import imaplib
import email
from email.header import decode_header
import email.utils
import re
import html
import asyncio
import logging
from typing import Dict, Any, List, Optional
from datetime import datetime
from zoneinfo import ZoneInfo
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models import ProcessedEmail
from app.services import expense_service, line_service, notification_service

logger = logging.getLogger("money_tracker.email")

async def is_email_already_processed(session: AsyncSession, message_id: str) -> bool:
    """ตรวจสอบว่า Message-ID นี้เคยประมวลผลแล้วหรือไม่ (ป้องกันการบันทึกซ้ำและป้องกัน loop เมื่อผู้ใช้ลบรายการ)"""
    if not message_id:
        return False
    try:
        stmt = select(ProcessedEmail.id).where(ProcessedEmail.message_id == message_id[:255]).limit(1)
        res = await session.execute(stmt)
        return res.scalar_one_or_none() is not None
    except Exception as e:
        logger.debug(f"Error checking is_email_already_processed: {e}")
        return False

async def mark_email_as_processed(session: AsyncSession, message_id: str, subject: str = "", sender: str = "", status: str = "recorded") -> None:
    """บันทึกสถานะว่าอีเมลนี้ผ่านการตรวจสอบแล้ว ไม่ต้องนำกลับมาประมวลผลซ้ำอีก"""
    if not message_id:
        return
    try:
        pe = ProcessedEmail(
            message_id=message_id[:255],
            subject=(subject or "")[:255],
            sender=(sender or "")[:255],
            status=status
        )
        session.add(pe)
        await session.commit()
    except Exception as e:
        await session.rollback()
        logger.debug(f"mark_email_as_processed note: {e}")

def decode_mime_header(header_value: Optional[str]) -> str:
    """ถอดรหัส MIME Header ภาษาไทยหรือ UTF-8 ให้เป็นข้อความปกติ"""
    if not header_value:
        return ""
    try:
        decoded_parts = decode_header(header_value)
        text_parts = []
        for content, encoding in decoded_parts:
            if isinstance(content, bytes):
                enc = encoding or "utf-8"
                try:
                    text_parts.append(content.decode(enc, errors="ignore"))
                except Exception:
                    text_parts.append(content.decode("utf-8", errors="ignore"))
            else:
                text_parts.append(str(content))
        return "".join(text_parts).strip()
    except Exception as e:
        logger.debug(f"Error decoding header {header_value}: {e}")
        return str(header_value).strip()

def strip_html_tags(html_content: str) -> str:
    """แปลง HTML เป็นข้อความตัวอักษรธรรมดาและทำความสะอาด Tag"""
    if not html_content:
        return ""
    # แทนที่ br และ p ด้วย newline
    text = re.sub(r"<(?:br|p|/p|tr|/tr)\s*/?>", "\n", html_content, flags=re.IGNORECASE)
    # ลบ tag ทั้งหมด
    text = re.sub(r"<[^>]+>", " ", text)
    # ถอดรหัส html entities (&nbsp;, &amp;)
    text = html.unescape(text)
    # รวมช่องว่างซ้ำซ้อน
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n", text)
    return text.strip()

def extract_email_body(msg: email.message.Message) -> str:
    """ดึงเนื้อหาข้อความจาก Email รองรับทั้ง multipart, text/plain และ text/html"""
    body_plain = ""
    body_html = ""

    if msg.is_multipart():
        for part in msg.walk():
            ctype = part.get_content_type()
            cdispo = str(part.get("Content-Disposition", ""))

            # ข้ามไฟล์แนบ
            if "attachment" in cdispo:
                continue

            charset = part.get_content_charset() or "utf-8"
            payload = part.get_payload(decode=True)
            if not payload:
                continue

            try:
                decoded = payload.decode(charset, errors="ignore")
            except Exception:
                decoded = payload.decode("utf-8", errors="ignore")

            if ctype == "text/plain":
                body_plain += decoded + "\n"
            elif ctype == "text/html":
                body_html += decoded + "\n"
    else:
        ctype = msg.get_content_type()
        charset = msg.get_content_charset() or "utf-8"
        payload = msg.get_payload(decode=True)
        if payload:
            try:
                decoded = payload.decode(charset, errors="ignore")
            except Exception:
                decoded = payload.decode("utf-8", errors="ignore")

            if ctype == "text/plain":
                body_plain = decoded
            elif ctype == "text/html":
                body_html = decoded

    if body_plain.strip():
        return body_plain.strip()
    return strip_html_tags(body_html)

