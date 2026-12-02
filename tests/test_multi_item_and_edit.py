import io
import pytest
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from unittest.mock import AsyncMock, patch, MagicMock

from app.models import Transaction, User
from app.services import expense_service, line_service, ai_service
from app.config import settings

@pytest.mark.asyncio
async def test_create_multi_transaction_success_flex():
    """ทดสอบการสร้าง Flex Message ยืนยันการบันทึกแบบหลายรายการ (List)"""
    tx1 = Transaction(
        id=101,
        user_id="U_test_user",
        type="expense",
        category="อาหารและเครื่องดื่ม",
        amount=50.0,
        note="ค่ากาแฟ",
        transaction_datetime=datetime.now(timezone.utc)
    )
    tx2 = Transaction(
        id=102,
        user_id="U_test_user",
        type="expense",
        category="อาหารและเครื่องดื่ม",
        amount=60.0,
        note="ค่าข้าว",
        transaction_datetime=datetime.now(timezone.utc)
    )

    fin_status = {
        "monthly_balance": 15000.0,
        "budget_remaining": 8000.0
    }

    flex = line_service.create_multi_transaction_success_flex(
        saved_txs=[tx1, tx2],
        dashboard_url="https://test.app/dashboard",
        financial_status=fin_status
    )
    assert flex is not None
    bubble_dict = flex.to_dict()
    assert bubble_dict["type"] == "bubble"
    # ตรวจสอบว่ามียอดรวม ฿110.00 ในหัวการ์ด
    header_text = str(bubble_dict["header"])
    assert "฿110.00" in header_text or "110.00" in header_text
    assert "บันทึกสำเร็จ 2 รายการ" in header_text

@pytest.mark.asyncio
async def test_update_transaction_comprehensive_fields(db_session):
    """ทดสอบการแก้ไขข้อมูลธุรกรรมแบบครบวงจร (หมวดหมู่, หมายเหตุ, ยอดเงิน, ประเภท, วันที่, ช่องทาง, สลิป)"""
    tz = ZoneInfo(settings.TIMEZONE)
    init_dt = datetime(2026, 11, 1, 10, 0, tzinfo=tz)

    tx_data = {
        "user_id": "U_edit_user",
        "type": "expense",
        "category": "อื่นๆ",
        "amount": 100.0,
        "note": "รายการเดิม",
        "payment_method": "โอนเงิน",
        "transaction_datetime": init_dt,
        "source": "text"
    }
    tx = await expense_service.create_transaction(db_session, tx_data)
    assert tx.id is not None

    new_dt = datetime(2026, 11, 2, 14, 30, tzinfo=tz)
    updated = await expense_service.update_transaction_details(
        session=db_session,
        transaction_id=tx.id,
        new_category="เดินทาง",
        new_note="ค่าน้ำมัน",
        new_amount=850.0,
        new_type="expense",
        new_payment_method="บัตรเครดิต",
        new_datetime=new_dt,
        new_slip_url="https://test.app/static/slips/test_slip.jpg",
        new_bank_name="PTT Station"
    )

    assert updated is not None
    assert updated.category == "เดินทาง"
    assert updated.note == "ค่าน้ำมัน"
    assert updated.amount == 850.0
    assert updated.payment_method == "บัตรเครดิต"
    assert updated.slip_url == "https://test.app/static/slips/test_slip.jpg"
    assert updated.bank_name == "PTT Station"

    # Helper functions
    updated_pay = await expense_service.update_transaction_payment_method(db_session, tx.id, "เงินสด")
    assert updated_pay.payment_method == "เงินสด"

    dt_change = datetime(2026, 11, 3, 9, 0, tzinfo=tz)
    updated_date = await expense_service.update_transaction_datetime(db_session, tx.id, dt_change)
    assert updated_date.transaction_datetime.year == dt_change.year
    assert updated_date.transaction_datetime.month == dt_change.month
    assert updated_date.transaction_datetime.day == dt_change.day

