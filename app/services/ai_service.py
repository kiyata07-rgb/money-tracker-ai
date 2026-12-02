import json
import logging
from datetime import datetime
from zoneinfo import ZoneInfo
from typing import Optional, List, Dict, Any
from google import genai
from google.genai import types
from app.config import settings
from app.models import DEFAULT_EXPENSE_CATEGORIES, DEFAULT_INCOME_CATEGORIES

logger = logging.getLogger("money_tracker.ai")

_gemini_client: Optional[genai.Client] = None

def get_gemini_client() -> genai.Client:
    global _gemini_client
    if _gemini_client is None:
        if not settings.GEMINI_API_KEY:
            raise ValueError("GEMINI_API_KEY is not configured in .env")
        _gemini_client = genai.Client(
            api_key=settings.GEMINI_API_KEY,
            http_options=types.HttpOptions(api_version="v1beta"),
        )
    return _gemini_client

def _strip_json_mime_type(config: Optional[types.GenerateContentConfig]) -> Optional[types.GenerateContentConfig]:
    """Return a copy of GenerateContentConfig without response_mime_type for models/endpoints without JSON mode."""
    if not config or not getattr(config, "response_mime_type", None):
        return None
    data = config.model_dump(exclude_none=True)
    data.pop("response_mime_type", None)
    return types.GenerateContentConfig(**data) if data else None

async def _generate_content_robust(contents: Any, config: Optional[types.GenerateContentConfig] = None) -> Any:
    """
    เรียกใช้งาน Gemini โมเดลหลัก (settings.GEMINI_MODEL)
    หากเกิดข้อผิดพลาดชั่วคราวจากเซิร์ฟเวอร์ (เช่น 503 Unavailable หรือ 429 Quota)
    จะสลับไปเรียก fallback models อัตโนมัติ เพื่อให้ระบบแชตและสแกนสลิปไม่สะดุด
    """
    client = get_gemini_client()
    primary_model = settings.GEMINI_MODEL
    candidates = [primary_model]
    for fb in ("gemini-2.5-flash", "gemini-2.5-flash-lite"):
        if fb not in candidates:
            candidates.append(fb)

    last_err: Optional[Exception] = None
    for idx, model_name in enumerate(candidates):
        kwargs: Dict[str, Any] = {"model": model_name, "contents": contents}
        if config:
            kwargs["config"] = config
        try:
            return await client.aio.models.generate_content(**kwargs)
        except Exception as e:
            last_err = e
            err_str = str(e)
            if "JSON mode is not enabled" in err_str and config and getattr(config, "response_mime_type", None):
                logger.warning(f"Model '{model_name}' rejected JSON mode; retrying without response_mime_type...")
                stripped_cfg = _strip_json_mime_type(config)
                retry_kwargs: Dict[str, Any] = {"model": model_name, "contents": contents}
                if stripped_cfg:
                    retry_kwargs["config"] = stripped_cfg
                try:
                    return await client.aio.models.generate_content(**retry_kwargs)
                except Exception as retry_err:
                    last_err = retry_err
                    e = retry_err
            if idx < len(candidates) - 1:
                logger.warning(
                    f"Model '{model_name}' encountered error: {e}. Falling back to '{candidates[idx + 1]}'..."
                )
    raise last_err  # type: ignore[misc]

import re

def clean_json_response(raw_text: str) -> dict:
    """ทำความสะอาด response จาก Gemini และแปลงเป็น dict หรือ list"""
    text = raw_text.strip()

    # 1. ลองค้นหา markdown code block ```json ... ``` (case-insensitive)
    match = re.search(r"```(?:json)?\s*([\s\S]*?)\s*```", text, re.IGNORECASE)
    if match:
        content = match.group(1).strip()
        try:
            return json.loads(content)
        except json.JSONDecodeError:
            pass

    # 2. ลองค้นหา JSON object { ... } หรือ array [ ... ] ด้านใน
    json_match = re.search(r"(\{[\s\S]*\}|\[[\s\S]*\])", text)
    if json_match:
        content = json_match.group(1).strip()
        try:
            return json.loads(content)
        except json.JSONDecodeError:
            pass

    # 3. Fallback แปลงตรงๆ
    return json.loads(text)

