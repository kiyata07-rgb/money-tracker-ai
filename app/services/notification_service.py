import re
import logging
from typing import Optional, Dict, Any, Tuple
from datetime import datetime
from zoneinfo import ZoneInfo

from app.config import settings
from app.services import ai_service

logger = logging.getLogger("money_tracker.notification")

# ธนาคารที่รองรับในไทยและแพ็กเกจ Android
PACKAGE_BANK_MAP = {
    "com.kasikorn.bank": "KBANK",
    "com.scb.phone": "SCB",
    "com.ktb.next": "KTB",
    "com.ttbbank.oneapp": "TTB",
    "com.bbl.mobilephone": "BBL",
    "com.kbtg.make": "MAKE",
    "com.bankayudhya": "BAY",
    "com.krungsri.kma": "BAY",
    "th.co.truemoney": "TRUEMONEY",
    "com.uob": "UOB",
    "com.cimb": "CIMB",
    "com.gsb.mymo": "GSB",
}

KEYWORD_BANK_MAP = [
    (r"(?:k\s*plus|kbank|กสิกร)", "KBANK"),
    (r"(?:scb|ไทยพาณิชย์|แม่มณี)", "SCB"),
    (r"(?:krungthai|ktb|กรุงไทย|next|เป๋าตัง)", "KTB"),
    (r"(?:ttb|ทีทีบี|tmb|ธนชาต)", "TTB"),
    (r"(?:bualuang|บัวหลวง|กรุงเทพ|bbl)", "BBL"),
    (r"(?:make\s*by\s*kbank|make)", "MAKE"),
    (r"(?:krungsri|kma|กรุงศรี)", "BAY"),
    (r"(?:truemoney|ทรูมันนี่)", "TRUEMONEY"),
    (r"(?:mymo|ออมสิน|gsb)", "GSB"),
    (r"(?:uob|ยูโอบี)", "UOB"),
]

# คำที่ไม่ใช่ธุรกรรมทางการเงิน (เช่น OTP, ข่าวสาร, สิทธิพิเศษ)
NON_TX_KEYWORDS = [
    r"รหัส\s*otp",
    r"otp",
    r"รหัสผ่านชั่วคราว",
    r"verification\s*code",
    r"เข้าสู่ระบบ",
    r"ลงชื่อเข้าใช้",
    r"login\s*success",
    r"เปลี่ยนรหัสผ่าน",
    r"คะแนนสะสม",
    r"พอยท์",
    r"โปรโมชั่น",
    r"สิทธิพิเศษ",
    r"ปิดปรับปรุงระบบ",
    r"อัปเดตแอป",
]

# ตรวจจับหมวดหมู่จากชื่อร้านค้าหรือผู้รับ
CATEGORY_RULES = [
    (
        "อาหารและเครื่องดื่ม",
        [
            r"ซีพี\s*ออลล์", r"cp\s*all", r"7-eleven", r"เซเว่น", r"cafe\s*amazon", r"amazon",
            r"starbucks", r"ชาบู", r"หมูกระทะ", r"สุกี้", r"ร้านอาหาร", r"ร้านข้าว", r"ส้มตำ",
            r"บะหมี่", r"ก๋วยเตี๋ยว", r"kfc", r"mcdonald", r"pizza", r"mk", r"s&p",
            r"swensen", r"แดรี่ควีน", r"lineman\s*food", r"grabfood", r"foodpanda", r"robinhood"
        ]
    ),
    (
        "เดินทาง",
        [
            r"bts", r"mrt", r"ทางด่วน", r"การทางพิเศษ", r"bplus", r"grab", r"bolt",
            r"taxi", r"ปตท", r"ptt", r"บางจาก", r"shell", r"caltex", r"esso",
            r"susco", r"น้ำมัน", r"ค่ารถ", r"วิน", r"แท็กซี่", r"รถไฟ", r"airasia", r"nokair"
        ]
    ),
    (
        "ช้อปปิ้ง",
        [
            r"shopee", r"lazada", r"tiktok\s*shop", r"uniqlo", r"zara", r"h&m",
            r"eveandboy", r"watsons", r"boots", r"mr\.?\s*diy", r"ikea", r"central",
            r"the\s*mall", r"เซ็นทรัล", r"เดอะมอลล์", r"โลตัส", r"lotus", r"big\s*c",
            r"บิ๊กซี", r"makro", r"แม็คโคร", r"ช้อปปิ้ง"
        ]
    ),
    (
        "บิล/สาธารณูปโภค",
        [
            r"การไฟฟ้า", r"กฟน", r"กฟภ", r"การประปา", r"true", r"ais", r"dtac",
            r"tot", r"3bb", r"ค่าไฟ", r"ค่าน้ำ", r"ค่าเน็ต", r"ประกัน", r"aia",
            r"muang\s*thai", r"allianz"
        ]
    ),
    (
        "สุขภาพ/รักษาพยาบาล",
        [
            r"โรงพยาบาล", r"รพ\.", r"คลินิก", r"ร้านยา", r"ฟาร์มาซี", r"ทำฟัน", r"ทันตกรรม"
        ]
    ),
    (
        "ความบันเทิง/ท่องเที่ยว",
        [
            r"sf\s*cinema", r"major", r"โรงหนัง", r"netflix", r"spotify", r"youtube",
            r"disney", r"steam", r"playstation", r"nintendo"
        ]
    ),
]


