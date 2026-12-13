"""NSE trading-day calendar, used only to gate the *daily* scheduled cron so
it doesn't burn a run (and email stale/unchanged prices) on a day the
exchange never opened. The weekly Saturday digest and manual
workflow_dispatch runs deliberately bypass this — see daily-brief.yml.

Holiday dates are maintained by hand and must be refreshed every year from
NSE's published trading-holiday circular (nseindia.com > Market Timings &
Holidays). Deliberately conservative: an omitted holiday just means one
extra run with unchanged prices, but a wrongly-added date would silently
skip a real trading day, so when a date can't be corroborated across
multiple sources it is left out rather than guessed.
"""

import datetime

NSE_HOLIDAYS_2026 = {
    "2026-01-26",  # Republic Day
    "2026-03-03",  # Holi
    "2026-03-26",  # Shri Ram Navami
    "2026-03-31",  # Shri Mahavir Jayanti
    "2026-04-03",  # Good Friday
    "2026-04-14",  # Dr. Baba Saheb Ambedkar Jayanti
    "2026-05-01",  # Maharashtra Day
    "2026-05-28",  # Bakri Id
    "2026-06-26",  # Muharram
    "2026-08-15",  # Independence Day (also a Saturday)
    "2026-09-14",  # Ganesh Chaturthi
    "2026-10-02",  # Mahatma Gandhi Jayanti
    "2026-11-08",  # Diwali Laxmi Pujan (also a Sunday)
    "2026-12-25",  # Christmas
}


def is_trading_day(date):
    """True if ``date`` (a ``datetime.date`` or ``datetime.datetime``) is a
    normal NSE trading day — not a Saturday/Sunday and not a known exchange
    holiday."""
    if isinstance(date, datetime.datetime):
        date = date.date()
    if date.weekday() >= 5:  # 5=Saturday, 6=Sunday
        return False
    return date.isoformat() not in NSE_HOLIDAYS_2026


def briefing_day(dt_ist: datetime.datetime) -> datetime.date:
    """Shift day rollover to 04:00 AM IST so a delayed run finishing past
    midnight still counts as the previous trading day's briefing."""
    return (dt_ist - datetime.timedelta(hours=4)).date()


def should_run_briefing(
    now_ist: datetime.datetime,
    event_name: str,
    schedule: str = "",
    last_run_ist: datetime.datetime = None,
    dispatch_mode: str = "",
    event_action: str = "",
):
    """Return ``(should_run, mode, reason)`` for daily-brief.yml.

    Uses a 04:00 AM IST rollover so delayed Friday crons arriving after
    midnight into Saturday morning recover Friday's daily brief instead of
    getting dropped as Saturday, while duplicate scheduled fallback runs on the
    same briefing day (after an external dispatch already delivered it) skip.
    """
    target_day = briefing_day(now_ist)
    last_day = briefing_day(last_run_ist) if last_run_ist is not None else None

    if event_name == "workflow_dispatch":
        chosen = (dispatch_mode or "").strip().lower()
        mode = (
            chosen
            if chosen in ("daily", "weekly")
            else ("weekly" if now_ist.weekday() == 5 else "daily")
        )
        return True, mode, f"manual dispatch ({mode})"

    if event_name == "repository_dispatch":
        action = (event_action or "").strip().lower()
        mode = (
            "weekly"
            if action == "run-weekly-brief"
            or (action != "run-daily-brief" and now_ist.weekday() == 5)
            else "daily"
        )
        return True, mode, f"repository_dispatch:{action or 'default'} ({mode})"

    if schedule in ("17 2 * * 6", "30 3 * * 6"):
        if last_day == target_day and now_ist.weekday() == 5:
            return (
                False,
                "weekly",
                f"Saturday weekly digest already ran for {target_day}",
            )
        return True, "weekly", "weekly Saturday digest always sends"

    if not is_trading_day(target_day):
        return False, "daily", f"daily cron skipped: {target_day} is not a trading day"
    if last_day == target_day:
        return (
            False,
            "daily",
            f"daily cron skipped: {target_day} briefing already delivered",
        )
    if target_day < now_ist.date():
        return (
            True,
            "daily",
            f"delayed {target_day} daily cron recovered at {now_ist.strftime('%H:%M IST')}",
        )
    return True, "daily", f"daily cron, {target_day} is_trading_day=True"


def briefing_day(dt_ist: datetime.datetime) -> datetime.date:
    """Shift day rollover to 04:00 AM IST so a delayed run finishing past
    midnight still counts as the previous trading day's briefing."""
    return (dt_ist - datetime.timedelta(hours=4)).date()


def should_run_briefing(
    now_ist: datetime.datetime,
    event_name: str,
    schedule: str = "",
    last_run_ist: datetime.datetime = None,
    dispatch_mode: str = "",
    event_action: str = "",
):
    """Return ``(should_run, mode, reason)`` for daily-brief.yml.

    Uses a 04:00 AM IST rollover so delayed Friday crons arriving after
    midnight into Saturday morning recover Friday's daily brief instead of
    getting dropped as Saturday, while duplicate scheduled fallback runs on the
    same briefing day (after an external dispatch already delivered it) skip.
    """
    target_day = briefing_day(now_ist)
    last_day = briefing_day(last_run_ist) if last_run_ist is not None else None

    if event_name == "workflow_dispatch":
        chosen = (dispatch_mode or "").strip().lower()
        mode = (
            chosen
            if chosen in ("daily", "weekly")
            else ("weekly" if now_ist.weekday() == 5 else "daily")
        )
        return True, mode, f"manual dispatch ({mode})"

    if event_name == "repository_dispatch":
        action = (event_action or "").strip().lower()
        mode = (
            "weekly"
            if action == "run-weekly-brief"
            or (action != "run-daily-brief" and now_ist.weekday() == 5)
            else "daily"
        )
        return True, mode, f"repository_dispatch:{action or 'default'} ({mode})"

    if schedule in ("17 2 * * 6", "30 3 * * 6"):
        if last_day == target_day and now_ist.weekday() == 5:
            return False, "weekly", f"Saturday weekly digest already ran for {target_day}"
        return True, "weekly", "weekly Saturday digest always sends"

    if not is_trading_day(target_day):
        return False, "daily", f"daily cron skipped: {target_day} is not a trading day"
    if last_day == target_day:
        return (
            False,
            "daily",
            f"daily cron skipped: {target_day} briefing already delivered",
        )
    if target_day < now_ist.date():
        return (
            True,
            "daily",
            f"delayed {target_day} daily cron recovered at {now_ist.strftime('%H:%M IST')}",
        )
    return True, "daily", f"daily cron, {target_day} is_trading_day=True"


if __name__ == "__main__":
    print(is_trading_day(datetime.date.today()))