async def parse_text_transaction(user_text: str, current_time: datetime = None) -> dict:
    """
    วิเคราะห์ข้อความธรรมชาติภาษาไทย แปลงเป็นข้อมูลรายรับ-รายจ่าย
    รองรับ: บันทึกรายการ, ตั้งงบประมาณ, หารบิล, ออมเงิน, หรือถามคำถามการเงิน
    """
    if current_time is None:
        current_time = datetime.now(ZoneInfo(settings.TIMEZONE))
    
    prompt = f"""
คุณเป็นผู้ช่วยบันทึกและจัดการการเงินอัจฉริยะใน LINE (Money Tracker AI Assistant)
เวลาปัจจุบัน: {current_time.strftime('%Y-%m-%d %H:%M:%S')} (เวลาไทย)

ข้อความจากผู้ใช้: "{user_text}"

หมวดหมู่รายจ่ายที่แนะนำ: {json.dumps(DEFAULT_EXPENSE_CATEGORIES, ensure_ascii=False)}
หมวดหมู่รายรับที่แนะนำ: {json.dumps(DEFAULT_INCOME_CATEGORIES, ensure_ascii=False)}

วิเคราะห์เจตนา (intent) ของผู้ใช้:
1. หากเป็นบันทึกรายรับหรือรายจ่าย (อาจมี 1 รายการ หรือเป็นลิสต์หลายรายการในข้อความเดียว เช่น "ค่ากาแฟ 50 ค่าข้าว 60", "กาแฟ 60 ข้าว 70 น้ำ 20", "เติมน้ำมัน 800 ซื้อขนม 120"):
   - intent: "transaction"
   - is_transaction: true
   - transactions: array ของ objects รายการธุรกรรมทั้งหมดที่พบ (สกัดแยกทีละรายการ เช่น ค่ากาแฟ 50 -> 1 รายการ, ค่าข้าว 60 -> 1 รายการ):
     [
       {{
         "type": "expense" (รายจ่าย) หรือ "income" (รายรับ),
         "amount": ตัวเลขจำนวนเงิน (float เช่น 50.0),
         "category": "หมวดหมู่ที่เหมาะสมที่สุด เช่น อาหารและเครื่องดื่ม",
         "note": "รายละเอียด เช่น ค่ากาแฟ",
         "payment_method": "โอนเงิน", "เงินสด", "บัตรเครดิต" (ค่าเริ่มต้น โอนเงิน),
         "transaction_datetime": "{current_time.strftime('%Y-%m-%dT%H:%M:%S')}"
       }}
     ]
   - payment_method: วิธีจ่ายเงิน ("โอนเงิน", "เงินสด", "บัตรเครดิต" - หากผู้ใช้พูดว่า เงินสด, สด, จ่ายสด ให้ใช้ "เงินสด", ถ้าไม่ระบุหรือพูดถึง โอน, บัญชี, สแกน ให้ใช้ "โอนเงิน")
   - กรณีเป็น "เงินสดตั้งต้น", "ยอดยกมาเงินสด" -> type: "income", category: "ยอดยกมา/เงินตั้งต้น", payment_method: "เงินสด", note: "ยอดเงินคงเหลือเริ่มต้น (เงินสด)"
   - กรณีเป็น "เงินในบัญชีตั้งต้น", "ยอดยกมาในบัญชี", "เงินตั้งต้น", "ยอดยกมา", "มีเงินอยู่ตอนนี้ 50000" -> type: "income", category: "ยอดยกมา/เงินตั้งต้น", payment_method: "โอนเงิน", note: "ยอดเงินคงเหลือเริ่มต้น (เงินในบัญชี)"
   - amount: ยอดเงินรวม หรือยอดเงินของรายการแรก (float)
   - category: หมวดหมู่ของรายการแรก
   - note: รายละเอียดของรายการแรก
   - type: "expense" หรือ "income"

2. หากเป็นการโอนย้ายเงินระหว่างกระเป๋า / ถอนเงินสด / ฝากเงินสด (เช่น "ถอนเงิน 1000", "กดเงิน 1000", "ถอนเงินสด 500", "กดเงินสด 2000", "ฝากเงินสด 2000", "ฝากเงินเข้าบัญชี 1500", "โอนเงินเข้าบัญชี 3000"):
   - intent: "transfer"
   - is_transaction: false
   - amount: ตัวเลขจำนวนเงินที่โอนย้าย (float)
   - from_wallet: "bank" หรือ "cash" (เช่น ถอนเงิน/กดเงิน -> from_wallet: "bank", to_wallet: "cash"; ฝากเงินเข้าบัญชี -> from_wallet: "cash", to_wallet: "bank")
   - to_wallet: "cash" หรือ "bank"
   - note: รายละเอียด (เช่น "ถอนเงินสดเข้ากระเป๋า", "ฝากเงินสดเข้าบัญชี")

3. หากเป็นคำสั่งแก้ไขรายการล่าสุด (เช่น "แก้เป็น 120", "แก้หมวดเป็น เดินทาง", "แก้ช่องทางเป็น เงินสด", "แก้วันที่เป็น เมื่อวาน", "แก้เป็นเงินสด", "แก้เป็นเมื่อวาน", "แก้ข้าวเมื่อกี้เป็น 70 จ่ายสด"):
   - intent: "edit_transaction"
   - is_transaction: false
   - amount: ตัวเลขจำนวนเงินใหม่ (float ถ้ามีระบุ ไม่งั้น null)
   - category: หมวดหมู่ใหม่ (ถ้ามีระบุ ไม่งั้น null)
   - note: บันทึกใหม่ (ถ้ามีระบุ ไม่งั้น null)
   - payment_method: ช่องทางใหม่ ("เงินสด", "โอนเงิน", "บัตรเครดิต" ถ้ามีระบุ ไม่งั้น null)
   - date_keyword: คำระบุวันที่ ("today", "yesterday", "2days_ago", หรือวันที่ "YYYY-MM-DD" ถ้ามีระบุ ไม่งั้น null)

4. หากเป็นคำสั่งหารบิลกับเพื่อน (เช่น "หาร 4 คน 1200 บาท กับ บาส บิ๊ก เจษ", "แชร์ค่าข้าว 600 หาร 3"):
   - intent: "bill_split"
   - is_transaction: false
   - total_amount: ยอดรวมทั้งหมด (float)
   - num_people: จำนวนคนทั้งหมดที่หาร (รวมผู้ใช้ด้วย)
   - participants: รายชื่อเพื่อน (array ของ string เช่น ["บาส", "บิ๊ก", "เจษ"])
   - note: รายการที่หาร (เช่น "ค่าข้าว", "ค่าหมูกระทะ")

5. หากเป็นการฝากเงินเข้าเป้าหมายออมเงิน (เช่น "ออมเงิน 2000 เข้าเป้าหมายเที่ยวญี่ปุ่น", "เก็บเงิน 500 ไปกองทุนฉุกเฉิน"):
   - intent: "savings_deposit"
   - is_transaction: false
   - goal_name: ชื่อเป้าหมายที่ต้องการฝากเข้า (เช่น "เที่ยวญี่ปุ่น", "กองทุนฉุกเฉิน")
   - amount: จำนวนเงินที่ฝาก (float)

6. หากเป็นการตั้งงบประมาณ (เช่น "ตั้งงบเดือนนี้ 25000", "งบสัปดาห์นี้ 5000", "คุมงบอาหาร 8000"):
   - intent: "set_budget"
   - is_transaction: false
   - amount: ยอดงบประมาณ (float)
   - period_type: "monthly" | "weekly" (ถ้าผู้ใช้พูดถึงสัปดาห์หรืออาทิตย์ ให้ใช้ "weekly" ถ้าพูดถึงเดือนหรือไม่ระบุ ให้ใช้ "monthly")
   - category: หมวดหมู่ที่ต้องการคุมงบ (ถ้าคุมงบรวมให้เป็น null)

7. หากเป็นคำสั่งขอดูรายงาน / สรุปยอด (เช่น "สรุปวันนี้", "สรุปเดือนนี้", "ขอดูยอดหน่อย", "ขอดูยอดเงินสด"):
   - intent: "summary"
   - is_transaction: false
   - period: "today" | "yesterday" | "week" | "month" | "all"

8. หากเป็นคำถามเกี่ยวกับการเงินหรือขอคำแนะนำ (เช่น "เดือนนี้กินชาบูกี่บาท", "หมวดไหนใช้เยอะสุด", "ช่วยวางแผนการเงินหน่อย"):
   - intent: "financial_query"
   - is_transaction: false
   - query_topic: หัวข้อที่ถาม (เช่น "อาหารและเครื่องดื่ม", "วิเคราะห์รายจ่าย", "คำแนะนำ")

9. หากเป็นคำทักทายหรือช่วยเหลือทั่วไป:
   - intent: "chat" หรือ "help"
   - is_transaction: false
   - reply_message: ข้อความตอบกลับสุภาพและแนะนำฟีเจอร์เด่น เช่น บันทึกด้วยเสียง, ส่งสลิป, หารบิล, ออมเงิน, กระเป๋าเงินสดและบัญชี

ตอบเป็น JSON เท่านั้น รูปแบบ:
{{
  "is_transaction": true/false,
  "intent": "transaction" | "transfer" | "edit_transaction" | "bill_split" | "savings_deposit" | "set_budget" | "summary" | "financial_query" | "help" | "chat",
  "transactions": [],
  "type": "expense" | "income",
  "amount": 0.0,
  "category": "หมวดหมู่",
  "note": "รายละเอียด",
  "payment_method": "โอนเงิน",
  "from_wallet": "bank",
  "to_wallet": "cash",
  "transaction_datetime": "{current_time.strftime('%Y-%m-%dT%H:%M:%S')}",
  "date_keyword": null,
  "total_amount": 0.0,
  "num_people": 1,
  "participants": [],
  "goal_name": null,
  "period": null,
  "period_type": "monthly",
  "query_topic": null,
  "reply_message": "ข้อความตอบกลับถ้ามี"
}}
"""
    try:
        response = await _generate_content_robust(
            contents=prompt,
            config=types.GenerateContentConfig(
                response_mime_type="application/json"
            )
        )
        return clean_json_response(response.text)
    except Exception as e:
        logger.error(f"Error in parse_text_transaction: {e}", exc_info=True)
        return {
            "is_transaction": False,
            "intent": "error",
            "reply_message": "ขออภัยครับ ระบบไม่สามารถประมวลผลข้อความได้ในขณะนี้ กรุณาลองใหม่อีกครั้ง"
        }