def detect_bank(title: Optional[str] = "", text: str = "", package_name: Optional[str] = "") -> Optional[str]:
    """ระบุชื่อธนาคารจาก Package Name, Title หรือ เนื้อหา Notification"""
    if package_name and package_name.strip() in PACKAGE_BANK_MAP:
        return PACKAGE_BANK_MAP[package_name.strip()]

    combined = f"{title or ''} {text or ''}".lower()
    for pattern, bank in KEYWORD_BANK_MAP:
        if re.search(pattern, combined, re.IGNORECASE):
            return bank

    return None


def is_non_transaction_notification(text: str) -> bool:
    """ตรวจสอบว่าเป็นข้อความที่ไม่ใช่รายการเงิน เช่น OTP หรือข่าวสาร"""
    clean_text = text.lower()
    has_non_tx_keyword = any(re.search(kw, clean_text, re.IGNORECASE) for kw in NON_TX_KEYWORDS)
    if not has_non_tx_keyword:
        return False

    # หากมีคำว่า OTP หรือ เข้าสู่ระบบ และไม่มีคำบอกเงินที่ชัดเจน -> ไม่ใช่ธุรกรรม
    has_money_signal = any(
        kw in clean_text
        for kw in ["บาท", "บ.", "thb", "เงินเข้า", "เงินออก", "โอนเงิน", "ชำระเงิน", "จ่าย"]
    )
    return not has_money_signal


def clean_amount_str(raw_amt: str) -> float:
    """แปลงตัวเลขจำนวนเงินที่อาจมีลูกน้ำเป็น float"""
    cleaned = raw_amt.replace(",", "").strip()
    return float(cleaned)


def match_category(text: str, default_cat: str = "อื่นๆ") -> str:
    """จำแนกหมวดหมู่จากข้อความร้านค้าหรือผู้รับ"""
    for cat_name, patterns in CATEGORY_RULES:
        for p in patterns:
            if re.search(p, text, re.IGNORECASE):
                return cat_name
    return default_cat


