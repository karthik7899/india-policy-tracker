import datetime
import sys
import os

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from market_calendar import (  # noqa: E402
    briefing_day,
    is_trading_day,
    should_run_briefing,
)


def test_weekday_non_holiday_is_trading_day():
    assert is_trading_day(datetime.date(2026, 7, 9)) is True  # Thursday


def test_saturday_and_sunday_are_not_trading_days():
    assert is_trading_day(datetime.date(2026, 7, 4)) is False  # Saturday
    assert is_trading_day(datetime.date(2026, 7, 5)) is False  # Sunday


def test_known_holiday_is_not_a_trading_day():
    assert is_trading_day(datetime.date(2026, 1, 26)) is False  # Republic Day (Mon)
    assert is_trading_day(datetime.date(2026, 12, 25)) is False  # Christmas (Fri)


def test_day_after_holiday_is_a_trading_day():
    assert is_trading_day(datetime.date(2026, 1, 27)) is True


def test_delayed_friday_cron_past_midnight_ist_still_runs():
    import zoneinfo

    ist = zoneinfo.ZoneInfo("Asia/Kolkata")
    # Friday Dec 11 cron delayed past midnight until Sat Dec 12 00:05 IST
    sat_early = datetime.datetime(2026, 12, 12, 0, 5, tzinfo=ist)
    thu_morning = datetime.datetime(2026, 12, 10, 8, 5, tzinfo=ist)
    assert briefing_day(sat_early) == datetime.date(2026, 12, 11)

    should_run, mode, _ = should_run_briefing(
        sat_early, "schedule", schedule="17 1 * * 1-5", last_run_ist=thu_morning
    )
    assert should_run is True and mode == "daily"


def test_fallback_cron_skips_when_already_delivered_same_day():
    import zoneinfo

    ist = zoneinfo.ZoneInfo("Asia/Kolkata")
    fri_dispatch = datetime.datetime(2026, 12, 11, 7, 45, tzinfo=ist)
    fri_late_cron = datetime.datetime(2026, 12, 11, 19, 10, tzinfo=ist)

    should_run, mode, _ = should_run_briefing(
        fri_late_cron, "schedule", schedule="17 1 * * 1-5", last_run_ist=fri_dispatch
    )
    assert should_run is False and mode == "daily"


def test_delayed_friday_finish_past_midnight_does_not_block_saturday_weekly():
    import zoneinfo

    ist = zoneinfo.ZoneInfo("Asia/Kolkata")
    # Friday delayed run committed at 00:30 AM IST Saturday (still Friday briefing_day)
    fri_late_commit = datetime.datetime(2026, 12, 12, 0, 30, tzinfo=ist)
    sat_weekly = datetime.datetime(2026, 12, 12, 7, 50, tzinfo=ist)

    should_run, mode, _ = should_run_briefing(
        sat_weekly, "schedule", schedule="17 2 * * 6", last_run_ist=fri_late_commit
    )
    assert should_run is True and mode == "weekly"


def test_dispatches_override_holiday_and_route_mode():
    import zoneinfo

    ist = zoneinfo.ZoneInfo("Asia/Kolkata")
    holiday_fri = datetime.datetime(2026, 12, 25, 7, 30, tzinfo=ist)
    assert (
        should_run_briefing(holiday_fri, "schedule", schedule="17 1 * * 1-5")[0]
        is False
    )
    assert should_run_briefing(holiday_fri, "workflow_dispatch", dispatch_mode="daily")[
        :2
    ] == (True, "daily")
    assert should_run_briefing(
        holiday_fri, "repository_dispatch", event_action="run-weekly-brief"
    )[:2] == (True, "weekly")


def test_external_daily_dispatch_respects_holidays_and_deduplicates():
    import zoneinfo

    ist = zoneinfo.ZoneInfo("Asia/Kolkata")
    holiday_fri = datetime.datetime(2026, 12, 25, 7, 10, tzinfo=ist)
    trading_thu = datetime.datetime(2026, 12, 24, 7, 10, tzinfo=ist)
    thu_later = datetime.datetime(2026, 12, 24, 7, 30, tzinfo=ist)
    sat_morning = datetime.datetime(2026, 12, 26, 7, 10, tzinfo=ist)
    sat_later = datetime.datetime(2026, 12, 26, 7, 35, tzinfo=ist)

    # Scheduled external repository_dispatch skips NSE holiday unless forced.
    assert (
        should_run_briefing(
            holiday_fri, "repository_dispatch", event_action="run-daily-brief"
        )[0]
        is False
    )
    assert (
        should_run_briefing(
            holiday_fri,
            "repository_dispatch",
            event_action="run-daily-brief",
            force=True,
        )[0]
        is True
    )
    # Scheduled external workflow_dispatch (Actions: write PAT) also skips holidays & dupes.
    assert (
        should_run_briefing(
            holiday_fri,
            "workflow_dispatch",
            dispatch_mode="daily",
            respect_calendar=True,
        )[0]
        is False
    )
    assert (
        should_run_briefing(
            thu_later,
            "workflow_dispatch",
            dispatch_mode="daily",
            last_run_ist=trading_thu,
            respect_calendar=True,
        )[0]
        is False
    )
    assert (
        should_run_briefing(
            thu_later,
            "repository_dispatch",
            event_action="run-daily-brief",
            last_run_ist=trading_thu,
        )[0]
        is False
    )
    # Same-day weekly Saturday dispatch also deduplicates cleanly.
    assert (
        should_run_briefing(
            sat_later,
            "repository_dispatch",
            event_action="run-weekly-brief",
            last_run_ist=sat_morning,
        )[0]
        is False
    )
    # New earlier Saturday fallback cron routes to weekly mode.
    assert should_run_briefing(sat_morning, "schedule", schedule="13 1 * * 6")[:2] == (
        True,
        "weekly",
    )