async def parse_voice_message(audio_bytes: bytes, mime_type: str = "audio/m4a", current_time: datetime = None) -> dict:
    """
    วิเคราะห์คลิปเสียงพูดภาษาไทยจาก LINE ผ่าน Gemini Multimodal Audio
    รองรับการพูดบันทึกรายรับ-รายจ่าย (1 รายการ หรือ หลายรายการพร้อมกัน)
    """
    if current_time is None:
        current_time = datetime.now(ZoneInfo(settings.TIMEZONE))

    prompt = f"""
คุณเป็นผู้ช่วยฟังเสียงบันทึกรายรับ-รายจ่ายภาษาไทยใน LINE (Voice-to-Expense AI)
เวลาปัจจุบัน: {current_time.strftime('%Y-%m-%d %H:%M:%S')} (เวลาไทย)

ฟังเสียงที่แนบมานี้อย่างละเอียด:
1. ถอดเสียงภาษาไทยที่ได้ยินออกมาเป็นข้อความ (transcription)
2. วิเคราะห์ว่าผู้ใช้แจ้งบันทึกรายรับหรือรายจ่ายอะไรบ้าง (อาจมีรายการเดียว หรือพูดหลายรายการในคลิปเดียว เช่น "เติมน้ำมัน 800 แล้วซื้อกาแฟ 60")
3. สกัดรายการธุรกรรม (transactions array):
   - type: "expense" (รายจ่าย) หรือ "income" (รายรับ)
   - amount: ตัวเลขจำนวนเงิน (float)
   - category: หมวดหมู่ที่เหมาะสม (อาหารและเครื่องดื่ม, เดินทาง, ช้อปปิ้ง, บิล/สาธารณูปโภค, สุขภาพ, บันเทิง, ฯลฯ)
   - note: บันทึกช่วยจำ เช่น "เติมน้ำมัน", "กาแฟ", "เงินเดือน"
   - payment_method: "โอนเงิน", "เงินสด", หรือ "บัตรเครดิต" (ค่าเริ่มต้น โอนเงิน)
   - transaction_datetime: "{current_time.strftime('%Y-%m-%dT%H:%M:%S')}"

ตอบเป็น JSON เท่านั้น รูปแบบ:
{{
  "transcription": "ข้อความที่ถอดเสียงได้",
  "success": true,
  "transactions": [
    {{
      "type": "expense",
      "amount": 800.0,
      "category": "เดินทาง",
      "note": "เติมน้ำมัน",
      "payment_method": "โอนเงิน",
      "transaction_datetime": "{current_time.strftime('%Y-%m-%dT%H:%M:%S')}"
    }}
  ]
}}
"""
    try:
        audio_part = types.Part.from_bytes(
            data=audio_bytes,
            mime_type=mime_type
        )
        response = await _generate_content_robust(
            contents=[prompt, audio_part],
            config=types.GenerateContentConfig(
                response_mime_type="application/json"
            )
        )
        data = clean_json_response(response.text)
        return data
    except Exception as e:
        logger.error(f"Error in parse_voice_message: {e}", exc_info=True)
        return {
            "transcription": "",
            "success": False,
            "transactions": [],
            "error": str(e)
        }

