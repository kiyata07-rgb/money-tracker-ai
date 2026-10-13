import pytest
from starlette.testclient import TestClient
from app.main import app

def test_get_bot_health_endpoint():
    """ทดสอบดึงข้อมูลสถานะและสุขภาพบอทผ่าน GET /api/bot-health"""
    with TestClient(app) as client:
        response = client.get("/api/bot-health")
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
    """ทดสอบ Endpoint Ping LINE Messaging API"""
    with TestClient(app) as client:
        response = client.post("/api/bot/test-ping")
        assert response.status_code == 200
        data = response.json()
        assert "latency_ms" in data
        assert "success" in data

def test_test_ai_ping_endpoint():
    """ทดสอบ Endpoint Ping Gemini AI Engine"""
    with TestClient(app) as client:
        response = client.post("/api/bot/test-ai")
        assert response.status_code == 200
        data = response.json()
        assert "status" in data
        assert "model" in data
