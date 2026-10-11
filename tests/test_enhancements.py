import pytest
import json
from datetime import datetime
from zoneinfo import ZoneInfo
from starlette.testclient import TestClient

from app.main import app
from app.config import settings
from app.models import Transaction
from app.services import expense_service, line_service, broadcaster

@pytest.mark.asyncio
async def test_get_quick_financial_status(db_session):
    """ทดสอบว่าฟังก์ชัน get_quick_financial_status คำนวณยอดคงเหลือและงบประมาณได้ถูกต้อง"""
    user_id = "test_user_enhancement"
    tz = ZoneInfo(settings.TIMEZONE)
    now = datetime.now(tz)

    # สร้างรายรับ 10,000
    await expense_service.create_transaction(db_session, {
        "user_id": user_id,
        "type": "income",
        "category": "เงินเดือน",
        "amount": 10000.0,
        "note": "ทดสอบรายรับ",
        "transaction_datetime": now
    })

    # สร้างรายจ่าย 3,000
    await expense_service.create_transaction(db_session, {
        "user_id": user_id,
        "type": "expense",
        "category": "อาหาร",
        "amount": 3000.0,
        "note": "ทดสอบรายจ่าย",
        "transaction_datetime": now
    })

    status = await expense_service.get_quick_financial_status(db_session, user_id, current_time=now)
    assert status["monthly_income"] == 10000.0
    assert status["monthly_expense"] == 3000.0
    assert status["monthly_balance"] == 7000.0
    assert status["total_balance"] == 7000.0
    assert status["actual_expense"] == 3000.0
    assert status["budget_remaining"] > 0

def test_create_transaction_success_flex_with_balance():
    """ทดสอบ Flex Card บันทึกรายการว่าแสดงยอดคงเหลือและงบประมาณอย่างถูกต้อง"""
    tx = Transaction(
        id=999,
        user_id="test_user",
        type="expense",
        category="อาหาร",
        amount=150.0,
        note="ข้าวมันไก่",
        payment_method="SCB Easy",
        transaction_datetime=datetime.now(ZoneInfo(settings.TIMEZONE)),
        source="text"
    )

    fin_status = {
        "monthly_balance": 15420.50,
        "budget_remaining": 8500.00,
        "percentage_used": 65.5
    }

    flex = line_service.create_transaction_success_flex(
        tx,
        dashboard_url="https://example.com/dashboard",
        financial_status=fin_status
    )
    flex_json = json.dumps(flex.to_dict(), ensure_ascii=False)

    assert "ข้าวมันไก่" in flex_json
    assert "฿150.00" in flex_json
    assert "ยอดคงเหลือเดือนนี้" in flex_json
    assert "15,420.50" in flex_json
    assert "งบประมาณคงเหลือ" in flex_json
    assert "8,500.00" in flex_json

def test_create_balance_and_budget_flex():
    """ทดสอบ Flex Card สำหรับดูยอดคงเหลือและงบประมาณประจำเดือน (ปุ่ม Rich Menu ใหม่)"""
    fin_status = {
        "month_year": "2026-10",
        "monthly_income": 35000.0,
        "monthly_expense": 12000.0,
        "monthly_balance": 23000.0,
        "total_balance": 45000.0,
        "budget_amount": 30000.0,
        "actual_expense": 12000.0,
        "budget_remaining": 18000.0,
        "percentage_used": 40.0,
        "is_over_budget": False
    }

    flex = line_service.create_balance_and_budget_flex(
        status=fin_status,
        dashboard_url="https://example.com/dashboard"
    )
    flex_json = json.dumps(flex.to_dict(), ensure_ascii=False)

    assert "ยอดคงเหลือ & งบประมาณ" in flex_json
    assert "23,000.00" in flex_json
    assert "45,000.00" in flex_json
    assert "30,000.00" in flex_json
    assert "18,000.00" in flex_json

@pytest.mark.asyncio
async def test_broadcaster_and_stream_route():
    """ทดสอบ Broadcaster และการลงทะเบียน Route /api/stream-updates"""
    # 1. ตรวจสอบว่า endpoint ถูก register ใน FastAPI app
    route_paths = [route.path for route in app.routes]
    assert "/api/stream-updates" in route_paths

    # 2. ตรวจสอบการส่ง broadcast ไปยัง queue
    q = broadcaster.subscribe_dashboard()
    try:
        await broadcaster.broadcast_event("test_event", {"hello": "world"})
        msg = await q.get()
        parsed = json.loads(msg)
        assert parsed["event"] == "test_event"
        assert parsed["data"]["hello"] == "world"
    finally:
        broadcaster.unsubscribe_dashboard(q)

def test_daily_trend_balance_calculation(client: TestClient):
    """ทดสอบว่า API Summary ส่งข้อมูล balance และ net ใน daily_trend สำหรับวาดกราฟเส้นยอดคงเหลือ"""
    res = client.get("/api/summary")
    assert res.status_code == 200
    payload = res.json()
    assert "daily_trend" in payload
    daily_trend = payload.get("daily_trend", [])
    if daily_trend:
        first = daily_trend[0]
        assert "expense" in first
        assert "income" in first
        assert "net" in first
        assert "balance" in first



