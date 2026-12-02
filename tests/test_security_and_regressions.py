import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from datetime import datetime
from zoneinfo import ZoneInfo
from starlette.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.services import expense_service, user_service, line_service


@pytest.mark.asyncio
async def test_unauthenticated_endpoints_return_401(client: TestClient):
    """Protected APIs, SSE, reports, and admin endpoints must reject unauthenticated callers."""
    protected_gets = [
        "/api/dashboard-data",
        "/api/summary",
        "/api/transactions",
        "/api/transactions/1",
        "/api/budgets",
        "/api/savings-goals",
        "/api/wallets/balance",
        "/api/recurring-bills",
        "/api/v1/reports/monthly-wrapup",
        "/api/export-csv",
        "/api/tax/download-plan",
        "/api/stream-updates",
        "/report/monthly",
        "/api/bot-health",
    ]
    for path in protected_gets:
        res = client.get(path)
        assert res.status_code == 401, f"Expected 401 on GET {path}, got {res.status_code}"

    protected_posts = [
        "/api/transactions",
        "/api/budgets",
        "/api/savings-goals",
        "/api/savings-goals/deposit",
        "/api/wallets/transfer",
        "/api/recurring-bills",
        "/api/bot/test-ping",
        "/api/bot/test-ai",
        "/api/setup-rich-menu",
        "/api/test-weekly-push",
    ]
    for path in protected_posts:
        res = client.post(path, json={})
        assert res.status_code == 401, f"Expected 401 on POST {path}, got {res.status_code}"

    assert client.patch("/api/transactions/1", json={"note": "x"}).status_code == 401
    assert client.delete("/api/transactions/1").status_code == 401
    assert client.delete("/api/recurring-bills/1").status_code == 401


@pytest.mark.asyncio
async def test_forged_static_admin_token_is_rejected(client: TestClient):
    """Static 'admin_session' string must never grant access."""
    headers = {"Authorization": "Bearer admin_session", "x-dashboard-token": "admin_session"}
    assert client.get("/api/dashboard-data", headers=headers).status_code == 401
    assert client.get("/api/bot-health", headers=headers).status_code == 401


@pytest.mark.asyncio
async def test_regular_user_receives_403_on_admin_endpoints(client: TestClient, db_session: AsyncSession):
    """Normal authenticated users must get 403 Forbidden on Admin endpoints."""
    user, _ = await user_service.get_or_create_user(db_session, "U_regular_member", "Regular Member")
    user_headers = {"Authorization": f"Bearer {user.auth_token}"}

    # Allowed on regular user's own dashboard
    assert client.get("/api/dashboard-data", headers=user_headers).status_code == 200

    # Forbidden on admin endpoints
    assert client.get("/api/bot-health", headers=user_headers).status_code == 403
    assert client.post("/api/bot/test-ping", headers=user_headers).status_code == 403
    assert client.post("/api/bot/test-ai", headers=user_headers).status_code == 403
    assert client.post("/api/setup-rich-menu", headers=user_headers).status_code == 403
    assert client.post("/api/test-weekly-push", headers=user_headers).status_code == 403


@pytest.mark.asyncio
async def test_idor_isolation_across_rest_and_line_postback(client: TestClient, db_session: AsyncSession):
    """User A cannot read, edit, delete, or override user B's data via REST or LINE Postback."""
    user_a, _ = await user_service.get_or_create_user(db_session, "U_owner_a", "Owner A")
    user_b, _ = await user_service.get_or_create_user(db_session, "U_victim_b", "Victim B")

    tz = ZoneInfo(settings.TIMEZONE)
    tx_b = await expense_service.create_transaction(db_session, {
        "user_id": user_b.id,
        "type": "expense",
        "category": "อาหารและเครื่องดื่ม",
        "amount": 999.0,
        "note": "ความลับของ B",
        "transaction_datetime": datetime.now(tz),
    })
    bill_b = await expense_service.create_recurring_bill(db_session, user_b.id, "ค่าเน็ต B", 599.0, 25)

    headers_a = {"Authorization": f"Bearer {user_a.auth_token}"}

    # REST IDOR attempts by A against B's records must return 404
    assert client.get(f"/api/transactions/{tx_b.id}", headers=headers_a).status_code == 404
    assert client.patch(f"/api/transactions/{tx_b.id}", headers=headers_a, json={"note": "hacked"}).status_code == 404
    assert client.put(f"/api/transactions/{tx_b.id}", headers=headers_a, json={"note": "hacked"}).status_code == 404
    assert client.delete(f"/api/transactions/{tx_b.id}", headers=headers_a).status_code == 404
    assert client.delete(f"/api/recurring-bills/{bill_b.id}", headers=headers_a).status_code == 404

    # Attempting to override ?user_id=user_b still isolates reads to user_a
    dash_res = client.get(f"/api/dashboard-data?user_id={user_b.id}", headers=headers_a)
    assert dash_res.status_code == 200
    assert dash_res.json()["transactions"] == []

    # LINE Postback IDOR attempt by A targeting B's transaction
    from linebot.v3.webhooks import PostbackEvent, PostbackContent, UserSource

    with patch("app.services.line_service.reply_message", new_callable=AsyncMock):
        pb_del = MagicMock(spec=PostbackEvent)
        pb_del.source = MagicMock(spec=UserSource)
        pb_del.source.user_id = user_a.id
        pb_del.reply_token = "tok_idor_del"
        pb_del.postback = MagicMock(spec=PostbackContent)
        pb_del.postback.data = f"action=delete_tx&tx_id={tx_b.id}"
        await line_service.handle_line_event(pb_del, db_session, "https://example.com")

        pb_cat = MagicMock(spec=PostbackEvent)
        pb_cat.source = MagicMock(spec=UserSource)
        pb_cat.source.user_id = user_a.id
        pb_cat.reply_token = "tok_idor_cat"
        pb_cat.postback = MagicMock(spec=PostbackContent)
        pb_cat.postback.data = f"action=set_cat&tx_id={tx_b.id}&cat=ช้อปปิ้ง"
        await line_service.handle_line_event(pb_cat, db_session, "https://example.com")

    # Verify B's record is untouched
    headers_b = {"Authorization": f"Bearer {user_b.auth_token}"}
    check_b = client.get(f"/api/transactions/{tx_b.id}", headers=headers_b)
    assert check_b.status_code == 200
    assert check_b.json()["transaction"]["note"] == "ความลับของ B"
    assert check_b.json()["transaction"]["category"] == "อาหารและเครื่องดื่ม"


