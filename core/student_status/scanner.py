"""Live device orchestrator for scanning all owned Blue Archive students.

Navigates Lobby -> Students Roster -> Student Detail via ``picture.co_detect()``
and steps circularly with '>' until wrap-around. Strictly read-only (zero resource
consumption) and zero ``time.sleep()`` calls.
"""

from __future__ import annotations

from concurrent.futures import Future, ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
import re
import time
from typing import Any, Callable

import cv2
import numpy as np

from core import color, image, position
from core.matcher.catalog import IconCatalog, get_matcher_bank
from core.matcher.formation_matcher import (
    FILTER_CONFIRM_XY,
    FILTER_RESET_XY,
    FILTER_TAB_XY,
    is_filter_popup_open,
)
from core.student_status.detector import (
    DETAIL_NAME_CHANGE_ROI,
    DETAIL_NEXT_ARROW_XY,
    DETAIL_RIGHT_PANEL_ROI,
    DETAIL_STATS_BOX_ROI,
    LOBBY_STUDENTS_BTN_XY,
    ROSTER_ALL_TAB_XY,
    ROSTER_FILTER_BTN_XY,
    ROSTER_FIRST_CARD_XY,
    SKILL_CARD_XS,
    default_ocr_language,
    detect_panel_lock_signature,
    detect_star_grade,
    detect_student_detail,
    detect_uw_unlocked,
    is_detail_page_ready,
    is_roster_filter_active,
    is_roster_loaded,
    make_baas_ocr_callable,
)
from core.student_status.schema import (
    ScanOptions,
    StudentStatusRecord,
    StudentStatusReport,
    write_json_report,
)

TPL_ROSTER_MENU = "student_roster-menu"
TPL_ALL_TAB = "student_all-tab-selected"
TPL_DETAIL_BASIC = "student_detail-basic-info"
TPL_FILTER_MENU = "event_recap_display-setting"

_FAST_CAPTURE_METHODS: frozenset[str] = frozenset({"nemu", "mss"})


def _has_template(baas: Any, name: str) -> bool:
    ident = getattr(baas, "identifier", "")
    return name in position.image_dic.get(ident, {})


def _supports_fast_capture(baas: Any) -> bool:
    """Return True if the active screenshot backend supports unthrottled lossless burst capture."""
    shot = getattr(baas, "screenshot", None)
    return (
        shot is not None
        and getattr(shot, "method", None) in _FAST_CAPTURE_METHODS
        and getattr(shot, "screenshot_instance", None) is not None
    )


def _capture_720p(baas: Any) -> np.ndarray:
    baas.update_screenshot_array()
    return image.canonical_frame(baas)


def _capture_raw_720p(baas: Any) -> np.ndarray:
    """Capture one canonical 720p frame directly on fast backends without the 0.3s sleep floor."""
    if not getattr(baas, "flag_run", True):
        return image.canonical_frame(baas)
    shot = baas.screenshot
    raw = shot.screenshot_instance.screenshot()
    if not getattr(baas, "is_android_device", True) and hasattr(baas, "handle_resolution_dynamic_change"):
        baas.handle_resolution_dynamic_change()
    shot.last_screenshot_time = time.time()
    norm = baas.normalize_screenshot(raw) if hasattr(baas, "normalize_screenshot") else raw
    if norm is not None:
        baas.latest_img_array = norm
    return image.canonical_frame(baas)


def _has_lock_transition(
    prev_sig: tuple[int, bool, tuple[bool, ...], tuple[bool, ...], bool] | None,
    cur_sig: tuple[int, bool, tuple[bool, ...], tuple[bool, ...], bool],
) -> bool:
    """Return True if lock states changed or a 5* UW may still be under a fading lock overlay."""
    cur_stars, cur_uw, cur_sk, cur_eq, cur_fi = cur_sig
    if cur_stars == 5 and not cur_uw:
        return True
    if prev_sig is None:
        return False
    prev_stars, prev_uw, prev_sk, prev_eq, prev_fi = prev_sig
    return (prev_stars < 5) != (cur_stars < 5) or (prev_uw, prev_sk, prev_eq, prev_fi) != (cur_uw, cur_sk, cur_eq, cur_fi)


