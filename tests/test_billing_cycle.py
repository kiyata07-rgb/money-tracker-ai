import pytest
from datetime import datetime, date
from zoneinfo import ZoneInfo
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.services import expense_service

def test_get_cycle_range_last_day():
    tz = ZoneInfo(settings.TIMEZONE)
    # พฤศจิกายน 2026: เริ่มต้น 31 ต.ค. (สิ้นเดือนก่อน) ถึง 29 พ.ย. (ก่อนสิ้นเดือนนี้ 1 วัน)
    start_dt, end_dt = expense_service.get_cycle_range(2026, 11, cycle_day="last_day", tz=tz)
    assert start_dt == datetime(2026, 10, 31, 0, 0, 0, tzinfo=tz)
    assert end_dt == datetime(2026, 11, 29, 23, 59, 59, tzinfo=tz)

    # ธันวาคม 2026: เริ่มต้น 30 พ.ย. ถึง 30 ธ.ค.
    start_dt, end_dt = expense_service.get_cycle_range(2026, 12, cycle_day="last_day", tz=tz)
    assert start_dt == datetime(2026, 11, 30, 0, 0, 0, tzinfo=tz)
    assert end_dt == datetime(2026, 12, 30, 23, 59, 59, tzinfo=tz)

    # มกราคม 2027: เริ่มต้น 31 ธ.ค. 2026 ถึง 30 ม.ค. 2027
    start_dt, end_dt = expense_service.get_cycle_range(2027, 1, cycle_day="last_day", tz=tz)
    assert start_dt == datetime(2026, 12, 31, 0, 0, 0, tzinfo=tz)
    assert end_dt == datetime(2027, 1, 30, 23, 59, 59, tzinfo=tz)

    # มีนาคม 2026: เริ่มต้น 28 ก.พ. ถึง 30 มี.ค.
    start_dt, end_dt = expense_service.get_cycle_range(2026, 3, cycle_day="last_day", tz=tz)
    assert start_dt == datetime(2026, 2, 28, 0, 0, 0, tzinfo=tz)
    assert end_dt == datetime(2026, 3, 30, 23, 59, 59, tzinfo=tz)

def test_get_cycle_range_custom_day():
    tz = ZoneInfo(settings.TIMEZONE)
    # ตัดรอบทุกวันที่ 25
    start_dt, end_dt = expense_service.get_cycle_range(2026, 11, cycle_day="25", tz=tz)
    assert start_dt == datetime(2026, 10, 25, 0, 0, 0, tzinfo=tz)
    assert end_dt == datetime(2026, 11, 24, 23, 59, 59, tzinfo=tz)

    # เดือนปฏิทินปกติ (วันที่ 1)
    start_dt, end_dt = expense_service.get_cycle_range(2026, 11, cycle_day="1", tz=tz)
    assert start_dt == datetime(2026, 11, 1, 0, 0, 0, tzinfo=tz)
    assert end_dt == datetime(2026, 11, 30, 23, 59, 59, tzinfo=tz)

def test_get_cycle_for_date():
    tz = ZoneInfo(settings.TIMEZONE)
    # เงินเดือนเข้า 31 ต.ค. (วันสุดท้ายของเดือน) -> ต้องนับเป็นรอบของเดือน 2026-11
    cycle_month, y, m = expense_service.get_cycle_for_date(datetime(2026, 10, 31, 10, 0, 0, tzinfo=tz), cycle_day="last_day")
    assert cycle_month == "2026-11"
    assert y == 2026
    assert m == 11

    # วันที่ 1 พ.ย. -> จัดอยู่ในรอบ 2026-11
    cycle_month, _, _ = expense_service.get_cycle_for_date(datetime(2026, 11, 1, 8, 0, 0, tzinfo=tz), cycle_day="last_day")
    assert cycle_month == "2026-11"

    # วันที่ 29 พ.ย. -> ยังอยู่ในรอบ 2026-11
    cycle_month, _, _ = expense_service.get_cycle_for_date(datetime(2026, 11, 29, 22, 0, 0, tzinfo=tz), cycle_day="last_day")
    assert cycle_month == "2026-11"

    # วันที่ 30 พ.ย. (วันสุดท้ายของ พ.ย.) -> เงินเดือนงวดใหม่เข้า ตัดเป็นรอบ 2026-12 ทันที
    cycle_month, y, m = expense_service.get_cycle_for_date(datetime(2026, 11, 30, 9, 0, 0, tzinfo=tz), cycle_day="last_day")
    assert cycle_month == "2026-12"
    assert y == 2026
    assert m == 12

def test_format_cycle_period():
    tz = ZoneInfo(settings.TIMEZONE)
    start_dt = datetime(2026, 10, 31, 0, 0, 0, tzinfo=tz)
    end_dt = datetime(2026, 11, 29, 23, 59, 59, tzinfo=tz)
    short_str = expense_service.format_cycle_period(start_dt, end_dt, format_type="short")
    assert short_str == "31 ต.ค. - 29 พ.ย."

    full_str = expense_service.format_cycle_period(start_dt, end_dt, format_type="full")
    assert "2569" in full_str

@pytest.mark.asyncio
async def test_salary_end_of_month_flow(db_session: AsyncSession):
    """
    ทดสอบสถานการณ์จริงของผู้ใช้:
    - เงินเดือนเข้าวันสุดท้ายของเดือน ต.ค. (31 ต.ค. 50,000 บาท)
    - วันที่ 1 พ.ย. มีรายจ่าย 500 บาท
    - ตรวจสอบว่าในวันที่ 1 พ.ย. ยอดคงเหลือประจำรอบ (monthly_balance) คำนวณรายรับ 50,000 เข้ามาอย่างถูกต้อง ไม่ติดลบ
    """
    tz = ZoneInfo(settings.TIMEZONE)
    user_id = "test_user_salary_cycle"

    # 1. เงินเดือนเข้าวันที่ 31 ต.ค. เวลา 17:00 น.
    salary_time = datetime(2026, 10, 31, 17, 0, 0, tzinfo=tz)
    await expense_service.create_transaction(db_session, {
        "user_id": user_id,
        "type": "income",
        "category": "เงินเดือน",
        "amount": 50000.0,
        "note": "เงินเดือนออก",
        "transaction_datetime": salary_time
    })

    # 2. รายจ่ายวันที่ 1 พ.ย. เวลา 12:00 น.
    expense_time = datetime(2026, 11, 1, 12, 0, 0, tzinfo=tz)
    await expense_service.create_transaction(db_session, {
        "user_id": user_id,
        "type": "expense",
        "category": "อาหารและเครื่องดื่ม",
        "amount": 500.0,
        "note": "กินข้าวเที่ยง",
        "transaction_datetime": expense_time
    })

    # 3. ตรวจสอบสถานะการเงิน ณ วันที่ 1 พ.ย.
    status = await expense_service.get_quick_financial_status(db_session, user_id=user_id, current_time=expense_time)

    assert status["month_year"] == "2026-11"
    assert status["monthly_income"] == 50000.0  # เงินเดือนที่เข้าวันที่ 31 ต.ค. ถูกนับเข้ามาในรอบ พ.ย.!
    assert status["monthly_expense"] == 500.0
    assert status["monthly_balance"] == 49500.0 # ไม่ติดลบ ยอดไม่เพี้ยนแล้ว!
    assert status["cycle_period"] == "31 ต.ค. - 29 พ.ย."

