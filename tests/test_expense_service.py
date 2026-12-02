import pytest
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from sqlalchemy.ext.asyncio import AsyncSession
from app.config import settings
from app.services.expense_service import (
    create_transaction,
    check_duplicate_slip,
    get_summary,
    delete_transaction,
    update_transaction_details,
    update_transaction_category
)

@pytest.mark.asyncio
class TestExpenseService:
    async def test_create_and_check_duplicate_slip(self, db_session: AsyncSession):
        # 1. Create transaction with a slip ref
        tx_data = {
            "user_id": "U_test_user_001",
            "type": "expense",
            "category": "อาหารและเครื่องดื่ม",
            "amount": 250.0,
            "slip_ref": "REF20261009001",
            "bank_name": "KBANK",
            "source": "slip"
        }
        tx = await create_transaction(db_session, tx_data)
        assert tx.id is not None
        assert tx.amount == 250.0
        assert tx.slip_ref == "REF20261009001"

        # 2. Duplicate check should detect this slip_ref
        duplicate = await check_duplicate_slip(db_session, "REF20261009001")
        assert duplicate is not None
        assert duplicate.id == tx.id

        # 3. Non-existent slip_ref returns None
        non_existent = await check_duplicate_slip(db_session, "NON_EXISTENT_REF")
        assert non_existent is None

        # 4. Empty or whitespace returns None
        empty_check = await check_duplicate_slip(db_session, "   ")
        assert empty_check is None

    async def test_get_summary_calculations(self, db_session: AsyncSession):
        now = datetime.now(ZoneInfo(settings.TIMEZONE))
        
        # Create an income: salary 30,000
        await create_transaction(db_session, {
            "user_id": "U_test_user_002",
            "type": "income",
            "category": "เงินเดือน",
            "amount": 30000.0,
            "transaction_datetime": now
        })

        # Create expense: lunch 100
        await create_transaction(db_session, {
            "user_id": "U_test_user_002",
            "type": "expense",
            "category": "อาหารและเครื่องดื่ม",
            "amount": 100.0,
            "transaction_datetime": now
        })

        # Create expense: transport 50
        await create_transaction(db_session, {
            "user_id": "U_test_user_002",
            "type": "expense",
            "category": "เดินทาง",
            "amount": 50.0,
            "transaction_datetime": now
        })

        # Get summary for user
        summary = await get_summary(db_session, user_id="U_test_user_002")
        assert summary["total_income"] == 30000.0
        assert summary["total_expense"] == 150.0
        assert summary["balance"] == 29850.0
        assert summary["transaction_count"] == 3
        
        # Check category breakdown
        categories = {item["category"]: item["amount"] for item in summary["category_breakdown"]}
        assert "อาหารและเครื่องดื่ม" in categories
        assert categories["อาหารและเครื่องดื่ม"] == 100.0
        assert categories["เดินทาง"] == 50.0

    async def test_update_transaction_details(self, db_session: AsyncSession):
        now = datetime.now(ZoneInfo(settings.TIMEZONE))
        tx = await create_transaction(db_session, {
            "user_id": "U_test_user_update",
            "type": "expense",
            "category": "อื่นๆ",
            "note": "ซื้อของ",
            "amount": 300.0,
            "transaction_datetime": now
        })
        assert tx.category == "อื่นๆ"
        assert tx.note == "ซื้อของ"

        # 1. Update only category
        updated1 = await update_transaction_details(db_session, tx.id, new_category="อาหารและเครื่องดื่ม")
        assert updated1.category == "อาหารและเครื่องดื่ม"
        assert updated1.note == "ซื้อของ"

        # 2. Update only note
        updated2 = await update_transaction_details(db_session, tx.id, new_note="ข้าวมันไก่พิเศษ")
        assert updated2.category == "อาหารและเครื่องดื่ม"
        assert updated2.note == "ข้าวมันไก่พิเศษ"

        # 3. Update both category and note
        updated3 = await update_transaction_details(db_session, tx.id, new_category="ค่าใช้จ่ายสัตว์เลี้ยง", new_note="อาหารแมว")
        assert updated3.category == "ค่าใช้จ่ายสัตว์เลี้ยง"
        assert updated3.note == "อาหารแมว"

        # 4. Backward compatibility wrapper update_transaction_category
        updated4 = await update_transaction_category(db_session, tx.id, "ช้อปปิ้ง")
        assert updated4.category == "ช้อปปิ้ง"
        assert updated4.note == "อาหารแมว"

    async def test_api_update_transaction_category_and_note(self, client, admin_headers, db_session: AsyncSession):
        now = datetime.now(ZoneInfo(settings.TIMEZONE))
        tx = await create_transaction(db_session, {
            "user_id": "default",
            "type": "expense",
            "category": "ทั่วไป",
            "note": "ค่าใช้จ่าย",
            "amount": 150.0,
            "transaction_datetime": now
        })

        # Test PATCH /api/transactions/{tx_id}/category
        res = client.patch(
            f"/api/transactions/{tx.id}/category",
            headers=admin_headers,
            json={"category": "สุขภาพ/รักษาพยาบาล", "note": "ซื้อยาแก้แพ้"}
        )
        assert res.status_code == 200
        data = res.json()
        assert data["success"] is True
        assert data["transaction"]["category"] == "สุขภาพ/รักษาพยาบาล"
        assert data["transaction"]["note"] == "ซื้อยาแก้แพ้"

        # Test alias PATCH /api/transactions/{tx_id}
        res_alias = client.patch(
            f"/api/transactions/{tx.id}",
            headers=admin_headers,
            json={"category": "โอนเงิน", "note": "โอนให้เพื่อน"}
        )
        assert res_alias.status_code == 200
        data_alias = res_alias.json()
        assert data_alias["success"] is True
        assert data_alias["transaction"]["category"] == "โอนเงิน"
        assert data_alias["transaction"]["note"] == "โอนให้เพื่อน"
