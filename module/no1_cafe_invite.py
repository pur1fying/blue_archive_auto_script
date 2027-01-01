import time
from datetime import datetime, timedelta, timezone

from core.utils import get_nearest_hour
from module.cafe_reward import (
    _CAFE_CONTROL_EXCEPTIONS,
    _CafeRefreshDetected,
    _cafe_invite_allowed,
    _cafe_invite_for_cafe,
    _cafe_invite_switches_linked,
    _cafe_next_reset_epoch,
    invite_girl,
    to_cafe,
    to_no2_cafe,
    get_invitation_ticket_status,
    interaction_for_cafe_solve_method3,
    get_invitation_ticket_next_time,
)


def _implement_cafe_invite(self, cafe_no):
    """Restore noN_cafe_invite as a refresh-time per-cafe invitation task (5.3)."""
    config = getattr(self, "config", None)
    scheduler = getattr(self, "scheduler", None)
    logger = getattr(self, "logger", None)
    try:
        if config is None or (_cafe_invite_switches_linked(self) and not bool(
                getattr(config, "cafe_reward_use_invitation_ticket", False))):
            logger.info("no%s_cafe_invite: master switch off; skip." % cafe_no)
            return True
        if cafe_no == 2 and not bool(getattr(config, "cafe_reward_has_no2_cafe", False)):
            logger.info("no2_cafe_invite: has_no2_cafe=false; skip.")
            return True
        if not _cafe_invite_allowed(self):
            logger.info("no%s_cafe_invite: invite window/margin closed; skip navigation." % cafe_no)
            return True
        self.to_main_page()
        to_cafe(self, True)
        if cafe_no == 2:
            to_no2_cafe(self)
        self._cafe_refresh_epoch = _cafe_next_reset_epoch(self, time.time())
        invited = _cafe_invite_for_cafe(self, cafe_no)
        if invited and scheduler is not None and hasattr(scheduler, "is_event_enabled") \
                and not scheduler.is_event_enabled("cafe_reward"):
            logger.info("no%s_cafe_invite: cafe_reward disabled; patting cafe%s fallback." % (
                cafe_no, cafe_no))
            interaction_for_cafe_solve_method3(self)
        return True
    except _CAFE_CONTROL_EXCEPTIONS:
        raise
    except _CafeRefreshDetected:
        logger.info("no%s_cafe_invite: refresh detected during invite task; skip." % cafe_no)
        return True
    except Exception as exc:  # noqa: BLE001 - invitation failures must not stop scheduling
        logger.warning("no%s_cafe_invite: unexpected failure; skip (%s)" % (cafe_no, exc))
        return True


def implement(self):
    return _implement_cafe_invite(self, 1)


def judge_use_invitation_ticket(self, cafe_no=1):
    self.logger.info(f"Judge No.{cafe_no} Cafe Invite.")
    current_time = datetime.now(timezone.utc)
    current_time = current_time.replace(microsecond=0)
    flag = get_invitation_ticket_status(self)
    invitation_ticket_cool_time = 0
    if not flag:
        invitation_ticket_cool_time = get_invitation_ticket_next_time(self)
        if invitation_ticket_cool_time is None:
            self.logger.warning("Failed to get invitation ticket cooldown time.")
            return False
    invitation_ticket_next_usable_time = current_time + timedelta(seconds=invitation_ticket_cool_time)
    expected_hour = (20 if cafe_no == 1 else 8) - (self.server == 'Global' or self.server == 'JP')
    nearest_time = get_nearest_hour(expected_hour)
    self.logger.info(f"Next usable time     :{invitation_ticket_next_usable_time}")
    self.logger.info(f"Nearest expected time:{nearest_time}")
    if invitation_ticket_next_usable_time > nearest_time:
        if (invitation_ticket_next_usable_time - nearest_time).seconds < 9 * 3600:
            if flag:
                self.logger.info(f"Use Invitation Ticket.")
                return True
            else:
                self.logger.info(f"Use Invitation Ticket After Cool Down.")
                self.next_time = invitation_ticket_cool_time
    return False


def delay_cafe_reward_execution_time(self):
    self.logger.info("Refresh cafe_reward schedule.")
    self.scheduler.systole("cafe_reward", 0, True)
