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

def test_daily_trend_balance_calculation(client: TestClient, admin_headers: dict):
    """ทดสอบว่า API Summary ส่งข้อมูล balance และ net ใน daily_trend สำหรับวาดกราฟเส้นยอดคงเหลือ"""
    res = client.get("/api/summary", headers=admin_headers)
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

@pytest.mark.asyncio
async def test_undo_and_quick_edit_latest_transaction(db_session):
    """ทดสอบการดึงรายการล่าสุด การยกเลิก (Undo) และการแก้ไขจำนวนเงินด่วน"""
    user_id = "test_user_undo_flow"
    tz = ZoneInfo(settings.TIMEZONE)
    now = datetime.now(tz)

    # 1. สร้างรายการแรก 100 บาท และรายการที่สอง 200 บาท
    tx1 = await expense_service.create_transaction(db_session, {
        "user_id": user_id,
        "type": "expense",
        "category": "อาหารและเครื่องดื่ม",
        "amount": 100.0,
        "note": "ชานมไข่มุก",
        "transaction_datetime": now
    })
    tx2 = await expense_service.create_transaction(db_session, {
        "user_id": user_id,
        "type": "expense",
        "category": "เดินทาง",
        "amount": 200.0,
        "note": "แท็กซี่",
        "transaction_datetime": now
    })

    # 2. ตรวจสอบว่า get_latest_transaction ดึง tx2
    latest = await expense_service.get_latest_transaction(db_session, user_id=user_id)
    assert latest is not None
    assert latest.id == tx2.id
    assert latest.amount == 200.0

    # 3. แก้ไขจำนวนเงินของ tx2 เป็น 250 บาท
    updated = await expense_service.update_transaction_amount(db_session, latest.id, 250.0)
    assert updated.amount == 250.0

    # 4. ทดสอบ Undo (ลบ tx2)
    deleted = await expense_service.delete_transaction(db_session, latest.id)
    assert deleted is True

    # 5. รายการล่าสุดตอนนี้ต้องกลับมาเป็น tx1 (100 บาท)
    latest_after_undo = await expense_service.get_latest_transaction(db_session, user_id=user_id)
    assert latest_after_undo is not None
    assert latest_after_undo.id == tx1.id
    assert latest_after_undo.amount == 100.0

@pytest.mark.asyncio
async def test_search_user_expenses(db_session):
    """ทดสอบการค้นหารายการธุรกรรมตามคำค้นหา (search_user_expenses)"""
    user_id = "test_user_search"
    tz = ZoneInfo(settings.TIMEZONE)
    now = datetime.now(tz)

    await expense_service.create_transaction(db_session, {
        "user_id": user_id,
        "type": "expense",
        "category": "อาหารและเครื่องดื่ม",
        "amount": 65.0,
        "note": "กาแฟอเมซอนยามเช้า",
        "transaction_datetime": now
    })
    await expense_service.create_transaction(db_session, {
        "user_id": user_id,
        "type": "expense",
        "category": "เดินทาง",
        "amount": 800.0,
        "note": "เติมน้ำมัน ปตท",
        "transaction_datetime": now
    })

    # ค้นหาคำว่า "กาแฟ"
    coffee_results = await expense_service.search_user_expenses(db_session, user_id, keyword="กาแฟ")
    assert len(coffee_results) == 1
    assert "กาแฟ" in coffee_results[0].note

    # ค้นหาคำว่า "น้ำมัน"
    gas_results = await expense_service.search_user_expenses(db_session, user_id, keyword="น้ำมัน")
    assert len(gas_results) == 1
    assert gas_results[0].amount == 800.0