def _settle_detail_panel(baas: Any, *, max_checks: int = 5, diff_threshold: float = 0.85) -> np.ndarray:
    image.wait_region_settle(
        baas,
        area=DETAIL_RIGHT_PANEL_ROI,
        max_checks=max_checks,
        stable_checks=1,
        diff_threshold=diff_threshold,
    )
    return image.canonical_frame(baas)


def _navigate_to_first_student(baas: Any, *, reset_dirty_filter: bool) -> np.ndarray:
    """Navigate Lobby -> Students Roster -> Clean All Tab -> First Student Detail."""
    from core import picture  # Deferred import avoids core.picture <-> module circular import.

    baas.to_main_page()

    # 1. Lobby -> Students Roster
    if _has_template(baas, TPL_ROSTER_MENU):
        picture.co_detect(
            baas,
            rgb_reactions={"main_page": LOBBY_STUDENTS_BTN_XY},
            img_reactions={"main_page_student": LOBBY_STUDENTS_BTN_XY},
            img_ends=TPL_ROSTER_MENU,
            skip_first_screenshot=True,
            tentative_click=True,
            tentative_x=LOBBY_STUDENTS_BTN_XY[0],
            tentative_y=LOBBY_STUDENTS_BTN_XY[1],
            max_fail_cnt=3,
            time_out=30,
        )
    else:
        for _ in range(18):
            if not getattr(baas, "flag_run", True):
                return image.canonical_frame(baas)
            baas.click(LOBBY_STUDENTS_BTN_XY[0], LOBBY_STUDENTS_BTN_XY[1], wait_over=True)
            if is_roster_loaded(_capture_720p(baas)):
                break

    image.wait_region_settle(
        baas,
        area=(62, 205, 220, 380),
        predicate=lambda: is_roster_loaded(image.canonical_frame(baas)),
        max_checks=10,
        stable_checks=2,
    )

    # 2. Reset dirty roster filter if active
    cur = image.canonical_frame(baas)
    if reset_dirty_filter and is_roster_filter_active(cur):
        baas.logger.info("Students roster has active filter; resetting filter before scan.")
        if _has_template(baas, TPL_FILTER_MENU) and _has_template(baas, TPL_ROSTER_MENU):
            picture.co_detect(
                baas,
                img_reactions={TPL_ROSTER_MENU: ROSTER_FILTER_BTN_XY},
                img_ends=TPL_FILTER_MENU,
                skip_first_screenshot=True,
                time_out=20,
            )
            baas.click(FILTER_TAB_XY[0], FILTER_TAB_XY[1], wait_over=True)
            baas.update_screenshot_array()
            baas.click(FILTER_RESET_XY[0], FILTER_RESET_XY[1], wait_over=True)
            baas.update_screenshot_array()
            picture.co_detect(
                baas,
                img_reactions={TPL_FILTER_MENU: FILTER_CONFIRM_XY},
                img_ends=TPL_ROSTER_MENU,
                skip_first_screenshot=True,
                time_out=20,
            )
        else:
            for _ in range(4):
                if not getattr(baas, "flag_run", True):
                    return image.canonical_frame(baas)
                if not is_filter_popup_open(cur):
                    baas.click(ROSTER_FILTER_BTN_XY[0], ROSTER_FILTER_BTN_XY[1], wait_over=True)
                    cur = _capture_720p(baas)
                if not is_filter_popup_open(cur):
                    continue
                baas.click(FILTER_TAB_XY[0], FILTER_TAB_XY[1], wait_over=True)
                _capture_720p(baas)
                baas.click(FILTER_RESET_XY[0], FILTER_RESET_XY[1], wait_over=True)
                _capture_720p(baas)
                baas.click(FILTER_CONFIRM_XY[0], FILTER_CONFIRM_XY[1], wait_over=True)
                cur = _capture_720p(baas)
                if not is_filter_popup_open(cur) and not is_roster_filter_active(cur):
                    break

    # 3. Tap 'All' tab once (resets scroll to top) and confirm active state
    baas.click(ROSTER_ALL_TAB_XY[0], ROSTER_ALL_TAB_XY[1], wait_over=True)
    if _has_template(baas, TPL_ALL_TAB) and _has_template(baas, TPL_ROSTER_MENU):
        picture.co_detect(
            baas,
            img_reactions={TPL_ROSTER_MENU: ROSTER_ALL_TAB_XY},
            img_ends=TPL_ALL_TAB,
            time_out=20,
        )
    image.wait_region_settle(
        baas,
        area=(62, 205, 220, 380),
        predicate=lambda: is_roster_loaded(image.canonical_frame(baas)),
        max_checks=6,
        stable_checks=1,
    )

    # 4. Roster -> First Student Detail
    if _has_template(baas, TPL_DETAIL_BASIC):
        reactions = {TPL_ROSTER_MENU: ROSTER_FIRST_CARD_XY} if _has_template(baas, TPL_ROSTER_MENU) else None
        picture.co_detect(
            baas,
            img_reactions=reactions,
            img_ends=TPL_DETAIL_BASIC,
            skip_first_screenshot=True,
            tentative_click=True,
            tentative_x=ROSTER_FIRST_CARD_XY[0],
            tentative_y=ROSTER_FIRST_CARD_XY[1],
            max_fail_cnt=2,
            time_out=30,
        )
        return _settle_detail_panel(baas)

    frame = image.canonical_frame(baas)
    for _ in range(12):
        if not getattr(baas, "flag_run", True):
            return frame
        if is_detail_page_ready(frame):
            return _settle_detail_panel(baas)
        baas.click(ROSTER_FIRST_CARD_XY[0], ROSTER_FIRST_CARD_XY[1], wait_over=True)
        frame = _capture_720p(baas)
    if not is_detail_page_ready(frame):
        raise RuntimeError("Failed to enter Student Detail screen from Students Roster.")
    return _settle_detail_panel(baas)


