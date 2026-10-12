import pytest
from starlette.testclient import TestClient
from app.config import settings

class TestBankWebhookEndpoint:
    def test_missing_or_invalid_api_key_rejected(self, client: TestClient):
        # 1. No key
        res = client.post("/api/v1/bank-notification", json={
            "text": "รายการชำระเงิน 100.00 บาท ให้กับ เซเว่นอีเลฟเว่น"
        })
        assert res.status_code == 401

        # 2. Wrong key
        res_wrong = client.post(
            "/api/v1/bank-notification",
            headers={"X-Api-Key": "wrong-secret-key"},
            json={"text": "รายการชำระเงิน 100.00 บาท ให้กับ เซเว่นอีเลฟเว่น"}
        )
        assert res_wrong.status_code == 401

    def test_valid_bank_notification_records_transaction(self, client: TestClient):
        valid_key = settings.NOTIFICATION_API_KEY
        payload = {
            "title": "K PLUS",
            "package_name": "com.kasikorn.bank",
            "text": "รายการชำระเงิน 150.00 บาท ให้กับ บจก. ซีพี ออลล์",
            "user_id": "U_test_android_001",
            "notify_line": False  # Don't try to push to real LINE during test
        }

        # 1. First request should succeed and create transaction
        res = client.post(
            "/api/v1/bank-notification",
            headers={"X-Api-Key": valid_key},
            json=payload
        )
        assert res.status_code == 200
        data = res.json()
        assert data["success"] is True
        assert data["duplicate"] is False
        assert data["transaction"]["amount"] == 150.0
        assert data["transaction"]["type"] == "expense"
        assert data["transaction"]["category"] == "อาหารและเครื่องดื่ม"
        assert data["transaction"]["source"] == "bank_notification"

        # 2. Second request immediately after (within 90s) with same amount/user should be flagged as duplicate
        res_dup = client.post(
            "/api/v1/bank-notification",
            headers={"X-Api-Key": valid_key},
            json=payload
        )
        assert res_dup.status_code == 200
        dup_data = res_dup.json()
        assert dup_data["success"] is True
        assert dup_data["duplicate"] is True
        assert "ป้องกันบันทึกซ้ำ" in dup_data["message"]

    def test_otp_notification_ignored(self, client: TestClient):
        valid_key = settings.NOTIFICATION_API_KEY
        res = client.post(
            "/api/v1/bank-notification",
            headers={"X-Api-Key": valid_key},
            json={
                "title": "K PLUS",
                "text": "รหัส OTP สำหรับเข้าใช้งานคือ 554321",
                "user_id": "U_test_android_001"
            }
        )
        assert res.status_code == 200
        data = res.json()
        assert data["success"] is False
        assert data["is_transaction"] is False

    def test_query_params_and_get_method(self, client: TestClient):
        valid_key = settings.NOTIFICATION_API_KEY
        # Test sending via GET with query params
        res = client.get(
            f"/api/v1/bank-notification?api_key={valid_key}&text=รายการชำระเงิน+59.00+บาท+ให้กับ+7-Eleven&user_id=U_test_android_002&notify_line=false"
        )
        assert res.status_code == 200
        data = res.json()
        assert data["success"] is True
        assert data["transaction"]["amount"] == 59.0
        assert data["transaction"]["type"] == "expense"

    def test_bank_notification_push_disabled(self, client: TestClient, monkeypatch: pytest.MonkeyPatch):
        from unittest.mock import AsyncMock, patch
        from app.config import settings

        monkeypatch.setattr(settings, "ENABLE_BANK_NOTIFICATION_PUSH", False)
        valid_key = settings.NOTIFICATION_API_KEY
        
        with patch("app.services.line_service.push_message", new_callable=AsyncMock) as mock_push:
            res = client.post(
                "/api/v1/bank-notification",
                headers={"X-Api-Key": valid_key},
                json={
                    "title": "SCB",
                    "text": "เงินโอนออก 888.00 บาท",
                    "user_id": "U_test_admin_push",
                    "notify_line": True  # User requested notify_line, but feature flag is False
                }
            )
            assert res.status_code == 200
            data = res.json()
            assert data["success"] is True
            # push_message must NOT have been called because ENABLE_BANK_NOTIFICATION_PUSH is False
            mock_push.assert_not_called()


