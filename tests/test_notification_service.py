import pytest
from app.services.notification_service import (
    parse_bank_notification,
    detect_bank,
    is_non_transaction_notification,
    regex_parse_bank_notification
)

class TestNotificationService:
    def test_detect_bank_from_package_and_keywords(self):
        assert detect_bank(package_name="com.kasikorn.bank") == "KBANK"
        assert detect_bank(package_name="com.scb.phone") == "SCB"
        assert detect_bank(package_name="com.ktb.next") == "KTB"
        assert detect_bank(title="K PLUS") == "KBANK"
        assert detect_bank(text="รายการจาก SCB EASY") == "SCB"
        assert detect_bank(package_name="com.kbtg.make") == "MAKE"

    def test_non_transaction_filtering(self):
        assert is_non_transaction_notification("รหัส OTP ของคุณคือ 123456 กรุณาอย่ายื่นยันให้ผู้อื่น") is True
        assert is_non_transaction_notification("เข้าสู่ระบบสำเร็จผ่านอุปกรณ์ใหม่") is True
        assert is_non_transaction_notification("สิทธิพิเศษแลกพอยท์รับส่วนลด 50%") is True
        # Real transaction mentioning 'ชำระเงิน' should NOT be filtered
        assert is_non_transaction_notification("ชำระเงิน 150 บาท สำเร็จ") is False

    def test_regex_parse_kbank_transfer_and_payment(self):
        # 1. KBank transfer
        text1 = "รายการโอนเงิน 150.00 บาท จากบัญชี xxx-x-xxxxx-x ไปยัง นาย สมชาย เข็มกลัด"
        res1 = regex_parse_bank_notification(text1)
        assert res1 is not None
        assert res1["type"] == "expense"
        assert res1["amount"] == 150.0
        assert "สมชาย" in res1["note"]

        # 2. KBank payment to CP ALL (Auto categorize to food & drink)
        text2 = "รายการชำระเงิน 320.50 บาท ให้กับ บจก. ซีพี ออลล์ จากบัญชี xxx-x-xxxxx-x"
        res2 = regex_parse_bank_notification(text2)
        assert res2 is not None
        assert res2["type"] == "expense"
        assert res2["amount"] == 320.50
        assert res2["category"] == "อาหารและเครื่องดื่ม"

    def test_regex_parse_scb_easy(self):
        # SCB Transfer
        text = "ท่านได้โอนเงิน 500.00 บาท ไปยัง น.ส. สุดา ขาวสะอาด"
        res = regex_parse_bank_notification(text)
        assert res is not None
        assert res["type"] == "expense"
        assert res["amount"] == 500.0

        # SCB Income
        text_inc = "เงินเข้า 2,500.00 บาท จาก บริษัท ดิจิทัล จำกัด"
        res_inc = regex_parse_bank_notification(text_inc)
        assert res_inc is not None
        assert res_inc["type"] == "income"
        assert res_inc["amount"] == 2500.0

        # SCB Connect in LINE format
        text_scb_connect = "เงินออก 125.50 บ. เข้าบช. นาย ธนดล ยอดคงเหลือ 1,500.00 บ."
        res_connect = regex_parse_bank_notification(text_scb_connect)
        assert res_connect is not None
        assert res_connect["type"] == "expense"
        assert res_connect["amount"] == 125.50
        assert "ธนดล" in res_connect["note"]

    def test_regex_parse_make_by_kbank(self):
        text = "คุณใช้ Cloud Pocket ค่ากิน จ่าย 65 บาท ให้กับ ร้านป้าสมศรี"
        res = regex_parse_bank_notification(text)
        assert res is not None
        assert res["type"] == "expense"
        assert res["amount"] == 65.0
        assert res["category"] == "อาหารและเครื่องดื่ม"
        assert "ป้าสมศรี" in res["note"]

    @pytest.mark.asyncio
    async def test_parse_bank_notification_full_flow(self):
        text = "รายการชำระเงิน 89.00 บาท ให้กับ Cafe Amazon"
        res = await parse_bank_notification(
            text=text,
            title="K PLUS",
            package_name="com.kasikorn.bank"
        )
        assert res["is_transaction"] is True
        assert res["bank_name"] == "KBANK"
        assert res["amount"] == 89.0
        assert res["category"] == "อาหารและเครื่องดื่ม"

    @pytest.mark.asyncio
    async def test_parse_bank_notification_otp_ignored(self):
        text = "รหัส OTP ของคุณคือ 883921 ห้ามเปิดเผยแก่บุคคลอื่น"
        res = await parse_bank_notification(text=text, title="K PLUS")
        assert res["is_transaction"] is False
        assert res["reason"] == "non_transaction_notification"