@pytest.mark.asyncio
async def test_get_monthly_wrapup_calculation(db_session):
    """ทดสอบการคำนวณสรุปปิดงบประจำเดือน (Wrap-up) เกรดวินัยการเงิน และการเปรียบเทียบ"""
    user_id = "test_user_wrapup"
    tz = ZoneInfo(settings.TIMEZONE)
    target_dt = datetime(2026, 10, 15, 12, 0, 0, tzinfo=tz)

    # สร้างรายรับ 50,000 บาท
    await expense_service.create_transaction(db_session, {
        "user_id": user_id,
        "type": "income",
        "category": "เงินเดือน",
        "amount": 50000.0,
        "note": "เงินเดือนเดือนตุลาคม",
        "transaction_datetime": target_dt
    })

    # สร้างรายจ่าย 15,000 บาท (อัตราออม 70% -> เกรด A)
    await expense_service.create_transaction(db_session, {
        "user_id": user_id,
        "type": "expense",
        "category": "อาหารและเครื่องดื่ม",
        "amount": 5000.0,
        "note": "ค่าอาหารรวม",
        "transaction_datetime": target_dt
    })
    await expense_service.create_transaction(db_session, {
        "user_id": user_id,
        "type": "expense",
        "category": "ช้อปปิ้ง",
        "amount": 10000.0,
        "note": "ซื้อโทรศัพท์ใหม่",
        "transaction_datetime": target_dt
    })

    wrapup = await expense_service.get_monthly_wrapup(db_session, user_id=user_id, year=2026, month=10)
    assert wrapup["total_income"] == 50000.0
    assert wrapup["total_expense"] == 15000.0
    assert wrapup["net_balance"] == 35000.0
    assert wrapup["savings_rate"] == 70.0
    assert wrapup["grade"] == "A"
    assert "เกรด A" in wrapup["grade_badge"]
    assert len(wrapup["top_categories"]) >= 2
    assert wrapup["largest_expense"]["amount"] == 10000.0

def test_create_monthly_wrapup_flex():
    """ทดสอบสร้าง Flex Card สรุปปิดงบประจำเดือน"""
    wrapup_mock = {
        "month_year": "2026-10",
        "month_title": "ตุลาคม 2569",
        "total_income": 40000.0,
        "total_expense": 22000.0,
        "net_balance": 18000.0,
        "savings_rate": 45.0,
        "transaction_count": 28,
        "diff_expense_pct": -12.5,
        "diff_expense": -3000.0,
        "grade": "A",
        "grade_badge": "🏆 เกรด A (ยอดเยี่ยม)",
        "grade_desc": "วินัยการเงินยอดเยี่ยม ออมเงินได้สูงและคุมงบได้อยู่หมัด!",
        "grade_color": "#10B981",
        "top_categories": [
            {"category": "อาหารและเครื่องดื่ม", "amount": 8000.0, "percentage": 36.4},
            {"category": "เดินทาง", "amount": 5000.0, "percentage": 22.7}
        ],
        "largest_expense": {"category": "ค่าหอ", "note": "จ่ายค่าเช่าห้อง", "amount": 6500.0}
    }

    flex = line_service.create_monthly_wrapup_flex(
        wrapup_mock,
        dashboard_url="http://localhost:8000/dashboard",
        report_url="http://localhost:8000/report/monthly?month=2026-10"
    )
    flex_json = json.dumps(flex.to_dict(), ensure_ascii=False)

    assert "สรุปปิดงบการเงิน" in flex_json
    assert "ตุลาคม 2569" in flex_json
    assert "เกรด A (ยอดเยี่ยม)" in flex_json
    assert "18,000.00" in flex_json
    assert "ดูรายงาน Statement / PDF" in flex_json

def test_monthly_report_page_and_api(client: TestClient, admin_headers: dict):
    """ทดสอบหน้าเอกสารรายงานสรุปรายเดือน /report/monthly และ API /api/v1/reports/monthly-wrapup"""
    # 1. ตรวจสอบ HTML page
    res_page = client.get("/report/monthly?month=2026-10", headers=admin_headers)
    assert res_page.status_code == 200
    assert "ใบสรุปสถานะการเงินประจำเดือน" in res_page.text
    assert "พิมพ์ / บันทึก PDF" in res_page.text
    assert "Money Tracker PRO" in res_page.text

    # 2. ตรวจสอบ API JSON
    res_api = client.get("/api/v1/reports/monthly-wrapup?month=2026-10", headers=admin_headers)
    assert res_api.status_code == 200
    data = res_api.json()
    assert data["success"] is True
    assert "data" in data
    assert "grade" in data["data"]


