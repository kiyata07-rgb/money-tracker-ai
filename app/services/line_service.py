import os
import json
import logging
from datetime import datetime, timedelta, time
from zoneinfo import ZoneInfo
from typing import Optional, Dict, Any, List

from linebot.v3 import WebhookParser
from linebot.v3.messaging import (
    Configuration,
    ApiClient,
    MessagingApi,
    MessagingApiBlob,
    ReplyMessageRequest,
    PushMessageRequest,
    TextMessage,
    FlexMessage,
    FlexContainer,
    QuickReply,
    QuickReplyItem,
    PostbackAction
)
from linebot.v3.webhooks import (
    MessageEvent,
    TextMessageContent,
    ImageMessageContent,
    PostbackEvent
)
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models import Transaction, DEFAULT_EXPENSE_CATEGORIES, DEFAULT_INCOME_CATEGORIES
from app.services import ai_service, expense_service

logger = logging.getLogger("money_tracker.line")

# Configuration สำหรับ LINE Messaging API
configuration = Configuration(access_token=settings.LINE_CHANNEL_ACCESS_TOKEN)
parser = WebhookParser(settings.LINE_CHANNEL_SECRET)

def format_thai_datetime(dt: datetime) -> str:
    """แปลง datetime เป็นภาษาไทยที่อ่านง่าย เช่น 06 ต.ค. 2026, 12:30 น."""
    if not dt:
        return ""
    thai_months = [
        "", "ม.ค.", "ก.พ.", "มี.ค.", "เม.ย.", "พ.ค.", "มิ.ย.",
        "ก.ค.", "ส.ค.", "ก.ย.", "ต.ค.", "พ.ย.", "ธ.ค."
    ]
    tz = ZoneInfo(settings.TIMEZONE)
    local_dt = dt.astimezone(tz) if dt.tzinfo else dt
    return f"{local_dt.day} {thai_months[local_dt.month]} {local_dt.year}, {local_dt.strftime('%H:%M')} น."