async def parse_financial_document(image_bytes: bytes, current_time: datetime = None) -> dict:
    """
    วิเคราะห์ภาพเอกสารการเงิน: รองรับทั้งสลิปโอนเงินธนาคาร (Bank Transfer Slip)
    และใบเสร็จรับเงิน/ใบเสร็จ 7-11/ซูเปอร์มาร์เก็ต/ร้านอาหาร (Retail Receipt with Item Breakdown)
    """
    if current_time is None:
        current_time = datetime.now(ZoneInfo(settings.TIMEZONE))

    prompt = f"""
คุณเป็นผู้เชี่ยวชาญด้านการอ่านและสกัดข้อมูลจากภาพเอกสารทางการเงินของไทย (Slip & Receipt OCR AI)
เวลาปัจจุบัน: {current_time.strftime('%Y-%m-%d %H:%M:%S')}

วิเคราะห์ภาพที่แนบมานี้:
1. ภาพนี้เป็นเอกสารประเภทใด:
   - "slip" (สลิปโอนเงินผ่านแอปธนาคาร / พร้อมเพย์)
   - "receipt" (ใบเสร็จรับเงินจากร้านค้า เช่น 7-Eleven, Lotus, Big C, Makro, ปั๊มน้ำมัน, ร้านอาหาร)
   - "invalid" (ไม่ใช่เอกสารการเงิน)

2. ถ้าเป็น "slip" (สลิปโอนเงิน):
   - doc_type: "slip"
   - is_valid: true
   - amount: ยอดเงินที่โอน (float เช่น 250.00)
   - transaction_datetime: วันที่เวลาโอนในรูปแบบ "YYYY-MM-DDTHH:MM:SS" (แปลง พ.ศ. เป็น ค.ศ.)
   - bank_name: ชื่อธนาคาร (กสิกรไทย, ไทยพาณิชย์, กรุงไทย, กรุงเทพ, ttb, กรุงศรี, TrueMoney ฯลฯ)
   - slip_ref: รหัสอ้างอิงธุรกรรม / เลขที่รายการ
   - sender_name: ชื่อผู้โอน
   - receiver_name: ชื่อผู้รับเงิน / ร้านค้า
   - category: หมวดหมู่ที่เหมาะสม
   - note: บันทึกช่วยจำ หรือชื่อผู้รับเงิน
   - type: "expense" หรือ "income" (ถ้าผู้รับเป็นชื่อผู้ใช้)

3. ถ้าเป็น "receipt" (ใบเสร็จรับเงินร้านค้า):
   - doc_type: "receipt"
   - is_valid: true
   - store_name: ชื่อร้านค้า (เช่น "7-Eleven สาขา...", "Lotus's go fresh", "Starbucks")
   - total_amount: ยอดเงินรวมสุทธิ (float)
   - transaction_datetime: วันที่เวลาที่ออกใบเสร็จ (YYYY-MM-DDTHH:MM:SS)
   - items: รายการสินค้าที่ตรวจพบ (array ของ objects: [{{"name": "นมสด", "qty": 1, "price": 27.0}}])
   - category: หมวดหมู่รวม (เช่น อาหารและเครื่องดื่ม, ของใช้, ช้อปปิ้ง)
   - note: สรุปสั้นๆ เช่น "ซื้อของ 7-Eleven 3 รายการ"
   - type: "expense"
   - slip_ref: เลขที่ใบเสร็จ (Receipt No / Tax Invoice No ถ้ามี)

ตอบเป็น JSON เท่านั้น รูปแบบ:
{{
  "is_valid": true,
  "doc_type": "slip" | "receipt" | "invalid",
  "type": "expense",
  "amount": 150.0,
  "category": "อาหารและเครื่องดื่ม",
  "note": "ซื้อของ 7-Eleven",
  "bank_name": "กสิกรไทย / 7-Eleven",
  "slip_ref": "REF12345678",
  "store_name": "7-Eleven",
  "items": [],
  "transaction_datetime": "{current_time.strftime('%Y-%m-%dT%H:%M:%S')}",
  "payment_method": "โอนเงิน / บัตร / เงินสด"
}}
"""
    try:
        image_part = types.Part.from_bytes(
            data=image_bytes,
            mime_type="image/jpeg"
        )
        response = await _generate_content_robust(
            contents=[prompt, image_part],
            config=types.GenerateContentConfig(
                response_mime_type="application/json"
            )
        )
        data = clean_json_response(response.text)
        return data
    except Exception as e:
        logger.error(f"Error in parse_financial_document: {e}", exc_info=True)
        return {
            "is_valid": False,
            "doc_type": "invalid",
            "error": str(e)
        }

