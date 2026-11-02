import pytest
from datetime import datetime, date
from zoneinfo import ZoneInfo
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.services import expense_service

def test_get_last_business_day():
    # ต.ค. 2569: วันสุดท้ายคือ 31 (เสาร์) -> เลื่อนเป็นศุกร์ที่ 30
    assert expense_service.get_last_business_day(2026, 10) == 30
    # พ.ย. 2569: วันสุดท้ายคือ 30 (จันทร์) -> วันที่ 30
    assert expense_service.get_last_business_day(2026, 11) == 30
    # ธ.ค. 2569: วันสุดท้ายคือ 31 (พฤหัสบดี) -> วันที่ 31
    assert expense_service.get_last_business_day(2026, 12) == 31
    # ม.ค. 2570: วันสุดท้ายคือ 31 (อาทิตย์) -> เลื่อนเป็นศุกร์ที่ 29
    assert expense_service.get_last_business_day(2027, 1) == 29
    # ก.พ. 2569: วันสุดท้ายคือ 28 (เสาร์) -> เลื่อนเป็นศุกร์ที่ 27
    assert expense_service.get_last_business_day(2026, 2) == 27

def test_get_cycle_range_last_day():
    tz = ZoneInfo(settings.TIMEZONE)
    # พฤศจิกายน 2026: เริ่มต้น 30 ต.ค. (วันทำการสุดท้ายก่อนสิ้นเดือน ต.ค.) ถึง 29 พ.ย.
    start_dt, end_dt = expense_service.get_cycle_range(2026, 11, cycle_day="last_day", tz=tz)
    assert start_dt == datetime(2026, 10, 30, 0, 0, 0, tzinfo=tz)
    assert end_dt == datetime(2026, 11, 29, 23, 59, 59, tzinfo=tz)

    # ธันวาคม 2026: เริ่มต้น 30 พ.ย. ถึง 30 ธ.ค.
    start_dt, end_dt = expense_service.get_cycle_range(2026, 12, cycle_day="last_day", tz=tz)
    assert start_dt == datetime(2026, 11, 30, 0, 0, 0, tzinfo=tz)
    assert end_dt == datetime(2026, 12, 30, 23, 59, 59, tzinfo=tz)

    # มกราคม 2027: เริ่มต้น 31 ธ.ค. 2026 ถึง 28 ม.ค. 2027 (เนื่องจาก 29 ม.ค. เป็นวันทำการสุดท้ายของ ม.ค.)
    start_dt, end_dt = expense_service.get_cycle_range(2027, 1, cycle_day="last_day", tz=tz)
    assert start_dt == datetime(2026, 12, 31, 0, 0, 0, tzinfo=tz)
    assert end_dt == datetime(2027, 1, 28, 23, 59, 59, tzinfo=tz)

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
    # วันที่ 29 ต.ค. -> ยังเป็นรอบ 2026-10
    cycle_month, _, _ = expense_service.get_cycle_for_date(datetime(2026, 10, 29, 23, 0, 0, tzinfo=tz), cycle_day="last_day")
    assert cycle_month == "2026-10"

    # เงินเดือนเข้า 30 ต.ค. (วันทำการสุดท้ายของ ต.ค.) -> ต้องนับเป็นรอบของเดือน 2026-11
    cycle_month, y, m = expense_service.get_cycle_for_date(datetime(2026, 10, 30, 3, 30, 0, tzinfo=tz), cycle_day="last_day")
    assert cycle_month == "2026-11"
    assert y == 2026
    assert m == 11

    # วันที่ 31 ต.ค. -> จัดอยู่ในรอบ 2026-11
    cycle_month, _, _ = expense_service.get_cycle_for_date(datetime(2026, 10, 31, 10, 0, 0, tzinfo=tz), cycle_day="last_day")
    assert cycle_month == "2026-11"

    # วันที่ 1 พ.ย. -> จัดอยู่ในรอบ 2026-11
    cycle_month, _, _ = expense_service.get_cycle_for_date(datetime(2026, 11, 1, 8, 0, 0, tzinfo=tz), cycle_day="last_day")
    assert cycle_month == "2026-11"

    # วันที่ 29 พ.ย. -> ยังอยู่ในรอบ 2026-11
    cycle_month, _, _ = expense_service.get_cycle_for_date(datetime(2026, 11, 29, 22, 0, 0, tzinfo=tz), cycle_day="last_day")
    assert cycle_month == "2026-11"

    # วันที่ 30 พ.ย. (วันทำการสุดท้ายของ พ.ย.) -> เงินเดือนงวดใหม่เข้า ตัดเป็นรอบ 2026-12 ทันที
    cycle_month, y, m = expense_service.get_cycle_for_date(datetime(2026, 11, 30, 9, 0, 0, tzinfo=tz), cycle_day="last_day")
    assert cycle_month == "2026-12"
    assert y == 2026
    assert m == 12

def test_format_cycle_period():
    tz = ZoneInfo(settings.TIMEZONE)
    start_dt = datetime(2026, 10, 30, 0, 0, 0, tzinfo=tz)
    end_dt = datetime(2026, 11, 29, 23, 59, 59, tzinfo=tz)
    short_str = expense_service.format_cycle_period(start_dt, end_dt, format_type="short")
    assert short_str == "30 ต.ค. - 29 พ.ย."

    full_str = expense_service.format_cycle_period(start_dt, end_dt, format_type="full")
    assert "2569" in full_str

@pytest.mark.asyncio
async def test_salary_end_of_month_flow(db_session: AsyncSession):
    """
    ทดสอบสถานการณ์จริงของผู้ใช้:
    - เงินเดือนเข้าวันที่ 30 ต.ค. (วันทำการสุดท้ายของ ต.ค. 50,000 บาท)
    - วันที่ 1 พ.ย. มีรายจ่าย 500 บาท
    - ตรวจสอบว่าในวันที่ 1 พ.ย. ยอดคงเหลือประจำรอบ (monthly_balance) คำนวณรายรับ 50,000 เข้ามาอย่างถูกต้อง ไม่ติดลบ
    """
    tz = ZoneInfo(settings.TIMEZONE)
    user_id = "test_user_salary_cycle"

    # 1. เงินเดือนเข้าวันที่ 30 ต.ค. เวลา 03:36 น. (เหมือนข้อมูลจริงของผู้ใช้)
    salary_time = datetime(2026, 10, 30, 3, 36, 0, tzinfo=tz)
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
    assert status["monthly_income"] == 50000.0  # เงินเดือนที่เข้าวันที่ 30 ต.ค. ถูกนับเข้ามาในรอบ พ.ย.!
    assert status["monthly_expense"] == 500.0
    assert status["monthly_balance"] == 49500.0 # ไม่ติดลบ ยอดไม่เพี้ยนแล้ว!
    assert status["cycle_period"] == "30 ต.ค. - 29 พ.ย."