def create_transaction_success_flex(tx: Transaction, dashboard_url: str) -> FlexContainer:
    """สร้าง LINE Flex Message ยืนยันการบันทึกรายการ"""
    is_income = tx.type == "income"
    header_color = "#10B981" if is_income else "#EF4444"
    type_badge = "รายรับ (+)" if is_income else "รายจ่าย (-)"
    amount_sign = "+" if is_income else "-"
    amount_color = "#059669" if is_income else "#DC2626"
    
    source_icon = "🧾 จากสลิปโอนเงิน" if tx.source == "slip" else "💬 จากข้อความ"

    body_rows = [
        {
            "type": "box",
            "layout": "horizontal",
            "contents": [
                {"type": "text", "text": "หมวดหมู่", "size": "sm", "color": "#64748B", "flex": 3},
                {"type": "text", "text": tx.category, "size": "sm", "color": "#0F172A", "weight": "bold", "flex": 5, "align": "end"}
            ]
        },
        {
            "type": "box",
            "layout": "horizontal",
            "contents": [
                {"type": "text", "text": "รายละเอียด", "size": "sm", "color": "#64748B", "flex": 3},
                {"type": "text", "text": tx.note or "-", "size": "sm", "color": "#0F172A", "flex": 5, "align": "end", "wrap": True}
            ]
        },
        {
            "type": "box",
            "layout": "horizontal",
            "contents": [
                {"type": "text", "text": "เวลาทำรายการ", "size": "sm", "color": "#64748B", "flex": 3},
                {"type": "text", "text": format_thai_datetime(tx.transaction_datetime), "size": "xs", "color": "#334155", "flex": 5, "align": "end"}
            ]
        },
        {
            "type": "box",
            "layout": "horizontal",
            "contents": [
                {"type": "text", "text": "ช่องทาง", "size": "sm", "color": "#64748B", "flex": 3},
                {"type": "text", "text": tx.payment_method or "โอนเงิน", "size": "sm", "color": "#334155", "flex": 5, "align": "end"}
            ]
        }
    ]

    if tx.bank_name:
        body_rows.append({
            "type": "box",
            "layout": "horizontal",
            "contents": [
                {"type": "text", "text": "ธนาคาร", "size": "sm", "color": "#64748B", "flex": 3},
                {"type": "text", "text": tx.bank_name, "size": "sm", "color": "#334155", "flex": 5, "align": "end"}
            ]
        })

    if tx.slip_ref:
        body_rows.append({
            "type": "box",
            "layout": "horizontal",
            "contents": [
                {"type": "text", "text": "รหัสอ้างอิง", "size": "xs", "color": "#94A3B8", "flex": 3},
                {"type": "text", "text": tx.slip_ref, "size": "xxs", "color": "#64748B", "flex": 5, "align": "end"}
            ]
        })

    bubble = {
        "type": "bubble",
        "size": "mega",
        "header": {
            "type": "box",
            "layout": "vertical",
            "backgroundColor": "#F8FAFC",
            "paddingAll": "16px",
            "contents": [
                {
                    "type": "box",
                    "layout": "horizontal",
                    "contents": [
                        {
                            "type": "text",
                            "text": f"✅ บันทึก{type_badge}",
                            "weight": "bold",
                            "color": header_color,
                            "size": "sm"
                        },
                        {
                            "type": "text",
                            "text": source_icon,
                            "size": "xxs",
                            "color": "#94A3B8",
                            "align": "end"
                        }
                    ]
                },
                {
                    "type": "text",
                    "text": f"{amount_sign}฿{tx.amount:,.2f}",
                    "weight": "bold",
                    "size": "3xl",
                    "color": amount_color,
                    "margin": "md"
                }
            ]
        },
        "body": {
            "type": "box",
            "layout": "vertical",
            "spacing": "md",
            "paddingAll": "16px",
            "contents": body_rows
        },
        "footer": {
            "type": "box",
            "layout": "vertical",
            "spacing": "sm",
            "paddingAll": "14px",
            "backgroundColor": "#F8FAFC",
            "contents": [
                {
                    "type": "box",
                    "layout": "horizontal",
                    "spacing": "sm",
                    "contents": [
                        {
                            "type": "button",
                            "style": "secondary",
                            "height": "sm",
                            "color": "#F1F5F9",
                            "action": {
                                "type": "postback",
                                "label": "🔄 แก้หมวด",
                                "data": f"action=change_cat_menu&tx_id={tx.id}"
                            }
                        },
                        {
                            "type": "button",
                            "style": "secondary",
                            "height": "sm",
                            "color": "#FEE2E2",
                            "action": {
                                "type": "postback",
                                "label": "🗑️ ลบรายการ",
                                "data": f"action=delete_tx&tx_id={tx.id}"
                            }
                        }
                    ]
                },
                {
                    "type": "button",
                    "style": "primary",
                    "height": "sm",
                    "color": "#4F46E5",
                    "action": {
                        "type": "uri",
                        "label": "📊 เปิดดู Dashboard",
                        "uri": dashboard_url
                    }
                }
            ]
        }
    }
    return FlexContainer.from_dict(bubble)