async def answer_financial_query(user_query: str, financial_context: dict) -> str:
    """
    ให้ Gemini ทำหน้าที่เป็นที่ปรึกษาการเงินส่วนตัว (AI Financial Advisor)
    ตอบคำถามเกี่ยวกับข้อมูลการเงินของผู้ใช้ พร้อมให้คำแนะนำอย่างเข้าใจง่ายและเป็นกันเอง
    """
    prompt = f"""
คุณเป็นที่ปรึกษาการเงินส่วนตัวอัจฉริยะ (AI Financial Coach)
ตอบคำถามของผู้ใช้โดยอ้างอิงจากข้อมูลการเงินจริงด้านล่างนี้:

ข้อมูลสรุปการเงินปัจจุบัน:
{json.dumps(financial_context, ensure_ascii=False, indent=2)}

คำถามจากผู้ใช้: "{user_query}"

คำแนะนำในการตอบ:
1. ตอบด้วยภาษาไทยที่สุภาพ เป็นกันเอง มีความกระตือรือร้นและใส่ใจ
2. อ้างอิงตัวเลขจริงจากข้อมูลด้านบนอย่างชัดเจน
3. หากในข้อมูลมี matched_transactions (รายการที่ตรงกับคำถามหรือคำค้นหา เช่น กาแฟ, น้ำมัน, ชาบู) ให้สรุปยอดรวม และแสดงรายการแต่ละครั้ง (วันที่, ชื่อ, ยอดเงิน) ให้ผู้ใช้อ่านเข้าใจทันที
4. หากมีจุดที่ควรระวังหรือคำแนะนำในการประหยัด ให้เสนอแนะอย่างสุภาพและสร้างสรรค์
5. จัดรูปแบบให้อ่านง่ายใน LINE (ใช้ bullet points หรือ emoji ประกอบอย่างพอเหมาะ)
6. ความยาวกระชับ ไม่เยิ่นเย้อ (ประมาณ 2-4 ย่อหน้า)
"""
    try:
        response = await _generate_content_robust(
            contents=prompt
        )
        return response.text.strip()
    except Exception as e:
        logger.error(f"Error in answer_financial_query: {e}", exc_info=True)
        return "ขออภัยครับ ขณะนี้ระบบไม่สามารถวิเคราะห์ข้อมูลการเงินได้ กรุณาลองใหม่อีกครั้งครับ"