def _advance_to_next_student(
    baas: Any,
    prev_frame: np.ndarray,
    *,
    max_clicks: int = 2,
    checks_per_click: int = 6,
) -> tuple[bool, np.ndarray]:
    """Tap '>' on Student Detail and wait for the next student's panel to settle."""
    cur = prev_frame
    for _ in range(max_clicks):
        if not getattr(baas, "flag_run", True):
            return False, cur
        baas.click(DETAIL_NEXT_ARROW_XY[0], DETAIL_NEXT_ARROW_XY[1], wait_over=True)
        for _ in range(checks_per_click):
            if not getattr(baas, "flag_run", True):
                return False, cur
            cur = _capture_720p(baas)
            if is_detail_page_ready(cur):
                if (
                    image.region_diff(prev_frame, cur, DETAIL_NAME_CHANGE_ROI) > 3.0
                    or image.region_diff(prev_frame, cur, DETAIL_STATS_BOX_ROI) > 2.0
                ):
                    return True, _settle_detail_panel(baas)
    return False, cur


def _advance_to_next_student_fast(
    baas: Any,
    prev_frame: np.ndarray,
    *,
    prev_lock_sig: tuple[int, bool, tuple[bool, ...], tuple[bool, ...], bool] | None = None,
    max_clicks: int = 4,
    change_timeout: float = 2.5,
) -> tuple[bool, np.ndarray]:
    """High-speed burst advance on fast lossless backends (nemu/mss), zero time.sleep()."""
    cur = prev_frame
    for _ in range(max_clicks):
        if not getattr(baas, "flag_run", True):
            return False, cur
        baas.click(DETAIL_NEXT_ARROW_XY[0], DETAIL_NEXT_ARROW_XY[1], wait_over=True)
        change_deadline = time.monotonic() + change_timeout
        changed = False
        while time.monotonic() < change_deadline:
            if not getattr(baas, "flag_run", True):
                return False, cur
            cur = _capture_raw_720p(baas)
            if not is_detail_page_ready(cur) or detect_star_grade(cur) < 1:
                continue
            # Require opaque nameplate (left of animated stars) or stats table change; zero Live2D/shimmer false positives.
            if (
                image.region_diff(prev_frame, cur, DETAIL_NAME_CHANGE_ROI) > 3.0
                or image.region_diff(prev_frame, cur, DETAIL_STATS_BOX_ROI) > 2.0
            ):
                changed = True
                break
        if not changed:
            continue

        t_changed = time.monotonic()
        anchor, anchor_t = cur, t_changed
        cur_sig = detect_panel_lock_signature(cur)
        fade_guard = _has_lock_transition(prev_lock_sig, cur_sig)
        min_span = 0.055 if fade_guard else 0.040
        min_total_settle = 0.22 if fade_guard else 0.040
        stable_thresh = 0.65 if fade_guard else 0.85
        settle_deadline = t_changed + (1.10 if fade_guard else 0.50)
        enh_x1 = SKILL_CARD_XS[2][0]

        while time.monotonic() < settle_deadline:
            if not getattr(baas, "flag_run", True):
                return False, cur
            cur = _capture_raw_720p(baas)
            now = time.monotonic()
            if (now - anchor_t) < min_span:
                continue
            if not fade_guard and is_detail_page_ready(cur) and _has_lock_transition(prev_lock_sig, detect_panel_lock_signature(cur)):
                fade_guard, min_span, min_total_settle, stable_thresh = True, 0.055, 0.22, 0.65
                settle_deadline = max(settle_deadline, t_changed + 1.10)
                anchor, anchor_t = cur, now
                continue
            # Enhanced+ mathematically requires UW >= 2*; wait for async UW sprite load on cold-visited 5* students.
            uw_pending = (
                detect_star_grade(cur) == 5
                and not detect_uw_unlocked(cur)
                and color.region_hsv_ratio(cur, (enh_x1 + 73, 344, enh_x1 + 94, 365), (0, 179, 61, 255, 0, 234)) > 0.20
            )
            if (
                not uw_pending
                and is_detail_page_ready(cur)
                and detect_star_grade(cur) >= 1
                and image.region_diff(anchor, cur, DETAIL_RIGHT_PANEL_ROI) < stable_thresh
                and image.region_diff(anchor, cur, DETAIL_NAME_CHANGE_ROI) < stable_thresh
                and (now - t_changed) >= min_total_settle
            ):
                return True, cur
            anchor, anchor_t = cur, now
        return True, cur
    return False, cur


