import pytest
import json
import io
from datetime import datetime
from zoneinfo import ZoneInfo
from unittest.mock import AsyncMock, patch

from linebot.v3.webhooks import MessageEvent, ImageMessageContent, UserSource
from linebot.v3.messaging import FlexMessage, TextMessage

from app.config import settings
from app.models import Transaction
from app.services import line_service, expense_service, ai_service

@pytest.mark.asyncio
async def test_create_batch_slip_summary_flex():
    """ทดสอบการสร้าง LINE Flex Message สรุปผล Batch OCR หลายรายการ"""
    tz = ZoneInfo(settings.TIMEZONE)
    now = datetime.now(tz)

    tx1 = Transaction(
        id=1,
        user_id="user_test",
        type="expense",
        category="อาหารและเครื่องดื่ม",
        amount=250.0,
        note="ข้าวมันไก่ & กาแฟ",
        transaction_datetime=now
    )
    tx2 = Transaction(
        id=2,
        user_id="user_test",
        type="expense",
        category="เดินทาง",
        amount=500.0,
        note="เติมน้ำมัน",
        transaction_datetime=now
    )

    fin_status = {
        "monthly_balance": 15000.0,
        "budget_remaining": 12000.0
    }

    flex = line_service.create_batch_slip_summary_flex(
        saved_txs=[tx1, tx2],
        duplicate_count=1,
        invalid_count=1,
        dashboard_url="https://example.com/dashboard",
        financial_status=fin_status
    )

    flex_json = json.dumps(flex.to_dict(), ensure_ascii=False)
    assert "BATCH OCR SUMMARY" in flex_json
    assert "สแกนสำเร็จ 2 รายการ" in flex_json
    assert "750.00" in flex_json
    assert "ข้าวมันไก่" in flex_json
    assert "เติมน้ำมัน" in flex_json
    assert "พบสลิปซ้ำ 1 ใบ" in flex_json
    assert "ภาพไม่ชัดเจน/ไม่ใช่สลิป 1 รูป" in flex_json
    assert "15,000.00" in flex_json

@pytest.mark.asyncio
async def test_save_parsed_document_transaction(db_session):
    """ทดสอบฟังก์ชัน save_parsed_document_transaction ทั้งกรณีสลิปปกติ ใบเสร็จ สลิปซ้ำ และภาพไม่ชัดเจน"""
    user_id = "test_user_save_doc"

    # 1. สลิปปกติ
    doc_res_slip = {
        "slip_web_url": "https://example.com/slip1.jpg",
        "doc_info": {
            "is_valid": True,
            "doc_type": "slip",
            "type": "expense",
            "amount": 350.0,
            "category": "อาหารและเครื่องดื่ม",
            "note": "โอนเงินให้ นายใจดี",
            "slip_ref": "REF_BATCH_001",
            "bank_name": "กสิกรไทย",
            "transaction_datetime": "2026-10-31T12:00:00"
        }
    }
    res1 = await line_service.save_parsed_document_transaction(doc_res_slip, user_id, db_session, "https://example.com")
    assert res1["status"] == "success"
    assert res1["tx"].amount == 350.0
    assert res1["tx"].slip_ref == "REF_BATCH_001"

    # 2. สลิปซ้ำ (ใช้ slip_ref เดิม)
    res_dup = await line_service.save_parsed_document_transaction(doc_res_slip, user_id, db_session, "https://example.com")
    assert res_dup["status"] == "duplicate"
    assert res_dup["slip_ref"] == "REF_BATCH_001"

    # 3. ใบเสร็จร้านค้า (receipt)
    doc_res_receipt = {
        "slip_web_url": "https://example.com/receipt1.jpg",
        "doc_info": {
            "is_valid": True,
            "doc_type": "receipt",
            "type": "expense",
            "amount": 120.0,
            "total_amount": 120.0,
            "store_name": "7-Eleven สาขาหน้าปากซอย",
            "category": "อาหารและเครื่องดื่ม",
            "items": [{"name": "นมสด", "price": 25.0}, {"name": "แซนด์วิช", "price": 35.0}],
            "slip_ref": "RCPT_002",
            "transaction_datetime": "2026-10-31T12:30:00"
        }
    }
    res_rcpt = await line_service.save_parsed_document_transaction(doc_res_receipt, user_id, db_session, "https://example.com")
    assert res_rcpt["status"] == "success"
    assert res_rcpt["doc_type"] == "receipt"
    assert res_rcpt["tx"].amount == 120.0

    # 4. ภาพไม่ชัดเจน (is_valid = False)
    doc_res_invalid = {
        "slip_web_url": "",
        "doc_info": {"is_valid": False, "doc_type": "invalid"}
    }
    res_inv = await line_service.save_parsed_document_transaction(doc_res_invalid, user_id, db_session, "https://example.com")
    assert res_inv["status"] == "invalid"