def regex_parse_bank_notification(text: str, title: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """
    พยายามแกะข้อมูลด้วย Regular Expression ความเร็วสูง (< 1ms)
    รองรับ Pattern แจ้งเตือนเงินเข้า/ออกจากธนาคารชั้นนำของไทย
    """
    clean_text = text.strip()
    num_pattern = r"([0-9]{1,3}(?:,[0-9]{3})*(?:\.[0-9]{1,2})?|[0-9]+(?:\.[0-9]{1,2})?)"

    # 0. รูปแบบอีเมลแจ้งเตือนธุรกรรมจากธนาคาร (SCB Easy, K PLUS, Krungthai NEXT ฯลฯ)
    # เช่น "ประเภทของรายการ: ชำระค่าสินค้าและบริการ" ... "จำนวนเงิน 780.00 บาท"
    # หรือ "ประเภทของรายการ: โอนเงินไปธนาคารอื่น" ... "จำนวนเงิน 1.00 บาท"
    email_amt_match = re.search(
        rf"(?:จำนวนเงิน|ยอดเงิน|จำนวนเงินรวม)\s*[:\s]*{num_pattern}\s*(?:บาท|บ\.|THB)",
        clean_text,
        re.IGNORECASE
    )
    if email_amt_match:
        amt = clean_amount_str(email_amt_match.group(1))
        if amt > 0:
            tx_type = "expense"
            if re.search(r"(?:เงินเข้า|เงินโอนเข้า|ได้รับเงิน|รับเงิน|รับโอน|มีเงินโอนเข้า)", clean_text, re.IGNORECASE):
                tx_type = "income"
                cat = "ได้รับโอน/เงินคืน"
            else:
                cat = "อื่นๆ"

            target = ""
            target_m = re.search(r"(?:ไปยัง|ผู้รับเงิน|เข้าบัญชี|ร้านค้า|ให้)\s*[:\s]*([^\n\r,]+)", clean_text)
            if target_m:
                target = target_m.group(1).strip()
                target = re.sub(r"(?:เบอร์บัญชี|บัญชี|เลขที่บัญชี|ยอดเงิน|เวลา).*$", "", target).strip()

            item_type_m = re.search(r"ประเภทของรายการ:\s*([^\n\r,]+)", clean_text)
            item_type = item_type_m.group(1).strip() if item_type_m else ""

            if not target and item_type:
                target = item_type

            note = f"{item_type} ({target})" if (item_type and target and item_type != target) else (target or item_type or "รายการธุรกรรมจากธนาคาร")
            cat = match_category(f"{clean_text} {item_type} {target}", default_cat="อื่นๆ" if tx_type == "expense" else cat)
            bank_method = "SCB Easy" if ("scb" in clean_text.lower() or "ไทยพาณิชย์" in clean_text) else "โอนเงิน"

            return {
                "type": tx_type,
                "amount": amt,
                "category": cat,
                "note": note[:100],
                "payment_method": bank_method,
            }

    # 1. MAKE by KBank (ตรวจจับก่อนเพราะมีคำว่า Cloud Pocket ชัดเจน)
    # เช่น "คุณใช้ Cloud Pocket ค่ากิน จ่าย 65 บาท ให้กับ ร้านป้าสมศรี"
    if "cloud pocket" in clean_text.lower():
        make_match = re.search(
            rf"คุณใช้\s*Cloud Pocket\s*(?:'(.+?)'|([^\s]+))\s*จ่าย\s*{num_pattern}\s*บาท\s*ให้กับ\s*(.+)",
            clean_text,
            re.IGNORECASE
        )
        if make_match:
            pocket = (make_match.group(1) or make_match.group(2) or "").strip()
            amt = clean_amount_str(make_match.group(3))
            merchant = make_match.group(4).strip()
            merchant = re.sub(r"(?:ยอดเงินคงเหลือ|บช\.|เวลา).*$", "", merchant).strip()
            cat = match_category(f"{pocket} {merchant}", default_cat="อาหารและเครื่องดื่ม" if "กิน" in pocket else "อื่นๆ")
            note = f"จ่าย {merchant} (Pocket: {pocket})" if pocket else f"จ่าย {merchant}"
            return {
                "type": "expense",
                "amount": amt,
                "category": cat,
                "note": note,
                "payment_method": "MAKE by KBank",
            }

    # 2. รายจ่ายทั่วไป (K PLUS, SCB EASY, Krungthai NEXT, ttb, BBL ฯลฯ)
    # เช่น "รายการโอนเงิน 150.00 บาท จากบัญชี xxx ไปยัง นาย สมชาย"
    # เช่น "ท่านได้ชำระเงิน 320.50 บาท ให้กับ บจก. ซีพี ออลล์"
    expense_match = re.search(
        rf"(?:รายการ)?(?:โอนเงิน|ชำระเงิน|ชำระค่า|จ่ายเงิน|จ่าย|ถอนเงิน|เงินออก)\s*(?:สำเร็จ)?\s*(?:จำนวน)?\s*{num_pattern}\s*(?:บาท|บ\.|THB)?",
        clean_text,
        re.IGNORECASE
    )
    if expense_match:
        amt = clean_amount_str(expense_match.group(1))
        # ดึงชื่อผู้รับ / ร้านค้า
        target = ""
        target_match = re.search(r"(?:ไปยัง|ให้กับ|ร้านค้า|ที่|ให้|เข้าบช\.|เข้าบัญชี|เข้า)\s*([^,\n\(\]]+)", clean_text)
        if target_match:
            target = target_match.group(1).strip()
            target = re.sub(r"(?:จากบัญชี|ผ่านบัญชี|ยอดเงินคงเหลือ|ยอดคงเหลือ|บช\.|เวลา).*$", "", target).strip()

        cat = match_category(f"{clean_text} {target}", default_cat="อื่นๆ")
        if target:
            note = f"{'ชำระเงิน ' if 'ชำระ' in clean_text else 'โอนเงิน '}{target}".strip()
        else:
            note = "รายการชำระเงิน/โอนเงิน"

        return {
            "type": "expense",
            "amount": amt,
            "category": cat,
            "note": note,
            "payment_method": "โอนเงิน",
        }

    # 3. รายรับทั่วไป (เงินเข้า / รับโอน / เงินเดือน)
    # เช่น "เงินเข้า 1,000.00 บาท จาก นาย ก เข้าบัญชี xxx"
    income_match = re.search(
        rf"(?:เงินเข้า|เงินโอนเข้า|ได้รับเงิน|รับโอน|มีเงินเข้า)\s*(?:บัญชี[^\s]+)?\s*(?:จำนวน)?\s*{num_pattern}\s*(?:บาท|บ\.|THB)?",
        clean_text,
        re.IGNORECASE
    )
    if income_match:
        amt = clean_amount_str(income_match.group(1))
        sender = ""
        sender_match = re.search(r"(?:จาก|โดย|จากบช\.|จากบัญชี)\s*([^,\n\(\]]+)", clean_text)
        if sender_match:
            sender = sender_match.group(1).strip()
            sender = re.sub(r"(?:เข้าบัญชี|ผ่านบัญชี|ยอดเงินคงเหลือ|ยอดคงเหลือ|บช\.|เวลา).*$", "", sender).strip()

        cat = "เงินเดือน" if re.search(r"(?:เงินเดือน|salary|payroll)", clean_text, re.IGNORECASE) else "ได้รับโอน/เงินคืน"
        note = f"เงินเข้า {sender}".strip() if sender else "เงินเข้าบัญชี"

        return {
            "type": "income",
            "amount": amt,
            "category": cat,
            "note": note,
            "payment_method": "โอนเงิน",
        }

    # 1.4 Short SMS or Push Format (เช่น "บช. xxx โอนออก 150.00 บ. คงเหลือ...")
    sms_out = re.search(rf"(?:โอนออก|เงินออก|จ่าย)\s*{num_pattern}\s*(?:บาท|บ\.)", clean_text)
    if sms_out:
        amt = clean_amount_str(sms_out.group(1))
        cat = match_category(clean_text, default_cat="อื่นๆ")
        return {
            "type": "expense",
            "amount": amt,
            "category": cat,
            "note": "โอนเงินออก",
            "payment_method": "โอนเงิน",
        }

    sms_in = re.search(rf"(?:เงินเข้า|รับโอน)\s*{num_pattern}\s*(?:บาท|บ\.)", clean_text)
    if sms_in:
        amt = clean_amount_str(sms_in.group(1))
        return {
            "type": "income",
            "amount": amt,
            "category": "ได้รับโอน/เงินคืน",
            "note": "เงินเข้าบัญชี",
            "payment_method": "โอนเงิน",
        }

    return None


async def parse_bank_notification(
    text: str,
    title: Optional[str] = None,
    package_name: Optional[str] = None
) -> Dict[str, Any]:
    """
    ฟังก์ชันหลักในการแปลงข้อความแจ้งเตือนจากแอปธนาคาร / LINE Connect เป็นรายการธุรกรรม
    1. ตรวจสอบ Bank Name
    2. กรองข้อความ OTP / ข่าวสาร
    3. ถอดรหัสด้วย Regex ความเร็วสูง (< 1ms)
    4. Fallback ไปใช้ Google Gemini AI หากเป็นข้อความรูปประโยคธรรมชาติที่ไม่ตรง Pattern
    """
    if not text or not text.strip():
        return {"is_transaction": False, "reason": "empty_notification_text"}

    bank = detect_bank(title, text, package_name)

    # กรองข้อความขยะ/ไม่ใช่รายการเงิน
    if is_non_transaction_notification(text):
        logger.info(f"Ignored non-transaction notification: '{text[:60]}...'")
        return {"is_transaction": False, "reason": "non_transaction_notification"}

    # ขั้นที่ 1: ตรวจจับด้วย High-Speed Regex
    regex_res = regex_parse_bank_notification(text, title)
    if regex_res and regex_res.get("amount", 0) > 0:
        regex_res["is_transaction"] = True
        regex_res["bank_name"] = bank
        return regex_res

    # ขั้นที่ 2: หาก Regex ไม่เจอ ให้เรียก Gemini AI เฉพาะกรณีที่มีคำบอกจำนวนเงินชัดเจน (ป้องกันการเปลือง Quota โดยไม่จำเป็น)
    clean_lower = text.lower()
    has_money_hint = any(kw in clean_lower for kw in ["บาท", "บ.", "thb", "฿", "จำนวนเงิน", "ยอดเงิน", "ชำระ", "โอน"])
    if has_money_hint:
        logger.info("Regex did not fully match, falling back to Gemini AI for bank notification parsing...")
        try:
            ai_res = await ai_service.parse_text_transaction(text)
            if ai_res.get("is_transaction") and ai_res.get("amount", 0) > 0:
                if bank and not ai_res.get("bank_name"):
                    ai_res["bank_name"] = bank
                return ai_res
        except Exception as e:
            logger.warning(f"AI parsing fallback skipped or failed: {e}")

    return {
        "is_transaction": False,
        "reason": "could_not_extract_transaction"
    }
