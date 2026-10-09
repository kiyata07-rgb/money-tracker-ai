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
