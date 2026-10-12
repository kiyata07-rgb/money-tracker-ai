import pytest
import email
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from starlette.testclient import TestClient

from app.services.email_service import (
    decode_mime_header,
    strip_html_tags,
    extract_email_body
)

def test_decode_mime_header():
    assert decode_mime_header(None) == ""
    assert decode_mime_header("Normal Text") == "Normal Text"
    # UTF-8 encoded subject: =?UTF-8?B?4Liq4Lij4Li44Lib?= (สรุป)
    encoded = "=?UTF-8?B?4Liq4Lij4Li44Lib?="
    assert decode_mime_header(encoded) == "สรุป"

def test_strip_html_tags():
    html_input = "<html><body><p>ท่านได้โอนเงิน 150.00 บาท</p><br/>ไปยัง <b>นาย สมชาย</b> &amp; เพื่อน</body></html>"
    cleaned = strip_html_tags(html_input)
    assert "150.00" in cleaned
    assert "นาย สมชาย" in cleaned
    assert "&" in cleaned
    assert "<b>" not in cleaned
    assert "<p>" not in cleaned

def test_extract_email_body_multipart():
    msg = MIMEMultipart("alternative")
    msg["Subject"] = "แจ้งเตือนการโอนเงิน SCB"
    msg["From"] = "scbeasy@scb.co.th"
    
    part_html = MIMEText("<p>รายการโอนเงิน 300.00 บาท ไปยัง 7-Eleven</p>", "html", "utf-8")
    msg.attach(part_html)

    body = extract_email_body(msg)
    assert "300.00" in body
    assert "7-Eleven" in body

def test_email_sync_disabled_by_default(client: TestClient, monkeypatch: pytest.MonkeyPatch):
    from app.config import settings
    monkeypatch.setattr(settings, "ENABLE_EMAIL_SYNC", False)
    res = client.post("/api/v1/test-email-sync")
    assert res.status_code == 200
    data = res.json()
    assert data["success"] is False
    assert "ENABLE_EMAIL_SYNC=False" in data["message"]

def test_email_sync_endpoint_without_creds(client: TestClient, monkeypatch: pytest.MonkeyPatch):
    from app.config import settings
    monkeypatch.setattr(settings, "ENABLE_EMAIL_SYNC", True)
    monkeypatch.setattr(settings, "IMAP_USER", "")
    monkeypatch.setattr(settings, "IMAP_PASSWORD", "")
    res = client.post("/api/v1/test-email-sync")
    assert res.status_code == 200
    data = res.json()
    assert data["success"] is False
    assert "IMAP_USER" in data["message"]

