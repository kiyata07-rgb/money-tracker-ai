import pytest
import json
from app.services.ai_service import clean_json_response

class TestCleanJsonResponse:
    def test_standard_markdown_json(self):
        raw = '```json\n{"type": "expense", "amount": 65.0}\n```'
        result = clean_json_response(raw)
        assert result == {"type": "expense", "amount": 65.0}

    def test_json_without_markdown_block(self):
        raw = '{"type": "income", "amount": 35000.0}'
        result = clean_json_response(raw)
        assert result == {"type": "income", "amount": 35000.0}

    def test_json_with_preamble_and_trailing_text(self):
        """Gemini frequently prepends conversational greetings or postscript notes"""
        raw = """
        Here is the parsed transaction data:
        ```json
        {
            "intent": "transaction",
            "type": "expense",
            "amount": 120.0,
            "category": "อาหารและเครื่องดื่ม"
        }
        ```
        Hope this was helpful!
        """
        result = clean_json_response(raw)
        assert result["amount"] == 120.0
        assert result["type"] == "expense"

    def test_uppercase_json_fence(self):
        raw = '```JSON\n{"amount": 50.0}\n```'
        result = clean_json_response(raw)
        assert result == {"amount": 50.0}

class TestGenerateContentRobust:
    @pytest.mark.asyncio
    async def test_fallback_when_primary_fails(self, monkeypatch):
        from unittest.mock import AsyncMock, MagicMock
        from app.services import ai_service
        from app.config import settings

        monkeypatch.setattr(settings, "GEMINI_MODEL", "gemini-3.5-flash")

        mock_client = MagicMock()
        mock_generate = AsyncMock()

        call_count = 0
        async def side_effect(**kwargs):
            nonlocal call_count
            call_count += 1
            if kwargs["model"] == "gemini-3.5-flash":
                raise RuntimeError("503 Service Unavailable")
            mock_res = MagicMock()
            mock_res.text = '{"status": "ok_fallback"}'
            return mock_res

        mock_generate.side_effect = side_effect
        mock_client.aio.models.generate_content = mock_generate
        monkeypatch.setattr(ai_service, "get_gemini_client", lambda: mock_client)

        resp = await ai_service._generate_content_robust(contents="test")
        assert resp.text == '{"status": "ok_fallback"}'
        assert call_count == 2

