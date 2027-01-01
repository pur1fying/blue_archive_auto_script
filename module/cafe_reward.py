import os
import json

import cv2
import time
import queue
import threading

from datetime import datetime, timezone

import numpy as np

from core import image, color, picture
from core.config.cafe_invite_switches import MARKER_NAME
from core.exception import FunctionCallTimeout, PackageIncorrect, RequestHumanTakeOver
from core.utils import merge_nearby_coordinates
from statistics import median


# ---------------------------------------------------------------------------
# Cafe interaction (patting students' heads) with closed-loop verification.
#
# The game disables patting in hide-UI / fullscreen mode, so every pat runs
# in normal UI mode.  A successful pat pops one of the reaction bubbles
# (heart / sweat / question mark) or triggers the relationship rank-up popup;
# we therefore:
#   1. make sure normal cafe UI is visible (recover a cafe left in fullscreen),
#   2. locate students by the "pat ready" marker (no gift menu needed),
#   3. click the head next to each marker,
#   4. verify the click ONLY by a reaction emote or rank-up popup; a marker
#      that merely disappears is never counted as success,
#   5. retry with slightly different offsets / re-locate when the student moved,
#   6. pan the cafe camera across the room so off-screen students are covered.
# ---------------------------------------------------------------------------

CAFE_PAT_READY_THRESHOLD = 0.55
CAFE_PAT_READY_SCALES = (0.70, 0.75, 0.80, 0.85, 0.90, 0.95, 1.00, 1.05, 1.10)
CAFE_EMOTE_THRESHOLD = 0.62
CAFE_EMOTE_EARLY_EXIT = 0.72
CAFE_EMOTE_SCALES = (0.70, 0.75, 0.80, 0.85, 0.90, 0.95, 1.00, 1.05)
CAFE_EMOTE_NAMES = ("happy", "sweat", "doubt")
# Click offsets relative to (marker center, marker template width/height).
# Live-measured working offset at 1280x720 is (0.65, 0.10): dx ~+34px with
# tw~53, dy ~+7px with th~68.  The first group covers the measured head grid
# dx/tw 0.60..0.75, dy/th 0.05..0.15 (head priority, working offset first);
# the wider fallbacks cover 0.80..1.15 * tw / 0.10..0.22 * th.  Bounded to
# 10 attempts.
CAFE_CLICK_OFFSETS = (
    (0.65, 0.10),
    (0.66, 0.10),
    (0.75, 0.10),
    (0.65, 0.15),
    (0.75, 0.05),
    (0.95, 0.10),
    (1.05, 0.10),
    (1.05, 0.22),
    (0.85, 0.22),
    (1.15, 0.10),
)
# Rank-up appears ~1.2-2.3s after the click (dark transition ~133s, fade-in
# ~134s, full RGB ~135s) and happy emotes were measured up to ~2.3s after the
# click log, so the base feedback window must exceed 3s.  While cafe chrome is
# hidden (transition / rank-up) the window extends dynamically up to
# CAFE_PAT_FEEDBACK_MAX_TIMEOUT; early exit still happens on emote / rank-up.
CAFE_PAT_FEEDBACK_TIMEOUT = 5.0
CAFE_PAT_FEEDBACK_MAX_TIMEOUT = 8.0
CAFE_PAT_FEEDBACK_TRANSITION_EXTEND = 1.5
CAFE_PAT_CONFIRM_DELAY = 0.35
# Fast crop-tracking radius around the last known marker position.
CAFE_PAT_MARKER_SEARCH_RADIUS = 70
# A marker re-detected within this radius of the last track position is treated
# as the same student walking.  Measured student walk speed is ~19px/s, so a
# student can leave this radius in ~3.6s; keeping it tight stops a neighbouring
# student's marker from being mistaken for the target.
CAFE_PAT_WALK_RADIUS = 70
# Confirmation radius when an emote has been seen (the target marker is gone
# right after a successful pat; pre-click neighbours are excluded by identity).
# Markers elsewhere on the frame never block this confirmation.
CAFE_PAT_EMOTE_CONFIRM_RADIUS = 50
# Emote search ROI top bound: top emotes near y~64 (template top around y~45)
# are cut off by a y0=95 or y0=50 bound.
CAFE_PAT_EMOTE_ROI_TOP = 35
# A marker within this radius of a pre-click neighbour position is that
# neighbour.  Walking neighbours drift ~19-21px/s, so the match radius grows
# with time since the snapshot (20 + 25*dt px, capped at 85px).  The cap stays
# below the ~92px spacing measured between adjacent students, so a neighbour
# 92px away is never confused with the target (nor vice versa).
CAFE_PAT_NEIGHBOUR_MATCH_RADIUS = 20
CAFE_PAT_NEIGHBOUR_DRIFT_PER_SEC = 25.0
CAFE_PAT_NEIGHBOUR_MAX_RADIUS = 85.0
# Relationship rank-up screen detection: RGB fast path (full feature, plus a
# relaxed white-banner path while cafe chrome is hidden) with a throttled OCR
# fallback on the banner text (e.g. "好感等级提升！").
CAFE_PAT_RANK_UP_OCR_REGION = (420, 575, 880, 670)
CAFE_PAT_RANK_UP_OCR_THROTTLE = 0.3
CAFE_PAT_RANK_UP_OCR_SLOW_INTERVAL = 1.5
CAFE_PAT_RANK_UP_FRAME_DIFF = 4.0
# Dismissal: tap the centre (floor in normal cafe, outside CAFE_UI_ZONE_RECTS),
# then require cafe chrome visible AND the rank-up detector false on 2
# consecutive frames before treating the overlay as dismissed.
CAFE_PAT_RANK_UP_DISMISS_TAPS = 4
CAFE_PAT_RANK_UP_VERIFY_WINDOW = 2.0
CAFE_PAT_RANK_UP_VERIFY_FRAMES = 2
CAFE_PAT_RANK_UP_VERIFY_POLL = 0.08
# Bounded wait for transition / fade frames before a pan swipe so the camera
# never swipes while a rank-up overlay is fading in.
CAFE_PAT_PAN_TRANSITION_WAIT = 3.5
# Bounded retries when the frame stays a busy transition after the wait, so a
# persistent chrome-less screen never burns every view slot / pan iteration.
CAFE_PAT_PAN_BUSY_RETRIES = 2
# Marker must stay absent (no target marker within walk radius, no speech bubble)
# for at least this long before the feedback wait stops watching.  Absence
# alone is NEVER a pat success: only an emote or rank-up confirms a pat.
CAFE_PAT_MARKER_GONE_MIN_ABSENT = 0.8
# Full-frame re-scan interval while tracking a marker that left the small crop.
CAFE_PAT_FULL_RESCAN_INTERVAL = 0.35
CAFE_PAT_VIEW_COUNT = 6
# GUI allows 4-15 pat rounds; honor the configured value (clamped to the GUI max).
CAFE_PAT_MAX_ROUNDS = 15
# Wall-clock budget per cafe interaction so pathological runs (e.g. stubborn
# markers retried across every offset) cannot drag on indefinitely.
CAFE_PAT_TOTAL_BUDGET = 480.0
CAFE_VIEW_SAME_SIMILARITY = 0.55
CAFE_VIEW_SAME_LIMIT = 2
CAFE_BUBBLE_WAIT = 3.0
CAFE_BUBBLE_MAX_WAITS = 3
# Cafe hide-UI / fullscreen recovery.  The game disables patting in fullscreen,
# so these helpers are only used to restore normal UI before patting/navigation.
CAFE_FULLSCREEN_TAP = (200, 640)
CAFE_FULLSCREEN_EXIT = (1227, 42)
# Entry probe uses a neutral scene point (top-center) where no UI button sits
# on cafe / main page layouts, so even a mis-gated probe cannot hit a control.
# The probe only runs after positive cafe evidence (pat-ready marker or speech
# bubble) has been detected on the frame, never on unknown screens.
CAFE_FULLSCREEN_PROBE_TAP = (640, 105)
CAFE_FULLSCREEN_EXIT_ATTEMPTS = 3
CAFE_FULLSCREEN_EXIT_WAIT = 0.8
CAFE_FULLSCREEN_PROBE_ATTEMPTS = 3
CAFE_FULLSCREEN_PROBE_WAIT = 0.5
# Shrink-button template (white rounded square interior + blue diagonal arrows)
# sits in the top-right corner in fullscreen.  The template is cropped inside
# the rounded square so it carries no theme wall/background pixels, and the ROI
# ends at y=64 well above the normal-UI expand button (white surface y~74-116),
# which uses the same glyph.
CAFE_FULLSCREEN_ICON_ROI = (1150, 0, 1280, 64)
CAFE_FULLSCREEN_ICON_THRESHOLD = 0.60
CAFE_FULLSCREEN_ICON_SCALES = (0.90, 0.95, 1.00, 1.05)
CAFE_FULLSCREEN_FRAME_DIFF = 8.0
# Scheduling / invitation / refresh-detection constants (schedule optimization v1.5).
CAFE_PAT_CYCLE_INTERVAL = 10800
CAFE_PAT_NEXT_BUFFER = 60
CAFE_REFRESH_START_DELAY = 20
CAFE_REFRESH_TAIL_WINDOW = 60
CAFE_REFRESH_GRACE = 2
CAFE_INVITE_REFRESH_MARGIN = 20
CAFE_INVITE_WINDOW = 2 * 3600
CAFE_INVITE_COOLDOWN_CONFIRM = 18 * 3600
CAFE_DEFAULT_RESETS = {'CN': [(8, 0, 0), (20, 0, 0)],
                       'Global': [(7, 0, 0), (19, 0, 0)],
                       'JP': [(7, 0, 0), (19, 0, 0)]}
_CAFE_CONTROL_EXCEPTIONS = (RequestHumanTakeOver, FunctionCallTimeout, PackageIncorrect)

# Normal-mode cafe UI rects in 1280x720 space: (x0, y0, x1, y1), inclusive.
# Patting is disabled in hide-UI mode, so this zone is always the normal-mode UI.
CAFE_UI_ZONE_RECTS = (
    (0, 0, 1280, 49),        # top bar (bar surface ends at y=45, shadow row 46)
    (0, 619, 1280, 720),     # bottom menu bar (unchanged)
    (0, 135, 112, 315),      # left 指定访问/随机访问 icons + labels
    (1131, 0, 1280, 139),    # top-right expand (fullscreen) button (unchanged)
    (690, 555, 960, 625),    # bottom-right 可购买 / 邀请券 labels (unchanged)
    (1121, 531, 1280, 720),  # right-bottom gift button / earnings panels (unchanged)
    (40, 72, 520, 126),      # 移动到1/2号店 + next-visit timer pills
    (20, 0, 92, 64),         # back circle button (circle center ~(57,31), radius ~32)
)
# Speech-bubble mask zeroes the same UI chrome, but the left rect only covers
# the actual button icons/labels so real bubbles overlapping the left edge stay
# detectable.
CAFE_BUBBLE_UI_RECTS = (
    (0, 0, 1280, 49),
    (0, 619, 1280, 720),
    (28, 140, 112, 330),
    (1131, 0, 1280, 139),
    (820, 555, 960, 630),
    (1121, 531, 1280, 720),
    (40, 72, 520, 126),
)

_CAFE_TEMPLATE_CACHE = {}
_CAFE_FALLBACK_WARNED = set()
# The pat-ready / emote / fullscreen-exit templates are currently captured on
# CN only (src/images/CN/cafe/).  Non-CN accounts resolve their own locale
# image dir first (CN, JP, Global_<lang>) and fall back to CN with a one-time
# warning per account source.


def _cafe_norm_img(img):
    """Normalize any screen resolution to the 1280x720 coordinate space used below."""
    if img is None:
        return None
    if img.shape[1] == 1280 and img.shape[0] == 720:
        return img
    return cv2.resize(img, (1280, 720), interpolation=cv2.INTER_AREA)


def _cafe_rects_mask(rects, h, w):
    """Boolean mask (True inside any inclusive (x0, y0, x1, y1) rect) for an h x w frame."""
    zone = np.zeros((h, w), dtype=bool)
    for x0, y0, x1, y1 in rects:
        zone[max(0, y0):min(h, y1 + 1), max(0, x0):min(w, x1 + 1)] = True
    return zone


def _cafe_yellow_mask(bgr):
    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(hsv, (14, 110, 150), (36, 255, 255))
    return cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))


def _cafe_template_dirs(self):
    """Ordered existing image dirs for this account: locale dir first, then CN.

    `identifier` is usually the real dir name (CN / JP / Global_en-us /
    Global_zh-tw / Global_ko-kr), but some call paths only set `server`
    (Global / JP).  Global without a locale suffix maps to Global_en-us.
    """
    identifier = getattr(self, "identifier", None)
    server = getattr(self, "server", None)
    candidates = []
    if identifier:
        candidates.append(identifier)
    if server:
        if server == "Global":
            if not (identifier and str(identifier).startswith("Global_")):
                candidates.append("Global_en-us")
        else:
            candidates.append(server)
    if "CN" not in candidates:
        candidates.append("CN")
    dirs = []
    for ident in candidates:
        if ident not in dirs and os.path.isdir("src/images/%s" % ident):
            dirs.append(ident)
    return dirs


def _cafe_template_path(self, name):
    identifier = getattr(self, "identifier", None)
    server = getattr(self, "server", None)
    source = identifier or server or "CN"
    for ident in _cafe_template_dirs(self):
        path = "src/images/%s/cafe/%s.png" % (ident, name)
        if os.path.exists(path):
            if ident == "CN" and source != "CN" and source not in _CAFE_FALLBACK_WARNED:
                _CAFE_FALLBACK_WARNED.add(source)
                logger = getattr(self, "logger", None)
                if logger is not None:
                    logger.warning(
                        "Cafe template '%s' not found for %s; falling back to CN cafe templates." % (name, source))
            return path
    return "src/images/CN/cafe/%s.png" % name


def _load_cafe_template(self, name, as_mask=False):
    path = _cafe_template_path(self, name)
    key = (path, as_mask)
    if key in _CAFE_TEMPLATE_CACHE:
        return _CAFE_TEMPLATE_CACHE[key]
    tpl = cv2.imread(path)
    if tpl is not None and as_mask:
        tpl = _cafe_yellow_mask(tpl)
    _CAFE_TEMPLATE_CACHE[key] = tpl
    return tpl


