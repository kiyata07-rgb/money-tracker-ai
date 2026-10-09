import pytest
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from sqlalchemy.ext.asyncio import AsyncSession
from app.config import settings
from app.services.expense_service import (
    create_transaction,
    check_duplicate_slip,
    get_summary,
    delete_transaction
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