def create_duplicate_slip_flex(tx: Transaction, dashboard_url: str) -> FlexContainer:
    """สร้าง Flex Message แจ้งเตือนสลิปซ้ำ"""
    bubble = {
        "type": "bubble",
        "size": "mega",
        "header": {
            "type": "box",
            "layout": "vertical",
            "backgroundColor": "#FEF3C7",
            "paddingAll": "16px",
            "contents": [
                {
                    "type": "text",
                    "text": "⚠️ สลิปนี้ถูกบันทึกไปแล้ว",
                    "weight": "bold",
                    "color": "#D97706",
                    "size": "md"
                },
                {
                    "type": "text",
                    "text": "ระบบตรวจพบรหัสอ้างอิงสลิปที่ซ้ำกัน จึงไม่บันทึกซ้ำเพื่อความแม่นยำของยอดเงินครับ",
                    "size": "xs",
                    "color": "#78350F",
                    "wrap": True,
                    "margin": "xs"
                }
            ]
        },
        "body": {
            "type": "box",
            "layout": "vertical",
            "spacing": "md",
            "paddingAll": "16px",
            "contents": [
                {
                    "type": "box",
                    "layout": "horizontal",
                    "contents": [
                        {"type": "text", "text": "ยอดเงินเดิม", "size": "sm", "color": "#64748B", "flex": 3},
                        {"type": "text", "text": f"฿{tx.amount:,.2f}", "size": "sm", "color": "#0F172A", "weight": "bold", "flex": 5, "align": "end"}
                    ]
                },
                {
                    "type": "box",
                    "layout": "horizontal",
                    "contents": [
                        {"type": "text", "text": "หมวดหมู่เดิม", "size": "sm", "color": "#64748B", "flex": 3},
                        {"type": "text", "text": tx.category, "size": "sm", "color": "#0F172A", "flex": 5, "align": "end"}
                    ]
                },
                {
                    "type": "box",
                    "layout": "horizontal",
                    "contents": [
                        {"type": "text", "text": "บันทึกเมื่อ", "size": "sm", "color": "#64748B", "flex": 3},
                        {"type": "text", "text": format_thai_datetime(tx.transaction_datetime), "size": "xs", "color": "#334155", "flex": 5, "align": "end"}
                    ]
                },
                {
                    "type": "box",
                    "layout": "horizontal",
                    "contents": [
                        {"type": "text", "text": "รหัสอ้างอิง", "size": "xs", "color": "#94A3B8", "flex": 3},
                        {"type": "text", "text": tx.slip_ref or "-", "size": "xxs", "color": "#64748B", "flex": 5, "align": "end"}
                    ]
                }
            ]
        },
        "footer": {
            "type": "box",
            "layout": "vertical",
            "paddingAll": "14px",
            "contents": [
                {
                    "type": "button",
                    "style": "primary",
                    "height": "sm",
                    "color": "#D97706",
                    "action": {
                        "type": "uri",
                        "label": "📊 ดูประวัติใน Dashboard",
                        "uri": dashboard_url
                    }
                }
            ]
        }
    }
    return FlexContainer.from_dict(bubble)