def _log_student_record(baas: Any, record: StudentStatusRecord) -> None:
    uw_s = f"UE{record.unique_weapon.stars}*Lv{record.unique_weapon.level}" if record.unique_weapon.unlocked else "-"
    warn_s = f" WARN={record.warnings}" if record.warnings else ""
    baas.logger.info(
        f"[{record.scan_index + 1:03d}] {record.display_name or record.raw_name} ({record.student_uid or 'unmapped'}) "
        f"Lv.{record.level} {record.star_grade}* B{record.bond_rank} "
        f"Sk={record.skills.compact_str()} UW={uw_s} Eq=[{record.equipment_compact_str()}] "
        f"FI={record.favorite_item.compact_str()} Tal={record.talent.compact_str()}{warn_s}"
    )


def _build_unowned_catalog(
    catalog: IconCatalog,
    owned_records: list[StudentStatusRecord],
    identifier: str,
) -> list[dict[str, Any]]:
    """Compute active SchaleDB catalog students not present in ``owned_records``."""
    owned_uids: set[str] = set()
    for rec in owned_records:
        if rec.student_uid:
            owned_uids.add(rec.student_uid)
            owned_uids.update(rec.linked_uids)

    seen_bases: set[str] = set()
    unowned: list[dict[str, Any]] = []
    for entry in catalog.students:
        uid = str(entry["uid"])
        base_uid = catalog.dual_form_base_key(uid)
        if base_uid in seen_bases:
            continue
        seen_bases.add(base_uid)
        if base_uid in owned_uids or uid in owned_uids:
            continue
        unowned.append(
            {
                "uid": base_uid,
                "id": int(entry["id"]),
                "display_name": catalog.student_display_name(base_uid, identifier),
            }
        )
    return unowned