def sync_imap_fetch_emails() -> List[Dict[str, Any]]:
    """เชื่อมต่อ IMAP ดึงอีเมลใหม่ที่ยังไม่ได้อ่าน (Synchronous สำหรับรันใน threadpool)"""
    if not settings.IMAP_USER or not settings.IMAP_PASSWORD:
        return []

    mail = None
    fetched_emails = []
    try:
        mail = imaplib.IMAP4_SSL(settings.IMAP_HOST, settings.IMAP_PORT, timeout=20)
        mail.login(settings.IMAP_USER, settings.IMAP_PASSWORD)
        mail.select("INBOX")

        # ค้นหาทั้ง UNSEEN และอีเมลล่าสุดใน INBOX
        # (เพื่อให้ตรวจพบแม้ผู้ใช้จะเปิดอ่านอีเมลในคอมหรือมือถือก่อนรอบการดึง)
        status, unseen_res = mail.search(None, "UNSEEN")
        unseen_ids = unseen_res[0].split() if (status == "OK" and unseen_res and unseen_res[0]) else []

        status, all_res = mail.search(None, "ALL")
        all_ids = all_res[0].split() if (status == "OK" and all_res and all_res[0]) else []
        recent_ids = all_ids[-15:] if len(all_ids) > 15 else all_ids

        # รวม IDs โดยตัดตัวซ้ำ
        target_ids = []
        for mid in unseen_ids[-10:] + recent_ids:
            if mid not in target_ids:
                target_ids.append(mid)

        if not target_ids:
            return []

        # ดึงและวิเคราะห์อีเมลเป้าหมาย
        for msg_id in target_ids:
            res, data = mail.fetch(msg_id, "(RFC822)")
            if res != "OK" or not data or not data[0]:
                continue

            raw_email = data[0][1]
            parsed_msg = email.message_from_bytes(raw_email)

            subject = decode_mime_header(parsed_msg.get("Subject", ""))
            sender = decode_mime_header(parsed_msg.get("From", ""))
            msg_unique_id = parsed_msg.get("Message-ID", f"email_{msg_id.decode()}_{int(datetime.now().timestamp())}")
            body = extract_email_body(parsed_msg)

            date_raw = parsed_msg.get("Date", "")
            email_dt = None
            if date_raw:
                try:
                    email_dt = email.utils.parsedate_to_datetime(date_raw)
                except Exception:
                    email_dt = None

            fetched_emails.append({
                "imap_id": msg_id,
                "message_id": msg_unique_id.strip("<> "),
                "subject": subject,
                "sender": sender,
                "body": body,
                "email_datetime": email_dt
            })

            # ทำเครื่องหมายว่าอ่านแล้ว (Seen)
            try:
                mail.store(msg_id, "+FLAGS", "\\Seen")
            except Exception:
                pass

    except Exception as e:
        logger.error(f"IMAP fetch error ({settings.IMAP_HOST}): {e}")
    finally:
        if mail:
            try:
                mail.close()
            except Exception:
                pass
            try:
                mail.logout()
            except Exception:
                pass

    return fetched_emails