def create_summary_flex(title: str, summary: Dict[str, Any], dashboard_url: str) -> FlexContainer:
    """สร้าง Flex Message แสดงสรุปยอดเงินและหมวดหมู่"""
    expense = summary.get("total_expense", 0.0)
    income = summary.get("total_income", 0.0)
    balance = summary.get("balance", 0.0)
    balance_color = "#059669" if balance >= 0 else "#DC2626"

    cat_rows = []
    top_cats = summary.get("category_breakdown", [])[:4]
    if top_cats:
        for cat in top_cats:
            cat_rows.append({
                "type": "box",
                "layout": "horizontal",
                "contents": [
                    {"type": "text", "text": cat["category"], "size": "xs", "color": "#334155", "flex": 4},
                    {"type": "text", "text": f"฿{cat['amount']:,.2f}", "size": "xs", "color": "#0F172A", "weight": "bold", "flex": 3, "align": "end"},
                    {"type": "text", "text": f"{cat['percentage']}%", "size": "xxs", "color": "#64748B", "flex": 2, "align": "end"}
                ]
            })
    else:
        cat_rows.append({
            "type": "text",
            "text": "ยังไม่มีรายการใช้จ่ายในช่วงนี้",
            "size": "xs",
            "color": "#94A3B8",
            "align": "center"
        })

    bubble = {
        "type": "bubble",
        "size": "mega",
        "header": {
            "type": "box",
            "layout": "vertical",
            "backgroundColor": "#1E293B",
            "paddingAll": "18px",
            "contents": [
                {
                    "type": "text",
                    "text": title,
                    "weight": "bold",
                    "color": "#FFFFFF",
                    "size": "lg"
                },
                {
                    "type": "text",
                    "text": "ภาพรวมการเงินและการใช้จ่ายของคุณ",
                    "color": "#94A3B8",
                    "size": "xs",
                    "margin": "xs"
                }
            ]
        },
        "body": {
            "type": "box",
            "layout": "vertical",
            "spacing": "md",
            "paddingAll": "16px",
            "contents": [
                {
                    "type": "box",
                    "layout": "horizontal",
                    "contents": [
                        {
                            "type": "box",
                            "layout": "vertical",
                            "flex": 1,
                            "contents": [
                                {"type": "text", "text": "รายจ่ายรวม", "size": "xs", "color": "#64748B"},
                                {"type": "text", "text": f"฿{expense:,.2f}", "size": "md", "color": "#DC2626", "weight": "bold"}
                            ]
                        },
                        {
                            "type": "box",
                            "layout": "vertical",
                            "flex": 1,
                            "contents": [
                                {"type": "text", "text": "รายรับรวม", "size": "xs", "color": "#64748B"},
                                {"type": "text", "text": f"฿{income:,.2f}", "size": "md", "color": "#059669", "weight": "bold"}
                            ]
                        }
                    ]
                },
                {
                    "type": "box",
                    "layout": "horizontal",
                    "paddingTop": "4px",
                    "contents": [
                        {"type": "text", "text": "คงเหลือสุทธิ:", "size": "sm", "color": "#475569"},
                        {"type": "text", "text": f"฿{balance:,.2f}", "size": "sm", "color": balance_color, "weight": "bold", "align": "end"}
                    ]
                },
                {"type": "separator"},
                {
                    "type": "text",
                    "text": "หมวดหมู่ค่าใช้จ่ายสูงสุด",
                    "size": "xs",
                    "weight": "bold",
                    "color": "#64748B"
                },
                {
                    "type": "box",
                    "layout": "vertical",
                    "spacing": "sm",
                    "contents": cat_rows
                }
            ]
        },
        "footer": {
            "type": "box",
            "layout": "vertical",
            "paddingAll": "14px",
            "contents": [
                {
                    "type": "button",
                    "style": "primary",
                    "height": "sm",
                    "color": "#4F46E5",
                    "action": {
                        "type": "uri",
                        "label": "📊 ดูกราฟใน Dashboard",
                        "uri": dashboard_url
                    }
                }
            ]
        }
    }
    return FlexContainer.from_dict(bubble)