@pytest.mark.asyncio
async def test_bank_notification_endpoint_auth_dedup_and_otp(client: TestClient, admin_headers: dict):
    """Validate /api/v1/bank-notification API key guard, transaction creation, 90s dedup, and OTP filtering."""
    payload = {
        "title": "KBank K PLUS",
        "text": "โอนเงิน 245.50 บาท ไปยัง กาแฟอเมซอน",
        "package_name": "com.kasikorn.bank",
        "user_id": "U_macrodroid_user",
    }

    with patch.object(settings, "NOTIFICATION_API_KEY", ""):
        res_unconfigured = client.post("/api/v1/bank-notification", json=payload, headers={"X-Api-Key": "anything"})
        assert res_unconfigured.status_code == 503

    with patch.object(settings, "NOTIFICATION_API_KEY", "secret-macro-key"), \
         patch.object(settings, "LINE_CHANNEL_ACCESS_TOKEN", ""):
        res_bad = client.post("/api/v1/bank-notification", json=payload, headers={"X-Api-Key": "wrong-key"})
        assert res_bad.status_code == 401

        res_ok = client.post("/api/v1/bank-notification", json=payload, headers={"X-Api-Key": "secret-macro-key"})
        assert res_ok.status_code == 200
        body_ok = res_ok.json()
        assert body_ok["saved"] is True
        assert body_ok["transaction"]["amount"] == 245.5

        # Duplicate within 90 seconds is skipped cleanly
        res_dup = client.post("/api/v1/bank-notification", json=payload, headers={"X-Api-Key": "secret-macro-key"})
        assert res_dup.status_code == 200
        assert res_dup.json()["saved"] is False
        assert res_dup.json()["duplicate"] is True

        # Non-transaction OTP ignored
        res_otp = client.post(
            "/api/v1/bank-notification",
            json={"title": "SCB", "text": "รหัส OTP ของคุณคือ 123456 ห้ามแจ้งผู้อื่น"},
            headers={"X-Api-Key": "secret-macro-key"},
        )
        assert res_otp.status_code == 200
        assert res_otp.json()["saved"] is False
        assert res_otp.json()["reason"] == "non_transaction_notification"


@pytest.mark.asyncio
async def test_line_bank_text_duplicate_uses_valid_window_seconds(db_session: AsyncSession):
    """LINE Bot bank SMS handler must not crash with invalid window_minutes kwarg."""
    from linebot.v3.webhooks import MessageEvent, TextMessageContent, UserSource

    uid = "U_bank_sms_tester"
    sms_text = "แจ้งเตือนเงินออก 180.00 บาท ร้านกาแฟ"
    msg = MagicMock(spec=TextMessageContent)
    msg.text = sms_text
    ev = MagicMock(spec=MessageEvent)
    ev.message = msg
    ev.source = MagicMock(spec=UserSource)
    ev.source.user_id = uid
    ev.reply_token = "tok_bank_1"

    with patch("app.services.line_service.reply_message", new_callable=AsyncMock) as mock_reply:
        await line_service.handle_line_event(ev, db_session, "https://example.com")
        assert mock_reply.await_count == 1
        # Repeat same SMS immediately -> triggers duplicate warning cleanly without TypeError
        await line_service.handle_line_event(ev, db_session, "https://example.com")
        assert mock_reply.await_count == 2
        dup_msg = mock_reply.await_args_list[1][0][1][0].text
        assert "มีบันทึกอยู่แล้ว" in dup_msg