def _cafe_templates_available(self):
    if _load_cafe_template(self, "pat_ready", as_mask=True) is None:
        return False
    for name in CAFE_EMOTE_NAMES:
        if _load_cafe_template(self, "emote_" + name) is None:
            return False
    if _load_cafe_template(self, "fullscreen_exit") is None:
        return False
    return True


def detect_pat_ready_markers(self, img, normalize=True):
    """Return list of (score, cx, cy, tw, th) for every pat-ready marker."""
    tpl_mask = _load_cafe_template(self, "pat_ready", as_mask=True)
    if tpl_mask is None or img is None:
        return []
    if normalize:
        img = _cafe_norm_img(img)
    mask = _cafe_yellow_mask(img)
    candidates = []
    kernel = np.ones((21, 21), np.float32)
    for scale in CAFE_PAT_READY_SCALES:
        tw = max(8, int(tpl_mask.shape[1] * scale))
        th = max(8, int(tpl_mask.shape[0] * scale))
        if tw >= mask.shape[1] or th >= mask.shape[0]:
            continue
        tpl = cv2.resize(tpl_mask, (tw, th), interpolation=cv2.INTER_AREA)
        res = cv2.matchTemplate(mask, tpl, cv2.TM_CCOEFF_NORMED)
        dilated = cv2.dilate(res, kernel)
        ys, xs = np.where((res == dilated) & (res >= CAFE_PAT_READY_THRESHOLD))
        for y, x in zip(ys, xs):
            candidates.append((float(res[y, x]), int(x + tw // 2), int(y + th // 2), tw, th))
    candidates.sort(key=lambda c: -c[0])
    markers = []
    for c in candidates:
        if normalize and _in_cafe_ui_zone(c[1], c[2]):
            # Full-frame path: exclude yellow UI chrome (top bar / buttons)
            # that can false-positive and poison tracking/stray checks.
            continue
        if all((c[1] - k[1]) ** 2 + (c[2] - k[2]) ** 2 > 40 ** 2 for k in markers):
            markers.append(c)
    return markers


def _find_nearest_pat_marker(markers, x, y, max_dist):
    best = None
    best_dist = max_dist * max_dist
    for m in markers:
        dist = (m[1] - x) ** 2 + (m[2] - y) ** 2
        if dist <= best_dist:
            best = m
            best_dist = dist
    return best


def detect_cafe_emote(self, img, roi):
    """Look for a heart / sweat / question bubble inside roi."""
    img = _cafe_norm_img(img)
    x0, y0, x1, y1 = roi
    x0 = max(0, int(x0))
    y0 = max(0, int(y0))
    x1 = min(img.shape[1], int(x1))
    y1 = min(img.shape[0], int(y1))
    if x1 - x0 < 20 or y1 - y0 < 20:
        return None
    sub = img[y0:y1, x0:x1]
    best = None
    for name in CAFE_EMOTE_NAMES:
        tpl = _load_cafe_template(self, "emote_" + name)
        if tpl is None:
            continue
        for scale in CAFE_EMOTE_SCALES:
            tw = max(8, int(tpl.shape[1] * scale))
            th = max(8, int(tpl.shape[0] * scale))
            if tw > sub.shape[1] or th > sub.shape[0]:
                continue
            t = cv2.resize(tpl, (tw, th), interpolation=cv2.INTER_AREA)
            res = cv2.matchTemplate(sub, t, cv2.TM_CCOEFF_NORMED)
            _, max_val, _, loc = cv2.minMaxLoc(res)
            if max_val >= CAFE_EMOTE_THRESHOLD and (best is None or max_val > best[2]):
                best = (name, (x0 + loc[0] + tw // 2, y0 + loc[1] + th // 2), round(float(max_val), 3))
                if max_val >= CAFE_EMOTE_EARLY_EXIT:
                    return best
    return best


def _cafe_neighbour_positions(markers, tx, ty):
    """Timestamped positions of the markers present before a click, excluding the target."""
    r2 = CAFE_PAT_NEIGHBOUR_MATCH_RADIUS ** 2
    now = time.time()
    return [(m[1], m[2], now) for m in markers
            if (m[1] - tx) ** 2 + (m[2] - ty) ** 2 > r2]


def _cafe_neighbour_radius(neighbour, now=None):
    """Match radius for a neighbour snapshot, grown with elapsed time (walking students)."""
    if len(neighbour) >= 3:
        dt = max(0.0, (now if now is not None else time.time()) - neighbour[2])
    else:
        dt = 0.0
    return min(CAFE_PAT_NEIGHBOUR_MAX_RADIUS,
               CAFE_PAT_NEIGHBOUR_MATCH_RADIUS + CAFE_PAT_NEIGHBOUR_DRIFT_PER_SEC * dt)


def _cafe_is_neighbour_marker(marker, neighbours, now=None):
    """True when marker matches a pre-click neighbour position (time-scaled drift radius)."""
    if not neighbours:
        return False
    now = time.time() if now is None else now
    for neighbour in neighbours:
        radius = _cafe_neighbour_radius(neighbour, now)
        if (marker[1] - neighbour[0]) ** 2 + (marker[2] - neighbour[1]) ** 2 <= radius * radius:
            return True
    return False


def _cafe_find_target_marker(markers, x, y, radius, neighbours=None):
    """Nearest marker within radius of (x, y), ignoring pre-click neighbour markers."""
    best = None
    best_dist = radius * radius
    for m in markers:
        if _cafe_is_neighbour_marker(m, neighbours):
            continue
        dist = (m[1] - x) ** 2 + (m[2] - y) ** 2
        if dist <= best_dist:
            best = m
            best_dist = dist
    return best


def _cafe_markers_near(self, img, mx, my, radius, neighbours=None):
    """Detect pat-ready markers inside a small crop around (mx, my), ignoring neighbours."""
    if img is None:
        return []
    img = _cafe_norm_img(img)
    margin = 90
    x0 = max(0, int(mx - radius - margin))
    y0 = max(0, int(my - radius - margin))
    x1 = min(img.shape[1], int(mx + radius + margin))
    y1 = min(img.shape[0], int(my + radius + margin))
    if x1 - x0 < 20 or y1 - y0 < 20:
        return []
    sub = img[y0:y1, x0:x1]
    markers = detect_pat_ready_markers(self, sub, normalize=False)
    shifted = [(m[0], m[1] + x0, m[2] + y0, m[3], m[4]) for m in markers]
    r2 = radius * radius
    return [m for m in shifted
            if (m[1] - mx) ** 2 + (m[2] - my) ** 2 <= r2
            and not _cafe_is_neighbour_marker(m, neighbours)
            and not _in_cafe_ui_zone(m[1], m[2])]


def _cafe_marker_near(self, img, mx, my, radius, neighbours=None):
    """Nearest pat-ready marker within radius of (mx, my), ignoring pre-click neighbours."""
    markers = _cafe_markers_near(self, img, mx, my, radius, neighbours)
    if not markers:
        return None
    return _find_nearest_pat_marker(markers, mx, my, radius)


def detect_cafe_speech_bubbles(self, img):
    """Detect white speech bubbles (students talking) that may hide markers.

    Returns a list of (x, y, w, h) boxes.
    """
    if img is None:
        return []
    img = _cafe_norm_img(img)
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    white = cv2.inRange(img, (232, 232, 232), (255, 255, 255))
    mask = np.zeros_like(white)
    h, w = white.shape[:2]
    # normal UI: play area between the top bar and the bottom menu bar, with
    # UI buttons/pills zeroed so their white surfaces are never bubbles
    mask[min(95, h):min(618, h), :] = white[min(95, h):min(618, h), :]
    mask[_cafe_rects_mask(CAFE_BUBBLE_UI_RECTS, h, w)] = 0
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((9, 9), np.uint8))
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    bubbles = []
    for c in contours:
        x, y, bw, bh = cv2.boundingRect(c)
        if bw < 80 or bw > 340 or bh < 36 or bh > 135:
            continue
        aspect = bw / float(bh)
        if aspect < 1.25 or aspect > 5.0:
            continue
        area = cv2.contourArea(c)
        if area / float(bw * bh) < 0.42:
            continue
        sub = gray[y:y + bh, x:x + bw]
        dark = float((sub < 110).mean())
        if dark < 0.03 or dark > 0.40:
            continue
        bubbles.append((int(x), int(y), int(bw), int(bh)))
    return bubbles


def _cafe_bubble_overlaps(bubbles, x0, y0, x1, y1):
    for (bx, by, bw, bh) in bubbles:
        if bx < x1 and bx + bw > x0 and by < y1 and by + bh > y0:
            return True
    return False


def _cafe_marker_gone(self, img, mx, my, radius=CAFE_PAT_WALK_RADIUS, neighbours=None):
    """True when no target marker is within radius of (mx,my) and no speech bubble hides it.

    Markers matching a pre-click neighbour position are ignored, so a nearby
    student's marker cannot block confirmation of a successful pat.
    """
    if img is None:
        return False
    if _cafe_marker_near(self, img, mx, my, radius, neighbours) is not None:
        return False
    if _cafe_bubble_overlaps(detect_cafe_speech_bubbles(self, img), mx - 60, my - 75, mx + 60, my + 75):
        return False
    return True


def _cafe_poll_marker_absent(self, mx, my, min_absent=CAFE_PAT_MARKER_GONE_MIN_ABSENT, timeout=None,
                             neighbours=None):
    """Confirm that no target marker is near (mx,my) on the full frame for min_absent seconds.

    Returns ("gone", None) when absence is confirmed bubble-free,
    ("present", marker) when a target marker is found within the walk radius,
    ("rank_up", None) when the relationship rank-up screen appeared and was
    dismissed (the caller decides whether it counts for the current click), or
    ("unknown", None) when the screen is unavailable, covered by a bubble, or
    stuck on a transition / rank-up frame.
    Markers elsewhere on the frame (other students / walking neighbours) are
    informational only and never block target-absence confirmation.
    """
    if timeout is None:
        timeout = min_absent + 1.0
    start = time.time()
    deadline = start + timeout
    hard_deadline = start + timeout + CAFE_PAT_FEEDBACK_MAX_TIMEOUT
    absent_since = None
    while True:
        if not self.flag_run:
            return "unknown", None
        now = time.time()
        if absent_since is not None and now - absent_since >= min_absent:
            return "gone", None
        if now >= deadline:
            break
        self.update_screenshot_array()
        frame_time = time.time()
        img = self.latest_img_array
        if img is None:
            time.sleep(0.05)
            continue
        if _cafe_is_rank_up_screen(self, img):
            self.logger.info("Cafe pat: relationship rank-up screen detected while checking marker; tap to continue.")
            if _dismiss_cafe_rank_up(self):
                self.logger.info("Cafe pat: rank-up screen dismissed; cafe UI restored.")
                return "rank_up", None
            # dismissal failed: never declare the marker gone on this overlay,
            # and never re-tap the stuck overlay in this poll.
            self.logger.warning(
                "Cafe pat: rank-up screen could not be dismissed while checking marker; stop.")
            return "unknown", None
        if _cafe_is_transition_frame(self, img):
            # transition / fade frame: wait, never treat chrome-less frames as "gone"
            absent_since = None
            deadline = min(hard_deadline, max(deadline, frame_time + CAFE_PAT_FEEDBACK_TRANSITION_EXTEND))
            time.sleep(0.06)
            continue
        markers = detect_pat_ready_markers(self, img)
        found = _cafe_find_target_marker(markers, mx, my, CAFE_PAT_WALK_RADIUS, neighbours)
        if found is not None:
            return "present", found
        if _cafe_bubble_overlaps(detect_cafe_speech_bubbles(self, img),
                                 mx - 60, my - 75, mx + 60, my + 75):
            return "unknown", None
        if absent_since is None:
            absent_since = frame_time
        time.sleep(0.08)
    if absent_since is not None and time.time() - absent_since >= min_absent:
        return "gone", None
    return "unknown", None


_CAFE_WINNING_OFFSET = {}


def _cafe_offset_order(tw, th):
    """Return CAFE_CLICK_OFFSETS rotated so the last winning offset for this scale goes first."""
    start = _CAFE_WINNING_OFFSET.get((int(tw), int(th)), 0)
    if not 0 < start < len(CAFE_CLICK_OFFSETS):
        return CAFE_CLICK_OFFSETS
    return CAFE_CLICK_OFFSETS[start:] + CAFE_CLICK_OFFSETS[:start]


def _remember_cafe_offset(tw, th, offset):
    try:
        _CAFE_WINNING_OFFSET[(int(tw), int(th))] = CAFE_CLICK_OFFSETS.index(offset)
    except ValueError:
        pass


def _cafe_wait_bubbles_clear(self, region=None, timeout=CAFE_BUBBLE_WAIT):
    """Wait until speech bubbles (optionally overlapping region) are gone.

    Returns the freshest frame captured.
    """
    start = time.time()
    img = self.latest_img_array
    while time.time() - start < timeout:
        if not self.flag_run:
            return img
        self.update_screenshot_array()
        if self.latest_img_array is not None:
            img = self.latest_img_array
        bubbles = detect_cafe_speech_bubbles(self, img)
        if region is not None:
            bubbles = [b for b in bubbles if _cafe_bubble_overlaps([b], *region)]
        if not bubbles:
            return img
        time.sleep(0.25)
    self.update_screenshot_array()
    if self.latest_img_array is not None:
        img = self.latest_img_array
    return img


def _cafe_frame_similarity(img_a, img_b):
    """Normalized correlation of the cafe play area between two frames."""
    if img_a is None or img_b is None:
        return None
    img_a = _cafe_norm_img(img_a)
    img_b = _cafe_norm_img(img_b)
    # crop to the play area so static UI fragments (top pills, bottom-right
    # buttons) do not inflate similarity when the camera is panned
    a = cv2.cvtColor(img_a[140:555, 150:1100], cv2.COLOR_BGR2GRAY).astype(np.float32)
    b = cv2.cvtColor(img_b[140:555, 150:1100], cv2.COLOR_BGR2GRAY).astype(np.float32)
    a -= a.mean()
    b -= b.mean()
    denom = float(np.sqrt((a * a).sum() * (b * b).sum()))
    if denom <= 0:
        return None
    return float((a * b).sum() / denom)


_CAFE_RGB_FEATURE_CACHE = {}
# Phrase-level keys only: bare nouns ("好感度", "호감도", "ランク") appear in
# unrelated cafe / story text and must never trigger the rank-up overlay.
_CAFE_RANK_UP_TEXT_KEYS = (
    "好感等级", "好感等級", "等级提升", "等級提升",
    "ランクアップ", "rankup", "호감도랭크", "랭크업",
)


def _cafe_rank_up_feature(self):
    """RGB feature definition for the relationship rank-up screen (cached)."""
    feat = getattr(self, "rgb_feature", None)
    if isinstance(feat, dict) and "relationship_rank_up" in feat:
        return feat["relationship_rank_up"]
    names = []
    identifier = getattr(self, "identifier", None)
    server = getattr(self, "server", None)
    if identifier:
        names.append(identifier)
    if server:
        names.append(server)
    names.append("CN")
    for name in names:
        path = os.path.join("src", "rgb_feature", "%s.json" % name)
        if path in _CAFE_RGB_FEATURE_CACHE:
            return _CAFE_RGB_FEATURE_CACHE[path]
        if not os.path.exists(path):
            continue
        try:
            with open(path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            value = data.get("rgb_feature", {}).get("relationship_rank_up")
        except Exception:
            value = None
        _CAFE_RGB_FEATURE_CACHE[path] = value
        return value
    return None


def _cafe_rank_up_point_hits(img, feature):
    """Per-point RGB feature hits on a normalized frame (same ranges as match_rgb_feature)."""
    if feature is None or len(feature) < 2:
        return []
    pts, ranges = feature[0], feature[1]
    h, w = img.shape[:2]
    hits = []
    for point, rng in zip(pts, ranges):
        if len(rng) < 6:
            hits.append(False)
            continue
        x, y = int(point[0]), int(point[1])
        if not (0 <= x < w and 0 <= y < h):
            hits.append(False)
            continue
        b, g, r = (int(v) for v in img[y, x])
        hits.append(rng[0] <= r <= rng[1] and rng[2] <= g <= rng[3] and rng[4] <= b <= rng[5])
    return hits


def _cafe_rank_up_white_hits(feature, hits):
    """Number of matched white-banner points (all-white 245..255 feature ranges)."""
    if feature is None or len(feature) < 2:
        return 0
    ranges = feature[1]
    count = 0
    for i, ok in enumerate(hits):
        if not ok or i >= len(ranges) or len(ranges[i]) < 6:
            continue
        rng = ranges[i]
        if rng[0] >= 240 and rng[2] >= 240 and rng[4] >= 240:
            count += 1
    return count


def _cafe_rank_up_text_matches(text):
    """True when OCR text looks like the relationship rank-up banner."""
    if not text:
        return False
    t = "".join(str(text).split()).lower()
    if "好感" in t and any(k in t for k in ("等级", "等級", "提升")):
        return True
    for key in _CAFE_RANK_UP_TEXT_KEYS:
        if key in t:
            return True
    return False


def _cafe_small_gray(img):
    gray = cv2.cvtColor(_cafe_norm_img(img), cv2.COLOR_BGR2GRAY)
    return cv2.resize(gray, (320, 180), interpolation=cv2.INTER_AREA)


class _CafeOcrFrame:
    """Baas-compatible view of one frame for Ocr.get_region_res.

    get_region_res crops baas.latest_img_array using baas.ratio, so passing
    `self` directly would OCR whatever frame the screenshot thread last stored
    instead of the frame handed to the detector.  This shim exposes the
    normalized frame at ratio 1.0 while forwarding the OCR transport fields.
    """

    def __init__(self, baas, img):
        self.latest_img_array = img
        self.ratio = 1.0
        self.ocr_img_pass_method = getattr(baas, "ocr_img_pass_method", 1)
        self.shared_memory_name = getattr(baas, "shared_memory_name", "")
        self.logger = getattr(baas, "logger", None)


def _cafe_ocr_rank_up_text(self, img):
    """OCR the rank-up banner region of the passed frame; "" when unavailable."""
    ocr = getattr(self, "ocr", None)
    if ocr is None or img is None:
        return ""
    language = getattr(self, "ocr_language", None) or "zh-cn"
    try:
        text = ocr.get_region_res(
            baas=_CafeOcrFrame(self, _cafe_norm_img(img)),
            region=CAFE_PAT_RANK_UP_OCR_REGION,
            language=language,
            log_info="Cafe pat rank-up",
            candidates="",
        )
        return text or ""
    except Exception as exc:
        logger = getattr(self, "logger", None)
        if logger is not None:
            logger.warning("Cafe pat: rank-up OCR failed: %s" % exc)
        return ""


def _cafe_rank_up_ocr_match(self, img):
    """Throttled OCR check for the rank-up banner text (never raises)."""
    now = time.time()
    last_t = getattr(self, "_cafe_rank_up_ocr_t", 0.0)
    last_match = getattr(self, "_cafe_rank_up_ocr_match", False)
    last_small = getattr(self, "_cafe_rank_up_ocr_frame", None)
    if now - last_t < CAFE_PAT_RANK_UP_OCR_THROTTLE:
        return last_match
    small = None
    try:
        small = _cafe_small_gray(img)
        if last_small is not None:
            changed = float(np.abs(small.astype(np.int16) - last_small.astype(np.int16)).mean()) >= CAFE_PAT_RANK_UP_FRAME_DIFF
        else:
            changed = True
    except Exception:
        changed = True
    if not changed and now - last_t < CAFE_PAT_RANK_UP_OCR_SLOW_INTERVAL:
        return last_match
    text = _cafe_ocr_rank_up_text(self, img)
    matched = _cafe_rank_up_text_matches(text)
    # Stamp the throttle after the (possibly slow) OCR call returns so a slow
    # request cannot defeat the interval check on the very next frame.
    self._cafe_rank_up_ocr_t = time.time()
    self._cafe_rank_up_ocr_match = matched
    if small is not None:
        self._cafe_rank_up_ocr_frame = small
    if matched:
        logger = getattr(self, "logger", None)
        if logger is not None:
            logger.info("Cafe pat: rank-up OCR matched: %s" % text)
    return matched


def _cafe_rank_up_dark_hits(feature, hits):
    """Matched non-white (dark bottom-bar) feature points."""
    if feature is None or len(feature) < 2:
        return []
    ranges = feature[1]
    result = []
    for i, ok in enumerate(hits):
        if i >= len(ranges) or len(ranges[i]) < 6:
            continue
        rng = ranges[i]
        if rng[0] >= 240 and rng[2] >= 240 and rng[4] >= 240:
            continue
        result.append(bool(ok))
    return result


def _cafe_is_rank_up_screen(self, img, allow_ocr=True):
    """True when img shows the relationship rank-up ("好感等级提升！") screen.

    Fast path: full relationship_rank_up RGB feature match.  The rank-up
    overlay never shows cafe chrome; while chrome is hidden and no fullscreen
    shrink icon is visible, a strict RGB fallback (all 5 white-banner points
    plus every dark bottom-bar point) or a throttled OCR of the banner region
    is required, so a pure-white / bright theme / loading / story frame never
    matches.  OCR is skipped when self.ocr is None and never runs while cafe
    chrome is visible.
    """
    if img is None:
        return False
    img = _cafe_norm_img(img)
    feature = _cafe_rank_up_feature(self)
    hits = _cafe_rank_up_point_hits(img, feature)
    if hits and all(hits):
        return True
    if _cafe_chrome_visible(self, img):
        return False
    if _cafe_shrink_icon_visible(self, img):
        # fullscreen cafe: chrome hidden but not a rank-up overlay
        return False
    white = _cafe_rank_up_white_hits(feature, hits)
    if white >= 3:
        dark = _cafe_rank_up_dark_hits(feature, hits)
        if white >= 5 and dark and all(dark):
            return True
        if not allow_ocr:
            return False
        return _cafe_rank_up_ocr_match(self, img)
    if not allow_ocr:
        return False
    return _cafe_rank_up_ocr_match(self, img)


def _cafe_is_transition_frame(self, img):
    """True for busy transition frames: cafe chrome hidden, not rank-up, not fullscreen.

    Used while patting in normal UI: dark/white rank-up transition frames (and
    any other chrome-less frame) must be waited on, never treated as "marker
    gone".
    """
    if img is None:
        return False
    img = _cafe_norm_img(img)
    if _cafe_chrome_visible(self, img):
        return False
    if _cafe_shrink_icon_visible(self, img):
        return False
    return not _cafe_is_rank_up_screen(self, img)


def _cafe_clear_rank_up_sticky(self):
    """Clear a failed rank-up dismissal once normal cafe chrome is confirmed."""
    self._cafe_rank_up_dismiss_failed = False
    self._cafe_rank_up_ok_frames = 0


def _cafe_rank_up_guard(self):
    """Detect and dismiss the rank-up screen.

    Returns "none" (no rank-up screen), "dismissed" (rank-up was present and
    cafe chrome verified back on 2 consecutive frames) or "failed" (rank-up
    present but dismissal failed; callers must not scan/click/pan).  A failed
    dismissal stays sticky while the overlay remains up so callers never
    re-tap the same stuck screen; it is cleared only on 2 consecutive non-None
    frames with cafe chrome verified visible and the detector false, never on
    a missing frame or a single detector-false frame (fade / OCR miss).
    """
    self.update_screenshot_array()
    img = self.latest_img_array
    if img is None:
        self._cafe_rank_up_ok_frames = 0
        return "none"
    if not _cafe_is_rank_up_screen(self, img):
        if getattr(self, "_cafe_rank_up_dismiss_failed", False) and _cafe_chrome_visible(self, img):
            ok_frames = getattr(self, "_cafe_rank_up_ok_frames", 0) + 1
            if ok_frames >= CAFE_PAT_RANK_UP_VERIFY_FRAMES:
                self._cafe_rank_up_dismiss_failed = False
                ok_frames = 0
            self._cafe_rank_up_ok_frames = ok_frames
        else:
            self._cafe_rank_up_ok_frames = 0
        return "none"
    self._cafe_rank_up_ok_frames = 0
    if getattr(self, "_cafe_rank_up_dismiss_failed", False):
        self.logger.warning("Cafe pat: rank-up screen still up after failed dismissal; abort.")
        return "failed"
    self.logger.info("Cafe pat: relationship rank-up screen detected; tap to continue.")
    if _dismiss_cafe_rank_up(self):
        self.logger.info("Cafe pat: rank-up screen dismissed; cafe UI restored.")
        return "dismissed"
    self.logger.warning("Cafe pat: rank-up screen detected but could not be dismissed.")
    return "failed"


def _dismiss_cafe_rank_up(self):
    """Tap the relationship rank-up screen until the cafe UI is verified back.

    A tap only counts as dismissed when cafe chrome is visible AND the rank-up
    detector is false on 2 consecutive frames, so fade-in / fade-out frames
    never end the wait early.  Retries with a fresh tap while the screen is
    still up.  Returns True only when dismissal is verified.  A failed
    dismissal is sticky for the current stuck episode so callers do not
    immediately spend another full tap budget on the same overlay.
    """
    if getattr(self, "_cafe_rank_up_dismiss_failed", False):
        self.logger.warning("Cafe pat: rank-up dismissal already failed; not retrying taps.")
        return False
    for attempt in range(CAFE_PAT_RANK_UP_DISMISS_TAPS):
        if not self.flag_run:
            return False
        self.click(640, 360, wait_over=True)
        start = time.time()
        ok_frames = 0
        while time.time() - start < CAFE_PAT_RANK_UP_VERIFY_WINDOW:
            if not self.flag_run:
                return False
            self.update_screenshot_array()
            img = self.latest_img_array
            if img is not None and _cafe_chrome_visible(self, img) and not _cafe_is_rank_up_screen(self, img):
                ok_frames += 1
                if ok_frames >= CAFE_PAT_RANK_UP_VERIFY_FRAMES:
                    self._cafe_rank_up_dismiss_failed = False
                    self._cafe_rank_up_ok_frames = 0
                    return True
            else:
                ok_frames = 0
            time.sleep(CAFE_PAT_RANK_UP_VERIFY_POLL)
        self.logger.info("Cafe pat: rank-up screen still present after tap %s/%s; retry." % (
            attempt + 1, CAFE_PAT_RANK_UP_DISMISS_TAPS))
        time.sleep(0.15)
    self._cafe_rank_up_dismiss_failed = True
    return False


def _cafe_ui_visible(self, img):
    """Detect the blue bottom menu bar to tell whether cafe UI is shown."""
    if img is None:
        return False
    img = _cafe_norm_img(img)
    points = ((95, 635), (180, 644), (371, 644), (475, 633))
    hits = 0
    for x, y in points:
        b, g, r = (int(v) for v in img[y, x])
        if 130 <= b <= 175 and 78 <= g <= 120 and 48 <= r <= 92:
            hits += 1
    return hits >= 3


def _cafe_loading_frame(img):
    """True for near-black loading/transition frames (e.g. splash with a logo).

    A dark cafe theme still has a lit background, so only frames dominated by
    pure black pixels are skipped; uniform dark navy/blue scenes pass.
    Entry restore only: the pat flow uses _cafe_is_transition_frame (chrome
    hidden), which also catches non-black transitions such as the rank-up fade.
    """
    if img is None:
        return False
    img = _cafe_norm_img(img)
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    return float(gray.mean()) < 40 and float((gray < 24).mean()) > 0.5


def _cafe_shrink_icon_visible(self, img):
    """Detect the fullscreen shrink button at top-right via template matching.

    The template only covers the white surface and its blue diagonal arrows
    (cropped inside the rounded square, no wall border), so detection is
    independent of the cafe theme/background.  The ROI ends at y=64 because the
    normal-UI expand button (same glyph) starts at y~74.
    """
    if img is None:
        return False
    img = _cafe_norm_img(img)
    tpl = _load_cafe_template(self, "fullscreen_exit")
    if tpl is None:
        return False
    x0, y0, x1, y1 = CAFE_FULLSCREEN_ICON_ROI
    x0 = max(0, int(x0))
    y0 = max(0, int(y0))
    x1 = min(img.shape[1], int(x1))
    y1 = min(img.shape[0], int(y1))
    sub = img[y0:y1, x0:x1]
    if sub.size == 0:
        return False
    for scale in CAFE_FULLSCREEN_ICON_SCALES:
        tw = max(8, int(round(tpl.shape[1] * scale)))
        th = max(8, int(round(tpl.shape[0] * scale)))
        if tw > sub.shape[1] or th > sub.shape[0]:
            continue
        if (tw, th) == (tpl.shape[1], tpl.shape[0]):
            t = tpl
        else:
            t = cv2.resize(tpl, (tw, th), interpolation=cv2.INTER_AREA)
        res = cv2.matchTemplate(sub, t, cv2.TM_CCOEFF_NORMED)
        _, max_val, _, _ = cv2.minMaxLoc(res)
        if max_val >= CAFE_FULLSCREEN_ICON_THRESHOLD:
            return True
    return False


def _cafe_top_bar_visible(self, img):
    """Detect the fixed cafe top-bar chrome (blue back/home icons).

    The top bar is game UI chrome shared by every cafe theme, so these fixed
    pixel checks are theme-independent.
    """
    if img is None:
        return False
    img = _cafe_norm_img(img)
    points = ((1221, 22), (1243, 25), (1235, 19), (39, 21), (45, 22), (32, 54))
    hits = 0
    for x, y in points:
        b, g, r = (int(v) for v in img[y, x])
        if 130 <= b <= 175 and 78 <= g <= 120 and 48 <= r <= 92:
            hits += 1
    return hits >= 4


def _cafe_chrome_visible(self, img):
    """True when cafe UI chrome (bottom menu bar or top bar) is visible."""
    return _cafe_ui_visible(self, img) or _cafe_top_bar_visible(self, img)


def _cafe_frame_changed(img_a, img_b, threshold=CAFE_FULLSCREEN_FRAME_DIFF):
    """True when two frames differ substantially (e.g. the probe navigated away)."""
    if img_a is None or img_b is None:
        return False
    a = cv2.cvtColor(_cafe_norm_img(img_a), cv2.COLOR_BGR2GRAY)
    b = cv2.cvtColor(_cafe_norm_img(img_b), cv2.COLOR_BGR2GRAY)
    a = cv2.resize(a, (320, 180), interpolation=cv2.INTER_AREA).astype(np.int16)
    b = cv2.resize(b, (320, 180), interpolation=cv2.INTER_AREA).astype(np.int16)
    return float(np.abs(a - b).mean()) >= threshold


def _cafe_click_exit_fullscreen(self):
    """Click the shrink-icon exit button and verify that the cafe UI returns."""
    for attempt in range(CAFE_FULLSCREEN_EXIT_ATTEMPTS):
        self.click(CAFE_FULLSCREEN_EXIT[0], CAFE_FULLSCREEN_EXIT[1], wait_over=True)
        time.sleep(CAFE_FULLSCREEN_EXIT_WAIT)
        for _ in range(2):
            self.update_screenshot_array()
            img = self.latest_img_array
            if img is not None and (_cafe_chrome_visible(self, img) or color.match_rgb_feature(self, "main_page")):
                return True
            time.sleep(CAFE_FULLSCREEN_EXIT_WAIT)
        img = self.latest_img_array
        if img is not None and not _cafe_shrink_icon_visible(self, img):
            self.logger.info("Cafe entry: shrink icon gone but UI not detected (exit attempt %s/%s)." % (
                attempt + 1, CAFE_FULLSCREEN_EXIT_ATTEMPTS))
            return False
        self.logger.info("Cafe entry: shrink icon still visible after exit click (attempt %s/%s)." % (
            attempt + 1, CAFE_FULLSCREEN_EXIT_ATTEMPTS))
    return False


def _cafe_bubble_in_play_area(bubble):
    """True when a speech bubble sits in the cafe play area (not edge UI)."""
    x, y, w, h = bubble
    return x >= 95 and x + w <= 1110 and y >= 135 and y + h <= 590


def _cafe_cafe_scene_evidence(self, img):
    """Positive theme-independent evidence that img shows the cafe play area.

    Pat-ready markers are only drawn over the cafe scene (also while fullscreen
    hides the UI chrome), so they always prove we are in the cafe.  Speech
    bubbles count only when at least two are present or one sits in the play
    area: a single small bubble-like white patch near the top-right UI (seen on
    the main-page lobby) is not cafe evidence.
    """
    if img is None:
        return False
    if detect_pat_ready_markers(self, img):
        return True
    bubbles = detect_cafe_speech_bubbles(self, img)
    if len(bubbles) >= 2:
        return True
    return any(_cafe_bubble_in_play_area(b) for b in bubbles)


def _cafe_restore_entry_fullscreen(self):
    """Restore normal cafe UI only on positive cafe-fullscreen evidence.

    Theme-independent state machine using UI chrome + templates (no scene colors):
      a) cafe bottom/top bar visible -> done;
      b) main page -> done;
      c) loading frame -> skip;
      d) shrink-icon template visible -> click exit and verify UI returns;
      e) otherwise probe the neutral point (640,105) ONLY when the frame shows
         positive cafe play-area evidence (pat-ready marker or speech bubble),
         and click exit only if the shrink-icon template appears.  Unknown
         screens (login, other modules, popups, invite list) are never tapped.
    """
    self.update_screenshot_array()
    img = self.latest_img_array
    if img is None:
        return
    if _cafe_chrome_visible(self, img) or color.match_rgb_feature(self, "main_page"):
        return
    img = _cafe_norm_img(img)
    if _cafe_loading_frame(img):
        self.logger.info("Cafe entry: near-black loading/transition frame; skip fullscreen restore.")
        return
    if _cafe_shrink_icon_visible(self, img):
        self.logger.info("Cafe entry: shrink icon already visible; exiting fullscreen.")
        if _cafe_click_exit_fullscreen(self):
            self.logger.info("Cafe was left in fullscreen mode on entry; UI restored.")
        else:
            self.logger.warning("Cafe entry: shrink icon visible but UI did not restore after exit clicks.")
        return
    scene_evidence = _cafe_cafe_scene_evidence(self, img)
    # Rank-up detection runs only after the loading / fullscreen checks; the
    # relaxed path itself requires OCR banner text (or full RGB), so a bright
    # / white non-cafe frame never reaches dismissal here.
    if _cafe_is_rank_up_screen(self, img):
        self.logger.info("Cafe entry: relationship rank-up screen detected; tap to continue.")
        if _dismiss_cafe_rank_up(self):
            self.logger.info("Cafe entry: rank-up screen dismissed; cafe UI restored.")
        else:
            self.logger.warning("Cafe entry: rank-up screen detected but could not be dismissed.")
        return
    if not scene_evidence:
        self.logger.info("Cafe entry: no cafe fullscreen evidence; skip restore.")
        return
    before = img.copy()
    for attempt in range(CAFE_FULLSCREEN_PROBE_ATTEMPTS):
        self.logger.info("Cafe entry: probing fullscreen with tap @ (%s,%s) (attempt %s/%s)." % (
            CAFE_FULLSCREEN_PROBE_TAP[0], CAFE_FULLSCREEN_PROBE_TAP[1], attempt + 1, CAFE_FULLSCREEN_PROBE_ATTEMPTS))
        self.click(CAFE_FULLSCREEN_PROBE_TAP[0], CAFE_FULLSCREEN_PROBE_TAP[1], wait_over=True)
        time.sleep(CAFE_FULLSCREEN_PROBE_WAIT)
        self.update_screenshot_array()
        img = self.latest_img_array
        if img is None:
            continue
        if _cafe_chrome_visible(self, img) or color.match_rgb_feature(self, "main_page"):
            return
        if _cafe_loading_frame(img):
            self.logger.info("Cafe entry: loading/transition frame during probe; abort restore.")
            return
        if _cafe_shrink_icon_visible(self, img):
            if _cafe_click_exit_fullscreen(self):
                self.logger.info("Cafe was left in fullscreen mode on entry; UI restored.")
            else:
                self.logger.warning("Cafe entry: shrink icon appeared but UI did not restore after exit clicks.")
            return
        if _cafe_frame_changed(before, img):
            self.logger.info("Cafe entry: probe changed the frame without showing the shrink icon; abort restore.")
            return
    self.logger.info("Cafe entry: no shrink icon after %s probe(s); continue without restore." % CAFE_FULLSCREEN_PROBE_ATTEMPTS)


def _cafe_exit_fullscreen(self):
    """Tap the empty floor to reveal the shrink icon, then restore the cafe UI.

    Only call this from a known-cafe context (after to_cafe / verified cafe
    chrome): the first tap is a blind floor tap at CAFE_FULLSCREEN_TAP.
    """
    for _ in range(3):
        self.update_screenshot_array()
        if _cafe_chrome_visible(self, self.latest_img_array):
            return True
        self.click(CAFE_FULLSCREEN_TAP[0], CAFE_FULLSCREEN_TAP[1], wait_over=True)
        time.sleep(0.5)
        self.update_screenshot_array()
        img = self.latest_img_array
        if _cafe_chrome_visible(self, img):
            return True
        if not _cafe_shrink_icon_visible(self, img):
            continue
        if _cafe_click_exit_fullscreen(self):
            self.logger.info("Cafe fullscreen exited; UI restored.")
            return True
        # Exit-click budget is exhausted; do not re-tap the floor blindly.
        break
    self.logger.warning("Cafe fullscreen exit did not restore the UI.")
    return False


def _in_cafe_ui_zone(x, y):
    """True when (x, y) lies on normal-mode cafe UI chrome (never click/pat there)."""
    for x0, y0, x1, y1 in CAFE_UI_ZONE_RECTS:
        if x0 <= x <= x1 and y0 <= y <= y1:
            return True
    return False


def _wait_cafe_pat_feedback(self, mx, my, cx, cy, neighbours=None):
    """Wait for the result of a pat click.

    Returns "rank_up" (rank-up screen detected and verified dismissed), an
    emote name, "rank_up_failed" (rank-up screen detected but dismissal failed;
    the caller must abort this student), "marker_gone" (no target marker within
    the walk radius of the tracked position and no bubble for >= 0.8s, emote
    never seen; absence alone is NOT a success), or None when nothing
    conclusive happened within the timeout.

    The window is CAFE_PAT_FEEDBACK_TIMEOUT (rank-up / emotes may appear >2.3s
    after the click) and extends dynamically up to CAFE_PAT_FEEDBACK_MAX_TIMEOUT
    while cafe chrome is hidden (transition / rank-up).  Early exit happens on
    emote confirmation or rank-up.

    `neighbours` are timestamped (x, y, t) positions of the other markers
    present before the click.  They are never adopted as the tracked student
    and never block the confirmation of a successful pat; markers elsewhere on
    the frame are informational only.
    """
    # clip the emote ROI to the play area so UI chrome near the edges is excluded
    roi = (cx - 150, max(CAFE_PAT_EMOTE_ROI_TOP, cy - 170), cx + 160, min(618, cy + 50))
    start = time.time()
    deadline = start + CAFE_PAT_FEEDBACK_TIMEOUT
    hard_deadline = start + CAFE_PAT_FEEDBACK_MAX_TIMEOUT
    track_x, track_y = mx, my
    absent_since = None
    last_full_check = 0.0
    processed = False
    while True:
        _cafe_refresh_check(self)
        if not self.flag_run:
            return None
        if time.time() >= deadline:
            break
        self.update_screenshot_array()
        frame_time = time.time()
        img = self.latest_img_array
        if img is None:
            if frame_time >= deadline:
                break
            time.sleep(0.05)
            continue
        if processed and frame_time >= deadline:
            break
        processed = True
        if _cafe_is_rank_up_screen(self, img):
            self.logger.info("Cafe pat triggered relationship rank up; tap to continue.")
            if _dismiss_cafe_rank_up(self):
                return "rank_up"
            # Dismissal failed: never report success on the overlay and do not
            # re-tap it; tell the caller to abort this student.
            self.logger.warning("Cafe pat: rank-up screen could not be dismissed; abort feedback wait.")
            return "rank_up_failed"
        if _cafe_is_transition_frame(self, img):
            # Rank-up transition / fade frame: wait and extend the window.
            absent_since = None
            deadline = min(hard_deadline, max(deadline, frame_time + CAFE_PAT_FEEDBACK_TRANSITION_EXTEND))
            time.sleep(0.04)
            continue
        near = _cafe_marker_near(self, img, track_x, track_y,
                                 CAFE_PAT_MARKER_SEARCH_RADIUS, neighbours)
        hit = detect_cafe_emote(self, img, roi)
        if hit is not None:
            name, pos, score = hit
            # Success = emote at the click ROI + target marker absent within
            # the confirm radius (bubble-free); other markers never veto it.
            if _cafe_marker_gone(self, img, track_x, track_y,
                                 CAFE_PAT_EMOTE_CONFIRM_RADIUS, neighbours):
                self.logger.info("Cafe pat feedback detected: %s at %s (score %s)" % (name, pos, score))
                return name
            # Emote may belong to a neighbour or our marker is still there:
            # keep tracking our marker below.
        if near is not None:
            # Follow the same marker while the student is still walking.
            track_x, track_y = near[1], near[2]
            absent_since = None
            last_full_check = 0.0
        else:
            now = time.time()
            walked = None
            if now - last_full_check >= CAFE_PAT_FULL_RESCAN_INTERVAL:
                last_full_check = now
                markers = detect_pat_ready_markers(self, img)
                walked = _cafe_find_target_marker(
                    markers, track_x, track_y, CAFE_PAT_WALK_RADIUS, neighbours)
                if walked is not None:
                    track_x, track_y = walked[1], walked[2]
            if walked is not None:
                absent_since = None
            elif _cafe_bubble_overlaps(detect_cafe_speech_bubbles(self, img),
                                       track_x - 60, track_y - 75, track_x + 60, track_y + 75):
                absent_since = None
            elif absent_since is None:
                absent_since = frame_time
        if time.time() >= deadline:
            break
        time.sleep(0.04)
    if absent_since is not None and time.time() - absent_since >= CAFE_PAT_MARKER_GONE_MIN_ABSENT:
        self.logger.info("Cafe pat: pat-ready marker absent >= %.1fs after click without emote; leave for next pass." % (
            CAFE_PAT_MARKER_GONE_MIN_ABSENT))
        return "marker_gone"
    return None


def _cafe_capture(self):
    """Return a fresh frame, retrying once when the screenshot is missing."""
    self.update_screenshot_array()
    img = self.latest_img_array
    if img is None:
        time.sleep(0.05)
        self.update_screenshot_array()
        img = self.latest_img_array
    return img


def _pat_cafe_student(self, marker):
    _, mx, my, tw, th = marker
    blocked_only = True
    clicked = False
    clicked_offset = None
    offset_idx = 0
    bubble_waits = 0
    offsets = _cafe_offset_order(tw, th)
    click_neighbours = []
    while offset_idx < len(offsets):
        _cafe_refresh_check(self)
        if not self.flag_run:
            return "failed"
        # Never click while the rank-up screen is up.  A rank-up found here was
        # not triggered by a new click: dismiss and resume the scan without
        # counting a new success.
        guard = _cafe_rank_up_guard(self)
        if guard == "failed":
            self.logger.warning("Cafe pat: rank-up screen still up; abort current student.")
            return "failed"
        if guard == "dismissed":
            if clicked:
                self.logger.info("Cafe pat success (relationship rank up).")
                _remember_cafe_offset(tw, th, clicked_offset)
                return "success"
            self.logger.info("Cafe pat: rank-up screen dismissed; resume scan.")
            return "gone"
        fx, fy = offsets[offset_idx]
        # re-locate the marker right before clicking: students walk around
        img = _cafe_capture(self)
        if img is None:
            self.logger.info(
                "Cafe pat: screen unavailable near (%s,%s); leave for next pass." % (mx, my))
            return "failed"
        if _cafe_is_rank_up_screen(self, img):
            if _dismiss_cafe_rank_up(self):
                if clicked:
                    self.logger.info("Cafe pat success (relationship rank up).")
                    _remember_cafe_offset(tw, th, clicked_offset)
                    return "success"
                self.logger.info("Cafe pat: rank-up screen dismissed; resume scan.")
                return "gone"
            self.logger.warning("Cafe pat: rank-up screen still up; abort current student.")
            return "failed"
        markers = detect_pat_ready_markers(self, img)
        cur = _cafe_find_target_marker(
            markers, mx, my, CAFE_PAT_WALK_RADIUS, click_neighbours if clicked else None)
        if cur is None:
            bubbles = detect_cafe_speech_bubbles(self, img)
            hidden = _cafe_bubble_overlaps(bubbles, mx - 60, my - 75, mx + 60, my + 75)
            if hidden and bubble_waits < CAFE_BUBBLE_MAX_WAITS:
                bubble_waits += 1
                self.logger.info(
                    "Cafe pat: speech bubble hides marker near (%s,%s); wait for it to clear." % (mx, my))
                _cafe_wait_bubbles_clear(self, (mx - 60, my - 75, mx + 60, my + 75), CAFE_BUBBLE_WAIT)
                continue
            if clicked:
                if hidden:
                    self.logger.info(
                        "Cafe pat: marker near (%s,%s) is still covered by a speech bubble; leave for next pass." % (mx, my))
                    return "failed"
                status, found = _cafe_poll_marker_absent(self, mx, my, neighbours=click_neighbours)
                if status == "rank_up":
                    # Rank-up screen appeared right after this student's click
                    # and was dismissed: the pat landed.
                    self.logger.info("Cafe pat success (relationship rank up).")
                    _remember_cafe_offset(tw, th, (fx, fy))
                    return "success"
                if status == "gone":
                    # Marker absence alone is not proof of a pat (student may
                    # have walked off / been occluded): never count it as success.
                    self.logger.info("Cafe pat: marker gone without emote; leave for next pass.")
                    return "failed"
                if status == "present":
                    mx, my, tw, th = found[1], found[2], found[3], found[4]
                    offsets = _cafe_offset_order(tw, th)
                    offset_idx += 1
                    continue
                self.logger.info(
                    "Cafe pat: marker near (%s,%s) could not be confirmed gone; leave for next pass." % (mx, my))
                return "failed"
            if hidden:
                self.logger.info(
                    "Cafe pat: marker near (%s,%s) is still covered by a speech bubble; skip for now." % (mx, my))
                return "gone"
            self.logger.info("Pat-ready marker near (%s,%s) is gone; skip." % (mx, my))
            return "gone"
        mx, my, tw, th = cur[1], cur[2], cur[3], cur[4]
        offsets = _cafe_offset_order(tw, th)
        cx = int(round(mx + tw * fx))
        cy = int(round(my + th * fy))
        if _in_cafe_ui_zone(cx, cy):
            offset_idx += 1
            continue
        bubbles = detect_cafe_speech_bubbles(self, img)
        if _cafe_bubble_overlaps(bubbles, cx - 55, cy - 65, cx + 55, cy + 55):
            if bubble_waits < CAFE_BUBBLE_MAX_WAITS:
                bubble_waits += 1
                self.logger.info(
                    "Cafe pat: speech bubble covers click target @ (%s,%s); wait for it to clear." % (cx, cy))
                _cafe_wait_bubbles_clear(self, (cx - 55, cy - 65, cx + 55, cy + 55), CAFE_BUBBLE_WAIT)
                continue
            self.logger.info(
                "Cafe pat: speech bubble still covers @ (%s,%s); try another offset." % (cx, cy))
            offset_idx += 1
            continue
        blocked_only = False
        clicked = True
        clicked_offset = (fx, fy)
        # Snapshot the neighbours present before the click (timestamped) so
        # their markers are never mistaken for the tracked student walking away.
        click_neighbours = _cafe_neighbour_positions(markers, mx, my)
        self.logger.info("Cafe pat: marker @ (%s,%s) -> click @ (%s,%s) offset=(%.2f,%.2f)" % (
            mx, my, cx, cy, fx, fy))
        self.click(cx, cy, wait_over=True)
        feedback = _wait_cafe_pat_feedback(self, mx, my, cx, cy, neighbours=click_neighbours)
        if feedback == "rank_up_failed":
            self.logger.warning("Cafe pat: rank-up screen still up; abort current student.")
            return "failed"
        if feedback == "rank_up":
            self.logger.info("Cafe pat success (relationship rank up).")
            _remember_cafe_offset(tw, th, (fx, fy))
            return "success"
        if feedback == "marker_gone":
            # Marker disappeared without any emote/rank-up: do NOT count as
            # success and do not click further on this student.
            self.logger.info("Cafe pat: marker gone without emote; leave for next pass.")
            return "failed"
        if feedback is not None:
            time.sleep(CAFE_PAT_CONFIRM_DELAY)
            # The rank-up screen may replace the emote right after the click;
            # dismiss it before confirming (never scan/click on the overlay).
            guard = _cafe_rank_up_guard(self)
            if guard == "failed":
                self.logger.warning("Cafe pat: rank-up screen still up; abort current student.")
                return "failed"
            img = _cafe_capture(self)
            if img is not None:
                markers = detect_pat_ready_markers(self, img)
                still = _cafe_find_target_marker(
                    markers, mx, my, CAFE_PAT_WALK_RADIUS, click_neighbours)
                if still is None:
                    bubbles = detect_cafe_speech_bubbles(self, img)
                    hit2 = detect_cafe_emote(
                        self, img,
                        (cx - 150, max(CAFE_PAT_EMOTE_ROI_TOP, cy - 170),
                         cx + 160, min(618, cy + 50)))
                    if hit2 is not None:
                        ex, ey = hit2[1]
                        d2_target = (ex - mx) ** 2 + (ey - my) ** 2
                        d2_neighbour = min(
                            ((ex - nb[0]) ** 2 + (ey - nb[1]) ** 2 for nb in click_neighbours),
                            default=None)
                        if d2_neighbour is None or d2_target <= d2_neighbour:
                            bubbles = [
                                b for b in bubbles
                                if not (b[0] - 8 <= ex <= b[0] + b[2] + 8
                                        and b[1] - 8 <= ey <= b[1] + b[3] + 8)
                            ]
                    if not _cafe_bubble_overlaps(bubbles, mx - 60, my - 75, mx + 60, my + 75):
                        self.logger.info("Cafe pat success (emote: %s)." % feedback)
                        _remember_cafe_offset(tw, th, (fx, fy))
                        return "success"
                    self.logger.info(
                        "Cafe pat: %s emote seen but marker area is covered by a speech bubble; try another offset." % feedback)
                else:
                    mx, my, tw, th = still[1], still[2], still[3], still[4]
                    offsets = _cafe_offset_order(tw, th)
                    self.logger.info("Cafe pat feedback seen but marker is still there; try another offset.")
            else:
                self.logger.info(
                    "Cafe pat: %s emote seen but screen unavailable for confirmation; try another offset." % feedback)
        else:
            # No emote within timeout: check for a late rank-up screen first,
            # then re-detect markers on the FULL frame.
            guard = _cafe_rank_up_guard(self)
            if guard == "failed":
                self.logger.warning("Cafe pat: rank-up screen still up; abort current student.")
                return "failed"
            if guard == "dismissed":
                self.logger.info("Cafe pat success (relationship rank up).")
                _remember_cafe_offset(tw, th, (fx, fy))
                return "success"
            img = _cafe_capture(self)
            if img is not None:
                markers = detect_pat_ready_markers(self, img)
                still = _cafe_find_target_marker(
                    markers, mx, my, CAFE_PAT_WALK_RADIUS, click_neighbours)
                if still is not None:
                    mx, my, tw, th = still[1], still[2], still[3], still[4]
                    offsets = _cafe_offset_order(tw, th)
                    self.logger.info(
                        "Cafe pat: no feedback detected; marker moved to (%s,%s); try another offset." % (mx, my))
                else:
                    # Markers elsewhere on the frame (other students / walking
                    # neighbours) are informational only: they are neither
                    # adopted nor allowed to block the target-absence check.
                    status, found = _cafe_poll_marker_absent(self, mx, my, neighbours=click_neighbours)
                    if status == "rank_up":
                        self.logger.info("Cafe pat success (relationship rank up).")
                        _remember_cafe_offset(tw, th, (fx, fy))
                        return "success"
                    if status == "gone":
                        self.logger.info("Cafe pat: marker gone without emote; leave for next pass.")
                        return "failed"
                    if status == "present":
                        mx, my, tw, th = found[1], found[2], found[3], found[4]
                        offsets = _cafe_offset_order(tw, th)
                        self.logger.info(
                            "Cafe pat: no feedback detected; marker moved to (%s,%s); try another offset." % (mx, my))
                    else:
                        self.logger.info("Cafe pat: no feedback detected; try another offset.")
            else:
                self.logger.info("Cafe pat: no feedback detected and screen unavailable; try another offset.")
        offset_idx += 1
    if blocked_only:
        return "blocked"
    return "failed"


def _cafe_pan_wait_stable(self, timeout=None):
    """Wait out transition / fade frames and handle rank-up before a pan swipe.

    Returns "ready" when the frame is stable enough to swipe, "rank_up" when
    the pan must not swipe because the rank-up screen was present (dismissed
    or stuck), "busy" when the frame is still a busy transition after the
    bounded wait, or "stopped" when the run was stopped.
    """
    if timeout is None:
        timeout = CAFE_PAT_PAN_TRANSITION_WAIT
    start = time.time()
    while True:
        if not self.flag_run:
            return "stopped"
        guard = _cafe_rank_up_guard(self)
        if guard == "failed":
            self.logger.warning("Cafe pat: rank-up screen still up; abort pan.")
            return "rank_up"
        if guard == "dismissed":
            self.logger.info("Cafe pat: rank-up screen dismissed; resume scan.")
            return "rank_up"
        img = self.latest_img_array
        if img is not None and not _cafe_is_transition_frame(self, img):
            return "ready"
        if time.time() - start >= timeout:
            self.logger.info("Cafe pat: frame still transitioning; skip pan swipe.")
            return "busy"
        time.sleep(0.08)
        self.update_screenshot_array()


def _cafe_pan_to_left_edge(self):
    """Pan left until the camera reaches the left edge (works from any start view).

    Returns "ok" when the pan finished (left edge reached or swipe budget
    spent), "rank_up" when aborted for the relationship rank-up screen
    (dismissed or stuck), "busy" when the frame stayed a busy transition
    (bounded retries, never 8 full waits) or "stopped" when the run stopped.
    """
    prev_img = None
    same = 0
    swipes_done = 0
    busy = 0
    while swipes_done < 8:
        if not self.flag_run:
            return "stopped"
        status = _cafe_pan_wait_stable(self)
        if status == "busy":
            busy += 1
            if busy > CAFE_PAT_PAN_BUSY_RETRIES:
                self.logger.info("Cafe pat: frame still transitioning during left pan; stop panning.")
                return "busy"
            continue
        if status != "ready":
            return status
        busy = 0
        self.swipe(300, 430, 1050, 430, duration=0.5)
        swipes_done += 1
        time.sleep(0.8)
        self.update_screenshot_array()
        status = _cafe_pan_wait_stable(self)
        if status != "ready":
            if status == "busy":
                busy += 1
                if busy > CAFE_PAT_PAN_BUSY_RETRIES:
                    self.logger.info("Cafe pat: frame still transitioning during left pan; stop panning.")
                    return "busy"
                continue
            return status
        busy = 0
        img = self.latest_img_array
        if prev_img is not None:
            sim = _cafe_frame_similarity(prev_img, img)
            if sim is not None and sim >= CAFE_VIEW_SAME_SIMILARITY:
                same += 1
                if same >= CAFE_VIEW_SAME_LIMIT:
                    return "ok"
            else:
                same = 0
        prev_img = img.copy() if img is not None else None
    return "ok"


def _cafe_pan_right_step(self):
    """Pan right one step.

    Returns "ok" after a real swipe, "rank_up" when aborted for the rank-up
    screen (dismissed or stuck), "busy" when the frame stayed a busy
    transition past the bounded wait (no swipe happened) or "stopped" when
    the run stopped.
    """
    if not self.flag_run:
        return "stopped"
    status = _cafe_pan_wait_stable(self)
    if status != "ready":
        return status
    self.swipe(1050, 430, 300, 430, duration=0.5)
    time.sleep(0.8)
    self.update_screenshot_array()
    status = _cafe_pan_wait_stable(self)
    if status == "busy":
        # Swipe already happened; the next frame is still transitioning.
        return "ok"
    if status != "ready":
        return status
    return "ok"


def _interaction_for_cafe_solve_method3_legacy(self):
    zoom_out(self)
    max_times = self.config.cafe_reward_affection_pat_round
    self.logger.info("Pat Round : [ " + str(max_times) + " ]")
    for i in range(0, max_times):
        cafe_to_gift(self)
        res = find_student_position(self)
        if len(res) == 0:
            continue
        self.logger.info("Find " + str(len(res)) + " interactions")
        for j in range(0, len(res)):
            self.click(res[j][0], min(res[j][1], 591), wait_over=True)
        if i != max_times - 1:
            time.sleep(2)
            to_cafe(self)
            self.click(68, 636, wait_over=True, duration=1)
            self.click(1169, 90, wait_over=True, duration=1)


def _cafe_ensure_normal_ui(self, known_cafe=False):
    """Make sure the cafe is in normal UI mode (patting is disabled in fullscreen).

    The shrink-icon template is the authoritative fullscreen signal.  Unknown
    screens are never blind-tapped: the floor tap in `_cafe_exit_fullscreen`
    only runs when `known_cafe` is True (caller already normalized to the cafe
    via to_cafe or verified cafe chrome).  A relationship rank-up overlay on
    entry is dismissed first.  Returns True only when cafe UI chrome is
    verified visible.
    """
    self.update_screenshot_array()
    img = self.latest_img_array
    if img is not None and _cafe_is_rank_up_screen(self, img):
        self.logger.info("Cafe pat: relationship rank-up screen detected; tap to continue.")
        if _dismiss_cafe_rank_up(self):
            self.logger.info("Cafe pat: rank-up screen dismissed; cafe UI restored.")
            self.update_screenshot_array()
            img = self.latest_img_array
        else:
            self.logger.warning("Cafe pat: rank-up screen detected but could not be dismissed; abort.")
            return False
    if img is not None and _cafe_chrome_visible(self, img):
        _cafe_clear_rank_up_sticky(self)
        return True
    if img is not None and _cafe_shrink_icon_visible(self, img):
        self.logger.info("Cafe pat: fullscreen shrink icon visible; exiting fullscreen before patting.")
        if _cafe_click_exit_fullscreen(self):
            self.update_screenshot_array()
            if _cafe_chrome_visible(self, self.latest_img_array):
                _cafe_clear_rank_up_sticky(self)
                return True
    if not known_cafe:
        return False
    if _cafe_exit_fullscreen(self):
        self.update_screenshot_array()
        if _cafe_chrome_visible(self, self.latest_img_array):
            _cafe_clear_rank_up_sticky(self)
            return True
    return False


class _CafeRefreshDetected(Exception):
    """Internal signal: the 04:00/16:00 student refresh happened mid-run."""


def _cafe_resets(self):
    scheduler = getattr(self, "scheduler", None)
    resets = []
    if scheduler is not None and hasattr(scheduler, "get_daily_reset"):
        resets = scheduler.get_daily_reset('cafe_reward')
    if resets:
        return [tuple(x) for x in resets]
    logger = getattr(self, "logger", None)
    if logger is not None:
        logger.warning("cafe_reward daily_reset missing; fallback to server default.")
    server = getattr(self, "server", None)
    return CAFE_DEFAULT_RESETS.get(server, CAFE_DEFAULT_RESETS['CN'])


def _cafe_next_reset_epoch(self, after_ts):
    resets = _cafe_resets(self)
    if not resets:
        return None
    day = datetime.fromtimestamp(after_ts, tz=timezone.utc).replace(
        hour=0, minute=0, second=0, microsecond=0)
    base = day.timestamp()
    best = None
    for h, m, s in resets:
        ts = base + h * 3600 + m * 60 + s
        if ts <= after_ts:
            ts += 86400
        if best is None or ts < best:
            best = ts
    return best


def _cafe_last_reset_epoch(self, now_ts):
    resets = _cafe_resets(self)
    if not resets:
        return None
    day = datetime.fromtimestamp(now_ts, tz=timezone.utc).replace(
        hour=0, minute=0, second=0, microsecond=0)
    base = day.timestamp()
    best = None
    for h, m, s in resets:
        ts = base + h * 3600 + m * 60 + s
        if ts > now_ts:
            ts -= 86400
        if best is None or ts > best:
            best = ts
    return best


def _cafe_event_interval_warning(self):
    scheduler = getattr(self, "scheduler", None)
    if scheduler is None or not hasattr(scheduler, "get_interval"):
        return
    try:
        interval = scheduler.get_interval('cafe_reward')
    except Exception:
        return
    if interval != CAFE_PAT_CYCLE_INTERVAL:
        logger = getattr(self, "logger", None)
        if logger is not None:
            logger.warning(
                "cafe_reward event interval %s != %s; using fixed 3h pat cycle." % (
                    interval, CAFE_PAT_CYCLE_INTERVAL))


def _cafe_pat_delay_plan(self, now=None):
    now = time.time() if now is None else now
    _cafe_event_interval_warning(self)
    interval = CAFE_PAT_CYCLE_INTERVAL
    last_reset = _cafe_last_reset_epoch(self, now)
    next_reset = _cafe_next_reset_epoch(self, now)
    if last_reset is not None and (now - last_reset) <= CAFE_REFRESH_TAIL_WINDOW:
        # Run finished within 60s after a refresh (may have crossed it unseen):
        # schedule the first round right after this refresh.
        target = last_reset + CAFE_REFRESH_START_DELAY
        return max(CAFE_PAT_NEXT_BUFFER, target - now), "refresh_align", next_reset
    nominal = now + interval + CAFE_PAT_NEXT_BUFFER
    if next_reset is not None and nominal >= next_reset:
        target = next_reset + CAFE_REFRESH_START_DELAY
        return max(0.0, target - now), "refresh_align", next_reset
    return interval + CAFE_PAT_NEXT_BUFFER, "interval", next_reset


def _cafe_next_pat_delay(self, now=None):
    return _cafe_pat_delay_plan(self, now)[0]


def _cafe_invite_window_open(self, now=None):
    now = time.time() if now is None else now
    last_reset = _cafe_last_reset_epoch(self, now)
    return last_reset is not None and (now - last_reset) <= CAFE_INVITE_WINDOW


def _cafe_invite_margin_ok(self, now=None):
    now = time.time() if now is None else now
    next_reset = _cafe_next_reset_epoch(self, now)
    return next_reset is None or (next_reset - now) >= CAFE_INVITE_REFRESH_MARGIN


def _cafe_invite_allowed(self, now=None):
    now = time.time() if now is None else now
    return _cafe_invite_window_open(self, now) and _cafe_invite_margin_ok(self, now)


def _cafe_refresh_check(self, now=None):
    epoch = getattr(self, "_cafe_refresh_epoch", None)
    if epoch is None:
        return
    now = time.time() if now is None else now
    if now >= epoch + CAFE_REFRESH_GRACE:
        raise _CafeRefreshDetected(
            "cafe refresh detected at %s (refresh epoch %s)" % (now, epoch))


def _cafe_format_epoch(ts):
    if ts is None:
        return "none"
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


def _cafe_batch_label(self, ts):
    resets = _cafe_resets(self)
    if not resets:
        return "unknown"
    day = datetime.fromtimestamp(ts, tz=timezone.utc).replace(
        hour=0, minute=0, second=0, microsecond=0)
    base = day.timestamp()
    best_label = "unknown"
    best_ts = None
    for h, m, s in resets:
        rts = base + h * 3600 + m * 60 + s
        if rts > ts:
            rts -= 86400
        if best_ts is None or rts > best_ts:
            best_ts = rts
            best_label = datetime.fromtimestamp(rts).strftime("%H:%M")
    return best_label


def interaction_for_cafe_solve_method3(self):
    self._cafe_attempt_patted = 0
    try:
        _interaction_for_cafe_solve_method3_impl(self)
    except _CafeRefreshDetected:
        patted = getattr(self, "_cafe_attempt_patted", 0)
        self._cafe_run_patted = getattr(self, "_cafe_run_patted", 0) + patted
        self.logger.info(
            "Cafe interaction interrupted by refresh: %s student(s) patted this attempt." % patted)
        raise
    self._cafe_run_patted = getattr(self, "_cafe_run_patted", 0) + getattr(self, "_cafe_attempt_patted", 0)


def _interaction_for_cafe_solve_method3_impl(self):
    if not _cafe_templates_available(self):
        self.logger.warning("Cafe pat-ready / emote templates missing; fallback to gift-based interaction.")
        _interaction_for_cafe_solve_method3_legacy(self)
        return
    self.logger.info("Start cafe interaction (normal UI + pat-ready marker + feedback verification).")
    # A relationship rank-up overlay may be up on entry: dismiss it before any
    # restore/navigation logic (never treat it as "no cafe evidence").
    guard = _cafe_rank_up_guard(self)
    if guard == "dismissed":
        self.logger.info("Cafe pat: rank-up screen dismissed; resume scan.")
    elif guard == "failed":
        self.logger.warning("Cafe pat: rank-up screen still up at entry; abort interaction.")
        return
    # Patting is disabled by the game in hide-UI/fullscreen mode, so every pat
    # runs in normal UI mode.  Recover a cafe left in fullscreen first, using
    # positive cafe evidence only (visible shrink icon, or pat-ready markers /
    # speech bubbles before the neutral probe); never blind-tap unknown screens.
    _cafe_restore_entry_fullscreen(self)
    # Normalize to the cafe menu before touching any UI: invite_girl can
    # early-return while the game is still on cafe_invitation-ticket (ticket
    # unavailable/invalid or target not found), and the no1/no2 invite modules
    # call this function directly right after invite_girl.
    to_cafe(self)
    if not _cafe_ensure_normal_ui(self, known_cafe=True):
        self.logger.warning(
            "Cafe pat aborted: cafe UI is still hidden (fullscreen disables patting); never pat hidden.")
        return
    zoom_out(self)
    # Never pat hidden: re-verify normal UI after the zoom gestures.
    self.update_screenshot_array()
    if not _cafe_chrome_visible(self, self.latest_img_array):
        if not _cafe_ensure_normal_ui(self, known_cafe=True):
            self.logger.warning(
                "Cafe pat aborted after zoom_out: cafe UI is not visible (fullscreen disables patting).")
            return
    configured_rounds = int(self.config.cafe_reward_affection_pat_round)
    max_passes = max(1, min(configured_rounds, CAFE_PAT_MAX_ROUNDS))
    self.logger.info("Pat rounds configured: %s" % configured_rounds)
    if configured_rounds > CAFE_PAT_MAX_ROUNDS:
        self.logger.info("Pat rounds %s clamped to GUI max %s." % (configured_rounds, CAFE_PAT_MAX_ROUNDS))
    elif configured_rounds < 1:
        self.logger.info("Pat rounds %s clamped to minimum 1." % configured_rounds)
    total_success = 0
    deadline = time.time() + CAFE_PAT_TOTAL_BUDGET
    budget_reached = False
    for pass_idx in range(max_passes):
        _cafe_refresh_check(self)
        if not self.flag_run:
            break
        if time.time() >= deadline:
            budget_reached = True
            break
        new_success = 0
        markers_seen = 0
        bubbles_persisted = False
        _cafe_pan_to_left_edge(self)
        prev_img = None
        same_views = 0
        view_idx = 0
        pan_busy_retries = 0
        while view_idx < CAFE_PAT_VIEW_COUNT:
            _cafe_refresh_check(self)
            if not self.flag_run:
                break
            if time.time() >= deadline:
                budget_reached = True
                break
            guard = _cafe_rank_up_guard(self)
            if guard == "failed":
                self.logger.warning("Cafe pat pass %s view %s: rank-up screen still up; abort scan." % (
                    pass_idx + 1, view_idx + 1))
                break
            if guard == "dismissed":
                self.logger.info("Cafe pat: rank-up screen dismissed; resume scan.")
                prev_img = None
                same_views = 0
            self.update_screenshot_array()
            img = self.latest_img_array
            if img is None:
                break
            if prev_img is not None:
                sim = _cafe_frame_similarity(prev_img, img)
                if sim is not None and sim >= CAFE_VIEW_SAME_SIMILARITY:
                    same_views += 1
                    if same_views >= CAFE_VIEW_SAME_LIMIT:
                        self.logger.info(
                            "Cafe pat pass %s: reached the camera edge (view unchanged, similarity %.2f)." % (
                                pass_idx + 1, sim))
                        break
                else:
                    same_views = 0
            if same_views == 0:
                bubbles = detect_cafe_speech_bubbles(self, img)
                if bubbles:
                    self.logger.info(
                        "Cafe pat pass %s view %s: %s speech bubble(s) present; wait for them to clear." % (
                            pass_idx + 1, view_idx + 1, len(bubbles)))
                    img = _cafe_wait_bubbles_clear(self, None, CAFE_BUBBLE_WAIT)
                    if img is None:
                        break
                    if detect_cafe_speech_bubbles(self, img):
                        bubbles_persisted = True
                markers = detect_pat_ready_markers(self, img)
                markers_seen += len(markers)
                if markers:
                    self.logger.info("Cafe pat pass %s view %s: found %s pat-ready marker(s)." % (
                        pass_idx + 1, view_idx + 1, len(markers)))
                pending = list(markers)
                while pending:
                    if not self.flag_run:
                        break
                    if time.time() >= deadline:
                        budget_reached = True
                        break
                    guard = _cafe_rank_up_guard(self)
                    if guard == "failed":
                        self.logger.warning("Cafe pat: rank-up screen still up; abort view scan.")
                        pending = []
                        break
                    if guard == "dismissed":
                        # Dismissed mid-view: re-detect markers on a fresh frame
                        # and resume the current view (remaining markers may have moved).
                        self.logger.info("Cafe pat: rank-up screen dismissed; resume scan.")
                        fresh_img = _cafe_capture(self)
                        if fresh_img is not None:
                            pending = detect_pat_ready_markers(self, fresh_img)
                        else:
                            pending = []
                        continue
                    marker = pending.pop(0)
                    # The snapshot list goes stale while earlier students are
                    # patted; re-verify this marker on a fresh frame.
                    fresh_img = _cafe_capture(self)
                    if fresh_img is None:
                        self.logger.info(
                            "Cafe pat: screen unavailable; skip marker near (%s,%s) for now." % (
                                marker[1], marker[2]))
                        continue
                    if _cafe_is_rank_up_screen(self, fresh_img):
                        self.logger.info("Cafe pat: relationship rank-up screen detected; tap to continue.")
                        if _dismiss_cafe_rank_up(self):
                            self.logger.info("Cafe pat: rank-up screen dismissed; resume scan.")
                            fresh_img = _cafe_capture(self)
                            if fresh_img is not None:
                                pending = detect_pat_ready_markers(self, fresh_img)
                            else:
                                pending = []
                        else:
                            self.logger.warning("Cafe pat: rank-up screen still up; abort view scan.")
                            pending = []
                        continue
                    cur = _cafe_marker_near(self, fresh_img, marker[1], marker[2], CAFE_PAT_WALK_RADIUS)
                    if cur is None:
                        self.logger.info("Pat-ready marker near (%s,%s) is gone; skip." % (marker[1], marker[2]))
                        continue
                    result = _pat_cafe_student(self, cur)
                    if result == "success":
                        new_success += 1
                        self._cafe_attempt_patted = total_success + new_success
            if view_idx == CAFE_PAT_VIEW_COUNT - 1:
                break
            self.update_screenshot_array()
            if self.latest_img_array is not None:
                prev_img = self.latest_img_array.copy()
            pan_status = _cafe_pan_right_step(self)
            if pan_status == "busy":
                # Transition timeout without a swipe: retry the same view
                # without consuming a view slot (bounded).
                pan_busy_retries += 1
                if pan_busy_retries > CAFE_PAT_PAN_BUSY_RETRIES:
                    self.logger.info(
                        "Cafe pat pass %s view %s: frame still transitioning; stop scanning this pass." % (
                            pass_idx + 1, view_idx + 1))
                    break
                self.logger.info(
                    "Cafe pat pass %s view %s: frame still transitioning; retry same view (%s/%s)." % (
                        pass_idx + 1, view_idx + 1, pan_busy_retries, CAFE_PAT_PAN_BUSY_RETRIES))
                prev_img = None
                same_views = 0
                continue
            pan_busy_retries = 0
            if pan_status == "stopped":
                break
            if pan_status == "rank_up":
                # Rank-up during the pan wait (dismissed or stuck): keep the
                # current view and resume scanning it on a fresh frame.
                self.logger.info("Cafe pat: rank-up during pan; resume view %s." % (view_idx + 1))
                prev_img = None
                same_views = 0
                continue
            view_idx += 1
        total_success += new_success
        self._cafe_attempt_patted = total_success
        self.logger.info("Cafe pat pass %s finished: +%s, total %s." % (
            pass_idx + 1, new_success, total_success))
        guard = _cafe_rank_up_guard(self)
        if guard == "dismissed":
            self.logger.info("Cafe pat: rank-up screen dismissed; resume scan.")
        elif guard == "failed":
            self.logger.warning("Cafe pat: rank-up screen still up; abort remaining passes.")
            break
        if budget_reached:
            break
        if markers_seen == 0 and (not bubbles_persisted or pass_idx >= 1):
            break
        if new_success == 0 and pass_idx >= 1:
            break
    if budget_reached:
        self.logger.info("Cafe pat: total time budget (%ss) reached; stopping with %s student(s) patted." % (
            int(CAFE_PAT_TOTAL_BUDGET), total_success))
    self.logger.info("Cafe interaction finished: %s student(s) patted." % total_success)


def _cafe_invite_for_cafe(self, cafe_no):
    now = time.time()
    if not _cafe_invite_allowed(self, now):
        self.logger.info(
            "Cafe invite: cafe%s skipped; window %s, margin %s (defer to next refresh)." % (
                cafe_no,
                "open" if _cafe_invite_window_open(self, now) else "closed",
                "ok" if _cafe_invite_margin_ok(self, now) else "too_close"))
        return False
    _cafe_refresh_check(self)
    if not get_invitation_ticket_status(self):
        self.logger.info("Cafe invite: cafe%s unavailable; defer to next refresh." % cafe_no)
        return False
    max_attempts = 3
    last_reason = "unknown"
    for attempt in range(1, max_attempts + 1):
        _cafe_refresh_check(self)
        try:
            result = invite_girl(self, cafe_no)
        except _CAFE_CONTROL_EXCEPTIONS:
            raise
        except _CafeRefreshDetected:
            raise
        except Exception as exc:
            self.logger.warning(
                "Cafe invite: cafe%s attempt %s/%s raised: %s" % (
                    cafe_no, attempt, max_attempts, exc))
            result = False
        if result == "rejected":
            self.logger.info(
                "Cafe invite: cafe%s attempt %s/%s rejected (duplicate/switch); not retrying." % (
                    cafe_no, attempt, max_attempts))
            to_cafe(self)
            return False
        try:
            to_cafe(self)
        except _CAFE_CONTROL_EXCEPTIONS:
            raise
        if getattr(self, "latest_img_array", None) is None:
            self.update_screenshot_array()
        if getattr(self, "latest_img_array", None) is None:
            self.logger.warning(
                "Cafe invite: cafe%s attempt %s/%s screenshot unavailable; result uncertain, not retrying." % (
                    cafe_no, attempt, max_attempts))
            return False
        if get_invitation_ticket_status(self):
            last_reason = "ticket still available after invite (result=%s)" % (result,)
        else:
            cooldown = get_invitation_ticket_next_time(self)
            if cooldown is None:
                self.logger.warning(
                    "Cafe invite: cafe%s attempt %s/%s ticket unavailable but cooldown OCR failed; result uncertain, not retrying." % (
                        cafe_no, attempt, max_attempts))
                return False
            if cooldown >= CAFE_INVITE_COOLDOWN_CONFIRM:
                self.logger.info(
                    "Cafe invite: cafe%s attempt %s/%s succeeded (cooldown %ss)." % (
                        cafe_no, attempt, max_attempts, cooldown))
                return True
            last_reason = "ticket cooldown %ss not consistent with fresh invite" % cooldown
        self.logger.info(
            "Cafe invite: cafe%s attempt %s/%s retryable failure (%s)." % (
                cafe_no, attempt, max_attempts, last_reason))
        if attempt < max_attempts:
            time.sleep(1.5)
    self.logger.warning(
        "Cafe invite: cafe%s failed after %s attempts (%s); continue patting regular students, ticket deferred to next refresh." % (
            cafe_no, max_attempts, last_reason))
    return False


def _cafe_invite_switches_linked(self):
    """Return True once the service migrated this profile to the switch tree.

    The legacy GUI and the CLI never run that migration, so their per-cafe tasks
    keep the default disabled state and must not gate the master switch.
    """
    config_path = getattr(self, "config_path", None)
    return bool(config_path) and os.path.exists(os.path.join(config_path, MARKER_NAME))


def _cafe_invite_cafe_enabled(self, cafe_no):
    """Parent/child switch tree: master AND per-cafe scheduler task once linked."""
    config = getattr(self, "config", None)
    if config is None:
        return False
    if not bool(getattr(config, "cafe_reward_use_invitation_ticket", False)):
        return False
    if cafe_no == 1:
        sub_event = "no1_cafe_invite"
    elif cafe_no == 2:
        sub_event = "no2_cafe_invite"
        if not bool(getattr(config, "cafe_reward_has_no2_cafe", False)):
            return False
    else:
        return False
    if not _cafe_invite_switches_linked(self):
        return True
    scheduler = getattr(self, "scheduler", None)
    if scheduler is None or not hasattr(scheduler, "is_event_enabled"):
        return False
    if not scheduler.is_event_enabled(sub_event):
        self.logger.info("Cafe invite: cafe%s skipped; %s is disabled." % (cafe_no, sub_event))
        return False
    return True


def _cafe_implement_attempt(self):
    # Only acts on positive cafe-fullscreen evidence (visible shrink icon, or
    # pat-ready markers / speech bubbles before a neutral probe); otherwise
    # this is a no-op and to_main_page() normalizes the entry.
    _cafe_restore_entry_fullscreen(self)
    self.to_main_page()
    to_cafe(self, True)
    if self.config.cafe_reward_collect_hour_reward and get_cafe_earning_status(self):
        collect(self)
        to_cafe(self, False)
    _cafe_refresh_check(self)
    if _cafe_invite_cafe_enabled(self, 1):
        _cafe_invite_for_cafe(self, 1)
    interaction_for_cafe_solve_method3(self)
    if self.config.cafe_reward_has_no2_cafe:
        self.logger.info("start no2 cafe relationship interaction")
        _cafe_refresh_check(self)
        _cafe_restore_entry_fullscreen(self)
        to_no2_cafe(self)
        if _cafe_invite_cafe_enabled(self, 2):
            _cafe_refresh_check(self)
            _cafe_invite_for_cafe(self, 2)
        _cafe_refresh_check(self)
        interaction_for_cafe_solve_method3(self)


def implement(self):
    restart_count = 0
    max_restarts = 1
    while True:
        now = time.time()
        self._cafe_run_patted = 0
        self._cafe_refresh_epoch = _cafe_next_reset_epoch(self, now)
        attempt = restart_count + 1
        self.logger.info(
            "Cafe batch %s attempt %s: refresh_epoch=%s" % (
                _cafe_batch_label(self, now), attempt,
                _cafe_format_epoch(self._cafe_refresh_epoch)))
        try:
            _cafe_implement_attempt(self)
        except _CafeRefreshDetected:
            patted = getattr(self, "_cafe_run_patted", 0)
            if restart_count >= max_restarts:
                self.logger.warning(
                    "Cafe refresh detected again after restart; stopping retries (patted %s before refresh)." % patted)
                break
            restart_count += 1
            self.logger.info(
                "Cafe refresh detected mid-run; restarting both cafes for new batch. (patted %s before refresh, restart %s/%s)" % (
                    patted, restart_count, max_restarts))
            time.sleep(CAFE_REFRESH_GRACE)
            now = time.time()
            self._cafe_refresh_epoch = _cafe_next_reset_epoch(self, now)
            continue
        break
    now = time.time()
    delay, mode, next_reset = _cafe_pat_delay_plan(self, now)
    self.next_time = delay
    self.logger.info(
        "Cafe pat schedule: next in %ss (mode=%s, next_refresh=%s, invite_window=%s)" % (
            int(round(delay)), mode, _cafe_format_epoch(next_reset),
            "open" if _cafe_invite_window_open(self, now) else "closed"))
    return True


def to_cafe(self, skip_first_screenshot=False):
    img_possibles = {
        'cafe_cafe-reward-status': (985, 159),
        'cafe_invitation-ticket': (835, 97),
        'cafe_students-arrived': (922, 189),
        'main_page_full-notice': (887, 165),
        'main_page_insufficient-inventory-space': (908, 138),
        'cafe_duplicate-invite-notice': (534, 497),
        'cafe_specified-visit': (983,  96),
        'cafe_random-visit-notice': (886, 172),
        'cafe_switch-clothes-notice': (534, 497),
    }
    rgb_possibles = {
        "main_page": (95, 699),
        'gift': (1240, 577),
        'reward_acquired': (640, 154),
        'relationship_rank_up': (640, 360)
    }
    img_possibles.update(picture.GAME_ONE_TIME_POP_UPS[self.server])
    picture.co_detect(self, None, rgb_possibles, 'cafe_menu', img_possibles, skip_first_screenshot)


def to_no2_cafe(self):
    to_cafe(self)
    img_ends = "cafe_button-goto-no1-cafe"
    img_possibles = {
        "cafe_button-goto-no2-cafe": (118, 98),
        "cafe_students-arrived": (922, 189),
    }
    picture.co_detect(self, None, None, img_ends, img_possibles, True)
    return


def match(img):
    res = []
    for i in range(1, 5):
        template = cv2.imread("src/images/CN/cafe/happy_face" + str(i) + ".png")
        result = cv2.matchTemplate(img, template, cv2.TM_CCOEFF_NORMED)
        threshold = 0.75
        locations = np.where(result >= threshold)
        for pt in zip(*locations[::-1]):
            res.append([int(pt[0] + template.shape[1] / 2), int(pt[1] + template.shape[0] / 2 + 58)])
    return res


def cafe_to_gift(self):
    rgb_possibles = {"cafe": (163, 639)}
    rgb_ends = "gift"
    img_possibles = {
        'cafe_students-arrived': (922, 189),
        'cafe_specified-visit': (983, 96),
        'cafe_random-visit-notice': (886, 172),
    }
    picture.co_detect(self, rgb_ends, rgb_possibles, None, img_possibles, True)


def screenshot_thread(self, delay):
    if not self.is_android_device:
        delay += 0.1
    time.sleep(delay)
    if self.is_android_device:
        self.latest_img_array = self.u2_get_screenshot()
    else:
        self.update_screenshot_array()
        cv2.imwrite("cafe_reward_shot.png", self.latest_img_array)

def gift_to_cafe(self):
    rgb_possibles = {"gift": (1240, 574)}
    rgb_ends = "cafe"
    picture.co_detect(self, rgb_ends, rgb_possibles, None, None, True)

def zoom_out(self):
    if self.is_android_device:
        # extra pinch_ins are harmless at min zoom and recover from max-zoom start
        for _ in range(7):
            self.u2().pinch_in(percent=50, steps=30)
            time.sleep(0.4)
    else:
        for _ in range(0, 15):
            self.control.scroll(640, 360, 10)
    duration = 0.2 if self.is_android_device else 0.5
    # swipe inside the open play area (x=560 avoids the 可购买/邀请券 button)
    self.swipe(560, 560, 560, 310, duration=duration)

def swipe_gift_thread(self, duration, ret_queue):
    start_t = time.time()
    self.swipe(131, 660, 1280, 660, duration=duration)
    ret_queue.put(round(time.time() - start_t, 3))

def swipe_gift_and_screenshot(self):
    shotDelay = self.config.cafe_reward_interaction_shot_delay
    if self.is_android_device:
        t1 = threading.Thread(target=screenshot_thread, args=(self, shotDelay))
        t1.start()
        start_t = time.time()
        self.u2_swipe(131, 660, 1280, 660, duration=0.5)
        return round(time.time() - start_t, 3)
    else:
        q = queue.Queue()
        t1 = threading.Thread(target=swipe_gift_thread, args=(self, 1, q))
        t1.start()
        time.sleep(shotDelay + 0.1)
        self.update_screenshot_array()
        t1.join()
        return q.get()

def find_student_position(self):
    swipe_t = swipe_gift_and_screenshot(self)
    img = cv2.resize(self.latest_img_array, (1280, 720), interpolation=cv2.INTER_AREA)
    res = match(img)
    if not res:
        self.logger.info("No interaction found")
        if swipe_t < self.config.cafe_reward_interaction_shot_delay + 0.3:
            self.logger.warning(
                "Swipe duration : [ " + str(swipe_t) + "] should be a bit larger than shot delay : ""[ " +
                str(self.config.cafe_reward_interaction_shot_delay) + " ]")
            self.logger.warning("It's might be caused by your emulator fps, please adjust it to lower than 60")
            if swipe_t > 0.4:
                self.logger.info("Adjusting shot delay to [ " + str(swipe_t - 0.3) + " ], and retry")
                self.config.cafe_reward_interaction_shot_delay = swipe_t - 0.3
                self.config_set.set("cafe_reward_interaction_shot_delay",
                                    self.config.cafe_reward_interaction_shot_delay)
        time.sleep(1)
    gift_to_cafe(self)
    index = 0
    while index < len(res):
        if res[index][0] > 1174 and res[index][1] < 134:
            res.pop(index)
        else:
            index += 1
    if res:
        res.sort(key=lambda x: x[0])
        temp = 0
        while temp < len(res):
            if temp == len(res) - 1:
                break
            tt = temp + 1
            pop_f = False
            while abs(res[temp][0] - res[tt][0]) <= 10:
                if abs(res[temp][1] - res[tt][1]) <= 10:
                    res.pop(tt)
                    pop_f = True
                    if tt > len(res) - 1:
                        break
                else:
                    tt = tt + 1
                    if tt > len(res) - 1:
                        break
            if not pop_f:
                temp += 1
            else:
                continue
        return res
    return []

def to_invitation_ticket(self, skip_first_screenshot=False):
    img_end = [
        'cafe_invitation-ticket',
        'cafe_invitation-ticket-invalid',
    ]
    img_possible = {
        'cafe_cafe-reward-status': (905, 159),
        'cafe_menu': (887, 647),
        'cafe_duplicate-invite-notice': (534, 497),
        'cafe_switch-clothes-notice': (534, 497),
        'cafe_duplicate-invite': (534, 497),
        'cafe_students-arrived': (922, 189)
    }
    return picture.co_detect(self, None, None, img_end, img_possible, skip_first_screenshot)


def checkConfirmInvite(self, y):
    try:
        res = to_confirm_invite(self, (785, y))
    except _CAFE_CONTROL_EXCEPTIONS:
        raise
    except Exception as exc:
        self.logger.warning("Cafe invite: confirm invite selection failed: %s" % exc)
        return False
    f = False
    if res == 'cafe_switch-clothes-notice' and not self.config.cafe_reward_allow_exchange_student:
        self.logger.warning("Not Allow Student Switch Clothes")
        f = True
    elif (res == 'cafe_duplicate-invite' or res == 'cafe_duplicate-invite-notice') \
            and not self.config.cafe_reward_allow_duplicate_invite:
        self.logger.warning("Not Allow Duplicate Invite")
        f = True
    if f:
        to_invitation_ticket(self, skip_first_screenshot=True)
        return "rejected"
    return confirm_invite(self)


def invite_by_affection(self, affection_order):
    if to_invitation_ticket(self, True) == 'cafe_invitation-ticket-invalid':
        self.logger.info("Invitation Ticket Not Available")
        return False
    order = {
        "lowest": "up",
        "highest": "down",
    }
    order = order[affection_order]
    self.logger.info("Invite affection [ " + affection_order + " ]")
    try:
        change_order_type(self, 'affection')
        change_invitation_ticket_up_down_order(self, order)
    except _CAFE_CONTROL_EXCEPTIONS:
        raise
    except Exception as exc:
        self.logger.warning("Cafe invite: affection order setup failed: %s" % exc)
        return False
    i = 0
    lo = [226, 309, 378, 456, 536]
    rejected = False
    while i < 5:
        res = checkConfirmInvite(self, lo[i])
        if res is True:
            return True
        if res == "rejected":
            rejected = True
        i += 1
    return "rejected" if rejected else False


def to_revise_order_type(self):
    img_possibles = {
        "cafe_invitation-ticket": (705, 151),
    }
    img_ends = "cafe_invitation-ticket-change-order-menu"
    picture.co_detect(self, None, None, img_ends, img_possibles, True)


def change_order_type(self, order_type):
    target = "cafe_invitation-ticket-order-" + order_type
    if image.compare_image(self, target, threshold=0.9):
        self.logger.info("Invitation ticket order [ " + order_type + " ]")
        return

    self.logger.info("Switch order --> [ " + order_type + " ]")
    to_revise_order_type(self)
    order_type_location = {
        'CN': {
            "academy": (531, 267),
            "affection": (745, 267),
            "starred": (531, 317),
        },
        'Global': {
            "name": (534, 256),
            "academy": (746, 256),
            "affection": (534, 317),
            "starred": (746, 317),
        },
        'JP': {
            "name": (534, 256),
            "academy": (746, 256),
            "affection": (534, 317),
            "starred": (746, 317),
        }
    }
    img_ends = "cafe_invitation-ticket-change-order-menu-" + order_type + "-chosen"
    img_possibles = {
        "cafe_invitation-ticket-change-order-menu": order_type_location[self.server][order_type],
    }
    picture.co_detect(self, None, None, img_ends, img_possibles, True)
    image.click_to_disappear(self, "cafe_invitation-ticket-change-order-menu", 628, 395)


def change_invitation_ticket_up_down_order(self, order):
    opposite_order = {
        "up": "down",
        "down": "up",
    }
    img_ends = "cafe_invitation-ticket-order-" + order
    img_possibles = {
        "cafe_invitation-ticket-order-" + opposite_order[order]: (815, 151),
    }
    picture.co_detect(self, None, None, img_ends, img_possibles, True)


def to_confirm_invite(self, lo):
    img_possibles = {
        'cafe_invitation-ticket': lo,
    }
    img_ends = [
        "cafe_confirm-invite",
        "cafe_switch-clothes-notice",
        "cafe_duplicate-invite-notice",
        "cafe_duplicate-invite",
    ]
    return picture.co_detect(self, None, None, img_ends, img_possibles, True)


def confirm_invite(self):
    img_possibles = {
        "cafe_confirm-invite": (767, 514),
        "cafe_duplicate-invite": (767, 514),
        "cafe_switch-clothes-notice": (764, 501),
        "cafe_duplicate-invite-notice": (764, 514),
        "cafe_students-arrived": (922, 189)
    }
    img_ends = "cafe_menu"
    try:
        picture.co_detect(self, None, None, img_ends, img_possibles, True)
    except _CAFE_CONTROL_EXCEPTIONS:
        raise
    except Exception as exc:
        self.logger.warning("Cafe invite: confirm invite failed: %s" % exc)
        return False
    return True


def invite_starred(self, no):
    self.logger.info("Invite Starred Student")
    try:
        change_order_type(self, 'starred')
        change_invitation_ticket_up_down_order(self, 'down')
        lo = [0, 226, 309, 378, 456, 536]
        return checkConfirmInvite(self, lo[no])
    except _CAFE_CONTROL_EXCEPTIONS:
        raise
    except Exception as exc:
        self.logger.warning("Cafe invite: invite_starred failed: %s" % exc)
        return False


def invite_girl(self, no=1):
    if to_invitation_ticket(self, True) == 'cafe_invitation-ticket-invalid':
        self.logger.info("Invitation Ticket Not Available")
        return False

    method = self.config_set.get('cafe_reward_invite' + str(no) + '_criterion')
    self.logger.info(f"No.{no} Cafe Invite Student Method : [ {method} ].")

    if method == 'lowest_affection':
        return invite_by_affection(self, 'lowest')
    elif method == 'highest_affection':
        return invite_by_affection(self, 'highest')
    elif method == 'starred':
        position = self.config_set.get("cafe_reward_invite" + str(no) + "_starred_student_position")
        return invite_starred(self, position)

    target_name_list = self.config_set.get('favorStudent' + str(no))

    if len(target_name_list) == 0:
        self.logger.warning(
            "Current mode is invite target student but no student name configured in favorStudent" + str(no))
        self.logger.warning("Current mode fallback to invite by lowest affection")
        return invite_by_affection(self, 'lowest')
    self.logger.info("Invite Student List : " + str(target_name_list))
    search_button_region = {
        'CN': (717, 185, 857, 604),
        'Global': (695, 187, 865, 604),
        'JP': (695, 187, 852, 604),
    }
    ocr_region_offsets = {
        'CN': (-255, -17, 225, 32),
        'Global': (-252, -14, 220, 27),
        'JP': (-258, -17, 222, 32),
    }
    search_button_region = search_button_region[self.server]
    ocr_region_offsets = ocr_region_offsets[self.server]
    rejected = False
    for i in range(0, len(target_name_list)):
        to_invitation_ticket(self, skip_first_screenshot=True)
        target_name = target_name_list[i]
        self.logger.info("Target Student [ " + target_name + " ].")
        target_name = operate_name(target_name)
        stop_flag = False
        last_student_name = None
        while not stop_flag and self.flag_run:
            all_position = image.get_image_all_appear_position(
                self,
                'cafe_invite-student-button',
                search_button_region,
                0.8,
                None,
                (5, 5)
            )
            if len(all_position) == 0:
                self.logger.warning("Can't Find Any Invite Student Button.")
                break
            detected_name = []
            for p in all_position:
                ocr_region = (
                    p[0] + ocr_region_offsets[0],
                    p[1] + ocr_region_offsets[1],
                    p[0] + ocr_region_offsets[0] + ocr_region_offsets[2],
                    p[1] + ocr_region_offsets[1] + ocr_region_offsets[3]
                )
                # img = image.screenshot_cut(self, ocr_region)
                # cv2.imshow("img", img)
                # cv2.waitKey(0)
                res = self.ocr.get_region_res(
                    baas=self,
                    region=ocr_region,
                    language=self.ocr_language,
                    log_info='Student Name',
                    candidates=''
                )
                detected_name.append(res)
                res = operate_name(res)
                if res == target_name:
                    self.logger.info("Find Target Student [ " + target_name + " ]")
                    confirm_res = checkConfirmInvite(self, p[1] + 10)
                    if confirm_res is True:
                        return True
                    if confirm_res == "rejected":
                        rejected = True
                    stop_flag = True
                    break
            st = ""
            for x in range(0, len(detected_name)):
                st = st + detected_name[x]
                if x != len(detected_name) - 1:
                    st = st + ","
            self.logger.info("Detected name : [ " + st + " ]")
            if detected_name[len(detected_name) - 1] == last_student_name:
                self.logger.warning("Already swipe to the end of the list")
                self.logger.warning("Can't Detect Target Student : [ " + target_name + " ].")
                stop_flag = True
            else:
                last_student_name = detected_name[len(detected_name) - 1]
                if not stop_flag:
                    self.logger.info("Didn't Find Target Student Swipe to Next Page")
                    self.swipe(412, 580, 412, 170, duration=0.5)
                    self.click(412, 500, wait_over=True)
                    self.update_screenshot_array()
        to_cafe(self)
    return "rejected" if rejected else False


def to_cafe_earning_status(self):
    rgb_possibles = {
        'cafe': (1142, 639)
    }
    img_ends = "cafe_cafe-reward-status"
    img_possibles = {
        'cafe_students-arrived': (922, 189),
    }
    picture.co_detect(self, None, rgb_possibles, img_ends, img_possibles, True)


def collect(self):
    to_cafe_earning_status(self)
    if color.rgb_in_range(self, 563, 539, 225, 255, 213, 255, 55, 95):
        self.logger.info("Collect Cafe Earnings")
        self.click(643, 521, wait_over=True)


def get_invitation_ticket_status(self):
    log = 'Invitation Ticket '
    if color.match_rgb_feature(self, "invitation_ticket_available_to_use"):
        self.logger.info(log + " Available To Use")
        return True
    else:
        self.logger.info(log + " Unavailable To Use")
        return False


def get_cafe_earning_status(self):
    if not image.compare_image(self, 'cafe_0.0'):
        return True
    return False


def find_k_b_of_point1_and_point2(point1, point2):
    k = (point1[1] - point2[1]) / (point1[0] - point2[0])
    b = point1[1] - k * point1[0]
    return k, b


# replace special characters in name and return lower case
def operate_name(name):
    name = name.replace(" ", "")
    name = name.replace(",", "")
    name = name.replace("，", "")
    name = name.replace("。", "")
    name = name.replace(".", "")
    name = name.replace("(", "")
    name = name.replace(")", "")
    name = name.replace("（", "")
    name = name.replace("）", "")
    name = name.replace("[", "")
    name = name.replace("]", "")
    name = name.replace("【", "")
    name = name.replace("】", "")
    name = name.replace("{", "")
    name = name.replace("}", "")
    ret = ""
    for i in range(0, len(name)):
        if is_english(name[i]):
            ret += name[i].lower()
        else:
            ret += name[i]
    return ret


def operate_student_name(names):
    res = []
    i = 0
    length = len(names)
    while i < length - 1:
        start_position = names[i]['position']
        temp = [(start_position[0][0], names[i]['text'])]
        while calc_y_difference(start_position, names[i + 1]['position']) <= 10 and i < length - 2:
            temp.append((names[i + 1]['position'][0][0], names[i + 1]['text']))
            i += 1
        temp.sort(key=lambda x: x[0])
        t = ""
        for j in range(0, len(temp)):
            t += temp[j][1]
        res.append({'text': t, 'position': start_position})
        i += 1
    return res


def calc_y_difference(position1, position2):
    return abs(position1[0][1] - position2[0][1]) + abs(position1[1][1] - position2[1][1])


def is_upper_english(char):
    if 'A' <= char <= 'Z':
        return True
    return False


def is_lower_english(char):
    if 'a' <= char <= 'z':
        return True
    return False


def is_english(char):
    return is_upper_english(char) or is_lower_english(char)


def get_invitation_ticket_next_time(self):
    for i in range(0, 3):
        if i != 0:
            self.update_screenshot_array()
        res = self.ocr.get_region_res(
            baas=self,
            region=(850, 588, 926, 614),
            language='en-us',
            log_info='Invitation Ticket Next Time',
            candidates='0123456789:'
        )
        if res.count(":") != 2:
            continue
        parts = res.split(":")
        try:
            hours, minutes, seconds = int(parts[0]), int(parts[1]), int(parts[2])
        except ValueError:
            continue
        if 0 <= hours <= 24 and 0 <= minutes < 60 and 0 <= seconds < 60:
            return hours * 3600 + minutes * 60 + seconds
    self.logger.warning("Failed to recognize invitation ticket cooldown time.")
    return None