def scan_all_students(
    baas: Any,
    options: ScanOptions | None = None,
    *,
    catalog: IconCatalog | None = None,
    progress_callback: Callable[[StudentStatusRecord], None] | None = None,
) -> StudentStatusReport:
    """Scan all owned students on the connected device and persist a JSON report."""
    opts = options or ScanOptions()
    cat = catalog if catalog is not None else get_matcher_bank().catalog
    server = str(getattr(baas, "server", "CN") or "CN")
    identifier = str(getattr(baas, "identifier", server) or server)
    ocr_lang = str(getattr(baas, "ocr_language", None) or default_ocr_language(server, identifier))
    worker_count = max(1, int(opts.ocr_workers))
    use_async = worker_count > 1
    use_fast = bool(opts.fast_capture and _supports_fast_capture(baas))
    ocr_fn = make_baas_ocr_callable(baas, verbose_logger=False, force_multipart=use_async)

    t0 = time.monotonic()
    baas.logger.section("Student Status Scan")
    baas.logger.kv("Server", f"{server} ({identifier})")
    baas.logger.kv("OCR Language", ocr_lang)
    baas.logger.kv("Fast Capture", use_fast)
    baas.logger.kv("OCR Workers", worker_count if use_async else 1)

    try:
        if getattr(baas, "ocr", None) is not None and hasattr(baas.ocr, "init_model"):
            baas.ocr.init_model(list(dict.fromkeys([ocr_lang, "en-us"])), _logger=baas.logger)
    except Exception as exc:  # noqa: BLE001
        baas.logger.warning(f"Optional OCR model pre-init warning: {exc}")

    cur_frame = _navigate_to_first_student(baas, reset_dirty_filter=opts.reset_dirty_filter)

    dump_dir = Path(opts.debug_dump_dir) if opts.debug_dump_dir else None
    if dump_dir is not None:
        dump_dir.mkdir(parents=True, exist_ok=True)

    students: list[StudentStatusRecord] = []
    first_key = ""
    seen_sigs: dict[str, tuple[int | None, int, int | None]] = {}
    consec_dups = 0
    complete = False
    stop_reason = "max_students_reached"

    def _consume_record(step_idx: int, record: StudentStatusRecord, frame_to_dump: np.ndarray | None) -> bool:
        nonlocal first_key, consec_dups, complete, stop_reason
        id_key = record.identity_key()
        sig = (record.level, record.star_grade, record.bond_rank)
        if not students:
            first_key = id_key
        elif len(students) >= 2 and id_key == students[-1].identity_key() and seen_sigs.get(id_key) == sig:
            # Consecutive identical student indicates a stale frame before transition settled, not roster wrap-around.
            consec_dups += 1
            baas.logger.warning(f"Skipping consecutive duplicate student frame: {record.display_name or record.raw_name} ({id_key})")
            if consec_dups >= 3:
                complete, stop_reason = False, "stalled_duplicate_student"
                return True
            return False
        elif first_key and id_key == first_key:
            complete, stop_reason = True, "wrapped_to_first_student"
            return True
        elif id_key in seen_sigs and seen_sigs[id_key] == sig:
            complete, stop_reason = True, "wrapped_to_seen_student"
            return True

        consec_dups = 0
        record.scan_index = len(students)
        seen_sigs[id_key] = sig
        students.append(record)
        if dump_dir is not None and frame_to_dump is not None:
            safe_slug = re.sub(r"[^a-zA-Z0-9_-]+", "_", record.student_uid or f"idx_{step_idx:03d}")
            cv2.imwrite(str(dump_dir / f"{step_idx:03d}_{safe_slug}.png"), frame_to_dump)
        _log_student_record(baas, record)
        if progress_callback is not None:
            progress_callback(record)
        return False

    def _advance(frame: np.ndarray, lock_sig: tuple[int, bool, tuple[bool, ...], tuple[bool, ...], bool]) -> tuple[bool, np.ndarray]:
        if use_fast:
            return _advance_to_next_student_fast(baas, frame, prev_lock_sig=lock_sig)
        return _advance_to_next_student(baas, frame)

    cur_lock_sig = detect_panel_lock_signature(cur_frame)
    detect_kw = dict(server=server, identifier=identifier, ocr_language=ocr_lang, catalog=cat, include_talent=opts.include_talent)

    if use_async:
        first_frame_ref = cur_frame.copy()
        pending: list[tuple[int, Future[StudentStatusRecord], np.ndarray | None]] = []
        drain_idx = 0
        ocr_wrapped = False

        def _drain_pending(*, wait_all: bool) -> bool:
            nonlocal drain_idx
            while drain_idx < len(pending):
                s_idx, fut, dumped = pending[drain_idx]
                if not wait_all and not fut.done():
                    break
                pending[drain_idx] = (s_idx, fut, None)
                drain_idx += 1
                if _consume_record(s_idx, fut.result(), dumped):
                    return True
            return False

        with ThreadPoolExecutor(max_workers=worker_count) as executor:
            try:
                for step in range(opts.max_students):
                    if not getattr(baas, "flag_run", True):
                        stop_reason = "human_takeover"
                        break
                    if (
                        step > 0
                        and image.region_diff(cur_frame, first_frame_ref, DETAIL_NAME_CHANGE_ROI) < 1.5
                        and image.region_diff(cur_frame, first_frame_ref, DETAIL_RIGHT_PANEL_ROI) < 1.5
                    ):
                        if not first_key and pending:
                            first_key = pending[0][1].result().identity_key()
                        probe = detect_student_detail(cur_frame, ocr_fn, scan_index=step, **detect_kw)
                        if first_key and probe.identity_key() == first_key:
                            complete, stop_reason = True, "wrapped_to_first_student"
                            break

                    frame_copy = cur_frame.copy()
                    fut = executor.submit(detect_student_detail, frame_copy, ocr_fn, scan_index=step, **detect_kw)
                    pending.append((step, fut, frame_copy if dump_dir is not None else None))

                    if _drain_pending(wait_all=False):
                        ocr_wrapped = True
                        break
                    if step + 1 >= opts.max_students:
                        complete, stop_reason = False, "max_students_reached"
                        break

                    moved, next_frame = _advance(cur_frame, cur_lock_sig)
                    if not moved:
                        ok = getattr(baas, "flag_run", True)
                        complete, stop_reason = len(pending) == 1 and ok, "end_of_list_no_change" if ok else "human_takeover"
                        break
                    cur_frame = next_frame
                    cur_lock_sig = detect_panel_lock_signature(cur_frame)
            except BaseException:
                for _, fut, _ in pending[drain_idx:]:
                    fut.cancel()
                raise
            finally:
                if stop_reason == "human_takeover" or ocr_wrapped:
                    for _, fut, _ in pending[drain_idx:]:
                        fut.cancel()

            if stop_reason == "human_takeover":
                _drain_pending(wait_all=False)
            elif not ocr_wrapped:
                _drain_pending(wait_all=True)
    else:
        for step in range(opts.max_students):
            if not getattr(baas, "flag_run", True):
                stop_reason = "human_takeover"
                break
            record = detect_student_detail(cur_frame, ocr_fn, scan_index=step, **detect_kw)
            if opts.retry_on_warning and record.warnings and getattr(baas, "flag_run", True):
                retry_frame = _settle_detail_panel(baas, max_checks=3)
                retry_rec = detect_student_detail(retry_frame, ocr_fn, scan_index=step, **detect_kw)
                if len(retry_rec.warnings) <= len(record.warnings):
                    record, cur_frame = retry_rec, retry_frame

            if _consume_record(step, record, cur_frame if dump_dir is not None else None):
                break
            if step + 1 >= opts.max_students:
                complete, stop_reason = False, "max_students_reached"
                break

            moved, next_frame = _advance(cur_frame, cur_lock_sig)
            if not moved:
                ok = getattr(baas, "flag_run", True)
                complete, stop_reason = len(students) == 1 and ok, "end_of_list_no_change" if ok else "human_takeover"
                break
            cur_frame = next_frame
            cur_lock_sig = detect_panel_lock_signature(cur_frame)

    duration = time.monotonic() - t0
    report = StudentStatusReport(
        generated_at_utc=datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        server=server,
        identifier=identifier,
        ocr_language=ocr_lang,
        duration_seconds=duration,
        complete=complete,
        stop_reason=stop_reason,
        students=students,
        unowned_students=_build_unowned_catalog(cat, students, identifier) if complete else [],
    )

    if opts.save_report:
        out_dir = Path(opts.output_dir) if opts.output_dir else Path(getattr(baas, "config_path", ".")) / "reports" / "student_status"
        write_json_report(report, out_dir)
        baas.logger.kv("JSON Report", report.report_files.get("json", ""))

    summary = report.build_summary()
    baas.logger.kv("Owned Scanned", summary["owned_count"])
    baas.logger.kv("Catalog Mapped", f"{summary['mapped_catalog_count']}/{summary['owned_count']}")
    baas.logger.kv("Warnings", summary["warning_student_count"])
    baas.logger.kv("Elapsed", f"{duration:.1f}s")
    baas.logger.section("Student Status Scan Finished")

    if opts.return_to_main_page and getattr(baas, "flag_run", True):
        baas.to_main_page()
    return report
