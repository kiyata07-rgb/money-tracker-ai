import pytest
from starlette.testclient import TestClient

class TestApiSecurity:
    def test_slip_path_traversal_is_blocked(self, client: TestClient):
        """Attacker trying to escape slips directory to read .env or system files"""
        # Testing various traversal attempts
        traversal_attempts = [
            "/static/slips/..%2f..%2f.env",
            "/static/slips/..%5c..%5c.env",
            "/static/slips/....//....//.env",
            "/static/slips/%2e%2e%2f%2e%2e%2fREADME.md",
        ]
        for url in traversal_attempts:
            response = client.get(url)
            # Must either be 400 Bad Request, 403 Forbidden, or 404 Not Found, never 200 with sensitive content
            if response.status_code == 200:
                # Confirm sensitive tokens were not leaked
                assert "GEMINI_API_KEY" not in response.text
                assert "DATABASE_URL" not in response.text
                assert "LINE_CHANNEL_SECRET" not in response.text
            assert response.status_code in [400, 403, 404]

    def test_invalid_slip_filename_rejected(self, client: TestClient):
        """Filename with illegal characters or suspicious patterns should be rejected"""
        response = client.get("/static/slips/invalid|file*name.jpg")
        assert response.status_code in [400, 404]

    def test_security_headers_present(self, client: TestClient):
        """Responses should include standard OWASP security headers"""
        response = client.get("/dashboard")
        assert response.headers.get("X-Content-Type-Options") == "nosniff"
        assert response.headers.get("X-Frame-Options") == "DENY"

    def test_webhook_missing_signature_rejected(self, client: TestClient):
        """Webhook without valid signature header must be rejected immediately"""
        response = client.post("/callback", content=b"{}")
        assert response.status_code == 400
        assert "X-Line-Signature" in response.json().get("detail", "")
