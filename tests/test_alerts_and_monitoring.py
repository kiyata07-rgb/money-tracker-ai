import pytest
from unittest.mock import AsyncMock, patch
from starlette.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.services import alert_service, user_service


@pytest.mark.asyncio
async def test_line_quota_alert_threshold_dedup(db_session: AsyncSession):
    """LINE push quota monitor notifies once per crossed tier and avoids spam or zero-quota errors."""
    mock_metrics = {
        "connected": True,
        "quota": {
            "limit": 300,
            "used": 150,
            "remaining": 150,
            "usage_percent": 50.0,
            "projected_month_end": 220,
            "reset_date_str": "1 ธ.ค. 2569",
        },
    }

    with patch.object(settings, "LINE_CHANNEL_ACCESS_TOKEN", "dummy-line-tok"), \
         patch.object(settings, "LINE_ADMIN_USER_ID", "U_ALERT_ADMIN"), \
         patch.object(settings, "LINE_PUSH_ALERT_THRESHOLDS", "80,90,97"), \
         patch("app.services.bot_health_service.fetch_line_api_metrics", new_callable=AsyncMock) as mock_fetch, \
         patch("app.services.line_service.push_message", new_callable=AsyncMock) as mock_push:

        # 1. Below threshold (50%) -> no alert
        mock_fetch.return_value = mock_metrics
        res1 = await alert_service.check_and_notify_line_quota(db_session, force=True)
        assert res1["checked"] is True
        assert res1["alerted"] is False
        mock_push.assert_not_awaited()

        # 2. Crosses 80% (245/300 = 81.7%) -> 1 alert
        mock_metrics["quota"]["used"] = 245
        mock_metrics["quota"]["remaining"] = 55
        mock_metrics["quota"]["usage_percent"] = 81.7
        res2 = await alert_service.check_and_notify_line_quota(db_session, force=True)
        assert res2["alerted"] is True
        assert res2["tier"] == 80
        assert mock_push.await_count == 1
        assert "U_ALERT_ADMIN" == mock_push.await_args_list[0].kwargs["to_user_id"]

        # 3. Still in 80% tier (255/300 = 85%) -> deduplicated, no extra push
        mock_metrics["quota"]["used"] = 255
        mock_metrics["quota"]["remaining"] = 45
        mock_metrics["quota"]["usage_percent"] = 85.0
        res3 = await alert_service.check_and_notify_line_quota(db_session, force=True)
        assert res3["alerted"] is False
        assert res3["reason"] == "already_notified_tier"
        assert mock_push.await_count == 1

        # 4. Crosses 90% (275/300 = 91.7%) -> sends 90% urgent alert
        mock_metrics["quota"]["used"] = 275
        mock_metrics["quota"]["remaining"] = 25
        mock_metrics["quota"]["usage_percent"] = 91.7
        res4 = await alert_service.check_and_notify_line_quota(db_session, force=True)
        assert res4["alerted"] is True
        assert res4["tier"] == 90
        assert mock_push.await_count == 2

        # 5. Limit completely exhausted (300/300 = 100%, remaining=0) -> skipped safely
        mock_metrics["quota"]["used"] = 300
        mock_metrics["quota"]["remaining"] = 0
        mock_metrics["quota"]["usage_percent"] = 100.0
        res5 = await alert_service.check_and_notify_line_quota(db_session, force=True)
        assert res5["alerted"] is False
        assert res5["reason"] == "no_remaining_quota"
        assert mock_push.await_count == 2


@pytest.mark.asyncio
async def test_health_and_admin_check_alerts_endpoints(
    client: TestClient,
    admin_headers: dict,
    db_session: AsyncSession,
):
    """/api/health verifies live DB query and /api/bot/check-alerts enforces admin privileges."""
    res_health = client.get("/api/health")
    assert res_health.status_code == 200
    body = res_health.json()
    assert body["status"] == "healthy"
    assert body["database_connected"] is True
    assert "database_latency_ms" in body

    assert client.post("/api/bot/check-alerts").status_code == 401

    user, _ = await user_service.get_or_create_user(db_session, "U_alert_regular", "Regular")
    user_headers = {"Authorization": f"Bearer {user.auth_token}"}
    assert client.post("/api/bot/check-alerts", headers=user_headers).status_code == 403

    with patch("app.services.alert_service.check_and_notify_line_quota", new_callable=AsyncMock) as mock_check:
        mock_check.return_value = {"checked": True, "alerted": False, "usage_percent": 10.0}
        res_admin = client.post("/api/bot/check-alerts", headers=admin_headers)
        assert res_admin.status_code == 200
        assert res_admin.json()["success"] is True
        assert res_admin.json()["quota_alert"]["checked"] is True