def create_weekly_push_flex(weekly_data: Dict[str, Any], dashboard_url: str) -> FlexContainer:
    """สร้าง LINE Flex Message สำหรับแจ้งเตือนสรุปสัปดาห์ทุกวันจันทร์ 8 โมงเช้า"""
    summary = weekly_data.get("summary", {})
    expense = summary.get("total_expense", 0.0)
    income = summary.get("total_income", 0.0)
    period_text = weekly_data.get("period_text", "")
    diff_pct = weekly_data.get("diff_pct", 0.0)
    diff_amount = weekly_data.get("diff_amount", 0.0)

    # เทียบสัปดาห์ก่อน
    if diff_amount > 0:
        compare_text = f"🔺 ใช้เพิ่มขึ้น +{abs(diff_pct):.1f}% (+฿{diff_amount:,.0f})"
        compare_color = "#DC2626"
    elif diff_amount < 0:
        compare_text = f"🔻 ประหยัดได้ -{abs(diff_pct):.1f}% (-฿{abs(diff_amount):,.0f})"
        compare_color = "#059669"
    else:
        compare_text = "➖ ค่าใช้จ่ายใกล้เคียงกับสัปดาห์ก่อน"
        compare_color = "#64748B"

    top_cat_rows = []
    top_cats = weekly_data.get("top_categories", [])
    if top_cats:
        for idx, cat in enumerate(top_cats, 1):
            top_cat_rows.append({
                "type": "box",
                "layout": "horizontal",
                "contents": [
                    {"type": "text", "text": f"{idx}. {cat['category']}", "size": "xs", "color": "#334155", "flex": 5},
                    {"type": "text", "text": f"฿{cat['amount']:,.2f}", "size": "xs", "color": "#0F172A", "weight": "bold", "flex": 3, "align": "end"},
                    {"type": "text", "text": f"{cat['percentage']}%", "size": "xxs", "color": "#64748B", "flex": 2, "align": "end"}
                ]
            })
    else:
        top_cat_rows.append({
            "type": "text",
            "text": "ไม่มีรายการค่าใช้จ่ายในสัปดาห์ที่ผ่านมา",
            "size": "xs",
            "color": "#94A3B8",
            "align": "center"
        })

    bubble = {
        "type": "bubble",
        "size": "mega",
        "header": {
            "type": "box",
            "layout": "vertical",
            "backgroundColor": "#312E81",
            "paddingAll": "18px",
            "contents": [
                {
                    "type": "box",
                    "layout": "horizontal",
                    "contents": [
                        {
                            "type": "text",
                            "text": "☀️ สรุปรายจ่ายสัปดาห์ที่ผ่านมา",
                            "weight": "bold",
                            "color": "#FCD34D",
                            "size": "sm"
                        },
                        {
                            "type": "text",
                            "text": "จันทร์ 08:00",
                            "size": "xxs",
                            "color": "#C7D2FE",
                            "align": "end"
                        }
                    ]
                },
                {
                    "type": "text",
                    "text": period_text,
                    "size": "xxs",
                    "color": "#E0E7FF",
                    "margin": "xs"
                },
                {
                    "type": "text",
                    "text": f"฿{expense:,.2f}",
                    "weight": "bold",
                    "size": "3xl",
                    "color": "#FFFFFF",
                    "margin": "md"
                },
                {
                    "type": "text",
                    "text": compare_text,
                    "size": "xs",
                    "color": compare_color,
                    "weight": "bold",
                    "margin": "sm"
                }
            ]
        },
        "body": {
            "type": "box",
            "layout": "vertical",
            "spacing": "md",
            "paddingAll": "16px",
            "contents": [
                {
                    "type": "box",
                    "layout": "horizontal",
                    "contents": [
                        {"type": "text", "text": "รายรับทั้งสัปดาห์:", "size": "xs", "color": "#64748B"},
                        {"type": "text", "text": f"+฿{income:,.2f}", "size": "xs", "color": "#059669", "weight": "bold", "align": "end"}
                    ]
                },
                {"type": "separator"},
                {
                    "type": "text",
                    "text": "หมวดที่ใช้จ่ายมากที่สุด 3 อันดับแรก",
                    "size": "xs",
                    "weight": "bold",
                    "color": "#475569"
                },
                {
                    "type": "box",
                    "layout": "vertical",
                    "spacing": "sm",
                    "contents": top_cat_rows
                }
            ]
        },
        "footer": {
            "type": "box",
            "layout": "vertical",
            "paddingAll": "14px",
            "contents": [
                {
                    "type": "button",
                    "style": "primary",
                    "height": "sm",
                    "color": "#4F46E5",
                    "action": {
                        "type": "uri",
                        "label": "📊 เปิดดู Dashboard สรุปเต็ม",
                        "uri": dashboard_url
                    }
                }
            ]
        }
    }
    return FlexContainer.from_dict(bubble)

async def reply_message(reply_token: str, messages: List[Any]):
    """ส่งข้อความตอบกลับผ่าน LINE Messaging API"""
    with ApiClient(configuration) as api_client:
        line_bot_api = MessagingApi(api_client)
        line_bot_api.reply_message(
            ReplyMessageRequest(
                reply_token=reply_token,
                messages=messages
            )
        )

async def push_message(to_user_id: str, messages: List[Any]):
    """ส่ง Push Message หาผู้ใช้"""
    with ApiClient(configuration) as api_client:
        line_bot_api = MessagingApi(api_client)
        line_bot_api.push_message(
            PushMessageRequest(
                to=to_user_id,
                messages=messages
            )
        )