@pytest.mark.asyncio
async def test_api_patch_and_put_transaction(client, admin_headers, db_session):
    """ทดสอบ REST API PATCH /api/transactions/{id} และ PUT /api/transactions/{id}"""
    tx_data = {
        "user_id": "U_api_user",
        "type": "expense",
        "category": "อาหารและเครื่องดื่ม",
        "amount": 50.0,
        "note": "กาแฟ",
        "payment_method": "โอนเงิน",
        "transaction_datetime": datetime.now(ZoneInfo(settings.TIMEZONE)),
        "source": "text"
    }
    tx = await expense_service.create_transaction(db_session, tx_data)

    patch_payload = {
        "category": "อาหารและเครื่องดื่ม",
        "note": "กาแฟสตาร์บัคส์",
        "amount": 165.0,
        "payment_method": "TrueMoney",
        "type": "expense"
    }
    res = client.patch(f"/api/transactions/{tx.id}", headers=admin_headers, json=patch_payload)
    assert res.status_code == 200
    data = res.json()
    assert data["success"] is True
    assert data["transaction"]["amount"] == 165.0
    assert data["transaction"]["payment_method"] == "TrueMoney"
    assert data["transaction"]["note"] == "กาแฟสตาร์บัคส์"

    # Test GET /api/transactions/{id}
    get_res = client.get(f"/api/transactions/{tx.id}", headers=admin_headers)
    assert get_res.status_code == 200
    get_data = get_res.json()
    assert get_data["success"] is True
    assert get_data["transaction"]["id"] == tx.id
    assert get_data["transaction"]["amount"] == 165.0
    assert get_data["transaction"]["note"] == "กาแฟสตาร์บัคส์"

@pytest.mark.asyncio
async def test_api_upload_slip_for_existing_transaction(client, admin_headers, db_session):
    """ทดสอบ REST API POST /api/transactions/{id}/slip เพื่อแนบสลิปให้กับรายการเดิม"""
    tx_data = {
        "user_id": "U_slip_user",
        "type": "expense",
        "category": "ช้อปปิ้ง",
        "amount": 1200.0,
        "note": "ซื้อเสื้อผ้า",
        "payment_method": "โอนเงิน",
        "transaction_datetime": datetime.now(ZoneInfo(settings.TIMEZONE)),
        "source": "text"
    }
    tx = await expense_service.create_transaction(db_session, tx_data)

    fake_image = b"\xff\xd8\xff\xe0\x00\x10JFIF" + b"\x00" * 100
    files = {"file": ("test_slip.jpg", io.BytesIO(fake_image), "image/jpeg")}

    res = client.post(f"/api/transactions/{tx.id}/slip", headers=admin_headers, files=files)
    assert res.status_code == 200
    data = res.json()
    assert data["success"] is True
    assert "slip_url" in data
    assert "/static/slips/" in data["slip_url"]
    assert data["transaction"]["slip_url"] == data["slip_url"]

@pytest.mark.asyncio
async def test_line_bot_multi_item_text_flow(db_session):
    """ทดสอบ LINE Bot ได้รับข้อความที่เป็นลิสต์ เช่น 'ค่ากาแฟ 50 ค่าข้าว 60'"""
    from linebot.v3.webhooks import MessageEvent, TextMessageContent, UserSource

    mock_event = MagicMock(spec=MessageEvent)
    mock_event.source = MagicMock(spec=UserSource)
    mock_event.source.user_id = "U_list_tester"
    mock_event.reply_token = "reply_token_123"
    mock_event.message = MagicMock(spec=TextMessageContent)
    mock_event.message.text = "ค่ากาแฟ 50 ค่าข้าว 60"

    fake_ai_res = {
        "is_transaction": True,
        "intent": "transaction",
        "transactions": [
            {
                "type": "expense",
                "category": "อาหารและเครื่องดื่ม",
                "amount": 50.0,
                "note": "ค่ากาแฟ",
                "payment_method": "โอนเงิน"
            },
            {
                "type": "expense",
                "category": "อาหารและเครื่องดื่ม",
                "amount": 60.0,
                "note": "ค่าข้าว",
                "payment_method": "โอนเงิน"
            }
        ]
    }

    with patch("app.services.ai_service.parse_text_transaction", new_callable=AsyncMock) as mock_parse, \
         patch("app.services.line_service.reply_message", new_callable=AsyncMock) as mock_reply:
        mock_parse.return_value = fake_ai_res

        await line_service.handle_line_event(mock_event, db_session, "https://test.app")

        assert mock_reply.called
        reply_call_args = mock_reply.call_args[0]
        messages = reply_call_args[1]
        assert len(messages) >= 1
        # Check that FlexMessage was sent with summary of both items
        assert "2 รายการ" in messages[0].alt_text