@pytest.mark.asyncio
async def test_flexcard_and_dashboard_balance_consistency(db_session):
    """ทดสอบความสอดคล้องของยอดคงเหลือสุทธิ (รวมกระเป๋า) และยอดคงเหลือเดือนนี้ระหว่าง Dashboard และ Flex Card"""
    from datetime import timedelta

    user_id = "test_user_balance_sync"
    tz = ZoneInfo(settings.TIMEZONE)
    now = datetime.now(tz)
    prev_cycle_dt = now - timedelta(days=45)
    later_today = now.replace(hour=23, minute=50, second=0, microsecond=0)

    # รายการรอบเดือนก่อน (+144.44 สุทธิ)
    await expense_service.create_transaction(db_session, {
        "user_id": user_id,
        "type": "income",
        "category": "รายรับอื่นๆ",
        "amount": 144.44,
        "note": "ยอดยกมารอบก่อน",
        "payment_method": "โอนเงิน",
        "transaction_datetime": prev_cycle_dt
    })

    # รายการรอบเดือนนี้ (รวมรายการที่เวลาท้ายวันหลัง now)
    await expense_service.create_transaction(db_session, {
        "user_id": user_id,
        "type": "income",
        "category": "เงินเดือน",
        "amount": 33069.44,
        "note": "เงินเดือน",
        "payment_method": "โอนเงิน",
        "transaction_datetime": now
    })
    tx = await expense_service.create_transaction(db_session, {
        "user_id": user_id,
        "type": "expense",
        "category": "อื่นๆ",
        "amount": 17753.21,
        "note": "ค่าใช้จ่ายรวม",
        "payment_method": "โอนเงิน",
        "transaction_datetime": later_today
    })

    fin_status = await expense_service.get_quick_financial_status(db_session, user_id, current_time=now)
    wallets = await expense_service.get_wallet_balances(db_session, user_id)

    assert fin_status["monthly_balance"] == pytest.approx(15316.23, abs=0.01)
    assert fin_status["total_balance"] == pytest.approx(wallets["total_balance"], abs=0.01)
    assert fin_status["total_balance"] == pytest.approx(15460.67, abs=0.01)

    flex = line_service.create_transaction_success_flex(
        tx,
        dashboard_url="https://example.com/dashboard",
        financial_status=fin_status
    )
    flex_json = json.dumps(flex.to_dict(), ensure_ascii=False)
    assert "ยอดคงเหลือสุทธิ (รวมกระเป๋า)" in flex_json
    assert "15,460.67" in flex_json
    assert "ยอดคงเหลือเดือนนี้" in flex_json
    assert "15,316.23" in flex_json


@pytest.mark.asyncio
async def test_gemini_client_v1beta_and_robust_fallback(monkeypatch):
    """ทดสอบว่า Gemini Client ใช้ v1beta และ _generate_content_robust สลับ fallback model ได้เมื่อโมเดลหลัก 503"""
    from types import SimpleNamespace
    from google.genai import types
    from app.services import ai_service

    monkeypatch.setattr(settings, "GEMINI_API_KEY", "dummy-key")
    monkeypatch.setattr(settings, "GEMINI_MODEL", "gemini-3.5-flash")
    ai_service._gemini_client = None

    client = ai_service.get_gemini_client()
    assert client._api_client._http_options.api_version == "v1beta"

    called_models = []

    async def fake_generate_content(**kwargs):
        called_models.append(kwargs["model"])
        if kwargs["model"] == "gemini-3.5-flash":
            raise RuntimeError("503 UNAVAILABLE")
        return SimpleNamespace(text='{"ok": true}')

    monkeypatch.setattr(client.aio.models, "generate_content", fake_generate_content)
    res = await ai_service._generate_content_robust(
        "test",
        config=types.GenerateContentConfig(response_mime_type="application/json"),
    )
    assert res.text == '{"ok": true}'
    assert called_models == ["gemini-3.5-flash", "gemini-2.5-flash"]
    ai_service._gemini_client = None