async def check_and_process_bank_emails(session: AsyncSession) -> Dict[str, Any]:
    """
    ฟังก์ชันหลักในการดึงอีเมลธนาคาร แปลงเป็นรายการบัญชี และส่งแจ้งเตือนเข้า LINE
    """
    if not settings.ENABLE_EMAIL_SYNC:
        return {"success": False, "reason": "IMAP Email sync is currently disabled (ENABLE_EMAIL_SYNC=False)"}

    if not settings.IMAP_USER or not settings.IMAP_PASSWORD:
        return {"success": False, "reason": "IMAP credentials not configured in .env"}

    # ดึงอีเมลใน Background Thread ไม่ให้บล็อก Event Loop
    raw_emails = await asyncio.to_thread(sync_imap_fetch_emails)
    if not raw_emails:
        return {"success": True, "count": 0, "processed": 0, "transactions": []}

    processed_txs = []
    tz = ZoneInfo(settings.TIMEZONE)
    target_user_id = settings.LINE_ADMIN_USER_ID or "default_user"

    for item in raw_emails:
        subject = item["subject"]
        body = item["body"]
        sender = item["sender"]
        ref_id = item["message_id"]
        email_dt = item.get("email_datetime")

        # 1. ตรวจสอบว่าเคยประมวลผลไปแล้วหรือไม่ (ป้องกันการบันทึกซ้ำ และป้องกัน loop เมื่อผู้ใช้ลบรายการ)
        if ref_id and await is_email_already_processed(session, ref_id):
            continue

        # 2. ตรวจสอบกับรายการ Transaction เดิมที่อาจมีอยู่แล้ว (Backwards compatibility)
        if ref_id:
            duplicate_ref = await expense_service.check_duplicate_slip(session, ref_id[:100])
            if duplicate_ref:
                logger.info(f"Email {ref_id} already exists in tx #{duplicate_ref.id}, marking processed.")
                await mark_email_as_processed(session, ref_id, subject, sender, status="recorded")
                continue

        # 3. ข้ามอีเมลที่เก่าเกิน 48 ชั่วโมง (ป้องกันการนำใบเสร็จเก่าเมื่อหลายวันก่อนมาบันทึก)
        if email_dt:
            try:
                now_utc = datetime.now(ZoneInfo("UTC"))
                email_utc = email_dt.astimezone(ZoneInfo("UTC")) if email_dt.tzinfo else email_dt.replace(tzinfo=ZoneInfo("UTC"))
                age_hours = (now_utc - email_utc).total_seconds() / 3600
                if age_hours > 48:
                    if ref_id:
                        await mark_email_as_processed(session, ref_id, subject, sender, status="expired")
                    continue
            except Exception:
                pass

        # 4. กรองเบื้องต้น: ต้องมีสัญญาณที่เกี่ยวกับธนาคาร หรือการเงิน
        combined_text = f"{subject} {sender} {body}".lower()
        has_bank_signal = any(
            kw in combined_text
            for kw in [
                "scb", "kbank", "kasikorn", "ktb", "krungthai", "ttb", "tmb",
                "bbl", "bangkokbank", "krungsri", "uob", "citi", "truemoney",
                "โอนเงิน", "ชำระเงิน", "เงินเข้า", "เงินออก", "payment",
                "transfer", "transaction", "ใบเสร็จ", "ยอดใช้จ่าย"
            ]
        )
        if not has_bank_signal:
            if ref_id:
                await mark_email_as_processed(session, ref_id, subject, sender, status="ignored")
            continue

        # 5. ใช้ notification_service แกะข้อมูลจาก Subject + Body
        content_to_parse = f"{subject}\n{body[:1500]}"
        parsed = await notification_service.parse_bank_notification(
            text=content_to_parse,
            title=subject
        )

        if not parsed.get("is_transaction"):
            if ref_id:
                await mark_email_as_processed(session, ref_id, subject, sender, status="ignored")
            continue

        amount = float(parsed.get("amount", 0.0))
        tx_type = parsed.get("type", "expense")
        if amount <= 0:
            if ref_id:
                await mark_email_as_processed(session, ref_id, subject, sender, status="ignored")
            continue

        # 6. ตรวจสอบป้องกันบันทึกซ้ำภายใน 180 วินาที
        duplicate_tx = await expense_service.check_recent_duplicate_transaction(
            session=session,
            user_id=target_user_id,
            amount=amount,
            tx_type=tx_type,
            window_seconds=180
        )
        if duplicate_tx:
            logger.info(f"Duplicate transaction detected for email {ref_id}: #{duplicate_tx.id}")
            if ref_id:
                await mark_email_as_processed(session, ref_id, subject, sender, status="recorded")
            continue

        # 7. บันทึก Transaction ลงฐานข้อมูล
        tx_dt = email_dt.astimezone(tz) if email_dt else datetime.now(tz)
        tx_data = {
            "user_id": target_user_id,
            "type": tx_type,
            "category": parsed.get("category", "อื่นๆ"),
            "amount": amount,
            "note": parsed.get("note") or f"จากอีเมล: {subject[:60]}",
            "payment_method": parsed.get("payment_method", "โอนเงิน"),
            "bank_name": parsed.get("bank_name"),
            "slip_ref": ref_id[:100] if ref_id else None,
            "transaction_datetime": tx_dt,
            "source": "email"
        }
        tx = await expense_service.create_transaction(session, tx_data)
        processed_txs.append(tx.to_dict())

        # 8. มาร์คว่าบันทึกสำเร็จแล้วทันที (เพื่อให้เมื่อผู้ใช้กดลบรายการ จะไม่ถูกดึงกลับมาบันทึกซ้ำ)
        if ref_id:
            await mark_email_as_processed(session, ref_id, subject, sender, status="recorded")

        # 9. ส่ง Flex Message แจ้งเตือนเข้า LINE Admin ทันที (ตรวจสอบ Feature Flag)
        if settings.ENABLE_EMAIL_LINE_PUSH and target_user_id and target_user_id != "default_user":
            try:
                dashboard_url = f"{settings.BASE_URL}/dashboard"
                fin_status = await expense_service.get_quick_financial_status(session, user_id=target_user_id)
                flex_content = line_service.create_transaction_success_flex(tx, dashboard_url, financial_status=fin_status)
                from linebot.v3.messaging import FlexMessage
                await line_service.push_message(
                    to_user_id=target_user_id,
                    messages=[
                        FlexMessage(
                            alt_text=f"📧 บันทึกจากอีเมล {tx_type}: ฿{amount:,.2f}",
                            contents=flex_content
                        )
                    ]
                )
            except Exception as e:
                logger.error(f"Failed to push LINE alert for email tx #{tx.id}: {e}")

    return {
        "success": True,
        "checked_emails": len(raw_emails),
        "recorded_transactions": len(processed_txs),
        "transactions": processed_txs
    }