@pytest.mark.asyncio
async def test_wallet_transfer_excluded_from_summary_and_wrapup(client: TestClient, db_session: AsyncSession):
    """Internal cash/bank transfers must not inflate expense/income KPIs, daily_trend, or monthly wrapup."""
    user, _ = await user_service.get_or_create_user(db_session, "U_transfer_check", "Transfer User")
    headers = {"Authorization": f"Bearer {user.auth_token}"}
    tz = ZoneInfo(settings.TIMEZONE)
    now = datetime.now(tz)

    await expense_service.create_transaction(db_session, {
        "user_id": user.id,
        "type": "income",
        "category": "เงินเดือน",
        "amount": 10000.0,
        "payment_method": "โอนเงิน",
        "transaction_datetime": now,
    })
    await expense_service.create_transaction(db_session, {
        "user_id": user.id,
        "type": "expense",
        "category": "อาหารและเครื่องดื่ม",
        "amount": 500.0,
        "payment_method": "โอนเงิน",
        "transaction_datetime": now,
    })
    await expense_service.transfer_between_wallets(db_session, user.id, 3000.0, "bank", "cash", dt=now)

    dash = client.get("/api/dashboard-data", headers=headers).json()
    assert dash["summary"]["total_income"] == 10000.0
    assert dash["summary"]["total_expense"] == 500.0
    assert dash["wallets"]["cash_balance"] == 3000.0
    assert dash["wallets"]["bank_balance"] == 6500.0

    # Daily trend also excludes transfers
    today_str = now.strftime("%Y-%m-%d")
    today_point = [p for p in dash["summary"]["daily_trend"] if p["date"] == today_str]
    assert today_point and today_point[0]["income"] == 10000.0
    assert today_point[0]["expense"] == 500.0

    # Monthly wrap-up largest expense is real spending (500), not 3000 transfer
    wrapup = await expense_service.get_monthly_wrapup(db_session, user.id, now.year, now.month)
    assert wrapup["total_income"] == 10000.0
    assert wrapup["total_expense"] == 500.0
    assert wrapup["largest_expense"]["amount"] == 500.0


@pytest.mark.asyncio
async def test_local_timezone_roundtrip_and_invalid_dates(client: TestClient, db_session: AsyncSession, admin_headers: dict):
    """Edited datetimes preserve +07:00 without -7h shift, and malformed date filters return HTTP 400."""
    tz = ZoneInfo(settings.TIMEZONE)
    tx = await expense_service.create_transaction(db_session, {
        "user_id": "U_tz_tester",
        "type": "expense",
        "category": "อาหารและเครื่องดื่ม",
        "amount": 95.0,
        "note": "มื้อเย็น",
        "transaction_datetime": datetime(2026, 11, 25, 18, 45, tzinfo=tz),
    })

    get_res = client.get(f"/api/transactions/{tx.id}", headers=admin_headers)
    assert get_res.status_code == 200
    assert "T18:45:00+07:00" in get_res.json()["transaction"]["transaction_datetime"]

    patch_res = client.patch(
        f"/api/transactions/{tx.id}",
        headers=admin_headers,
        json={"transaction_datetime": "2026-11-25T20:15:00+07:00"},
    )
    assert patch_res.status_code == 200
    assert "T20:15:00+07:00" in patch_res.json()["transaction"]["transaction_datetime"]

    # Invalid date params must return HTTP 400 cleanly
    assert client.get("/api/dashboard-data?start_date=bad-date", headers=admin_headers).status_code == 400
    assert client.get("/api/summary?end_date=2026-99-99", headers=admin_headers).status_code == 400


@pytest.mark.asyncio
async def test_cookie_auth_flow_and_no_spend_stats_and_savings_pct(client: TestClient, db_session: AsyncSession):
    """Magic token URL login sets HttpOnly cookie usable on /report/monthly, and goals expose progress_percentage."""
    user, _ = await user_service.get_or_create_user(db_session, "U_cookie_user", "Cookie User")
    await expense_service.create_savings_goal(db_session, user.id, "กองทุนฉุกเฉิน", 20000.0)
    await expense_service.deposit_to_savings_goal(db_session, user.id, "กองทุนฉุกเฉิน", 5000.0)

    # Visiting /dashboard?token=... sets HttpOnly cookie
    dash_html = client.get(f"/dashboard?token={user.auth_token}")
    assert dash_html.status_code == 200
    assert "dashboard_token" in dash_html.cookies

    # Using that cookie accesses /report/monthly without query param
    report_res = client.get("/report/monthly")
    assert report_res.status_code == 200

    dash_json = client.get("/api/dashboard-data").json()
    assert len(dash_json["savings_goals"]) == 1
    assert dash_json["savings_goals"][0]["progress_percentage"] == 25.0
    assert "no_spend_days" in dash_json["no_spend_stats"]