@pytest.mark.asyncio
async def test_handle_batch_image_events(db_session):
    """ทดสอบ handle_batch_image_events เมื่อ LINE ส่งรูปภาพเข้ามาหลายใบพร้อมกัน"""
    from unittest.mock import MagicMock
    user_id = "test_user_batch_line"

    ev1 = MagicMock()
    ev1.reply_token = "reply_tok_1"
    ev1.source.user_id = user_id
    ev1.message.id = "msg_img_101"

    ev2 = MagicMock()
    ev2.reply_token = "reply_tok_2"
    ev2.source.user_id = user_id
    ev2.message.id = "msg_img_102"

    mock_download = AsyncMock(return_value=b"mock_image_bytes")
    mock_ocr = AsyncMock(side_effect=[
        {
            "is_valid": True,
            "doc_type": "slip",
            "type": "expense",
            "amount": 150.0,
            "category": "อาหารและเครื่องดื่ม",
            "note": "สลิป 1",
            "slip_ref": "REF_BATCH_L1",
            "bank_name": "กสิกรไทย",
            "transaction_datetime": "2026-10-31T10:00:00"
        },
        {
            "is_valid": True,
            "doc_type": "slip",
            "type": "expense",
            "amount": 200.0,
            "category": "ช้อปปิ้ง",
            "note": "สลิป 2",
            "slip_ref": "REF_BATCH_L2",
            "bank_name": "ไทยพาณิชย์",
            "transaction_datetime": "2026-10-31T11:00:00"
        }
    ])
    mock_reply = AsyncMock()

    with patch("app.services.line_service.download_line_image", mock_download), \
         patch("app.services.ai_service.parse_financial_document", mock_ocr), \
         patch("app.services.line_service.reply_message", mock_reply):

        await line_service.handle_batch_image_events([ev1, ev2], db_session, "https://example.com")

        # ตรวจสอบว่ามีการเรียก reply_message โดยส่ง FlexMessage กลับไปที่ reply_token แรก
        assert mock_reply.called
        call_args = mock_reply.call_args[0]
        assert call_args[0] == "reply_tok_1"
        assert isinstance(call_args[1][0], FlexMessage)
        assert "บันทึกสลิป 2 รายการ" in call_args[1][0].alt_text

@pytest.mark.asyncio
async def test_upload_slips_batch_api_endpoint(client, admin_headers, db_session):
    """ทดสอบ API POST /api/transactions/upload-slips บนเว็บ Dashboard"""
    mock_ocr = AsyncMock(side_effect=[
        {
            "is_valid": True,
            "doc_type": "slip",
            "type": "expense",
            "amount": 400.0,
            "category": "เดินทาง",
            "note": "ค่าตั๋วรถไฟ",
            "slip_ref": "REF_WEB_01",
            "bank_name": "ttb",
            "transaction_datetime": "2026-10-31T09:00:00"
        },
        {
            "is_valid": True,
            "doc_type": "slip",
            "type": "expense",
            "amount": 600.0,
            "category": "อาหารและเครื่องดื่ม",
            "note": "บุฟเฟ่ต์",
            "slip_ref": "REF_WEB_02",
            "bank_name": "กรุงเทพ",
            "transaction_datetime": "2026-10-31T13:00:00"
        }
    ])

    with patch("app.services.ai_service.parse_financial_document", mock_ocr):
        file1 = ("slip1.jpg", io.BytesIO(b"dummy image 1"), "image/jpeg")
        file2 = ("slip2.jpg", io.BytesIO(b"dummy image 2"), "image/jpeg")

        response = client.post(
            "/api/transactions/upload-slips",
            headers=admin_headers,
            files=[("files", file1), ("files", file2)]
        )

        assert response.status_code == 200
        data = response.json()
        assert data["success"] is True
        assert data["total_uploaded"] == 2
        assert data["saved_count"] == 2
        assert data["total_amount"] == 1000.0
        assert data["duplicate_count"] == 0
        assert data["invalid_count"] == 0
        assert len(data["results"]) == 2
        assert data["results"][0]["status"] == "success"
        assert data["results"][1]["status"] == "success"
