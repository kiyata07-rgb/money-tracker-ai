import pytest
import json
from datetime import datetime
from zoneinfo import ZoneInfo
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.testclient import TestClient

from app.main import app
from app.config import settings
from app.services import expense_service, line_service

class TestWalletFeatures:
    def test_normalize_wallet_type(self):
        """ทดสอบการจำแนกประเภทกระเป๋าเงิน (Cash vs Bank)"""
        assert expense_service.normalize_wallet_type("เงินสด") == "cash"
        assert expense_service.normalize_wallet_type("สด") == "cash"
        assert expense_service.normalize_wallet_type("จ่ายสด") == "cash"
        assert expense_service.normalize_wallet_type("cash") == "cash"
        assert expense_service.normalize_wallet_type("CASH") == "cash"

        assert expense_service.normalize_wallet_type("โอนเงิน") == "bank"
        assert expense_service.normalize_wallet_type("KBANK") == "bank"
        assert expense_service.normalize_wallet_type("SCB") == "bank"
        assert expense_service.normalize_wallet_type("PromptPay") == "bank"
        assert expense_service.normalize_wallet_type(None) == "bank"
        assert expense_service.normalize_wallet_type("") == "bank"

    @pytest.mark.asyncio
    async def test_wallet_balances_calculation(self, db_session: AsyncSession):
        """ทดสอบคำนวณยอดเงินคงเหลือแยกกระเป๋าเงินสดและบัญชีธนาคารอย่างถูกต้อง"""
        user_id = "U_wallet_user_001"
        now = datetime.now(ZoneInfo(settings.TIMEZONE))

        # 1. เงินในบัญชีตั้งต้น 20,000 (Bank Income)
        await expense_service.create_transaction(db_session, {
            "user_id": user_id,
            "type": "income",
            "category": "ยอดยกมา/เงินตั้งต้น",
            "amount": 20000.0,
            "payment_method": "โอนเงิน",
            "transaction_datetime": now
        })

        # 2. เงินสดตั้งต้น 5,000 (Cash Income)
        await expense_service.create_transaction(db_session, {
            "user_id": user_id,
            "type": "income",
            "category": "ยอดยกมา/เงินตั้งต้น",
            "amount": 5000.0,
            "payment_method": "เงินสด",
            "transaction_datetime": now
        })

        # 3. จ่ายค่าอาหารด้วยเงินสด 150 (Cash Expense)
        await expense_service.create_transaction(db_session, {
            "user_id": user_id,
            "type": "expense",
            "category": "อาหารและเครื่องดื่ม",
            "amount": 150.0,
            "payment_method": "เงินสด",
            "transaction_datetime": now
        })

        # 4. โอนจ่ายค่าไฟ 1,200 (Bank Expense)
        await expense_service.create_transaction(db_session, {
            "user_id": user_id,
            "type": "expense",
            "category": "บิล/สาธารณูปโภค",
            "amount": 1200.0,
            "payment_method": "โอนเงิน",
            "transaction_datetime": now
        })

        balances = await expense_service.get_wallet_balances(db_session, user_id=user_id)
        assert balances["cash_income"] == 5000.0
        assert balances["cash_expense"] == 150.0
        assert balances["cash_balance"] == 4850.0

        assert balances["bank_income"] == 20000.0
        assert balances["bank_expense"] == 1200.0
        assert balances["bank_balance"] == 18800.0

        assert balances["total_balance"] == 23650.0
        assert balances["total_balance"] == balances["cash_balance"] + balances["bank_balance"]

    @pytest.mark.asyncio
    async def test_transfer_between_wallets(self, db_session: AsyncSession):
        """ทดสอบการโอนย้ายเงินระหว่างกระเป๋า (ถอนเงินสด และ ฝากเงินสด)"""
        user_id = "U_wallet_user_002"
        now = datetime.now(ZoneInfo(settings.TIMEZONE))

        # เริ่มต้น: บัญชี 10,000, เงินสด 1,000
        await expense_service.create_transaction(db_session, {
            "user_id": user_id,
            "type": "income",
            "category": "ยอดยกมา/เงินตั้งต้น",
            "amount": 10000.0,
            "payment_method": "โอนเงิน",
            "transaction_datetime": now
        })
        await expense_service.create_transaction(db_session, {
            "user_id": user_id,
            "type": "income",
            "category": "ยอดยกมา/เงินตั้งต้น",
            "amount": 1000.0,
            "payment_method": "เงินสด",
            "transaction_datetime": now
        })

        # 1. ถอนเงินสดจากบัญชี 2,000 (Withdrawal)
        tx_out, tx_in = await expense_service.transfer_between_wallets(
            db_session,
            user_id=user_id,
            amount=2000.0,
            from_wallet="bank",
            to_wallet="cash",
            note="กดเงินสดจากตู้ ATM"
        )
        assert tx_out.type == "expense"
        assert tx_out.category == "โอนย้าย/ถอนเงิน"
        assert tx_out.payment_method == "โอนเงิน"

        assert tx_in.type == "income"
        assert tx_in.category == "โอนย้าย/ฝากเงิน"
        assert tx_in.payment_method == "เงินสด"

        b1 = await expense_service.get_wallet_balances(db_session, user_id=user_id)
        assert b1["bank_balance"] == 8000.0  # 10,000 - 2,000
        assert b1["cash_balance"] == 3000.0  # 1,000 + 2,000
        assert b1["total_balance"] == 11000.0  # ยอดรวมไม่เปลี่ยน

        # 2. ฝากเงินสดเข้าบัญชี 500 (Deposit)
        tx_out2, tx_in2 = await expense_service.transfer_between_wallets(
            db_session,
            user_id=user_id,
            amount=500.0,
            from_wallet="cash",
            to_wallet="bank",
            note="ฝากเงินสดเข้าบัญชี"
        )
        assert tx_out2.payment_method == "เงินสด"
        assert tx_in2.payment_method == "โอนเงิน"

        b2 = await expense_service.get_wallet_balances(db_session, user_id=user_id)
        assert b2["bank_balance"] == 8500.0  # 8,000 + 500
        assert b2["cash_balance"] == 2500.0  # 3,000 - 500
        assert b2["total_balance"] == 11000.0  # ยอดรวมไม่เปลี่ยน

    @pytest.mark.asyncio
    async def test_set_wallet_balance_smart_reconciliation(self, db_session: AsyncSession):
        """ทดสอบการตั้งยอดเงินกระเป๋าแบบอัจฉริยะ (หักลบปรับยอดให้อัตโนมัติแม้มีรายการเก่า)"""
        user_id = "U_smart_wallet_user"
        now = datetime.now(ZoneInfo(settings.TIMEZONE))

        # 1. มีรายจ่ายเงินสดเก่า 105 บาท (ทำให้ยอดคงเหลือเงินสดติดลบ -105)
        await expense_service.create_transaction(db_session, {
            "user_id": user_id,
            "type": "expense",
            "category": "อาหารและเครื่องดื่ม",
            "amount": 105.0,
            "payment_method": "เงินสด",
            "transaction_datetime": now
        })

        # ผู้ใช้ต้องการให้เงินสดคงเหลือเป็น 500.00 พอดี
        tx, w1 = await expense_service.set_wallet_balance(db_session, user_id=user_id, wallet_type="cash", target_amount=500.0)
        assert tx is not None
        assert tx.type == "income"
        assert tx.amount == 605.0  # 500 - (-105) = 605
        assert w1["cash_balance"] == 500.0

        # 2. มีเงินในบัญชี 1,000 บาท แต่อยากปรับยอดให้เหลือ 382.44 (Reconciliation)
        await expense_service.create_transaction(db_session, {
            "user_id": user_id,
            "type": "income",
            "category": "ยอดยกมา/เงินตั้งต้น",
            "amount": 1000.0,
            "payment_method": "โอนเงิน",
            "transaction_datetime": now
        })
        tx2, w2 = await expense_service.set_wallet_balance(db_session, user_id=user_id, wallet_type="bank", target_amount=382.44)
        assert tx2 is not None
        assert tx2.type == "expense"
        assert tx2.amount == 617.56  # 1000 - 382.44 = 617.56
        assert w2["bank_balance"] == 382.44

        # 3. ตั้งยอดเท่าเดิม (diff == 0) ต้องไม่สร้างรายการซ้ำ
        tx3, w3 = await expense_service.set_wallet_balance(db_session, user_id=user_id, wallet_type="bank", target_amount=382.44)
        assert tx3 is None
        assert w3["bank_balance"] == 382.44

    def test_wallets_flex_cards(self):
        """ทดสอบการสร้าง Flex Card กระเป๋าเงิน และยืนยันการโอนย้ายเงิน"""
        wallets = {
            "cash_balance": 3500.0,
            "bank_balance": 42000.0,
            "total_balance": 45500.0
        }
        flex_wallets = line_service.create_wallets_flex(wallets, "https://example.com/dashboard")
        w_json = json.dumps(flex_wallets.to_dict(), ensure_ascii=False)
        assert "กระเป๋าเงินของคุณ" in w_json
        assert "45,500.00" in w_json
        assert "3,500.00" in w_json
        assert "42,000.00" in w_json

        # Transfer Flex Card
        flex_transfer = line_service.create_wallet_transfer_success_flex(
            amount=1000.0,
            from_wallet="bank",
            to_wallet="cash",
            note="ถอนเงินสดเข้ากระเป๋า",
            wallets=wallets,
            dashboard_url="https://example.com/dashboard"
        )
        t_json = json.dumps(flex_transfer.to_dict(), ensure_ascii=False)
        assert "ถอนเงินสดสำเร็จ" in t_json
        assert "1,000.00" in t_json
        assert "กระเป๋าเงินสด" in t_json
        assert "บัญชีธนาคาร" in t_json

    def test_wallets_api_endpoints(self, client: TestClient, admin_headers: dict):
        """ทดสอบ API /api/wallets/balance และ /api/wallets/transfer"""
        # 1. Balance Endpoint
        res = client.get("/api/wallets/balance", headers=admin_headers)
        assert res.status_code == 200
        data = res.json()
        assert data["success"] is True
        assert "cash_balance" in data["wallets"]
        assert "bank_balance" in data["wallets"]
        assert "total_balance" in data["wallets"]

        # 2. Transfer Endpoint (ถอนเงินสด)
        transfer_payload = {
            "amount": 500.0,
            "from_wallet": "bank",
            "to_wallet": "cash",
            "note": "ทดสอบถอนเงินสดผ่าน API"
        }
        res_t = client.post("/api/wallets/transfer", headers=admin_headers, json=transfer_payload)
        assert res_t.status_code == 200
        t_data = res_t.json()
        assert t_data["success"] is True
        assert t_data["transfer_out"]["amount"] == 500.0
        assert t_data["transfer_in"]["amount"] == 500.0
        assert "wallets" in t_data

    @pytest.mark.asyncio
    async def test_wallet_line_chat_commands(self, db_session: AsyncSession):
        """ทดสอบคำสั่งแชท LINE สำหรับกระเป๋าเงิน (กระเป๋า, ถอนเงิน, ฝากเงิน, เงินสดตั้งต้น, เงินในบัญชีตั้งต้น)"""
        from unittest.mock import AsyncMock, patch
        from linebot.v3.webhooks import MessageEvent, TextMessageContent

        user_id = "U_line_wallet_user"

        def make_event(text_content):
            msg = TextMessageContent.construct(text=text_content)
            src = type("UserSrc", (), {"user_id": user_id})()
            return MessageEvent.construct(message=msg, source=src, reply_token="reply_token_wallet")

        with patch("app.services.line_service.reply_message", new_callable=AsyncMock) as mock_reply:
            # 1. ตั้งเงินสดตั้งต้น 3,000
            await line_service.handle_line_event(make_event("เงินสดตั้งต้น 3000"), db_session, "https://example.com")
            assert mock_reply.called
            mock_reply.reset_mock()

            # 2. ตั้งเงินในบัญชีตั้งต้น 20,000
            await line_service.handle_line_event(make_event("เงินในบัญชีตั้งต้น 20000"), db_session, "https://example.com")
            assert mock_reply.called
            mock_reply.reset_mock()

            # 3. ตรวจสอบกระเป๋าเงิน
            w = await expense_service.get_wallet_balances(db_session, user_id=user_id)
            assert w["cash_balance"] == 3000.0
            assert w["bank_balance"] == 20000.0
            assert w["total_balance"] == 23000.0

            # 4. พิมพ์คำสั่ง 'กระเป๋า'
            await line_service.handle_line_event(make_event("กระเป๋า"), db_session, "https://example.com")
            assert mock_reply.called
            args, _ = mock_reply.call_args
            assert "👛 ยอดเงินรวม" in args[1][0].alt_text
            mock_reply.reset_mock()

            # 5. ถอนเงินสด 1,000 (บัญชี ➡️ สด)
            await line_service.handle_line_event(make_event("ถอนเงิน 1000"), db_session, "https://example.com")
            assert mock_reply.called
            args, _ = mock_reply.call_args
            assert "ถอนเงินสด" in args[1][0].alt_text
            w2 = await expense_service.get_wallet_balances(db_session, user_id=user_id)
            assert w2["cash_balance"] == 4000.0  # 3,000 + 1,000
            assert w2["bank_balance"] == 19000.0  # 20,000 - 1,000
            assert w2["total_balance"] == 23000.0
            mock_reply.reset_mock()

            # 6. ฝากเงินสดเข้าบัญชี 500 (สด ➡️ บัญชี)
            await line_service.handle_line_event(make_event("ฝากเงินสด 500"), db_session, "https://example.com")
            assert mock_reply.called
            w3 = await expense_service.get_wallet_balances(db_session, user_id=user_id)
            assert w3["cash_balance"] == 3500.0  # 4,000 - 500
            assert w3["bank_balance"] == 19500.0  # 19,000 + 500
            assert w3["total_balance"] == 23000.0
