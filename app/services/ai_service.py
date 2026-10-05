import json
import logging
from datetime import datetime
from zoneinfo import ZoneInfo
from google import genai
from google.genai import types
from app.config import settings
from app.models import DEFAULT_EXPENSE_CATEGORIES, DEFAULT_INCOME_CATEGORIES

logger = logging.getLogger("money_tracker.ai")

def get_gemini_client():
    if not settings.GEMINI_API_KEY:
        raise ValueError("GEMINI_API_KEY is not configured in .env")
    return genai.Client(api_key=settings.GEMINI_API_KEY)

def clean_json_response(raw_text: str) -> dict:
    """ทำความสะอาด response จาก Gemini และแปลงเป็น dict"""
    text = raw_text.strip()
    if text.startswith("```json"):
        text = text[7:]
    elif text.startswith("```"):
        text = text[3:]
    if text.endswith("```"):
        text = text[:-3]
    text = text.strip()
    return json.loads(text)

async def parse_text_transaction(user_text: str, current_time: datetime = None) -> dict:
    """
    วิเคราะห์ข้อความธรรมชาติภาษาไทย แปลงเป็นข้อมูลรายรับ-รายจ่าย
    """
    if current_time is None:
        current_time = datetime.now(ZoneInfo(settings.TIMEZONE))
    
    prompt = f"""
คุณเป็นผู้ช่วยบันทึกรายรับ-รายจ่ายอัจฉริยะใน LINE
เวลาปัจจุบัน: {current_time.strftime('%Y-%m-%d %H:%M:%S')} (เวลาไทย)

ข้อความจากผู้ใช้: "{user_text}"

หมวดหมู่รายจ่ายที่แนะนำ: {json.dumps(DEFAULT_EXPENSE_CATEGORIES, ensure_ascii=False)}
หมวดหมู่รายรับที่แนะนำ: {json.dumps(DEFAULT_INCOME_CATEGORIES, ensure_ascii=False)}

วิเคราะห์เจตนาและข้อมูลจากข้อความ:
1. หากเป็นบันทึกรายรับหรือรายจ่าย หรือเงินคงเหลือเริ่มต้น:
   - is_transaction: true
   - intent: "transaction"
   - type: "expense" (รายจ่าย) หรือ "income" (รายรับ)
   - กรณีเป็น "เงินคงเหลือเริ่มต้น", "เงินตั้งต้น", "ยอดยกมา", "มีเงินอยู่ตอนนี้ 50000", "เริ่มต้น 20000" -> ให้กำหนด type: "income", category: "ยอดยกมา/เงินตั้งต้น", note: "ยอดเงินคงเหลือเริ่มต้น (ยอดยกมา)"
   - amount: ตัวเลขจำนวนเงิน (float เช่น 65.0)
   - category: หมวดหมู่ที่เหมาะสมที่สุดจากรายการด้านบน (หรือสร้างใหม่อย่างกระชับ)
   - note: รายละเอียดสั้นๆ (เช่น "ข้าวกะเพราหมูกรอบ", "ค่าน้ำมัน", "เงินเดือน", "ยอดยกมา")
   - payment_method: วิธีจ่ายเงิน ("เงินสด", "โอนเงิน", "บัตรเครดิต", "พร้อมเพย์") หากไม่ระบุให้เป็น "โอนเงิน" หรือ "เงินสด" ตามบริบท
   - transaction_datetime: วันเวลาทำรายการในรูปแบบ "YYYY-MM-DDTHH:MM:SS" (อิงจากเวลาปัจจุบัน)
2. หากเป็นคำสั่งขอดูรายงาน / สรุปยอด:
   - is_transaction: false
   - intent: "summary" (ระบุ period: "today", "yesterday", "week", "month", "all")
3. หากเป็นคำทักทายหรือคำถามทั่วไป:
   - is_transaction: false
   - intent: "chat" หรือ "help"
   - reply_message: ข้อความตอบกลับสุภาพและแนะนำวิธีใช้งาน

ตอบเป็น JSON เท่านั้น รูปแบบ:
{{
  "is_transaction": true/false,
  "intent": "transaction" | "summary" | "help" | "chat",
  "type": "expense" | "income",
  "amount": 0.0,
  "category": "หมวดหมู่",
  "note": "รายละเอียด",
  "payment_method": "โอนเงิน",
  "transaction_datetime": "{current_time.strftime('%Y-%m-%d %H:%M:%S')}",
  "period": "today" | "week" | "month" | null,
  "reply_message": "ข้อความถ้าไม่ใช่ transaction"
}}
"""
    try:
        client = get_gemini_client()
        response = client.models.generate_content(
            model=settings.GEMINI_MODEL,
            contents=prompt,
            config=types.GenerateContentConfig(
                response_mime_type="application/json"
            )
        )
        data = clean_json_response(response.text)
        return data
    except Exception as e:
        logger.error(f"Error in parse_text_transaction: {e}", exc_info=True)
        return {
            "is_transaction": False,
            "intent": "error",
            "reply_message": "ขออภัยครับ ระบบไม่สามารถประมวลผลข้อความได้ในขณะนี้ กรุณาลองใหม่อีกครั้ง"
        }

