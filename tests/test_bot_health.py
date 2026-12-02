import pytest
from starlette.testclient import TestClient
from app.main import app
from app.services import user_service

def test_get_bot_health_endpoint():
    """ทดสอบดึงข้อมูลสถานะและสุขภาพบอทผ่าน GET /api/bot-health (Admin auth)"""
    headers = {"Authorization": f"Bearer {user_service.create_admin_session_token()}"}
    with TestClient(app) as client:
        response = client.get("/api/bot-health", headers=headers)
        assert response.status_code == 200
        data = response.json()
        
        # ตรวจสอบโครงสร้างหลัก
        assert "overall" in data
        assert "line_bot" in data
        assert "database" in data
        assert "ai_engine" in data
        assert "scheduler" in data
        assert "inbound_integrations" in data
        assert "system" in data
        
        # ตรวจสอบข้อมูล Push Quota
        assert "quota" in data["line_bot"]
        quota = data["line_bot"]["quota"]
        assert "limit" in quota
        assert "used" in quota
        assert "remaining" in quota
        assert "usage_percent" in quota
        assert "status_level" in quota
        assert "reset_date_str" in quota
        
        # ตรวจสอบสถานะภาพรวม
        assert data["overall"]["status"] in ["operational", "degraded", "needs_attention"]
        assert "checked_at" in data["overall"]

def test_test_line_ping_endpoint():
    """ทดสอบ Endpoint Ping LINE Messaging API (Admin auth)"""
    headers = {"Authorization": f"Bearer {user_service.create_admin_session_token()}"}
    with TestClient(app) as client:
        response = client.post("/api/bot/test-ping", headers=headers)
        assert response.status_code == 200
        data = response.json()
        assert "latency_ms" in data
        assert "success" in data

def test_test_ai_ping_endpoint():
    """ทดสอบ Endpoint Ping Gemini AI Engine (Admin auth)"""
    headers = {"Authorization": f"Bearer {user_service.create_admin_session_token()}"}
    with TestClient(app) as client:
        response = client.post("/api/bot/test-ai", headers=headers)
        assert response.status_code == 200
        data = response.json()
        assert "status" in data
        assert "model" in data

@pytest.mark.asyncio
async def test_send_evening_nudge_disabled():
    """ทดสอบว่าเมื่อ ENABLE_EVENING_NUDGE เป็น False จะไม่มีการส่ง Push Message"""
    from unittest.mock import patch, AsyncMock
    from app.services import scheduler_service
    from app.config import settings

    with patch.object(settings, "ENABLE_EVENING_NUDGE", False), \
         patch("app.services.line_service.push_message", new_callable=AsyncMock) as mock_push:
        await scheduler_service.send_evening_nudge_to_admin()
        mock_push.assert_not_called()

def test_start_scheduler_evening_nudge_toggle():
    """ทดสอบว่า start_scheduler จะไม่เพิ่ม job 21:00 น. หาก ENABLE_EVENING_NUDGE เป็น False"""
    from unittest.mock import patch
    from app.services import scheduler_service
    from app.config import settings

    with patch.object(scheduler_service.scheduler, "add_job") as mock_add_job, \
         patch.object(scheduler_service.scheduler, "start"), \
         patch.object(settings, "ENABLE_EVENING_NUDGE", False):
        scheduler_service._start_scheduler_fn()
        job_ids = [call.kwargs.get("id") for call in mock_add_job.call_args_list]
        assert "weekly_summary_monday" in job_ids
        assert "evening_nudge_daily" not in job_ids

    with patch.object(scheduler_service.scheduler, "add_job") as mock_add_job, \
         patch.object(scheduler_service.scheduler, "start"), \
         patch.object(settings, "ENABLE_EVENING_NUDGE", True):
        scheduler_service._start_scheduler_fn()
        job_ids = [call.kwargs.get("id") for call in mock_add_job.call_args_list]
        assert "weekly_summary_monday" in job_ids
        assert "evening_nudge_daily" in job_ids
