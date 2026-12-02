import pytest
from datetime import datetime, timedelta, timezone
from starlette.testclient import TestClient

from app.services import user_service, expense_service
from app.models import User, Transaction
from app.config import settings

@pytest.mark.asyncio
async def test_get_or_create_user(db_session):
    """ทดสอบสร้างผู้ใช้ใหม่และดึงข้อมูลผู้ใช้เดิม"""
    line_uid = "U_test_user_123"
    name = "Somchai Test"
    avatar = "https://example.com/avatar.jpg"

    # 1. First time creation
    user, is_created = await user_service.get_or_create_user(db_session, line_uid, display_name=name, picture_url=avatar)
    assert is_created is True
    assert user.id == line_uid
    assert user.display_name == name
    assert user.picture_url == avatar
    assert user.role == "user"
    assert len(user.auth_token) >= 32

    # 2. Subsequent call updates profile and returns same user
    updated_name = "Somchai Updated"
    user2, is_created2 = await user_service.get_or_create_user(db_session, line_uid, display_name=updated_name)
    assert is_created2 is False
    assert user2.id == line_uid
    assert user2.display_name == updated_name
    assert user2.auth_token == user.auth_token

@pytest.mark.asyncio
async def test_get_user_by_token(db_session):
    """ทดสอบค้นหาผู้ใช้ด้วย Magic Token"""
    user, _ = await user_service.get_or_create_user(db_session, "U_token_user_1", "Token User")
    token = user.auth_token

    found_user = await user_service.get_user_by_token(db_session, token)
    assert found_user is not None
    assert found_user.id == "U_token_user_1"

    invalid_user = await user_service.get_user_by_token(db_session, "invalid_non_existent_token")
    assert invalid_user is None

@pytest.mark.asyncio
async def test_generate_and_verify_pc_login_pin(db_session):
    """ทดสอบขอรหัส PIN 6 หลักและนำไปยืนยันเข้าสู่ระบบบน PC (ใช้ได้ครั้งเดียวและหมดอายุใน 5 นาที)"""
    user, _ = await user_service.get_or_create_user(db_session, "U_pin_user_99", "PIN User")

    # 1. Generate PIN
    pin = await user_service.generate_pc_login_pin(db_session, user.id)
    assert len(pin) == 6
    assert pin.isdigit()

    # 2. Verify PIN successfully
    verified_user = await user_service.verify_pc_login_pin(db_session, pin)
    assert verified_user is not None
    assert verified_user.id == user.id

    # 3. Single-use check: Second attempt with same PIN must fail
    second_attempt = await user_service.verify_pc_login_pin(db_session, pin)
    assert second_attempt is None

@pytest.mark.asyncio
async def test_expired_pc_login_pin(db_session):
    """ทดสอบว่า PIN ที่หมดอายุแล้วไม่สามารถใช้ล็อกอินได้"""
    user, _ = await user_service.get_or_create_user(db_session, "U_expired_user", "Expired User")
    pin = await user_service.generate_pc_login_pin(db_session, user.id)

    # Manually expire the PIN in DB
    user.otp_expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    await db_session.commit()

    verified_user = await user_service.verify_pc_login_pin(db_session, pin)
    assert verified_user is None

@pytest.mark.asyncio
async def test_multi_user_data_isolation(db_session, client: TestClient):
    """
    ทดสอบการแยกข้อมูลระหว่างผู้ใช้งาน (Data Isolation):
    ผู้ใช้ A และ B ต้องเห็นเฉพาะข้อมูลของตนเองเท่านั้น
    """
    # 1. สร้าง User A และ User B
    user_a, _ = await user_service.get_or_create_user(db_session, "U_user_AAA", "User A")
    user_b, _ = await user_service.get_or_create_user(db_session, "U_user_BBB", "User B")

    # 2. บันทึกรายการให้ User A
    await expense_service.create_transaction(db_session, {
        "user_id": user_a.id,
        "type": "expense",
        "category": "อาหาร",
        "amount": 150.0,
        "note": "ส้มตำ User A",
        "transaction_datetime": datetime.now()
    })

    # 3. บันทึกรายการให้ User B
    await expense_service.create_transaction(db_session, {
        "user_id": user_b.id,
        "type": "expense",
        "category": "ช้อปปิ้ง",
        "amount": 990.0,
        "note": "เสื้อผ้า User B",
        "transaction_datetime": datetime.now()
    })

    # 4. เรียก API transactions ด้วย Token ของ User A
    res_a = client.get("/api/transactions", headers={"Authorization": f"Bearer {user_a.auth_token}"})
    assert res_a.status_code == 200
    txs_a = res_a.json()["transactions"]
    assert len(txs_a) == 1
    assert txs_a[0]["user_id"] == user_a.id
    assert txs_a[0]["amount"] == 150.0

    # 5. เรียก API transactions ด้วย Token ของ User B
    res_b = client.get("/api/transactions", headers={"Authorization": f"Bearer {user_b.auth_token}"})
    assert res_b.status_code == 200
    txs_b = res_b.json()["transactions"]
    assert len(txs_b) == 1
    assert txs_b[0]["user_id"] == user_b.id
    assert txs_b[0]["amount"] == 990.0

    # 6. แม้ User A จะพยายามส่ง ?user_id=U_user_BBB ระบบต้องบังคับส่งคืนเฉพาะของ User A เท่านั้น
    res_hack = client.get(f"/api/transactions?user_id={user_b.id}", headers={"Authorization": f"Bearer {user_a.auth_token}"})
    assert res_hack.status_code == 200
    txs_hack = res_hack.json()["transactions"]
    assert len(txs_hack) == 1
    assert txs_hack[0]["user_id"] == user_a.id

def test_auth_api_routes(client: TestClient):
    """ทดสอบ Endpoint ระบบตรวจสอบสิทธิ์ /api/auth/me, verify-passcode, logout"""
    from unittest.mock import patch

    # 1. Check unauthenticated
    res_me_anon = client.get("/api/auth/me")
    assert res_me_anon.status_code == 200
    assert res_me_anon.json()["authenticated"] is False

    # 2. Check forged static token is rejected
    res_forged = client.get("/api/auth/me", headers={"Authorization": "Bearer admin_session"})
    assert res_forged.status_code == 200
    assert res_forged.json()["authenticated"] is False

    # 3. Check admin passcode verification issues signed admin token
    passcode = settings.DASHBOARD_PASSCODE or "testpasscode"
    with patch.object(settings, "DASHBOARD_PASSCODE", passcode):
        res_login = client.post("/api/auth/verify-passcode", json={"passcode": passcode})
        assert res_login.status_code == 200
        login_data = res_login.json()
        assert login_data["success"] is True
        admin_token = login_data["token"]
        assert admin_token != "admin_session"
        assert admin_token.startswith("adm.")

        # 4. Check me with signed admin token
        res_me_admin = client.get("/api/auth/me", headers={"Authorization": f"Bearer {admin_token}"})
        assert res_me_admin.status_code == 200
        assert res_me_admin.json()["authenticated"] is True
        assert res_me_admin.json()["user"]["role"] == "admin"

    # 5. Check logout
    res_logout = client.post("/api/auth/logout")
    assert res_logout.status_code == 200
    assert res_logout.json()["success"] is True