async def parse_slip_image(image_bytes: bytes, current_time: datetime = None) -> dict:
    """
    วิเคราะห์ภาพสลิปโอนเงินด้วย Gemini Multimodal Vision
    """
    if current_time is None:
        current_time = datetime.now(ZoneInfo(settings.TIMEZONE))

    prompt = f"""
คุณเป็นผู้ช่วยอ่านและสกัดข้อมูลจากภาพสลิปโอนเงินของธนาคารไทย (Bank Transfer Slip OCR)
เวลาปัจจุบัน: {current_time.strftime('%Y-%m-%d %H:%M:%S')}

หมวดหมู่รายจ่ายที่แนะนำ: {json.dumps(DEFAULT_EXPENSE_CATEGORIES, ensure_ascii=False)}

จงวิเคราะห์ภาพนี้:
1. ภาพนี้เป็นสลิปโอนเงิน/ใบเสร็จธุรกรรมการเงินที่ถูกต้องหรือไม่?
   - ถ้าไม่ใช่สลิปโอนเงิน ให้กำหนด is_valid_slip: false
2. ถ้าเป็นสลิป ให้ดึงข้อมูลสำคัญ:
   - is_valid_slip: true
   - amount: ยอดเงินที่โอน (ตัวเลขทศนิยม float เช่น 250.00)
   - transaction_datetime: วันที่และเวลาที่โอนจากสลิป ในรูปแบบ "YYYY-MM-DDTHH:MM:SS" (หากไม่มีปี ค.ศ. ให้แปลง พ.ศ. เป็น ค.ศ. เช่น 2567 -> 2024, 2568 -> 2025, 2569 -> 2026)
   - bank_name: ชื่อธนาคาร เช่น "กสิกรไทย", "ไทยพาณิชย์", "กรุงไทย", "กรุงเทพ", "ttb", "กรุงศรี", "ออมสิน", "TrueMoney"
   - slip_ref: รหัสอ้างอิงธุรกรรม / เลขที่รายการ (สำคัญมากสำหรับการป้องกันสลิปซ้ำ เช่น 20240901... หรือรหัสอ้างอิงด้านล่าง)
   - sender_name: ชื่อผู้โอน
   - receiver_name: ชื่อผู้รับเงิน / ร้านค้า
   - category: วิเคราะห์หมวดหมู่ที่เหมาะสมที่สุดจากชื่อผู้รับเงิน หรือข้อความบันทึกช่วยจำ (เช่น ร้านอาหาร -> อาหารและเครื่องดื่ม, ปั๊มน้ำมัน -> เดินทาง)
   - note: บันทึกช่วยจำในสลิป หรือชื่อร้านค้า/ผู้รับเงิน
   - type: "expense" (รายจ่ายปกติ) หรือ "income" (กรณีผู้รับเป็นชื่อผู้ใช้)

ตอบกลับเป็น JSON เท่านั้น รูปแบบ:
{{
  "is_valid_slip": true,
  "type": "expense",
  "amount": 150.0,
  "category": "อาหารและเครื่องดื่ม",
  "note": "โอนให้ กะเพราถาดยักษ์",
  "bank_name": "กสิกรไทย",
  "slip_ref": "2026100612345678",
  "sender_name": "นาย ก",
  "receiver_name": "กะเพราถาดยักษ์",
  "payment_method": "โอนเงิน",
  "transaction_datetime": "2026-10-06T12:00:00"
}}
"""
    try:
        client = get_gemini_client()
        image_part = types.Part.from_bytes(
            data=image_bytes,
            mime_type="image/jpeg"
        )
        response = client.models.generate_content(
            model=settings.GEMINI_MODEL,
            contents=[prompt, image_part],
            config=types.GenerateContentConfig(
                response_mime_type="application/json"
            )
        )
        data = clean_json_response(response.text)
        return data
    except Exception as e:
        logger.error(f"Error in parse_slip_image: {e}", exc_info=True)
        return {
            "is_valid_slip": False,
            "error": str(e)
        }
