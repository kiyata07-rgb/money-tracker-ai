import pytest
from datetime import datetime, date, timedelta, time
from zoneinfo import ZoneInfo
from app.services import expense_service
from app.main import build_continuous_daily_trend
from app.models import Transaction

@pytest.mark.asyncio
async def test_weekly_budget_operations(db_session):
    user_id = "test_weekly_user_001"
    tz = ZoneInfo("Asia/Bangkok")
    now = datetime(2026, 11, 4, 12, 0, 0, tzinfo=tz) # Wednesday

    week_key, start_dt, end_dt = expense_service.get_current_week_range(now, tz)
    assert week_key == "2026-W45"
    assert start_dt.date() == date(2026, 11, 2) # Monday
    assert end_dt.date() == date(2026, 11, 8) # Sunday

    # Set weekly budget
    budget_record = await expense_service.set_weekly_budget(
        db_session, user_id=user_id, week_key=week_key, amount=7000.0
    )
    assert budget_record.amount == 7000.0
    assert budget_record.month_year == "2026-W45"
    assert budget_record.period_type == "weekly"

    # Add an expense transaction within the week
    tx1 = Transaction(
        user_id=user_id,
        type="expense",
        category="อาหารและเครื่องดื่ม",
        amount=1400.0,
        transaction_datetime=now,
        source="text"
    )
    db_session.add(tx1)
    await db_session.commit()

    # Get weekly budget status
    status = await expense_service.get_weekly_budget_status(
        db_session, user_id=user_id, week_key=week_key, current_time=now
    )
    assert status["weekly_budget_amount"] == 7000.0
    assert status["actual_expense"] == 1400.0
    assert status["remaining_amount"] == 5600.0
    assert status["percentage_used"] == 20.0
    assert status["is_over_budget"] is False
    assert status["days_remaining_in_week"] == 5 # Wed, Thu, Fri, Sat, Sun
    assert status["daily_allowance_remaining"] == round(5600.0 / 5, 2)

def test_build_continuous_daily_trend():
    tz = ZoneInfo("Asia/Bangkok")
    s_dt = datetime(2026, 11, 1, 0, 0, 0, tzinfo=tz)
    e_dt = datetime(2026, 11, 5, 23, 59, 59, tzinfo=tz)

    # Only transactions on Nov 1 and Nov 4
    rows = [
        (datetime(2026, 11, 1, 10, 0, 0, tzinfo=tz), "expense", 100.0),
        (datetime(2026, 11, 1, 12, 0, 0, tzinfo=tz), "income", 500.0),
        (datetime(2026, 11, 4, 18, 0, 0, tzinfo=tz), "expense", 250.0),
    ]

    trend = build_continuous_daily_trend(rows, s_dt, e_dt, tz)
    # Should contain exactly 5 continuous calendar days: Nov 1, 2, 3, 4, 5
    assert len(trend) == 5
    assert [d["date"] for d in trend] == [
        "2026-11-01", "2026-11-02", "2026-11-03", "2026-11-04", "2026-11-05"
    ]

    # Day 1: expense 100, income 500, net +400, balance 400
    assert trend[0]["expense"] == 100.0
    assert trend[0]["income"] == 500.0
    assert trend[0]["net"] == 400.0
    assert trend[0]["balance"] == 400.0

    # Day 2: idle day, expense 0, income 0, net 0, balance 400
    assert trend[1]["expense"] == 0.0
    assert trend[1]["income"] == 0.0
    assert trend[1]["balance"] == 400.0

    # Day 4: expense 250, income 0, net -250, balance 150
    assert trend[3]["expense"] == 250.0
    assert trend[3]["income"] == 0.0
    assert trend[3]["net"] == -250.0
    assert trend[3]["balance"] == 150.0

@pytest.mark.asyncio
async def test_download_tax_plan_endpoint(client, admin_headers):
    res = client.get("/api/tax/download-plan", headers=admin_headers)
    assert res.status_code == 200
    assert "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" in res.headers["content-type"]
    assert len(res.content) > 10000 # Valid excel file