async def generate_financial_advice(summary_data: dict, budget_data: dict = None) -> str:
    """
    สร้างบทวิเคราะห์และคำแนะนำการเงิน 3 ข้อสำหรับแสดงบนหน้าเว็บ Dashboard
    """
    context = {
        "summary": summary_data,
        "budget": budget_data or {}
    }
    prompt = f"""
คุณเป็น AI Financial Analyst
วิเคราะห์ข้อมูลการเงินเดือนนี้:
{json.dumps(context, ensure_ascii=False)}

จงสร้างข้อสังเกตและคำแนะนำทางการเงินที่เจาะจง 3 ข้อสั้นๆ (ภาษาไทย) เพื่อแสดงบน Dashboard
เน้นการชี้ให้เห็นจุดเด่น, จุดที่ใช้เงินเยอะ, และข้อเสนอแนะในการปรับปรุง
ตอบเป็นข้อๆ เริ่มต้นด้วยหัวข้อย่อยและคำอธิบายสั้นๆ (รวมไม่เกิน 150 คำ)
"""
    try:
        response = await _generate_content_robust(
            contents=prompt
        )
        return response.text.strip()
    except Exception as e:
        logger.error(f"Error in generate_financial_advice: {e}", exc_info=True)
        return "สถานะการเงินเดือนนี้เป็นปกติ หมั่นบันทึกรายจ่ายอย่างสม่ำเสมอเพื่อสุขภาพทางการเงินที่ดียิ่งขึ้นครับ"

async def ping_gemini_health() -> str:
    """Lightweight health check against Gemini without generating a full coaching essay."""
    response = await _generate_content_robust(
        contents="Reply with OK",
        config=types.GenerateContentConfig(max_output_tokens=10)
    )
    return (response.text or "OK").strip()


# Backward compatibility alias
parse_slip_image = parse_financial_document