async def download_line_image(message_id: str) -> bytes:
    """ดาวน์โหลดภาพจาก LINE Content API"""
    with ApiClient(configuration) as api_client:
        blob_api = MessagingApiBlob(api_client)
        content = blob_api.get_message_content(message_id)
        return content

async def handle_line_event(event: Any, session: AsyncSession, base_url: str):
    """ฟังก์ชันหลักสำหรับจัดส่งและจัดการ Event ต่างๆ ของ LINE Webhook"""
    tz = ZoneInfo(settings.TIMEZONE)
    current_time = datetime.now(tz)
    user_id = getattr(event.source, "user_id", "unknown_user")
    dashboard_url = f"{base_url}/dashboard"

    # ========================================================
    # 1. ข้อความ Text
    # ========================================================
    if isinstance(event, MessageEvent) and isinstance(event.message, TextMessageContent):
        text = event.message.text.strip()
        lower_text = text.lower()

        # คำสั่งลัดดูสรุป / Dashboard
        if text in ["สรุป", "สรุปวันนี้", "วันนี้"]:
            start_dt = datetime.combine(current_time.date(), time.min, tzinfo=tz)
            end_dt = datetime.combine(current_time.date(), time.max, tzinfo=tz)
            summary = await expense_service.get_summary(session, user_id=user_id, start_date=start_dt, end_date=end_dt)
            flex = create_summary_flex(f"📊 สรุปยอด วันนี้ ({current_time.strftime('%d/%m/%Y')})", summary, dashboard_url)
            await reply_message(event.reply_token, [FlexMessage(alt_text="สรุปยอดรายวัน", contents=flex)])
            return

        if text in ["สรุปสัปดาห์นี้", "สัปดาห์นี้", "สัปดาห์"]:
            monday = current_time.date() - timedelta(days=current_time.weekday())
            start_dt = datetime.combine(monday, time.min, tzinfo=tz)
            end_dt = datetime.combine(current_time.date(), time.max, tzinfo=tz)
            summary = await expense_service.get_summary(session, user_id=user_id, start_date=start_dt, end_date=end_dt)
            flex = create_summary_flex("📊 สรุปยอด สัปดาห์นี้", summary, dashboard_url)
            await reply_message(event.reply_token, [FlexMessage(alt_text="สรุปยอดสัปดาห์นี้", contents=flex)])
            return

        if text in ["สรุปเดือนนี้", "เดือนนี้", "เดือน"]:
            start_dt = datetime(current_time.year, current_time.month, 1, tzinfo=tz)
            summary = await expense_service.get_summary(session, user_id=user_id, start_date=start_dt, end_date=current_time)
            flex = create_summary_flex(f"📊 สรุปยอด เดือนนี้ ({current_time.strftime('%m/%Y')})", summary, dashboard_url)
            await reply_message(event.reply_token, [FlexMessage(alt_text="สรุปยอดเดือนนี้", contents=flex)])
            return

        if lower_text in ["dashboard", "แดชบอร์ด", "เว็บ"]:
            msg = TextMessage(
                text=f"📊 คุณสามารถเปิดดู Web Dashboard สรุปภาพรวมและสถิติการเงินได้ที่ลิงก์นี้ครับ:\n\n🔗 {dashboard_url}"
            )
            await reply_message(event.reply_token, [msg])
            return

        if lower_text in ["help", "ช่วยเหลือ", "วิธีใช้"]:
            help_text = (
                "💡 วิธีใช้งาน Money Tracker Bot:\n\n"
                "1️⃣ บันทึกด้วยข้อความ: พิมพ์ได้ตามธรรมชาติ เช่น\n"
                "   • ข้าวเที่ยง 65\n"
                "   • เติมน้ำมัน 800\n"
                "   • ค่าเน็ต 599 บัตรเครดิต\n"
                "   • เงินเดือนออก 35,000\n\n"
                "2️⃣ บันทึกด้วยรูปสลิป: ส่งรูปสลิปโอนเงินเข้ามาได้เลย ระบบจะอ่านยอดเงิน ร้านค้า และกันสลิปซ้ำให้อัตโนมัติ!\n\n"
                "3️⃣ ดูสรุปยอด: พิมพ์ 'สรุปวันนี้', 'สัปดาห์นี้', 'เดือนนี้' หรือ 'dashboard'"
            )
            await reply_message(event.reply_token, [TextMessage(text=help_text)])
            return

        # ถ้าไม่ใช่คำสั่งลัด ให้ AI วิเคราะห์ข้อความ
        ai_res = await ai_service.parse_text_transaction(text, current_time=current_time)

        if ai_res.get("is_transaction") and ai_res.get("amount", 0) > 0:
            tx_data = {
                "user_id": user_id,
                "type": ai_res.get("type", "expense"),
                "category": ai_res.get("category", "อื่นๆ"),
                "amount": float(ai_res.get("amount", 0)),
                "note": ai_res.get("note", text),
                "payment_method": ai_res.get("payment_method", "โอนเงิน"),
                "transaction_datetime": ai_res.get("transaction_datetime"),
                "source": "text"
            }
            tx = await expense_service.create_transaction(session, tx_data)
            flex = create_transaction_success_flex(tx, dashboard_url)
            await reply_message(event.reply_token, [FlexMessage(alt_text=f"บันทึก {tx.category} ฿{tx.amount:,.2f}", contents=flex)])
            return

        elif ai_res.get("intent") == "summary":
            # AI วิเคราะห์ว่าผู้ใช้ต้องการดูสรุป
            period = ai_res.get("period", "today")
            if period == "month":
                start_dt = datetime(current_time.year, current_time.month, 1, tzinfo=tz)
                summary = await expense_service.get_summary(session, user_id=user_id, start_date=start_dt, end_date=current_time)
                title = "📊 สรุปยอด เดือนนี้"
            elif period == "week":
                monday = current_time.date() - timedelta(days=current_time.weekday())
                start_dt = datetime.combine(monday, time.min, tzinfo=tz)
                summary = await expense_service.get_summary(session, user_id=user_id, start_date=start_dt, end_date=current_time)
                title = "📊 สรุปยอด สัปดาห์นี้"
            else:
                start_dt = datetime.combine(current_time.date(), time.min, tzinfo=tz)
                summary = await expense_service.get_summary(session, user_id=user_id, start_date=start_dt, end_date=current_time)
                title = "📊 สรุปยอด วันนี้"

            flex = create_summary_flex(title, summary, dashboard_url)
            await reply_message(event.reply_token, [FlexMessage(alt_text=title, contents=flex)])
            return
        else:
            # ตอบข้อความปกติจาก AI หรือแจ้งเตือน
            reply_msg = ai_res.get("reply_message") or "รับทราบครับ หากต้องการบันทึกรายรับหรือรายจ่าย สามารถพิมพ์จำนวนเงิน เช่น 'กินข้าว 60' หรือส่งรูปสลิปเข้ามาได้เลยครับ"
            await reply_message(event.reply_token, [TextMessage(text=reply_msg)])
            return

    # ========================================================
    # 2. รูปภาพสลิปโอนเงิน (Image OCR)
    # ========================================================
    elif isinstance(event, MessageEvent) and isinstance(event.message, ImageMessageContent):
        msg_id = event.message.id
        image_bytes = await download_line_image(msg_id)

        # บันทึกไฟล์ภาพสลิปลง disk
        file_name = f"slip_{msg_id}_{int(current_time.timestamp())}.jpg"
        file_path = os.path.join(settings.SLIP_STORAGE_DIR, file_name)
        with open(file_path, "wb") as f:
            f.write(image_bytes)
        
        slip_web_url = f"{base_url}/static/slips/{file_name}"

        # สกัดข้อมูลจากสลิปด้วย AI
        slip_info = await ai_service.parse_slip_image(image_bytes, current_time=current_time)

        if not slip_info.get("is_valid_slip"):
            await reply_message(event.reply_token, [
                TextMessage(text="📷 ขออภัยครับ รูปนี้อาจไม่ใช่สลิปโอนเงินของธนาคาร หรือภาพไม่ชัดเจน กรุณาลองส่งรูปใหม่อีกครั้ง หรือพิมพ์บันทึกเป็นข้อความแทนได้ครับ")
            ])
            return

        slip_ref = slip_info.get("slip_ref")

        # ตรวจสอบสลิปซ้ำ
        if slip_ref:
            duplicate = await expense_service.check_duplicate_slip(session, slip_ref)
            if duplicate:
                dup_flex = create_duplicate_slip_flex(duplicate, dashboard_url)
                await reply_message(event.reply_token, [
                    FlexMessage(alt_text="สลิปนี้ถูกบันทึกไปแล้ว", contents=dup_flex)
                ])
                return

        # บันทึกรายการใหม่จากสลิป
        tx_data = {
            "user_id": user_id,
            "type": slip_info.get("type", "expense"),
            "category": slip_info.get("category", "อื่นๆ"),
            "amount": float(slip_info.get("amount", 0.0)),
            "note": slip_info.get("note") or f"โอนเงินให้ {slip_info.get('receiver_name', '')}".strip(),
            "payment_method": "โอนเงิน",
            "transaction_datetime": slip_info.get("transaction_datetime"),
            "slip_url": slip_web_url,
            "slip_ref": slip_ref,
            "bank_name": slip_info.get("bank_name"),
            "source": "slip"
        }
        tx = await expense_service.create_transaction(session, tx_data)
        flex = create_transaction_success_flex(tx, dashboard_url)
        await reply_message(event.reply_token, [
            FlexMessage(alt_text=f"บันทึกสลิป {tx.category} ฿{tx.amount:,.2f} เรียบร้อย", contents=flex)
        ])
        return

    # ========================================================
    # 3. Postback Events (ปุ่มกดใน Flex Message)
    # ========================================================
    elif isinstance(event, PostbackEvent):
        data_str = event.postback.data
        params = dict(param.split("=") for param in data_str.split("&") if "=" in param)
        action = params.get("action")

        if action == "delete_tx":
            tx_id = int(params.get("tx_id", 0))
            success = await expense_service.delete_transaction(session, tx_id)
            if success:
                await reply_message(event.reply_token, [
                    TextMessage(text=f"🗑️ ลบรายการรหัส #{tx_id} เรียบร้อยแล้วครับ")
                ])
            else:
                await reply_message(event.reply_token, [
                    TextMessage(text="⚠️ ไม่พบรายการนี้ หรืออาจถูกลบไปแล้ว")
                ])
            return

        elif action == "change_cat_menu":
            tx_id = params.get("tx_id")
            # ส่ง Quick Reply ให้เลือกหมวดหมู่ใหม่
            items = []
            for cat in DEFAULT_EXPENSE_CATEGORIES[:8]:
                items.append(
                    QuickReplyItem(
                        action=PostbackAction(
                            label=cat[:20],
                            data=f"action=set_cat&tx_id={tx_id}&cat={cat}",
                            display_text=f"เปลี่ยนเป็น: {cat}"
                        )
                    )
                )
            quick_reply = QuickReply(items=items)
            msg = TextMessage(
                text="🏷️ กรุณาเลือกหมวดหมู่ใหม่ที่ต้องการเปลี่ยน:",
                quick_reply=quick_reply
            )
            await reply_message(event.reply_token, [msg])
            return

        elif action == "set_cat":
            tx_id = int(params.get("tx_id", 0))
            new_cat = params.get("cat", "อื่นๆ")
            updated_tx = await expense_service.update_transaction_category(session, tx_id, new_cat)
            if updated_tx:
                await reply_message(event.reply_token, [
                    TextMessage(text=f"✅ เปลี่ยนหมวดหมู่ของรายการ #{tx_id} เป็น '{new_cat}' เรียบร้อยแล้วครับ")
                ])
            else:
                await reply_message(event.reply_token, [
                    TextMessage(text="⚠️ ไม่สามารถอัปเดตรายการได้")
                ])
            return