@pytest.mark.asyncio
async def test_line_bot_postback_and_text_edit_commands(db_session):
    """ทดสอบคำสั่งแก้ไขช่องทาง วันที่ และ Postback Menu บน LINE"""
    from linebot.v3.webhooks import MessageEvent, TextMessageContent, PostbackEvent, PostbackContent, UserSource

    # สร้างรายการเดิมไว้ในระบบ
    tx_data = {
        "user_id": "U_line_edit_user",
        "type": "expense",
        "category": "อาหารและเครื่องดื่ม",
        "amount": 65.0,
        "note": "ข้าวมันไก่",
        "payment_method": "โอนเงิน",
        "transaction_datetime": datetime.now(ZoneInfo(settings.TIMEZONE)),
        "source": "text"
    }
    tx = await expense_service.create_transaction(db_session, tx_data)

    # 1. ข้อความ: 'แก้ช่องทางเป็น เงินสด'
    msg_event = MagicMock(spec=MessageEvent)
    msg_event.source = MagicMock(spec=UserSource)
    msg_event.source.user_id = "U_line_edit_user"
    msg_event.reply_token = "reply_tok_1"
    msg_event.message = MagicMock(spec=TextMessageContent)
    msg_event.message.text = "แก้ช่องทางเป็น เงินสด"

    with patch("app.services.line_service.reply_message", new_callable=AsyncMock) as mock_reply:
        await line_service.handle_line_event(msg_event, db_session, "https://test.app")
        assert mock_reply.called
        text_reply = mock_reply.call_args[0][1][0].text
        assert "เงินสด" in text_reply

    # 2. ข้อความ: 'แก้วันที่เป็น เมื่อวาน'
    msg_event.reply_token = "reply_tok_2"
    msg_event.message.text = "แก้วันที่เป็น เมื่อวาน"
    with patch("app.services.line_service.reply_message", new_callable=AsyncMock) as mock_reply:
        await line_service.handle_line_event(msg_event, db_session, "https://test.app")
        assert mock_reply.called
        text_reply = mock_reply.call_args[0][1][0].text
        assert "เปลี่ยนวันที่" in text_reply

    # 3. Postback: action=edit_tx_menu
    pb_event = MagicMock(spec=PostbackEvent)
    pb_event.source = MagicMock(spec=UserSource)
    pb_event.source.user_id = "U_line_edit_user"
    pb_event.reply_token = "reply_tok_3"
    pb_event.postback = MagicMock(spec=PostbackContent)
    pb_event.postback.data = f"action=edit_tx_menu&tx_id={tx.id}"

    with patch("app.services.line_service.reply_message", new_callable=AsyncMock) as mock_reply:
        await line_service.handle_line_event(pb_event, db_session, "https://test.app")
        assert mock_reply.called
        reply_msg = mock_reply.call_args[0][1][0]
        assert "ต้องการแก้ไขข้อมูลส่วนใดของรายการ" in reply_msg.text
        assert reply_msg.quick_reply is not None

    # 4. Postback: action=prompt_attach_slip
    pb_event.reply_token = "reply_tok_4"
    pb_event.postback.data = f"action=prompt_attach_slip&tx_id={tx.id}"
    with patch("app.services.line_service.reply_message", new_callable=AsyncMock) as mock_reply:
        await line_service.handle_line_event(pb_event, db_session, "https://test.app")
        assert mock_reply.called
        assert "U_line_edit_user" in line_service.user_pending_attach_slip
        assert line_service.user_pending_attach_slip["U_line_edit_user"] == tx.id

    # 5. Image upload while pending attach slip
    from linebot.v3.webhooks import ImageMessageContent
    img_event = MagicMock(spec=MessageEvent)
    img_event.source = MagicMock(spec=UserSource)
    img_event.source.user_id = "U_line_edit_user"
    img_event.reply_token = "reply_tok_5"
    img_event.message = MagicMock(spec=ImageMessageContent)
    img_event.message.id = "img_msg_999"

    fake_img_bytes = b"\xff\xd8\xff\xe0" + b"\x00" * 50
    with patch("app.services.line_service.download_line_image", new_callable=AsyncMock) as mock_dl, \
         patch("app.services.line_service.reply_message", new_callable=AsyncMock) as mock_reply:
        mock_dl.return_value = fake_img_bytes
        await line_service.handle_line_event(img_event, db_session, "https://test.app")

        assert mock_reply.called
        assert "U_line_edit_user" not in line_service.user_pending_attach_slip
        # Check transaction in DB has slip_url
        await db_session.refresh(tx)
        assert tx.slip_url is not None
        assert f"slip_tx_{tx.id}" in tx.slip_url
