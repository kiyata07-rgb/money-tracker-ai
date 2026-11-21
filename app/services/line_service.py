import os
import re
import json
import asyncio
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
    PostbackAction,
    RichMenuRequest,
    RichMenuSize,
    RichMenuArea,
    RichMenuBounds,
    URIAction,
    MessageAction
)
from linebot.v3.webhooks import (
    MessageEvent,
    TextMessageContent,
    ImageMessageContent,
    AudioMessageContent,
    PostbackEvent,
    FollowEvent
)
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models import Transaction, DEFAULT_EXPENSE_CATEGORIES, DEFAULT_INCOME_CATEGORIES
from app.services import ai_service, expense_service, notification_service, user_service

logger = logging.getLogger("money_tracker.line")

# Configuration สำหรับ LINE Messaging API
configuration = Configuration(access_token=settings.LINE_CHANNEL_ACCESS_TOKEN)
parser = WebhookParser(settings.LINE_CHANNEL_SECRET)

# พจนานุกรมเก็บสถานะผู้ใช้ที่กดปุ่ม "แนบรูปสลิป" เพื่อรอรับรูปภาพสลิปมาผูกกับ Transaction ID
user_pending_attach_slip: Dict[str, int] = {}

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

def create_transaction_success_flex(
    tx: Transaction,
    dashboard_url: str,
    financial_status: Optional[Dict[str, Any]] = None
) -> FlexContainer:
    """สร้าง LINE Flex Message ยืนยันการบันทึกรายการ พร้อมแสดงยอดคงเหลือและงบประมาณ"""
    is_income = tx.type == "income"
    header_color = "#10B981" if is_income else "#EF4444"
    type_badge = "รายรับ (+)" if is_income else "รายจ่าย (-)"
    amount_sign = "+" if is_income else "-"
    amount_color = "#059669" if is_income else "#DC2626"
    
    if tx.source == "slip":
        source_icon = "🧾 จากสลิปโอนเงิน"
    elif tx.source in ("bank_notification", "notification"):
        source_icon = "🔔 แจ้งเตือนมือถือ (Auto)"
    elif tx.source == "email":
        source_icon = "📧 จากอีเมล (Auto)"
    elif tx.source == "voice":
        source_icon = "🎙️ จากเสียง"
    else:
        source_icon = "💬 จากข้อความ"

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

    # แสดงยอดเงินคงเหลือและงบประมาณหลังจากทำรายการ (ตามที่ผู้ใช้ร้องขอ)
    if financial_status:
        monthly_bal = financial_status.get("monthly_balance", 0.0)
        budget_rem = financial_status.get("budget_remaining", 0.0)
        bal_color = "#059669" if monthly_bal >= 0 else "#DC2626"
        budget_color = "#0284C7" if budget_rem > 0 else "#DC2626"

        body_rows.extend([
            {"type": "separator", "margin": "md", "color": "#E2E8F0"},
            {
                "type": "box",
                "layout": "vertical",
                "margin": "md",
                "backgroundColor": "#F8FAFC",
                "cornerRadius": "8px",
                "paddingAll": "10px",
                "contents": [
                    {
                        "type": "box",
                        "layout": "horizontal",
                        "contents": [
                            {"type": "text", "text": "💰 ยอดคงเหลือเดือนนี้", "size": "xs", "color": "#475569", "flex": 5},
                            {"type": "text", "text": f"฿{monthly_bal:,.2f}", "size": "xs", "color": bal_color, "weight": "bold", "flex": 5, "align": "end"}
                        ]
                    },
                    {
                        "type": "box",
                        "layout": "horizontal",
                        "margin": "xs",
                        "contents": [
                            {"type": "text", "text": "🎯 งบประมาณคงเหลือ", "size": "xs", "color": "#475569", "flex": 5},
                            {"type": "text", "text": f"฿{budget_rem:,.2f}", "size": "xs", "color": budget_color, "weight": "bold", "flex": 5, "align": "end"}
                        ]
                    }
                ]
            }
        ])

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
                                "label": "✏️ แก้ไขข้อมูล",
                                "data": f"action=edit_tx_menu&tx_id={tx.id}"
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

def create_multi_transaction_success_flex(
    saved_txs: List[Transaction],
    dashboard_url: str,
    financial_status: Optional[Dict[str, Any]] = None
) -> FlexContainer:
    """สร้าง LINE Flex Message ยืนยันการบันทึกรายการแบบเป็นลิสต์หลายรายการในข้อความเดียว"""
    total_amount = sum(t.amount for t in saved_txs)
    tz = ZoneInfo(settings.TIMEZONE)
    current_time_str = datetime.now(tz).strftime("%d/%m/%Y %H:%M น.")

    body_rows = []
    for i, tx in enumerate(saved_txs[:8]):
        is_income = tx.type == "income"
        sign = "+" if is_income else "-"
        amt_color = "#059669" if is_income else "#DC2626"
        note_str = tx.note or tx.category
        if len(note_str) > 20:
            note_str = note_str[:19] + "…"

        body_rows.append({
            "type": "box",
            "layout": "horizontal",
            "margin": "sm",
            "contents": [
                {"type": "text", "text": f"{i+1}. {note_str}", "size": "xs", "color": "#0F172A", "weight": "bold", "flex": 5, "wrap": True},
                {"type": "text", "text": tx.category, "size": "xxs", "color": "#64748B", "flex": 3, "align": "center"},
                {"type": "text", "text": f"{sign}฿{tx.amount:,.2f}", "size": "xs", "color": amt_color, "weight": "bold", "flex": 4, "align": "end"}
            ]
        })

    if len(saved_txs) > 8:
        body_rows.append({
            "type": "text",
            "text": f"+ อีก {len(saved_txs) - 8} รายการ (ดูทั้งหมดบนเว็บ)",
            "size": "xxs",
            "color": "#94A3B8",
            "align": "center",
            "margin": "sm"
        })

    if financial_status:
        monthly_bal = financial_status.get("monthly_balance", 0.0)
        budget_rem = financial_status.get("budget_remaining", 0.0)
        bal_color = "#059669" if monthly_bal >= 0 else "#DC2626"
        budget_color = "#0284C7" if budget_rem > 0 else "#DC2626"

        body_rows.extend([
            {"type": "separator", "margin": "md", "color": "#E2E8F0"},
            {
                "type": "box",
                "layout": "horizontal",
                "margin": "sm",
                "contents": [
                    {"type": "text", "text": "💰 เงินคงเหลือเดือนนี้", "size": "xxs", "color": "#64748B", "flex": 5},
                    {"type": "text", "text": f"฿{monthly_bal:,.2f}", "size": "xxs", "color": bal_color, "weight": "bold", "flex": 5, "align": "end"}
                ]
            },
            {
                "type": "box",
                "layout": "horizontal",
                "margin": "xs",
                "contents": [
                    {"type": "text", "text": "🎯 งบประมาณคงเหลือ", "size": "xxs", "color": "#64748B", "flex": 5},
                    {"type": "text", "text": f"฿{budget_rem:,.2f}", "size": "xxs", "color": budget_color, "weight": "bold", "flex": 5, "align": "end"}
                ]
            }
        ])

    bubble = {
        "type": "bubble",
        "size": "mega",
        "header": {
            "type": "box",
            "layout": "vertical",
            "backgroundColor": "#0F172A",
            "paddingAll": "16px",
            "contents": [
                {
                    "type": "box",
                    "layout": "horizontal",
                    "contents": [
                        {"type": "text", "text": "📝 จดบันทึกรายการ (List)", "size": "xxs", "color": "#38BDF8", "weight": "bold", "flex": 7},
                        {"type": "text", "text": current_time_str, "size": "xxs", "color": "#94A3B8", "flex": 5, "align": "end"}
                    ]
                },
                {
                    "type": "text",
                    "text": f"บันทึกสำเร็จ {len(saved_txs)} รายการ",
                    "size": "md",
                    "color": "#FFFFFF",
                    "weight": "bold",
                    "margin": "xs"
                },
                {
                    "type": "text",
                    "text": f"-฿{total_amount:,.2f}",
                    "weight": "bold",
                    "size": "xxl",
                    "color": "#F87171",
                    "margin": "xs"
                }
            ]
        },
        "body": {
            "type": "box",
            "layout": "vertical",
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
                                "label": "✏️ แก้ไขล่าสุด",
                                "data": f"action=edit_tx_menu&tx_id={saved_txs[-1].id}"
                            }
                        },
                        {
                            "type": "button",
                            "style": "secondary",
                            "height": "sm",
                            "color": "#FEE2E2",
                            "action": {
                                "type": "postback",
                                "label": "🗑️ ลบล่าสุด",
                                "data": f"action=delete_tx&tx_id={saved_txs[-1].id}"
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

def create_wallets_flex(wallets: Dict[str, Any], dashboard_url: str) -> FlexContainer:
    """สร้าง LINE Flex Message แสดงสถานะกระเป๋าเงิน (เงินสด & เงินในบัญชี)"""
    cash_bal = float(wallets.get("cash_balance", 0.0))
    bank_bal = float(wallets.get("bank_balance", 0.0))
    total_bal = float(wallets.get("total_balance", 0.0))

    cash_color = "#059669" if cash_bal >= 0 else "#DC2626"
    bank_color = "#2563EB" if bank_bal >= 0 else "#DC2626"

    bubble = {
        "type": "bubble",
        "size": "mega",
        "header": {
            "type": "box",
            "layout": "vertical",
            "backgroundColor": "#0F172A",
            "paddingAll": "18px",
            "contents": [
                {
                    "type": "box",
                    "layout": "horizontal",
                    "contents": [
                        {
                            "type": "text",
                            "text": "👛 กระเป๋าเงินของคุณ",
                            "weight": "bold",
                            "color": "#38BDF8",
                            "size": "md"
                        },
                        {
                            "type": "text",
                            "text": "เงินสด & ในบัญชี",
                            "size": "xs",
                            "color": "#94A3B8",
                            "align": "end"
                        }
                    ]
                },
                {
                    "type": "text",
                    "text": f"฿{total_bal:,.2f}",
                    "weight": "bold",
                    "size": "3xl",
                    "color": "#FFFFFF",
                    "margin": "md"
                },
                {
                    "type": "text",
                    "text": "ยอดเงินคงเหลือสะสมสุทธิทั้งหมด (เงินสด + ในบัญชี)",
                    "size": "xxs",
                    "color": "#94A3B8"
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
                    "layout": "vertical",
                    "backgroundColor": "#F0FDF4",
                    "cornerRadius": "10px",
                    "paddingAll": "12px",
                    "borderColor": "#BBF7D0",
                    "borderWidth": "1px",
                    "contents": [
                        {
                            "type": "box",
                            "layout": "horizontal",
                            "contents": [
                                {"type": "text", "text": "💵 กระเป๋าเงินสด", "size": "sm", "weight": "bold", "color": "#166534", "flex": 6},
                                {"type": "text", "text": f"฿{cash_bal:,.2f}", "size": "sm", "weight": "bold", "color": cash_color, "flex": 6, "align": "end"}
                            ]
                        },
                        {
                            "type": "box",
                            "layout": "horizontal",
                            "margin": "xs",
                            "contents": [
                                {"type": "text", "text": "เงินสดติดตัว / ค่าใช้จ่ายเงินสด", "size": "xxs", "color": "#15803D"}
                            ]
                        }
                    ]
                },
                {
                    "type": "box",
                    "layout": "vertical",
                    "backgroundColor": "#EFF6FF",
                    "cornerRadius": "10px",
                    "paddingAll": "12px",
                    "borderColor": "#BFDBFE",
                    "borderWidth": "1px",
                    "contents": [
                        {
                            "type": "box",
                            "layout": "horizontal",
                            "contents": [
                                {"type": "text", "text": "🏦 บัญชีธนาคาร", "size": "sm", "weight": "bold", "color": "#1E40AF", "flex": 6},
                                {"type": "text", "text": f"฿{bank_bal:,.2f}", "size": "sm", "weight": "bold", "color": bank_color, "flex": 6, "align": "end"}
                            ]
                        },
                        {
                            "type": "box",
                            "layout": "horizontal",
                            "margin": "xs",
                            "contents": [
                                {"type": "text", "text": "เงินในบัญชี / โอนเงิน / สลิปโอน", "size": "xxs", "color": "#1D4ED8"}
                            ]
                        }
                    ]
                },
                {
                    "type": "box",
                    "layout": "vertical",
                    "backgroundColor": "#F8FAFC",
                    "cornerRadius": "8px",
                    "paddingAll": "10px",
                    "contents": [
                        {
                            "type": "text",
                            "text": "💡 คำสั่งด่วน:\n• ถอนเงิน: พิมพ์ 'ถอนเงิน 1000' (บัญชี ➡️ สด)\n• ฝากเงิน: พิมพ์ 'ฝากเงินสด 2000' (สด ➡️ บัญชี)\n• ตั้งเงินต้น: พิมพ์ 'เงินสดตั้งต้น 3000' หรือ 'เงินในบัญชีตั้งต้น 25000'",
                            "size": "xxs",
                            "color": "#64748B",
                            "wrap": True
                        }
                    ]
                }
            ]
        },
        "footer": {
            "type": "box",
            "layout": "vertical",
            "spacing": "xs",
            "paddingAll": "12px",
            "contents": [
                {
                    "type": "button",
                    "action": {
                        "type": "uri",
                        "label": "📊 เปิดดูบน Dashboard",
                        "uri": dashboard_url
                    },
                    "style": "primary",
                    "color": "#0284C7",
                    "height": "sm"
                }
            ]
        }
    }
    return FlexContainer.from_dict(bubble)

def create_wallet_transfer_success_flex(
    amount: float,
    from_wallet: str,
    to_wallet: str,
    note: str,
    wallets: Dict[str, Any],
    dashboard_url: str
) -> FlexContainer:
    """สร้าง LINE Flex Message ยืนยันการโอนย้ายเงินระหว่างกระเป๋า (ถอนเงินสด / ฝากเงินสด)"""
    from_text = "🏦 บัญชีธนาคาร" if from_wallet == "bank" else "💵 กระเป๋าเงินสด"
    to_text = "💵 กระเป๋าเงินสด" if to_wallet == "cash" else "🏦 บัญชีธนาคาร"
    action_title = "ถอนเงินสดสำเร็จ 💵" if to_wallet == "cash" else "ฝากเงินสดเข้าบัญชีสำเร็จ 🏦"

    cash_bal = float(wallets.get("cash_balance", 0.0))
    bank_bal = float(wallets.get("bank_balance", 0.0))
    total_bal = float(wallets.get("total_balance", 0.0))

    bubble = {
        "type": "bubble",
        "size": "mega",
        "header": {
            "type": "box",
            "layout": "vertical",
            "backgroundColor": "#0F172A",
            "paddingAll": "16px",
            "contents": [
                {
                    "type": "text",
                    "text": action_title,
                    "weight": "bold",
                    "color": "#38BDF8",
                    "size": "md"
                },
                {
                    "type": "text",
                    "text": f"฿{amount:,.2f}",
                    "weight": "bold",
                    "size": "xxl",
                    "color": "#FFFFFF",
                    "margin": "sm"
                },
                {
                    "type": "text",
                    "text": f"จาก {from_text} ➡️ {to_text}",
                    "size": "xs",
                    "color": "#94A3B8"
                }
            ]
        },
        "body": {
            "type": "box",
            "layout": "vertical",
            "spacing": "sm",
            "paddingAll": "16px",
            "contents": [
                {
                    "type": "box",
                    "layout": "horizontal",
                    "contents": [
                        {"type": "text", "text": "รายละเอียด", "size": "xs", "color": "#64748B", "flex": 4},
                        {"type": "text", "text": note or "-", "size": "xs", "color": "#1E293B", "flex": 8, "align": "end", "wrap": True}
                    ]
                },
                {"type": "separator", "color": "#E2E8F0"},
                {
                    "type": "text",
                    "text": "📊 สถานะกระเป๋าเงินล่าสุด:",
                    "size": "xs",
                    "weight": "bold",
                    "color": "#334155"
                },
                {
                    "type": "box",
                    "layout": "horizontal",
                    "contents": [
                        {"type": "text", "text": "💵 เงินสดคงเหลือ", "size": "xs", "color": "#166534", "flex": 6},
                        {"type": "text", "text": f"฿{cash_bal:,.2f}", "size": "xs", "color": "#166534", "weight": "bold", "flex": 6, "align": "end"}
                    ]
                },
                {
                    "type": "box",
                    "layout": "horizontal",
                    "contents": [
                        {"type": "text", "text": "🏦 ในบัญชีคงเหลือ", "size": "xs", "color": "#1E40AF", "flex": 6},
                        {"type": "text", "text": f"฿{bank_bal:,.2f}", "size": "xs", "color": "#1E40AF", "weight": "bold", "flex": 6, "align": "end"}
                    ]
                },
                {
                    "type": "box",
                    "layout": "horizontal",
                    "contents": [
                        {"type": "text", "text": "💰 ยอดรวมสุทธิ", "size": "xs", "color": "#475569", "flex": 6},
                        {"type": "text", "text": f"฿{total_bal:,.2f}", "size": "xs", "color": "#059669", "weight": "bold", "flex": 6, "align": "end"}
                    ]
                }
            ]
        },
        "footer": {
            "type": "box",
            "layout": "vertical",
            "paddingAll": "10px",
            "contents": [
                {
                    "type": "button",
                    "action": {
                        "type": "uri",
                        "label": "📊 ดูแดชบอร์ด",
                        "uri": dashboard_url
                    },
                    "style": "secondary",
                    "height": "sm"
                }
            ]
        }
    }
    return FlexContainer.from_dict(bubble)

def create_balance_and_budget_flex(status: Dict[str, Any], dashboard_url: str) -> FlexContainer:
    """สร้าง LINE Flex Message แสดงยอดคงเหลือและงบประมาณประจำเดือนอย่างละเอียด"""
    month_year = status.get("month_year", datetime.now().strftime("%Y-%m"))
    parts = month_year.split("-")
    month_display = f"{parts[1]}/{parts[0]}" if len(parts) == 2 else month_year
    period_label = f"รอบ {status['cycle_period']}" if status.get("cycle_period") else f"เดือน {month_display}"

    monthly_income = status.get("monthly_income", 0.0)
    monthly_expense = status.get("monthly_expense", 0.0)
    monthly_bal = status.get("monthly_balance", 0.0)
    total_bal = status.get("total_balance", 0.0)
    cash_bal = status.get("cash_balance")
    bank_bal = status.get("bank_balance")
    budget_amt = status.get("budget_amount", 30000.0)
    actual_exp = status.get("actual_expense", 0.0)
    budget_rem = status.get("budget_remaining", 0.0)
    pct_used = status.get("percentage_used", 0.0)
    is_over = status.get("is_over_budget", False)

    bal_color = "#059669" if monthly_bal >= 0 else "#DC2626"
    total_color = "#059669" if total_bal >= 0 else "#DC2626"
    bar_color = "#EF4444" if is_over else ("#F59E0B" if pct_used >= 80 else "#10B981")
    status_tag = "⚠️ เกินงบ!" if is_over else ("⚡ ใกล้ครบงบ" if pct_used >= 80 else "✅ คุมงบได้ดี")

    bubble = {
        "type": "bubble",
        "size": "mega",
        "header": {
            "type": "box",
            "layout": "vertical",
            "backgroundColor": "#0F172A",
            "paddingAll": "18px",
            "contents": [
                {
                    "type": "box",
                    "layout": "horizontal",
                    "contents": [
                        {
                            "type": "text",
                            "text": "💳 ยอดคงเหลือ & งบประมาณ",
                            "weight": "bold",
                            "color": "#38BDF8",
                            "size": "md"
                        },
                        {
                            "type": "text",
                            "text": period_label,
                            "size": "xs",
                            "color": "#94A3B8",
                            "align": "end"
                        }
                    ]
                },
                {
                    "type": "text",
                    "text": f"฿{monthly_bal:,.2f}",
                    "weight": "bold",
                    "size": "3xl",
                    "color": "#FFFFFF",
                    "margin": "md"
                },
                {
                    "type": "text",
                    "text": "ยอดคงเหลือสุทธิเดือนนี้ (รายรับ - รายจ่าย)",
                    "size": "xxs",
                    "color": "#94A3B8"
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
                                {"type": "text", "text": "รายรับเดือนนี้", "size": "xxs", "color": "#64748B"},
                                {"type": "text", "text": f"+฿{monthly_income:,.2f}", "size": "sm", "color": "#10B981", "weight": "bold"}
                            ]
                        },
                        {
                            "type": "box",
                            "layout": "vertical",
                            "flex": 1,
                            "contents": [
                                {"type": "text", "text": "รายจ่ายเดือนนี้", "size": "xxs", "color": "#64748B"},
                                {"type": "text", "text": f"-฿{monthly_expense:,.2f}", "size": "sm", "color": "#EF4444", "weight": "bold"}
                            ]
                        }
                    ]
                },
                {"type": "separator", "color": "#E2E8F0"},
                {
                    "type": "box",
                    "layout": "horizontal",
                    "contents": [
                        {"type": "text", "text": "ยอดเงินคงเหลือสะสมรวม", "size": "xs", "color": "#64748B", "flex": 6},
                        {"type": "text", "text": f"฿{total_bal:,.2f}", "size": "xs", "color": total_color, "weight": "bold", "flex": 4, "align": "end"}
                    ]
                },
                *(
                    [
                        {
                            "type": "box",
                            "layout": "horizontal",
                            "contents": [
                                {"type": "text", "text": "  💵 เงินสด", "size": "xxs", "color": "#166534", "flex": 6},
                                {"type": "text", "text": f"฿{cash_bal:,.2f}", "size": "xxs", "color": "#166534", "weight": "bold", "flex": 4, "align": "end"}
                            ]
                        },
                        {
                            "type": "box",
                            "layout": "horizontal",
                            "contents": [
                                {"type": "text", "text": "  🏦 ในบัญชี", "size": "xxs", "color": "#1E40AF", "flex": 6},
                                {"type": "text", "text": f"฿{bank_bal:,.2f}", "size": "xxs", "color": "#1E40AF", "weight": "bold", "flex": 4, "align": "end"}
                            ]
                        }
                    ] if cash_bal is not None and bank_bal is not None else []
                ),
                {"type": "separator", "color": "#E2E8F0"},
                {
                    "type": "box",
                    "layout": "vertical",
                    "spacing": "xs",
                    "contents": [
                        {
                            "type": "box",
                            "layout": "horizontal",
                            "contents": [
                                {"type": "text", "text": "🎯 งบประมาณประจำเดือน", "size": "xs", "color": "#334155", "weight": "bold", "flex": 6},
                                {"type": "text", "text": status_tag, "size": "xxs", "color": bar_color, "weight": "bold", "flex": 4, "align": "end"}
                            ]
                        },
                        {
                            "type": "box",
                            "layout": "horizontal",
                            "contents": [
                                {"type": "text", "text": f"ตั้งไว้: ฿{budget_amt:,.2f}", "size": "xxs", "color": "#64748B"},
                                {"type": "text", "text": f"ใช้ไป: ฿{actual_exp:,.2f} ({pct_used}%)", "size": "xxs", "color": "#64748B", "align": "end"}
                            ]
                        },
                        {
                            "type": "box",
                            "layout": "vertical",
                            "height": "6px",
                            "backgroundColor": "#E2E8F0",
                            "cornerRadius": "3px",
                            "margin": "xs",
                            "contents": [
                                {
                                    "type": "box",
                                    "layout": "vertical",
                                    "width": f"{min(100.0, pct_used)}%",
                                    "height": "6px",
                                    "backgroundColor": bar_color,
                                    "cornerRadius": "3px",
                                    "contents": []
                                }
                            ]
                        },
                        {
                            "type": "box",
                            "layout": "horizontal",
                            "margin": "xs",
                            "contents": [
                                {"type": "text", "text": "คงเหลือให้ใช้ได้อีก:", "size": "xs", "color": "#475569", "flex": 5},
                                {"type": "text", "text": f"฿{budget_rem:,.2f}", "size": "sm", "color": bar_color, "weight": "bold", "flex": 5, "align": "end"}
                            ]
                        }
                    ]
                }
            ]
        },
        "footer": {
            "type": "box",
            "layout": "vertical",
            "spacing": "sm",
            "paddingAll": "14px",
            "backgroundColor": "#F8FAFC",
            "contents": [
                {
                    "type": "button",
                    "style": "primary",
                    "height": "sm",
                    "color": "#0284C7",
                    "action": {
                        "type": "uri",
                        "label": "📊 ดูแดชบอร์ดการเงิน",
                        "uri": dashboard_url
                    }
                }
            ]
        }
    }
    return FlexContainer.from_dict(bubble)

def create_budget_status_flex(b_status: Dict[str, Any], dashboard_url: str, period_type: str = "monthly") -> FlexContainer:
    """สร้าง LINE Flex Message แสดงผลการตั้งและติดตามงบประมาณ (ทั้งรายเดือนและรายสัปดาห์)"""
    is_weekly = (period_type == "weekly")
    if is_weekly:
        title_text = "⚡ งบประมาณรายสัปดาห์"
        period_text = b_status.get("week_period_text") or b_status.get("week_key") or "สัปดาห์นี้"
        budget_amt = float(b_status.get("weekly_budget_amount") or 0.0)
    else:
        title_text = "🎯 งบประมาณประจำเดือน"
        period_text = f"เดือน {b_status.get('month_year', datetime.now().strftime('%Y-%m'))}"
        budget_amt = float(b_status.get("budget_amount") or 0.0)

    actual_exp = float(b_status.get("actual_expense") or 0.0)
    budget_rem = float(b_status.get("remaining_amount") or 0.0)
    pct_used = float(b_status.get("percentage_used") or 0.0)
    is_over = b_status.get("is_over_budget", False)
    status_text = b_status.get("status_text", "สถานะปกติ")

    bar_color = "#EF4444" if is_over else ("#F59E0B" if pct_used >= 80 else "#10B981")

    sub_info_rows = []
    if is_weekly and "daily_allowance_remaining" in b_status:
        allowance = float(b_status.get("daily_allowance_remaining") or 0.0)
        days_left = b_status.get("days_remaining_in_week", 1)
        sub_info_rows.append({
            "type": "box",
            "layout": "horizontal",
            "contents": [
                {"type": "text", "text": f"💡 ใช้ได้เฉลี่ยวันละ (เหลืออีก {days_left} วัน):", "size": "xxs", "color": "#64748B", "flex": 7},
                {"type": "text", "text": f"฿{allowance:,.2f}", "size": "xxs", "color": "#0284C7", "weight": "bold", "flex": 4, "align": "end"}
            ]
        })

    bubble = {
        "type": "bubble",
        "size": "mega",
        "header": {
            "type": "box",
            "layout": "vertical",
            "backgroundColor": "#0F172A",
            "paddingAll": "18px",
            "contents": [
                {
                    "type": "box",
                    "layout": "horizontal",
                    "contents": [
                        {
                            "type": "text",
                            "text": title_text,
                            "weight": "bold",
                            "color": "#38BDF8",
                            "size": "md"
                        },
                        {
                            "type": "text",
                            "text": period_text,
                            "size": "xs",
                            "color": "#94A3B8",
                            "align": "end"
                        }
                    ]
                },
                {
                    "type": "text",
                    "text": f"฿{budget_amt:,.2f}",
                    "weight": "bold",
                    "size": "3xl",
                    "color": "#FFFFFF",
                    "margin": "md"
                },
                {
                    "type": "text",
                    "text": f"สถานะ: {status_text}",
                    "size": "xs",
                    "color": bar_color,
                    "weight": "bold"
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
                        {"type": "text", "text": f"ใช้ไปแล้ว: ฿{actual_exp:,.2f} ({pct_used}%)", "size": "xs", "color": "#64748B"},
                        {"type": "text", "text": f"คงเหลือ: ฿{budget_rem:,.2f}", "size": "xs", "color": bar_color, "weight": "bold", "align": "end"}
                    ]
                },
                {
                    "type": "box",
                    "layout": "vertical",
                    "height": "8px",
                    "backgroundColor": "#E2E8F0",
                    "cornerRadius": "4px",
                    "contents": [
                        {
                            "type": "box",
                            "layout": "vertical",
                            "width": f"{min(100.0, pct_used)}%",
                            "height": "8px",
                            "backgroundColor": bar_color,
                            "cornerRadius": "4px",
                            "contents": []
                        }
                    ]
                },
                *sub_info_rows
            ]
        },
        "footer": {
            "type": "box",
            "layout": "vertical",
            "spacing": "sm",
            "paddingAll": "14px",
            "backgroundColor": "#F8FAFC",
            "contents": [
                {
                    "type": "button",
                    "style": "primary",
                    "height": "sm",
                    "color": "#0284C7",
                    "action": {
                        "type": "uri",
                        "label": "📊 ดูแดชบอร์ดงบประมาณ",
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

def create_monthly_wrapup_flex(
    wrapup_data: Dict[str, Any],
    dashboard_url: str,
    report_url: str = ""
) -> FlexContainer:
    """สร้าง LINE Flex Message สรุปปิดงบประจำเดือน พร้อมเกรดวินัยการเงิน และปุ่มเปิด PDF"""
    month_title = wrapup_data.get("month_title", "ประจำเดือน")
    income = wrapup_data.get("total_income", 0.0)
    expense = wrapup_data.get("total_expense", 0.0)
    balance = wrapup_data.get("net_balance", 0.0)
    savings_rate = wrapup_data.get("savings_rate", 0.0)
    tx_count = wrapup_data.get("transaction_count", 0)
    diff_pct = wrapup_data.get("diff_expense_pct", 0.0)
    diff_amt = wrapup_data.get("diff_expense", 0.0)
    grade_badge = wrapup_data.get("grade_badge", "เกรด B")
    grade_desc = wrapup_data.get("grade_desc", "")
    grade_color = wrapup_data.get("grade_color", "#0284C7")
    top_cats = wrapup_data.get("top_categories", [])
    largest = wrapup_data.get("largest_expense")

    bal_color = "#10B981" if balance >= 0 else "#EF4444"
    bal_sign = "+" if balance >= 0 else ""

    if diff_amt > 0:
        compare_text = f"🔺 ใช้เพิ่ม +{abs(diff_pct):.1f}% (+฿{abs(diff_amt):,.0f})"
        compare_color = "#DC2626"
    elif diff_amt < 0:
        compare_text = f"🔻 ประหยัด -{abs(diff_pct):.1f}% (-฿{abs(diff_amt):,.0f})"
        compare_color = "#059669"
    else:
        compare_text = "➖ ใกล้เคียงกับเดือนก่อนหน้า"
        compare_color = "#64748B"

    top_cat_contents = []
    if top_cats:
        for idx, cat in enumerate(top_cats, 1):
            top_cat_contents.append({
                "type": "box",
                "layout": "horizontal",
                "contents": [
                    {"type": "text", "text": f"{idx}. {cat['category']}", "size": "xs", "color": "#334155", "flex": 5},
                    {"type": "text", "text": f"฿{cat['amount']:,.2f}", "size": "xs", "color": "#0F172A", "weight": "bold", "flex": 4, "align": "end"},
                    {"type": "text", "text": f"{cat['percentage']}%", "size": "xxs", "color": "#64748B", "flex": 2, "align": "end"}
                ]
            })
    else:
        top_cat_contents.append({
            "type": "text",
            "text": "ไม่มีรายการรายจ่ายในเดือนนี้",
            "size": "xs",
            "color": "#94A3B8",
            "align": "center"
        })

    body_contents = [
        {
            "type": "box",
            "layout": "vertical",
            "backgroundColor": "#F8FAFC",
            "cornerRadius": "14px",
            "paddingAll": "12px",
            "contents": [
                {
                    "type": "box",
                    "layout": "horizontal",
                    "contents": [
                        {"type": "text", "text": grade_badge, "weight": "bold", "color": grade_color, "size": "sm", "flex": 1},
                        {"type": "text", "text": f"ออมได้ {savings_rate}%", "size": "xs", "color": "#64748B", "align": "end"}
                    ]
                },
                {"type": "text", "text": grade_desc, "size": "xxs", "color": "#64748B", "wrap": True, "margin": "xs"}
            ]
        },
        {
            "type": "box",
            "layout": "vertical",
            "margin": "md",
            "contents": [
                {"type": "text", "text": "ยอดคงเหลือสุทธิ (Net Savings)", "size": "xxs", "color": "#64748B"},
                {"type": "text", "text": f"{bal_sign}฿{balance:,.2f}", "size": "xxl", "weight": "bold", "color": bal_color}
            ]
        },
        {"type": "separator", "margin": "md", "color": "#F1F5F9"},
        {
            "type": "box",
            "layout": "vertical",
            "margin": "md",
            "spacing": "sm",
            "contents": [
                {
                    "type": "box",
                    "layout": "horizontal",
                    "contents": [
                        {"type": "text", "text": "🟢 รายรับรวม", "size": "xs", "color": "#64748B", "flex": 4},
                        {"type": "text", "text": f"+฿{income:,.2f}", "size": "xs", "weight": "bold", "color": "#059669", "flex": 6, "align": "end"}
                    ]
                },
                {
                    "type": "box",
                    "layout": "horizontal",
                    "contents": [
                        {"type": "text", "text": "🔴 รายจ่ายรวม", "size": "xs", "color": "#64748B", "flex": 4},
                        {"type": "text", "text": f"-฿{expense:,.2f}", "size": "xs", "weight": "bold", "color": "#DC2626", "flex": 6, "align": "end"}
                    ]
                },
                {
                    "type": "box",
                    "layout": "horizontal",
                    "contents": [
                        {"type": "text", "text": "📊 เทียบเดือนก่อน", "size": "xs", "color": "#64748B", "flex": 4},
                        {"type": "text", "text": compare_text, "size": "xs", "color": compare_color, "flex": 6, "align": "end"}
                    ]
                },
                {
                    "type": "box",
                    "layout": "horizontal",
                    "contents": [
                        {"type": "text", "text": "📝 บันทึกทั้งหมด", "size": "xs", "color": "#64748B", "flex": 4},
                        {"type": "text", "text": f"{tx_count} รายการ", "size": "xs", "color": "#334155", "flex": 6, "align": "end"}
                    ]
                }
            ]
        },
        {"type": "separator", "margin": "md", "color": "#F1F5F9"},
        {
            "type": "box",
            "layout": "vertical",
            "margin": "md",
            "spacing": "xs",
            "contents": [
                {"type": "text", "text": "🏆 3 หมวดหมู่ที่จ่ายเยอะสุด:", "size": "xs", "weight": "bold", "color": "#1E293B"},
                *top_cat_contents
            ]
        }
    ]

    if largest:
        body_contents.append({"type": "separator", "margin": "md", "color": "#F1F5F9"})
        body_contents.append({
            "type": "box",
            "layout": "vertical",
            "margin": "md",
            "contents": [
                {"type": "text", "text": "⚡ รายการที่จ่ายสูงสุดในเดือน:", "size": "xxs", "color": "#64748B"},
                {
                    "type": "box",
                    "layout": "horizontal",
                    "margin": "xs",
                    "contents": [
                        {"type": "text", "text": f"• {largest.get('category')} ({largest.get('note') or '-'})", "size": "xs", "color": "#0F172A", "flex": 6},
                        {"type": "text", "text": f"฿{largest.get('amount', 0):,.2f}", "size": "xs", "weight": "bold", "color": "#DC2626", "flex": 4, "align": "end"}
                    ]
                }
            ]
        })

    footer_buttons = []
    if report_url:
        footer_buttons.append({
            "type": "button",
            "style": "primary",
            "height": "sm",
            "color": "#2563EB",
            "action": {
                "type": "uri",
                "label": "📄 ดูรายงาน Statement / PDF",
                "uri": report_url
            }
        })
    footer_buttons.append({
        "type": "button",
        "style": "secondary",
        "height": "sm",
        "action": {
            "type": "uri",
            "label": "📊 เปิดดู Dashboard สรุปเต็ม",
            "uri": dashboard_url
        }
    })

    bubble = {
        "type": "bubble",
        "size": "mega",
        "header": {
            "type": "box",
            "layout": "vertical",
            "backgroundColor": "#1E1B4B",
            "paddingAll": "18px",
            "contents": [
                {
                    "type": "box",
                    "layout": "horizontal",
                    "contents": [
                        {"type": "text", "text": "🏆 สรุปปิดงบการเงิน", "weight": "bold", "color": "#FCD34D", "size": "md", "flex": 7},
                        {"type": "text", "text": "Wrap-up", "size": "xs", "color": "#A5B4FC", "align": "end", "flex": 3}
                    ]
                },
                {"type": "text", "text": month_title, "size": "xs", "color": "#E0E7FF", "margin": "xs"}
            ]
        },
        "body": {
            "type": "box",
            "layout": "vertical",
            "paddingAll": "18px",
            "contents": body_contents
        },
        "footer": {
            "type": "box",
            "layout": "vertical",
            "spacing": "sm",
            "paddingAll": "14px",
            "contents": footer_buttons
        }
    }
    return FlexContainer.from_dict(bubble)

def create_bill_split_flex(total_amount: float, num_people: int, per_person: float, note: str, participants: List[str] = None) -> FlexContainer:
    """สร้าง Flex Message สำหรับหารค่าใช้จ่ายกับเพื่อน"""
    part_rows = []
    if participants:
        for p in participants:
            part_rows.append({
                "type": "box",
                "layout": "horizontal",
                "contents": [
                    {"type": "text", "text": f"• {p}", "size": "xs", "color": "#475569", "flex": 3},
                    {"type": "text", "text": f"฿{per_person:,.2f}", "size": "xs", "color": "#2563EB", "weight": "bold", "flex": 2, "align": "end"}
                ]
            })

    bubble = {
        "type": "bubble",
        "size": "mega",
        "header": {
            "type": "box",
            "layout": "vertical",
            "backgroundColor": "#1E293B",
            "paddingAll": "16px",
            "contents": [
                {
                    "type": "text",
                    "text": "👥 สรุปหารค่าใช้จ่าย (Bill Split)",
                    "weight": "bold",
                    "color": "#38BDF8",
                    "size": "sm"
                },
                {
                    "type": "text",
                    "text": note or "ค่าใช้จ่ายร่วมกัน",
                    "size": "xxs",
                    "color": "#94A3B8",
                    "margin": "xs"
                },
                {
                    "type": "text",
                    "text": f"คนละ ฿{per_person:,.2f}",
                    "weight": "bold",
                    "size": "xxl",
                    "color": "#FFFFFF",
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
                        {"type": "text", "text": "ยอดรวมทั้งหมด:", "size": "xs", "color": "#64748B"},
                        {"type": "text", "text": f"฿{total_amount:,.2f}", "size": "xs", "color": "#0F172A", "weight": "bold", "align": "end"}
                    ]
                },
                {
                    "type": "box",
                    "layout": "horizontal",
                    "contents": [
                        {"type": "text", "text": "จำนวนคนหาร:", "size": "xs", "color": "#64748B"},
                        {"type": "text", "text": f"{num_people} คน", "size": "xs", "color": "#0F172A", "weight": "bold", "align": "end"}
                    ]
                },
                {"type": "separator"},
                *(part_rows if part_rows else []),
                {
                    "type": "box",
                    "layout": "vertical",
                    "backgroundColor": "#F8FAFC",
                    "paddingAll": "10px",
                    "cornerRadius": "6px",
                    "contents": [
                        {"type": "text", "text": "💡 ส่งต่อข้อความนี้ให้เพื่อนเพื่อโอนเงินได้เลยครับ", "size": "xxs", "color": "#64748B", "align": "center"}
                    ]
                }
            ]
        }
    }
    return FlexContainer.from_dict(bubble)

def create_savings_goal_flex(goal: Any, deposit_amount: float) -> FlexContainer:
    """สร้าง Flex Message แจ้งเตือนการออมเงินเข้าเป้าหมาย"""
    pct = goal.progress_percentage if hasattr(goal, "progress_percentage") else min(100.0, round(goal.current_amount / goal.target_amount * 100, 1))
    remaining = max(0.0, goal.target_amount - goal.current_amount)

    bubble = {
        "type": "bubble",
        "size": "mega",
        "header": {
            "type": "box",
            "layout": "vertical",
            "backgroundColor": "#0F172A",
            "paddingAll": "16px",
            "contents": [
                {
                    "type": "text",
                    "text": "🎯 ออมเงินสำเร็จ (Savings Goal)",
                    "weight": "bold",
                    "color": "#10B981",
                    "size": "sm"
                },
                {
                    "type": "text",
                    "text": f"เป้าหมาย: {goal.name}",
                    "size": "md",
                    "color": "#FFFFFF",
                    "weight": "bold",
                    "margin": "xs"
                },
                {
                    "type": "text",
                    "text": f"+฿{deposit_amount:,.2f}",
                    "weight": "bold",
                    "size": "xxl",
                    "color": "#34D399",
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
                        {"type": "text", "text": "สะสมแล้ว:", "size": "xs", "color": "#64748B"},
                        {"type": "text", "text": f"฿{goal.current_amount:,.2f}", "size": "xs", "color": "#0F172A", "weight": "bold", "align": "end"}
                    ]
                },
                {
                    "type": "box",
                    "layout": "horizontal",
                    "contents": [
                        {"type": "text", "text": "เป้าหมายทั้งหมด:", "size": "xs", "color": "#64748B"},
                        {"type": "text", "text": f"฿{goal.target_amount:,.2f}", "size": "xs", "color": "#0F172A", "weight": "bold", "align": "end"}
                    ]
                },
                {
                    "type": "box",
                    "layout": "horizontal",
                    "contents": [
                        {"type": "text", "text": "ความคืบหน้า:", "size": "xs", "color": "#64748B"},
                        {"type": "text", "text": f"{pct}%", "size": "xs", "color": "#059669", "weight": "bold", "align": "end"}
                    ]
                },
                {"type": "separator"},
                {
                    "type": "box",
                    "layout": "horizontal",
                    "contents": [
                        {"type": "text", "text": "เหลืออีกเพียง:", "size": "xs", "color": "#64748B"},
                        {"type": "text", "text": f"฿{remaining:,.2f}", "size": "xs", "color": "#EF4444", "weight": "bold", "align": "end"}
                    ]
                }
            ]
        }
    }
    return FlexContainer.from_dict(bubble)

def create_receipt_success_flex(store_name: str, total_amount: float, items: List[Dict[str, Any]], category: str, dashboard_url: str) -> FlexContainer:
    """สร้าง Flex Message บันทึกใบเสร็จร้านค้าพร้อมรายการย่อย"""
    item_rows = []
    for item in items[:5]:  # แสดงสูงสุด 5 รายการแรก
        name = item.get("name", "สินค้า")
        price = float(item.get("price", 0))
        item_rows.append({
            "type": "box",
            "layout": "horizontal",
            "contents": [
                {"type": "text", "text": f"• {name}", "size": "xxs", "color": "#475569", "flex": 3, "wrap": True},
                {"type": "text", "text": f"฿{price:,.2f}", "size": "xxs", "color": "#0F172A", "flex": 2, "align": "end"}
            ]
        })

    bubble = {
        "type": "bubble",
        "size": "mega",
        "header": {
            "type": "box",
            "layout": "vertical",
            "backgroundColor": "#1E293B",
            "paddingAll": "16px",
            "contents": [
                {
                    "type": "text",
                    "text": "🧾 บันทึกใบเสร็จร้านค้าสำเร็จ",
                    "weight": "bold",
                    "color": "#F59E0B",
                    "size": "sm"
                },
                {
                    "type": "text",
                    "text": store_name or "ร้านค้า",
                    "size": "md",
                    "color": "#FFFFFF",
                    "weight": "bold",
                    "margin": "xs"
                },
                {
                    "type": "text",
                    "text": f"-฿{total_amount:,.2f}",
                    "weight": "bold",
                    "size": "xxl",
                    "color": "#F87171",
                    "margin": "sm"
                }
            ]
        },
        "body": {
            "type": "box",
            "layout": "vertical",
            "spacing": "sm",
            "paddingAll": "16px",
            "contents": [
                {
                    "type": "box",
                    "layout": "horizontal",
                    "contents": [
                        {"type": "text", "text": "หมวดหมู่:", "size": "xs", "color": "#64748B"},
                        {"type": "text", "text": category, "size": "xs", "color": "#0F172A", "weight": "bold", "align": "end"}
                    ]
                },
                {"type": "separator"},
                *(item_rows if item_rows else []),
                {
                    "type": "button",
                    "style": "secondary",
                    "height": "sm",
                    "action": {
                        "type": "uri",
                        "label": "📊 ดูประวัติใน Dashboard",
                        "uri": dashboard_url
                    },
                    "margin": "md"
                }
            ]
        }
    }
    return FlexContainer.from_dict(bubble)

def create_batch_slip_summary_flex(
    saved_txs: List[Transaction],
    duplicate_count: int,
    invalid_count: int,
    dashboard_url: str,
    financial_status: Optional[Dict[str, Any]] = None
) -> FlexContainer:
    """สร้าง LINE Flex Message สรุปการบันทึกสลิป/ใบเสร็จหลายใบพร้อมกัน (Batch Slip Summary)"""
    total_amount = sum(tx.amount for tx in saved_txs)
    saved_count = len(saved_txs)
    tz = ZoneInfo(settings.TIMEZONE)
    current_time_str = datetime.now(tz).strftime("%d/%m/%Y %H:%M น.")

    body_contents = []

    # แสดงรายการที่บันทึกสำเร็จ (สูงสุด 6 รายการ)
    if saved_txs:
        body_contents.append({
            "type": "text",
            "text": f"รายการที่บันทึกสำเร็จ ({saved_count} รายการ):",
            "size": "xs",
            "weight": "bold",
            "color": "#64748B",
            "margin": "xs"
        })

        for i, tx in enumerate(saved_txs[:6]):
            short_note = (tx.note or tx.category)
            if len(short_note) > 18:
                short_note = short_note[:17] + "…"
            type_sign = "+" if tx.type == "income" else "-"
            amt_color = "#059669" if tx.type == "income" else "#DC2626"

            body_contents.append({
                "type": "box",
                "layout": "horizontal",
                "margin": "sm",
                "contents": [
                    {"type": "text", "text": f"{i+1}. {tx.category}", "size": "xxs", "color": "#0F172A", "weight": "bold", "flex": 4},
                    {"type": "text", "text": short_note, "size": "xxs", "color": "#64748B", "flex": 5, "wrap": False},
                    {"type": "text", "text": f"{type_sign}฿{tx.amount:,.2f}", "size": "xxs", "color": amt_color, "weight": "bold", "flex": 4, "align": "end"}
                ]
            })

        if saved_count > 6:
            body_contents.append({
                "type": "text",
                "text": f"+ อีก {saved_count - 6} รายการ (ดูทั้งหมดบนเว็บ)",
                "size": "xxs",
                "color": "#94A3B8",
                "margin": "sm",
                "align": "center"
            })

    # กล่องแจ้งเตือนสลิปซ้ำ
    if duplicate_count > 0:
        body_contents.append({
            "type": "box",
            "layout": "horizontal",
            "backgroundColor": "#FEF3C7",
            "cornerRadius": "6px",
            "paddingAll": "8px",
            "margin": "md",
            "contents": [
                {"type": "text", "text": f"⚠️ พบสลิปซ้ำ {duplicate_count} ใบ (ข้ามการบันทึก)", "size": "xxs", "color": "#92400E", "weight": "bold"}
            ]
        })

    # กล่องแจ้งเตือนรูปที่ไม่ใช่สลิป
    if invalid_count > 0:
        body_contents.append({
            "type": "box",
            "layout": "horizontal",
            "backgroundColor": "#F1F5F9",
            "cornerRadius": "6px",
            "paddingAll": "8px",
            "margin": "xs",
            "contents": [
                {"type": "text", "text": f"📷 ภาพไม่ชัดเจน/ไม่ใช่สลิป {invalid_count} รูป", "size": "xxs", "color": "#475569"}
            ]
        })

    # ข้อมูลสถานะการเงินคงเหลือ
    if financial_status:
        monthly_bal = financial_status.get("monthly_balance", 0.0)
        budget_rem = financial_status.get("budget_remaining", 0.0)
        bal_color = "#059669" if monthly_bal >= 0 else "#DC2626"
        budget_color = "#0284C7" if budget_rem > 0 else "#DC2626"

        body_contents.extend([
            {"type": "separator", "margin": "md", "color": "#E2E8F0"},
            {
                "type": "box",
                "layout": "horizontal",
                "margin": "sm",
                "contents": [
                    {"type": "text", "text": "💰 เงินคงเหลือเดือนนี้", "size": "xxs", "color": "#64748B", "flex": 5},
                    {"type": "text", "text": f"฿{monthly_bal:,.2f}", "size": "xxs", "color": bal_color, "weight": "bold", "flex": 5, "align": "end"}
                ]
            },
            {
                "type": "box",
                "layout": "horizontal",
                "margin": "xs",
                "contents": [
                    {"type": "text", "text": "🎯 งบประมาณคงเหลือ", "size": "xxs", "color": "#64748B", "flex": 5},
                    {"type": "text", "text": f"฿{budget_rem:,.2f}", "size": "xxs", "color": budget_color, "weight": "bold", "flex": 5, "align": "end"}
                ]
            }
        ])

    bubble = {
        "type": "bubble",
        "size": "mega",
        "header": {
            "type": "box",
            "layout": "vertical",
            "backgroundColor": "#0F172A",
            "paddingAll": "16px",
            "contents": [
                {
                    "type": "box",
                    "layout": "horizontal",
                    "contents": [
                        {"type": "text", "text": "🧾 BATCH OCR SUMMARY", "size": "xxs", "color": "#38BDF8", "weight": "bold", "flex": 7},
                        {"type": "text", "text": current_time_str, "size": "xxs", "color": "#94A3B8", "flex": 5, "align": "end"}
                    ]
                },
                {
                    "type": "text",
                    "text": f"สแกนสำเร็จ {saved_count} รายการ",
                    "size": "md",
                    "color": "#FFFFFF",
                    "weight": "bold",
                    "margin": "sm"
                },
                {
                    "type": "text",
                    "text": f"-฿{total_amount:,.2f}" if total_amount > 0 else f"฿{total_amount:,.2f}",
                    "weight": "bold",
                    "size": "xxl",
                    "color": "#F87171" if total_amount > 0 else "#34D399",
                    "margin": "xs"
                }
            ]
        },
        "body": {
            "type": "box",
            "layout": "vertical",
            "paddingAll": "16px",
            "contents": body_contents
        },
        "footer": {
            "type": "box",
            "layout": "vertical",
            "spacing": "sm",
            "paddingAll": "14px",
            "contents": [
                {
                    "type": "button",
                    "style": "primary",
                    "height": "sm",
                    "color": "#0284C7",
                    "action": {
                        "type": "uri",
                        "label": "📊 ดูรายการบน Dashboard",
                        "uri": dashboard_url
                    }
                },
                {
                    "type": "button",
                    "style": "secondary",
                    "height": "sm",
                    "action": {
                        "type": "postback",
                        "label": "❌ ยกเลิกรายการล่าสุด",
                        "data": "action=undo_last"
                    }
                }
            ]
        }
    }
    return FlexContainer.from_dict(bubble)
    """สร้าง Flex Message สรุปสถานะงบประมาณรายเดือน"""
    is_over = status.get("is_over_budget", False)
    header_color = "#DC2626" if is_over else "#2563EB"
    badge_text = "⚠️ ใช้งบเกินกำหนดแล้ว!" if is_over else "🎯 สถานะงบประมาณรายเดือน"

    bubble = {
        "type": "bubble",
        "size": "mega",
        "header": {
            "type": "box",
            "layout": "vertical",
            "backgroundColor": header_color,
            "paddingAll": "16px",
            "contents": [
                {
                    "type": "text",
                    "text": badge_text,
                    "weight": "bold",
                    "color": "#FFFFFF",
                    "size": "sm"
                },
                {
                    "type": "text",
                    "text": f"เดือน {status.get('month_year')}",
                    "size": "xxs",
                    "color": "#E0E7FF",
                    "margin": "xs"
                },
                {
                    "type": "text",
                    "text": f"ใช้ไปแล้ว {status.get('percentage_used')}%",
                    "weight": "bold",
                    "size": "xxl",
                    "color": "#FFFFFF",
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
                        {"type": "text", "text": "งบประมาณที่ตั้งไว้:", "size": "xs", "color": "#64748B"},
                        {"type": "text", "text": f"฿{status.get('budget_amount', 0):,.2f}", "size": "xs", "color": "#0F172A", "weight": "bold", "align": "end"}
                    ]
                },
                {
                    "type": "box",
                    "layout": "horizontal",
                    "contents": [
                        {"type": "text", "text": "ใช้จ่ายไปแล้ว:", "size": "xs", "color": "#64748B"},
                        {"type": "text", "text": f"฿{status.get('actual_expense', 0):,.2f}", "size": "xs", "color": "#EF4444", "weight": "bold", "align": "end"}
                    ]
                },
                {
                    "type": "box",
                    "layout": "horizontal",
                    "contents": [
                        {"type": "text", "text": "คงเหลือที่ใช้ได้:", "size": "xs", "color": "#64748B"},
                        {"type": "text", "text": f"฿{status.get('remaining_amount', 0):,.2f}", "size": "xs", "color": "#059669", "weight": "bold", "align": "end"}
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
                    "color": "#2563EB",
                    "action": {
                        "type": "uri",
                        "label": "📊 ดูรายละเอียดใน Dashboard",
                        "uri": dashboard_url
                    }
                }
            ]
        }
    }
    return FlexContainer.from_dict(bubble)

def create_welcome_flex(display_name: str, dashboard_url: str) -> FlexContainer:
    """สร้าง Welcome Flex Message ต้อนรับสมาชิกใหม่ แนะนำฟีเจอร์เด่น 3 ข้อ และปุ่มเข้า Dashboard"""
    bubble = {
        "type": "bubble",
        "size": "mega",
        "header": {
            "type": "box",
            "layout": "vertical",
            "backgroundColor": "#0F172A",
            "paddingAll": "20px",
            "contents": [
                {
                    "type": "text",
                    "text": "🎉 ยินดีต้อนรับสู่ Money Tracker AI",
                    "weight": "bold",
                    "color": "#38BDF8",
                    "size": "md"
                },
                {
                    "type": "text",
                    "text": f"สวัสดีครับคุณ {display_name} บันทึกการเงินง่ายๆ ได้ทันที",
                    "color": "#94A3B8",
                    "size": "xs",
                    "margin": "sm"
                }
            ]
        },
        "body": {
            "type": "box",
            "layout": "vertical",
            "paddingAll": "20px",
            "contents": [
                {
                    "type": "text",
                    "text": "✨ 3 วิธีบันทึกง่ายๆ ผ่านแชตนี้:",
                    "weight": "bold",
                    "size": "sm",
                    "color": "#0F172A"
                },
                {
                    "type": "box",
                    "layout": "vertical",
                    "margin": "md",
                    "spacing": "sm",
                    "contents": [
                        {
                            "type": "box",
                            "layout": "horizontal",
                            "contents": [
                                {"type": "text", "text": "💬", "size": "sm", "flex": 1},
                                {"type": "text", "text": "พิมพ์ข้อความ เช่น 'กาแฟ 60', 'เงินเดือน 35000'", "size": "xs", "color": "#334155", "flex": 9, "wrap": True}
                            ]
                        },
                        {
                            "type": "box",
                            "layout": "horizontal",
                            "contents": [
                                {"type": "text", "text": "🧾", "size": "sm", "flex": 1},
                                {"type": "text", "text": "ส่งรูปสลิปโอนเงิน หรือใบเสร็จ 7-11 (AI OCR อ่านยอดทันที)", "size": "xs", "color": "#334155", "flex": 9, "wrap": True}
                            ]
                        },
                        {
                            "type": "box",
                            "layout": "horizontal",
                            "contents": [
                                {"type": "text", "text": "🎙️", "size": "sm", "flex": 1},
                                {"type": "text", "text": "กดอัดคลิปเสียงพูดบันทึกรายรับ-รายจ่าย", "size": "xs", "color": "#334155", "flex": 9, "wrap": True}
                            ]
                        }
                    ]
                },
                {
                    "type": "separator",
                    "margin": "lg"
                },
                {
                    "type": "text",
                    "text": "💻 เข้าใช้งานบน PC: พิมพ์คำว่า 'รหัส pc' เพื่อรับรหัสเข้าเว็บ",
                    "size": "xxs",
                    "color": "#64748B",
                    "margin": "md"
                }
            ]
        },
        "footer": {
            "type": "box",
            "layout": "vertical",
            "paddingAll": "16px",
            "contents": [
                {
                    "type": "button",
                    "style": "primary",
                    "height": "sm",
                    "color": "#0284C7",
                    "action": {
                        "type": "uri",
                        "label": "📊 เปิด Web Dashboard ส่วนตัว",
                        "uri": dashboard_url
                    }
                }
            ]
        }
    }
    return FlexContainer.from_dict(bubble)

def create_dashboard_link_flex(display_name: str, dashboard_url: str) -> FlexContainer:
    """สร้าง Flex Message สำหรับส่ง Magic Link เข้า Dashboard ส่วนตัว"""
    bubble = {
        "type": "bubble",
        "size": "mega",
        "header": {
            "type": "box",
            "layout": "vertical",
            "backgroundColor": "#0F172A",
            "paddingAll": "18px",
            "contents": [
                {
                    "type": "text",
                    "text": "📊 Web Dashboard ส่วนตัวของคุณ",
                    "weight": "bold",
                    "color": "#38BDF8",
                    "size": "md"
                },
                {
                    "type": "text",
                    "text": f"บัญชีของ: คุณ {display_name}",
                    "color": "#94A3B8",
                    "size": "xs",
                    "margin": "xs"
                }
            ]
        },
        "body": {
            "type": "box",
            "layout": "vertical",
            "paddingAll": "18px",
            "contents": [
                {
                    "type": "text",
                    "text": "กดปุ่มด้านล่างเพื่อเปิดดูภาพรวม สถิติ กราฟรายจ่าย และบันทึกยอดยกมาได้ทันที (เข้าสู่ระบบอัตโนมัติ 100% ส่วนตัว)",
                    "size": "xs",
                    "color": "#334155",
                    "wrap": True
                },
                {
                    "type": "box",
                    "layout": "vertical",
                    "backgroundColor": "#F1F5F9",
                    "cornerRadius": "8px",
                    "paddingAll": "12px",
                    "margin": "md",
                    "contents": [
                        {
                            "type": "text",
                            "text": "💡 ใช้งานบนคอมพิวเตอร์ (PC):",
                            "size": "xxs",
                            "weight": "bold",
                            "color": "#0F172A"
                        },
                        {
                            "type": "text",
                            "text": "พิมพ์ 'รหัส pc' ในแชตนี้ เพื่อรับรหัสผ่าน 6 หลักนำไปกรอกบนจอคอม",
                            "size": "xxs",
                            "color": "#475569",
                            "wrap": True,
                            "margin": "xs"
                        }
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
                    "color": "#0284C7",
                    "action": {
                        "type": "uri",
                        "label": "🚀 เปิดแดชบอร์ดส่วนตัว",
                        "uri": dashboard_url
                    }
                }
            ]
        }
    }
    return FlexContainer.from_dict(bubble)

async def get_line_user_profile(user_id: str) -> Optional[dict]:
    """ดึงโปรไฟล์ LINE User (Display Name, Picture URL) จาก LINE API"""
    if not settings.LINE_CHANNEL_ACCESS_TOKEN or not user_id or user_id == "unknown_user":
        return None
    def _call():
        try:
            with ApiClient(configuration) as api_client:
                line_bot_api = MessagingApi(api_client)
                prof = line_bot_api.get_profile(user_id)
                return {
                    "display_name": prof.display_name,
                    "picture_url": prof.picture_url
                }
        except Exception as e:
            logger.debug(f"Could not fetch LINE profile for {user_id}: {e}")
            return None
    return await asyncio.to_thread(_call)

async def reply_message(reply_token: str, messages: List[Any], user_id: Optional[str] = None):
    """ส่งข้อความตอบกลับผ่าน LINE Messaging API (Non-blocking via threadpool) พร้อมระบบ Fallback ป้องกันข้อความเงียบหาย"""
    def _call():
        with ApiClient(configuration) as api_client:
            line_bot_api = MessagingApi(api_client)
            try:
                line_bot_api.reply_message(
                    ReplyMessageRequest(
                        reply_token=reply_token,
                        messages=messages
                    )
                )
            except Exception as e:
                err_body = getattr(e, "body", str(e))
                logger.error(f"reply_message failed: {e} | body: {err_body}", exc_info=True)
                # Fallback: ดึงข้อความสำรอง (alt_text หรือ text) เพื่อส่งแจ้งผู้ใช้
                alt_texts = []
                for m in messages:
                    if hasattr(m, "alt_text") and m.alt_text:
                        alt_texts.append(m.alt_text)
                    elif hasattr(m, "text") and m.text:
                        alt_texts.append(m.text)
                fallback_txt = "\n".join(alt_texts) if alt_texts else "✅ บันทึกรายการเรียบร้อยแล้วครับ"
                
                # หากมี user_id ให้ส่งเป็น Push Message ทันที เพราะ reply_token อาจถูก LINE กินไปแล้วจากข้อผิดพลาด 400
                if user_id and user_id != "unknown_user":
                    try:
                        line_bot_api.push_message(
                            PushMessageRequest(
                                to=user_id,
                                messages=[TextMessage(text=fallback_txt)]
                            )
                        )
                        logger.info(f"Successfully sent fallback PushMessage to user {user_id}")
                        return
                    except Exception as push_err:
                        logger.error(f"Fallback push_message failed: {push_err}")

                try:
                    line_bot_api.reply_message(
                        ReplyMessageRequest(
                            reply_token=reply_token,
                            messages=[TextMessage(text=fallback_txt)]
                        )
                    )
                    logger.info("Successfully sent fallback TextMessage to user.")
                except Exception as fb_err:
                    logger.error(f"Fallback reply_message also failed: {fb_err}")
    await asyncio.to_thread(_call)

async def push_message(to_user_id: str, messages: List[Any]):
    """ส่ง Push Message หาผู้ใช้ (Non-blocking via threadpool)"""
    def _call():
        with ApiClient(configuration) as api_client:
            line_bot_api = MessagingApi(api_client)
            line_bot_api.push_message(
                PushMessageRequest(
                    to=to_user_id,
                    messages=messages
                )
            )
    await asyncio.to_thread(_call)

async def download_line_image(message_id: str) -> bytes:
    """ดาวน์โหลดภาพจาก LINE Content API (Non-blocking via threadpool)"""
    def _call():
        with ApiClient(configuration) as api_client:
            blob_api = MessagingApiBlob(api_client)
            return blob_api.get_message_content(message_id)
    return await asyncio.to_thread(_call)

async def process_financial_image_bytes(
    image_bytes: bytes,
    identifier: str,
    base_url: str,
    current_time: Optional[datetime] = None
) -> Dict[str, Any]:
    """บันทึกไฟล์และทำ OCR ผ่าน Gemini (ไม่ต้องใช้ DB Session เพื่อให้รันแบบ Parallel ได้รวดเร็ว)"""
    if current_time is None:
        tz = ZoneInfo(settings.TIMEZONE)
        current_time = datetime.now(tz)

    file_name = f"slip_{identifier}_{int(current_time.timestamp())}.jpg"
    file_path = os.path.join(settings.SLIP_STORAGE_DIR, file_name)
    os.makedirs(settings.SLIP_STORAGE_DIR, exist_ok=True)
    with open(file_path, "wb") as f:
        f.write(image_bytes)

    alt_dir = os.path.join("app", "static", "slips")
    os.makedirs(alt_dir, exist_ok=True)
    with open(os.path.join(alt_dir, file_name), "wb") as f:
        f.write(image_bytes)

    slip_web_url = f"{base_url}/static/slips/{file_name}"
    doc_info = await ai_service.parse_financial_document(image_bytes, current_time=current_time)

    return {
        "file_name": file_name,
        "slip_web_url": slip_web_url,
        "doc_info": doc_info
    }

async def save_parsed_document_transaction(
    doc_result: Dict[str, Any],
    user_id: str,
    session: AsyncSession,
    base_url: str
) -> Dict[str, Any]:
    """ตรวจสอบความถูกต้อง, ตรวจสลิปซ้ำ และบันทึก Transaction ลงฐานข้อมูล"""
    doc_info = doc_result.get("doc_info", {})
    slip_web_url = doc_result.get("slip_web_url", "")

    if not doc_info.get("is_valid"):
        return {"status": "invalid", "message": "รูปภาพอาจไม่ใช่สลิปโอนเงินหรือใบเสร็จรับเงินที่ชัดเจน"}

    doc_type = doc_info.get("doc_type", "slip")
    slip_ref = doc_info.get("slip_ref")

    if slip_ref:
        duplicate = await expense_service.check_duplicate_slip(session, slip_ref)
        if duplicate:
            return {"status": "duplicate", "duplicate_tx": duplicate, "slip_ref": slip_ref}

    if doc_type == "receipt":
        store_name = doc_info.get("store_name", "ร้านค้า")
        total_amount = float(doc_info.get("total_amount") or doc_info.get("amount") or 0.0)
        items = doc_info.get("items", [])
        item_summary = ", ".join([it.get("name", "") for it in items[:3]]) if items else ""
        note = f"ซื้อของ {store_name}" + (f" ({item_summary})" if item_summary else "")

        tx_data = {
            "user_id": user_id,
            "type": "expense",
            "category": doc_info.get("category", "ช้อปปิ้ง"),
            "amount": total_amount,
            "note": note,
            "payment_method": doc_info.get("payment_method", "โอนเงิน"),
            "transaction_datetime": doc_info.get("transaction_datetime"),
            "slip_url": slip_web_url,
            "slip_ref": slip_ref,
            "bank_name": store_name,
            "source": "receipt"
        }
        tx = await expense_service.create_transaction(session, tx_data)
        return {
            "status": "success",
            "tx": tx,
            "doc_type": "receipt",
            "store_name": store_name,
            "items": items
        }
    else:
        # slip
        tx_data = {
            "user_id": user_id,
            "type": doc_info.get("type", "expense"),
            "category": doc_info.get("category", "อื่นๆ"),
            "amount": float(doc_info.get("amount", 0.0)),
            "note": doc_info.get("note") or f"โอนเงินให้ {doc_info.get('receiver_name', '')}".strip(),
            "payment_method": "โอนเงิน",
            "transaction_datetime": doc_info.get("transaction_datetime"),
            "slip_url": slip_web_url,
            "slip_ref": slip_ref,
            "bank_name": doc_info.get("bank_name"),
            "source": "slip"
        }
        tx = await expense_service.create_transaction(session, tx_data)
        return {
            "status": "success",
            "tx": tx,
            "doc_type": "slip"
        }

async def handle_batch_image_events(
    events: List[Any],
    session: AsyncSession,
    base_url: str
):
    """
    ประมวลผลชุดรูปภาพหลายรูปพร้อมกัน (Batch Image OCR):
    - ดาวน์โหลดและทำ OCR พร้อมกันแบบขนาน (Parallel) ด้วย asyncio.gather + Semaphore(5)
    - บันทึกรายการลง DB
    - ตอบกลับด้วย Batch Slip Summary Flex Message
    """
    if not events:
        return

    tz = ZoneInfo(settings.TIMEZONE)
    current_time = datetime.now(tz)
    first_event = events[0]
    user_id = getattr(first_event.source, "user_id", "unknown_user")
    dashboard_url = f"{base_url}/dashboard"

    # ถ้าผู้ใช้อยู่ในโหมดรอแนบสลิป ให้ส่งไปประมวลผลแนบกับรายการที่เลือก
    if user_id in user_pending_attach_slip:
        await handle_line_event(first_event, session, base_url)
        return

    # 1. Semaphore จำกัดการ OCR ขนานกันสูงสุด 5 รูป
    sem = asyncio.Semaphore(5)

    async def _download_and_ocr(ev):
        async with sem:
            try:
                msg_id = ev.message.id
                img_bytes = await download_line_image(msg_id)
                res = await process_financial_image_bytes(img_bytes, msg_id, base_url, current_time)
                return {"success": True, "res": res, "event": ev}
            except Exception as e:
                logger.error(f"Error OCR for message {getattr(ev.message, 'id', 'unknown')}: {e}", exc_info=True)
                return {"success": False, "error": str(e), "event": ev}

    ocr_results = await asyncio.gather(*[_download_and_ocr(ev) for ev in events])

    # 2. บันทึกลงฐานข้อมูลทีละรายการ
    saved_txs: List[Transaction] = []
    duplicate_count = 0
    invalid_count = 0
    error_count = 0

    for item in ocr_results:
        if not item.get("success"):
            error_count += 1
            continue
        save_res = await save_parsed_document_transaction(item["res"], user_id, session, base_url)
        st = save_res.get("status")
        if st == "success":
            saved_txs.append(save_res["tx"])
        elif st == "duplicate":
            duplicate_count += 1
        elif st == "invalid":
            invalid_count += 1
        else:
            error_count += 1

    # 3. ตอบกลับ LINE
    try:
        if saved_txs:
            fin_status = await expense_service.get_quick_financial_status(session, user_id=user_id, current_time=current_time)
            batch_flex = create_batch_slip_summary_flex(
                saved_txs=saved_txs,
                duplicate_count=duplicate_count,
                invalid_count=invalid_count,
                dashboard_url=dashboard_url,
                financial_status=fin_status
            )
            total_amt = sum(tx.amount for tx in saved_txs)
            await reply_message(first_event.reply_token, [
                FlexMessage(alt_text=f"🧾 บันทึกสลิป {len(saved_txs)} รายการ (฿{total_amt:,.2f}) เรียบร้อย", contents=batch_flex)
            ])
        elif duplicate_count > 0:
            await reply_message(first_event.reply_token, [
                TextMessage(text=f"⚠️ สลิปทั้งหมด {duplicate_count} ใบนี้ถูกบันทึกไปแล้วครับ ระบบจึงไม่บันทึกซ้ำเพื่อความถูกต้องของยอดเงิน")
            ])
        elif invalid_count > 0:
            await reply_message(first_event.reply_token, [
                TextMessage(text="📷 ขออภัยครับ รูปภาพที่ส่งมาอาจไม่ใช่สลิปโอนเงินหรือใบเสร็จรับเงินที่ชัดเจน กรุณาลองใหม่อีกครั้งครับ")
            ])
        else:
            await reply_message(first_event.reply_token, [
                TextMessage(text="⚠️ ขออภัยครับ ระบบพบข้อผิดพลาดในการประมวลผลรูปภาพชุดนี้ กรุณาลองใหม่อีกครั้งครับ")
            ])
    except Exception as e:
        logger.error(f"Error replying to batch image events: {e}", exc_info=True)

async def handle_line_event(event: Any, session: AsyncSession, base_url: str):
    """ฟังก์ชันหลักสำหรับจัดส่งและจัดการ Event ต่างๆ ของ LINE Webhook"""
    tz = ZoneInfo(settings.TIMEZONE)
    current_time = datetime.now(tz)
    user_id = getattr(event.source, "user_id", "unknown_user")

    # 0. ตรวจสอบและลงทะเบียนผู้ใช้อัตโนมัติ (Zero-Friction Auto-Registration)
    current_user = None
    if user_id and user_id != "unknown_user":
        try:
            prof = await get_line_user_profile(user_id)
            d_name = prof.get("display_name") if prof else None
            p_url = prof.get("picture_url") if prof else None
            current_user, is_new = await user_service.get_or_create_user(
                session, user_id=user_id, display_name=d_name, picture_url=p_url
            )
        except Exception as e:
            logger.warning(f"Auto-registration error for {user_id}: {e}")
            try:
                await session.rollback()
            except Exception:
                pass

    # กำหนด Dashboard URL ส่วนตัวที่มี Magic Token ของผู้ใช้นั้นๆ
    if current_user and current_user.auth_token:
        dashboard_url = f"{base_url}/dashboard?token={current_user.auth_token}"
    else:
        dashboard_url = f"{base_url}/dashboard"

    # ========================================================
    # 0. ผู้ใช้กดเพิ่มเพื่อน / ปลดบล็อก (Follow Event)
    # ========================================================
    if isinstance(event, FollowEvent):
        display_name = current_user.display_name if current_user else "คุณ"
        welcome_flex = create_welcome_flex(display_name, dashboard_url)
        await reply_message(event.reply_token, [
            FlexMessage(alt_text=f"🎉 ยินดีต้อนรับคุณ {display_name} สู่ Money Tracker AI!", contents=welcome_flex)
        ])
        return

    # ========================================================
    # 1. ข้อความ Text
    # ========================================================
    if isinstance(event, MessageEvent) and isinstance(event.message, TextMessageContent):
        text = event.message.text.strip()
        lower_text = text.lower()

        # คำสั่งขอรหัสผ่านสำหรับเข้าสู่ระบบบน PC
        if lower_text in ["pc", "รหัส pc", "รหัสเว็บ", "ขอรหัส pc", "ขอรหัสเว็บ", "login pc", "login", "รหัส", "ขอรหัส"]:
            try:
                pin = await user_service.generate_pc_login_pin(session, user_id)
                msg = TextMessage(
                    text=(
                        f"🔐 รหัสเข้าสู่ระบบบน PC ของคุณคือ:\n\n"
                        f"👉  {pin}  👈\n\n"
                        f"⏳ รหัสนี้มีอายุ 5 นาที\n"
                        f"ให้นำรหัส 6 หลักนี้ไปกรอกบนหน้าเว็บ Dashboard บนคอมพิวเตอร์ของคุณได้ทันทีครับ:\n"
                        f"🔗 {base_url}/dashboard"
                    )
                )
                await reply_message(event.reply_token, [msg])
            except Exception as e:
                logger.error(f"Error generating PC login PIN for {user_id}: {e}", exc_info=True)
                try:
                    await session.rollback()
                except Exception:
                    pass
                await reply_message(event.reply_token, [
                    TextMessage(text="❌ ขออภัยครับ ไม่สามารถสร้างรหัสเข้าสู่ระบบได้ในขณะนี้ กรุณาลองใหม่อีกครั้ง")
                ])
            return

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
            month_year, start_dt, end_dt = expense_service.get_current_cycle(current_time, settings.BILLING_CYCLE_DAY, tz)
            summary = await expense_service.get_summary(session, user_id=user_id, start_date=start_dt, end_date=current_time)
            period_str = expense_service.format_cycle_period(start_dt, end_dt)
            flex = create_summary_flex(f"📊 สรุปยอด รอบเดือน ({period_str})", summary, dashboard_url)
            await reply_message(event.reply_token, [FlexMessage(alt_text=f"สรุปยอดรอบเดือน ({period_str})", contents=flex)])
            return

        if lower_text in ["dashboard", "แดชบอร์ด", "เว็บ", "ดูเว็บ"]:
            display_name = current_user.display_name if current_user else "คุณ"
            flex = create_dashboard_link_flex(display_name, dashboard_url)
            await reply_message(event.reply_token, [
                FlexMessage(alt_text="📊 ลิงก์เข้าสู่ระบบ Dashboard ส่วนตัวของคุณ", contents=flex)
            ])
            return

        # คำสั่งตรวจเช็กสถานะกระเป๋าเงิน (เงินสด & ในบัญชี)
        if text in ["กระเป๋า", "กระเป๋าเงิน", "ยอดเงิน", "เงินสด", "เงินในบัญชี", "เงินเหลือ", "เช็กกระเป๋า", "เช็คกระเป๋า", "wallets", "wallet", "ดูเงิน"]:
            wallets = await expense_service.get_wallet_balances(session, user_id=user_id)
            flex = create_wallets_flex(wallets, dashboard_url)
            await reply_message(event.reply_token, [
                FlexMessage(alt_text=f"👛 ยอดเงินรวม ฿{wallets['total_balance']:,.2f} (สด ฿{wallets['cash_balance']:,.2f} | บัญชี ฿{wallets['bank_balance']:,.2f})", contents=flex)
            ])
            return

        # คำสั่งลัดถอนเงินสด / กดเงิน (ย้ายจากบัญชี ➡️ เงินสด)
        withdraw_match = re.match(r"^(?:ถอนเงินสด|ถอนเงิน|กดเงินสด|กดเงิน|เบิกเงินสด|เบิกเงิน)\s*([0-9,]+(?:\.\d+)?)\s*(?:บาท|บ\.)?(?:\s*(.+))?$", text.strip())
        if withdraw_match:
            raw_amt = withdraw_match.group(1).replace(",", "")
            amt = float(raw_amt)
            note = withdraw_match.group(2) or "ถอนเงินสดเข้ากระเป๋า"
            await expense_service.transfer_between_wallets(session, user_id, amt, "bank", "cash", note=note, dt=current_time)
            wallets = await expense_service.get_wallet_balances(session, user_id=user_id)
            flex = create_wallet_transfer_success_flex(amt, "bank", "cash", note, wallets, dashboard_url)
            await reply_message(event.reply_token, [
                FlexMessage(alt_text=f"ถอนเงินสด ฿{amt:,.2f} เรียบร้อยครับ", contents=flex)
            ])
            return

        # คำสั่งลัดฝากเงินสดเข้าบัญชี (ย้ายจากเงินสด ➡️ บัญชี)
        deposit_match = re.match(r"^(?:ฝากเงินสดเข้าบัญชี|ฝากเงินเข้าบัญชี|ฝากเงินสด|ฝากเงิน)\s*([0-9,]+(?:\.\d+)?)\s*(?:บาท|บ\.)?(?:\s*(.+))?$", text.strip())
        if deposit_match:
            raw_amt = deposit_match.group(1).replace(",", "")
            amt = float(raw_amt)
            note = deposit_match.group(2) or "ฝากเงินสดเข้าบัญชี"
            await expense_service.transfer_between_wallets(session, user_id, amt, "cash", "bank", note=note, dt=current_time)
            wallets = await expense_service.get_wallet_balances(session, user_id=user_id)
            flex = create_wallet_transfer_success_flex(amt, "cash", "bank", note, wallets, dashboard_url)
            await reply_message(event.reply_token, [
                FlexMessage(alt_text=f"ฝากเงินสดเข้าบัญชี ฿{amt:,.2f} เรียบร้อยครับ", contents=flex)
            ])
            return

        # คำสั่งตั้งเงินสดตั้งต้น (ยอดยกมาเงินสด)
        init_cash_match = re.match(r"^(?:เงินสดตั้งต้น|ยอดยกมาเงินสด|เงินสดเริ่มต้น)\s*([0-9,]+(?:\.\d+)?)\s*(?:บาท|บ\.)?$", text.strip())
        if init_cash_match:
            raw_amt = init_cash_match.group(1).replace(",", "")
            amt = float(raw_amt)
            await expense_service.create_transaction(session, {
                "user_id": user_id,
                "type": "income",
                "category": "ยอดยกมา/เงินตั้งต้น",
                "amount": amt,
                "payment_method": "เงินสด",
                "note": "ยอดเงินคงเหลือเริ่มต้น (เงินสด)",
                "transaction_datetime": current_time,
                "source": "text"
            })
            wallets = await expense_service.get_wallet_balances(session, user_id=user_id)
            flex = create_wallets_flex(wallets, dashboard_url)
            await reply_message(event.reply_token, [
                TextMessage(text=f"💵 บันทึกเงินสดตั้งต้น ฿{amt:,.2f} เรียบร้อยครับ!"),
                FlexMessage(alt_text=f"สถานะกระเป๋าเงิน (เงินสด ฿{wallets['cash_balance']:,.2f})", contents=flex)
            ])
            return

        # คำสั่งตั้งเงินในบัญชีตั้งต้น (ยอดยกมาในบัญชี)
        init_bank_match = re.match(r"^(?:เงินในบัญชีตั้งต้น|เงินในบัญชีเริ่มต้น|ยอดยกมาในบัญชี|เงินบัญชีตั้งต้น)\s*([0-9,]+(?:\.\d+)?)\s*(?:บาท|บ\.)?$", text.strip())
        if init_bank_match:
            raw_amt = init_bank_match.group(1).replace(",", "")
            amt = float(raw_amt)
            await expense_service.create_transaction(session, {
                "user_id": user_id,
                "type": "income",
                "category": "ยอดยกมา/เงินตั้งต้น",
                "amount": amt,
                "payment_method": "โอนเงิน",
                "note": "ยอดเงินคงเหลือเริ่มต้น (เงินในบัญชี)",
                "transaction_datetime": current_time,
                "source": "text"
            })
            wallets = await expense_service.get_wallet_balances(session, user_id=user_id)
            flex = create_wallets_flex(wallets, dashboard_url)
            await reply_message(event.reply_token, [
                TextMessage(text=f"🏦 บันทึกเงินในบัญชีตั้งต้น ฿{amt:,.2f} เรียบร้อยครับ!"),
                FlexMessage(alt_text=f"สถานะกระเป๋าเงิน (ในบัญชี ฿{wallets['bank_balance']:,.2f})", contents=flex)
            ])
            return

        if text in ["ยอดยกมา", "บันทึกยอดยกมา", "เงินตั้งต้น", "ยอดยกมาเริ่มต้น"]:
            guide_msg = (
                "💵 วิธีบันทึกยอดยกมา / เงินตั้งต้น:\n\n"
                "คุณสามารถพิมพ์แยกตามกระเป๋าเงินได้ทันที เช่น:\n"
                "• เงินสดตั้งต้น 3,000 (ตั้งเงินสดในกระเป๋า)\n"
                "• เงินในบัญชีตั้งต้น 25,000 (ตั้งเงินในบัญชีธนาคาร)\n"
                "• ยอดยกมา 25,000 (ตั้งยอดเงินรวม)\n\n"
                "และสามารถโยกย้ายเงินได้ตลอดเวลา:\n"
                "• ถอนเงิน 1,000 (บัญชี ➡️ เงินสด)\n"
                "• ฝากเงินสด 2,000 (เงินสด ➡️ บัญชี)\n\n"
                "หรือกดปุ่ม 'บันทึกยอดยกมา / รายรับ' บนหน้า Dashboard ได้ทันทีครับ:\n"
                f"🔗 {dashboard_url}"
            )
            await reply_message(event.reply_token, [TextMessage(text=guide_msg)])
            return

        # คำสั่งยกเลิกรายการล่าสุด (Undo)
        if text in ["ยกเลิก", "ยกเลิกรายการ", "ลบล่าสุด", "ลบรายการล่าสุด", "ยกเลิกล่าสุด", "undo", "cancel", "ขอยกเลิก"]:
            latest_tx = await expense_service.get_latest_transaction(session, user_id=user_id)
            if not latest_tx:
                await reply_message(event.reply_token, [TextMessage(text="ℹ️ ไม่พบรายการล่าสุดที่สามารถยกเลิกได้ครับ")])
                return
            t_type = "รายรับ" if latest_tx.type == "income" else "รายจ่าย"
            tx_detail = f"• หมวดหมู่: {latest_tx.category}\n• รายละเอียด: {latest_tx.note or '-'}\n• ยอดเงิน: ฿{latest_tx.amount:,.2f} ({t_type})\n• เวลาที่บันทึก: {format_thai_datetime(latest_tx.transaction_datetime)}"
            deleted = await expense_service.delete_transaction(session, latest_tx.id)
            if deleted:
                await reply_message(
                    event.reply_token,
                    [TextMessage(text=f"🗑️ ยกเลิกรายการล่าสุดเรียบร้อยแล้วครับ!\n\n{tx_detail}")]
                )
            else:
                await reply_message(event.reply_token, [TextMessage(text="❌ ไม่สามารถยกเลิกรายการได้ กรุณาลองใหม่อีกครั้งครับ")])
            return

        # คำสั่งสรุปปิดงบประจำเดือน (Monthly Wrap-up & Financial Grade)
        if text in ["สรุปปิดเดือน", "ปิดเดือน", "wrapup", "wrap-up", "สรุปสิ้นเดือน", "ปิดงวด", "รีวิวเดือนนี้", "รีวิวสิ้นเดือน"]:
            wrapup_data = await expense_service.get_monthly_wrapup(session, user_id=user_id, year=current_time.year, month=current_time.month)
            report_url = f"{base_url}/report/monthly?month={wrapup_data['month_year']}"
            flex = create_monthly_wrapup_flex(wrapup_data, dashboard_url, report_url=report_url)
            await reply_message(
                event.reply_token,
                [FlexMessage(alt_text=f"🏆 สรุปปิดงบประจำเดือน {wrapup_data['month_title']} ({wrapup_data['grade_badge']})", contents=flex)]
            )
            return

        # คำสั่งลัดแก้ไขจำนวนเงินรายการล่าสุด เช่น "แก้เป็น 120", "แก้เงิน 150", "แก้ 80", "เปลี่ยนเป็น 250"
        edit_amt_match = re.match(r"^(?:แก้เป็น|แก้เงิน|แก้จำนวนเงิน|เปลี่ยนเป็น|เปลี่ยนยอดเป็น|แก้)\s*([0-9]+(?:\.[0-9]+)?)\s*(?:บาท|บ\.)?$", text)
        if edit_amt_match:
            new_amt = float(edit_amt_match.group(1))
            if new_amt > 0:
                latest_tx = await expense_service.get_latest_transaction(session, user_id=user_id)
                if not latest_tx:
                    await reply_message(event.reply_token, [TextMessage(text="ℹ️ ไม่พบรายการล่าสุดที่สามารถแก้ไขได้ครับ")])
                    return
                old_amt = latest_tx.amount
                updated_tx = await expense_service.update_transaction_amount(session, latest_tx.id, new_amt)
                fin_status = await expense_service.get_quick_financial_status(session, user_id=user_id, current_time=current_time)
                flex = create_transaction_success_flex(updated_tx, dashboard_url, financial_status=fin_status)
                await reply_message(
                    event.reply_token,
                    [
                        TextMessage(text=f"✏️ แก้ไขยอดเงินรายการล่าสุดเรียบร้อยครับ:\nจาก ฿{old_amt:,.2f} ➜ ยอดใหม่: ฿{new_amt:,.2f}"),
                        FlexMessage(alt_text=f"อัปเดต {updated_tx.category} ฿{updated_tx.amount:,.2f}", contents=flex)
                    ]
                )
                return

        # คำสั่งลัดเปลี่ยนหมวดหมู่รายการล่าสุด เช่น "เปลี่ยนหมวดเป็น เดินทาง", "แก้หมวดเป็น ช้อปปิ้ง", "แก้หมวด อาหาร"
        edit_cat_match = re.match(r"^(?:เปลี่ยนหมวดเป็น|แก้หมวดเป็น|เปลี่ยนหมวด|แก้หมวด)\s*(.+)$", text)
        if edit_cat_match:
            new_cat = edit_cat_match.group(1).strip()
            latest_tx = await expense_service.get_latest_transaction(session, user_id=user_id)
            if not latest_tx:
                await reply_message(event.reply_token, [TextMessage(text="ℹ️ ไม่พบรายการล่าสุดที่สามารถเปลี่ยนหมวดได้ครับ")])
                return
            old_cat = latest_tx.category
            updated_tx = await expense_service.update_transaction_category(session, latest_tx.id, new_cat)
            await reply_message(
                event.reply_token,
                [TextMessage(text=f"🔄 เปลี่ยนหมวดหมู่รายการล่าสุดเรียบร้อยครับ:\nจาก '{old_cat}' ➜ '{new_cat}'\n({updated_tx.note or '-'} ฿{updated_tx.amount:,.2f})")]
            )
            return

        # คำสั่งลัดแก้ไขช่องทางชำระเงินรายการล่าสุด เช่น "แก้ช่องทางเป็น เงินสด", "แก้ช่องทาง บัตรเครดิต", "เปลี่ยนช่องทางเป็น โอนเงิน"
        edit_pay_match = re.match(r"^(?:แก้ช่องทางเป็น|แก้ช่องทาง|เปลี่ยนช่องทางเป็น|เปลี่ยนช่องทาง|แก้จ่ายเป็น)\s*(.+)$", text)
        if edit_pay_match:
            new_pay = edit_pay_match.group(1).strip()
            latest_tx = await expense_service.get_latest_transaction(session, user_id=user_id)
            if not latest_tx:
                await reply_message(event.reply_token, [TextMessage(text="ℹ️ ไม่พบรายการล่าสุดที่สามารถแก้ไขได้ครับ")])
                return
            old_pay = latest_tx.payment_method or "ไม่ระบุ"
            updated_tx = await expense_service.update_transaction_payment_method(session, latest_tx.id, new_pay)
            await reply_message(
                event.reply_token,
                [TextMessage(text=f"💳 เปลี่ยนช่องทางชำระเงินรายการล่าสุดเรียบร้อยครับ:\nจาก '{old_pay}' ➜ '{new_pay}'\n({updated_tx.category} ฿{updated_tx.amount:,.2f})")]
            )
            return

        # คำสั่งลัดแก้วันที่รายการล่าสุด เช่น "แก้วันที่เป็น เมื่อวาน", "แก้วันที่ เมื่อวาน", "เปลี่ยนวันที่เป็น 2 วันก่อน"
        edit_date_match = re.match(r"^(?:แก้วันที่เป็น|แก้วันที่|เปลี่ยนวันที่เป็น|เปลี่ยนวันที่)\s*(.+)$", text)
        if edit_date_match:
            raw_date = edit_date_match.group(1).strip().lower()
            latest_tx = await expense_service.get_latest_transaction(session, user_id=user_id)
            if not latest_tx:
                await reply_message(event.reply_token, [TextMessage(text="ℹ️ ไม่พบรายการล่าสุดที่สามารถแก้ไขได้ครับ")])
                return

            new_dt = None
            if raw_date in ["เมื่อวาน", "เมื่อวานนี้", "yesterday"]:
                new_dt = current_time - timedelta(days=1)
            elif raw_date in ["วันนี้", "today"]:
                new_dt = current_time
            elif "2 วัน" in raw_date or "2 days" in raw_date:
                new_dt = current_time - timedelta(days=2)
            elif "3 วัน" in raw_date or "3 days" in raw_date:
                new_dt = current_time - timedelta(days=3)
            else:
                d_match = re.match(r"^(\d{1,2})[/.-](\d{1,2})(?:[/.-](\d{2,4}))?$", raw_date)
                if d_match:
                    try:
                        d = int(d_match.group(1))
                        m = int(d_match.group(2))
                        y = int(d_match.group(3)) if d_match.group(3) else current_time.year
                        if y < 100:
                            y += 2000
                        elif y > 2500:
                            y -= 543
                        new_dt = datetime(y, m, d, current_time.hour, current_time.minute, tzinfo=tz)
                    except Exception:
                        pass

            if not new_dt:
                await reply_message(event.reply_token, [
                    TextMessage(text="⚠️ รูปแบบวันที่ไม่ถูกต้อง กรุณาระบุ เช่น 'แก้วันที่เป็น เมื่อวาน', 'แก้วันที่เป็น 2 วันก่อน' หรือ 'แก้วันที่เป็น 25/10/2026'")
                ])
                return

            updated_tx = await expense_service.update_transaction_datetime(session, latest_tx.id, new_dt)
            await reply_message(
                event.reply_token,
                [TextMessage(text=f"📅 เปลี่ยนวันที่ของรายการล่าสุดเรียบร้อยครับ:\nเป็น {format_thai_datetime(new_dt)}\n({updated_tx.category} ฿{updated_tx.amount:,.2f})")]
            )
            return

        # คำสั่งลัดแก้หมายเหตุรายการล่าสุด เช่น "แก้บันทึกเป็น ค่ากาแฟอเมซอน", "แก้หมายเหตุเป็น ค่ารถ"
        edit_note_match = re.match(r"^(?:แก้บันทึกเป็น|แก้หมายเหตุเป็น|แก้โน้ตเป็น|แก้บันทึก|แก้หมายเหตุ|แก้โน้ต)\s*(.+)$", text)
        if edit_note_match:
            new_note = edit_note_match.group(1).strip()
            latest_tx = await expense_service.get_latest_transaction(session, user_id=user_id)
            if not latest_tx:
                await reply_message(event.reply_token, [TextMessage(text="ℹ️ ไม่พบรายการล่าสุดที่สามารถแก้ไขได้ครับ")])
                return
            updated_tx = await expense_service.update_transaction_details(session, latest_tx.id, new_note=new_note)
            await reply_message(
                event.reply_token,
                [TextMessage(text=f"📝 แก้ไขบันทึกรายการล่าสุดเรียบร้อยครับ:\nเป็น '{new_note}'\n({updated_tx.category} ฿{updated_tx.amount:,.2f})")]
            )
            return
        if text in ["ดูยอดคงเหลือ", "ยอดคงเหลือ", "เช็กยอดคงเหลือ", "เช็คยอดคงเหลือ", "งบประมาณ", "งบประมาณประจำเดือน"]:
            status = await expense_service.get_quick_financial_status(session, user_id=user_id, current_time=current_time)
            flex = create_balance_and_budget_flex(status, dashboard_url)
            await reply_message(
                event.reply_token,
                [FlexMessage(
                    alt_text=f"💳 ยอดคงเหลือเดือนนี้ ฿{status['monthly_balance']:,.2f} | งบประมาณคงเหลือ ฿{status['budget_remaining']:,.2f}",
                    contents=flex
                )]
            )
            return

        if text in ["เป้าหมายออมเงิน", "กระปุกออมเงิน", "ดูเงินออม", "เงินออม"]:
            goals = await expense_service.get_savings_goals(session, user_id=user_id)
            if not goals:
                msg = (
                    "🎯 คุณยังไม่มีเป้าหมายการออมเงินครับ\n\n"
                    "💡 วิธีเริ่มต้น:\n"
                    "• พิมพ์สั่งออมเงิน เช่น 'ออมเงิน 2000 เข้าเป้าหมายเที่ยวญี่ปุ่น'\n"
                    "• หรือเข้าหน้า Dashboard เพื่อกด '+ เพิ่มเป้าหมาย' ได้เลยครับ:\n"
                    f"🔗 {dashboard_url}"
                )
                await reply_message(event.reply_token, [TextMessage(text=msg)])
            else:
                lines = ["🎯 รายการกระปุกออมเงินของคุณ:"]
                for g in goals:
                    pct = g.get("percentage", 0)
                    cur = g.get("current_amount", 0)
                    tgt = g.get("target_amount", 0)
                    lines.append(f"• {g.get('name')}: ฿{cur:,.2f} / ฿{tgt:,.2f} ({pct}%)")
                lines.append(f"\n💡 พิมพ์ฝากเงินได้ทันที เช่น: 'ออมเงิน 1000 เข้าเป้าหมาย{goals[0].get('name')}'")
                lines.append(f"🔗 จัดการเพิ่มเติม: {dashboard_url}")
                await reply_message(event.reply_token, [TextMessage(text="\n".join(lines))])
            return

        if text in ["ปรึกษา ai coach", "ai coach", "ขอคำแนะนำการเงิน", "โค้ชการเงิน", "คำแนะนำ"]:
            start_dt = datetime(current_time.year, current_time.month, 1, tzinfo=tz)
            summary = await expense_service.get_summary(session, user_id=user_id, start_date=start_dt, end_date=current_time)
            b_status = await expense_service.get_budget_status(session, user_id, current_time.strftime("%Y-%m"))
            fin_context = {
                "period": f"เดือน {current_time.strftime('%m/%Y')}",
                "total_income": summary.get("total_income", 0.0),
                "total_expense": summary.get("total_expense", 0.0),
                "balance": summary.get("balance", 0.0),
                "budget": b_status,
                "top_categories": summary.get("category_breakdown", [])[:5]
            }
            advice = await ai_service.answer_financial_query("ขอคำแนะนำและวิเคราะห์ภาพรวมการเงินเดือนนี้หน่อยครับ", fin_context)
            await reply_message(event.reply_token, [TextMessage(text=f"🧠 [AI Financial Coach]:\n\n{advice}")])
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

        # 1. ตรวจจับข้อความแจ้งเตือนธนาคารความเร็วสูง (เช่น ส่งต่อ/คัดลอกมาจาก SCB Connect, KBank Live, SMS ธนาคาร)
        bank_res = notification_service.regex_parse_bank_notification(text)
        if bank_res and bank_res.get("amount", 0) > 0:
            bank_name = notification_service.detect_bank(text=text) or bank_res.get("bank_name")
            amt = float(bank_res["amount"])
            tx_type = bank_res.get("type", "expense")

            # ป้องกันบันทึกซ้ำซ้อนในรอบ 30 นาที
            is_dup = await expense_service.check_recent_duplicate_transaction(
                session, user_id, amt, tx_type, window_minutes=30
            )
            if is_dup:
                await reply_message(
                    event.reply_token,
                    [TextMessage(text=f"⚠️ รายการนี้ ({'รายรับ' if tx_type == 'income' else 'รายจ่าย'} ฿{amt:,.2f}) มีบันทึกอยู่แล้วในระบบเมื่อสักครู่ครับ ข้ามเพื่อป้องกันรายการซ้ำ")]
                )
                return

            tx_data = {
                "user_id": user_id,
                "type": tx_type,
                "category": bank_res.get("category", "อื่นๆ"),
                "amount": amt,
                "note": bank_res.get("note", text[:100]),
                "payment_method": bank_name or bank_res.get("payment_method", "โอนเงิน"),
                "bank_name": bank_name,
                "transaction_datetime": current_time,
                "source": "bank_notification"
            }
            tx = await expense_service.create_transaction(session, tx_data)
            fin_status = await expense_service.get_quick_financial_status(session, user_id=user_id, current_time=current_time)
            flex = create_transaction_success_flex(tx, dashboard_url, financial_status=fin_status)
            await reply_message(
                event.reply_token,
                [FlexMessage(alt_text=f"บันทึก {tx.category} ฿{tx.amount:,.2f}", contents=flex)]
            )
            return

        # 2. ถ้าไม่ใช่คำสั่งลัดหรือแจ้งเตือนธนาคาร ให้ AI วิเคราะห์ข้อความภาษาธรรมชาติ
        ai_res = await ai_service.parse_text_transaction(text, current_time=current_time)
        intent = ai_res.get("intent")

        if ai_res.get("is_transaction"):
            tx_list = ai_res.get("transactions")
            if isinstance(tx_list, list) and len(tx_list) > 1:
                saved_txs = []
                for item in tx_list:
                    amt = float(item.get("amount") or 0.0)
                    if amt <= 0:
                        continue
                    tx_item_data = {
                        "user_id": user_id,
                        "type": item.get("type", "expense"),
                        "category": item.get("category", "อื่นๆ"),
                        "amount": amt,
                        "note": item.get("note", text),
                        "payment_method": item.get("payment_method", "โอนเงิน"),
                        "transaction_datetime": item.get("transaction_datetime") or current_time.isoformat(),
                        "source": "text_list"
                    }
                    t = await expense_service.create_transaction(session, tx_item_data)
                    saved_txs.append(t)

                if saved_txs:
                    fin_status = await expense_service.get_quick_financial_status(session, user_id=user_id, current_time=current_time)
                    flex = create_multi_transaction_success_flex(saved_txs, dashboard_url, financial_status=fin_status)
                    total_amt = sum(t.amount for t in saved_txs)
                    await reply_message(
                        event.reply_token,
                        [FlexMessage(alt_text=f"บันทึกสำเร็จ {len(saved_txs)} รายการ (฿{total_amt:,.2f})", contents=flex)],
                        user_id=user_id
                    )
                    return

            # Single transaction
            if ai_res.get("amount", 0) > 0:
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
                fin_status = await expense_service.get_quick_financial_status(session, user_id=user_id, current_time=current_time)
                flex = create_transaction_success_flex(tx, dashboard_url, financial_status=fin_status)
                await reply_message(
                    event.reply_token,
                    [FlexMessage(alt_text=f"บันทึก {tx.category} ฿{tx.amount:,.2f}", contents=flex)],
                    user_id=user_id
                )
                return

        elif intent == "edit_transaction":
            latest_tx = await expense_service.get_latest_transaction(session, user_id=user_id)
            if not latest_tx:
                await reply_message(event.reply_token, [TextMessage(text="ℹ️ ไม่พบรายการล่าสุดที่สามารถแก้ไขได้ครับ")])
                return

            new_amt = float(ai_res.get("amount")) if ai_res.get("amount") else None
            new_cat = ai_res.get("category")
            new_note = ai_res.get("note")
            new_pay = ai_res.get("payment_method")
            date_kw = str(ai_res.get("date_keyword") or "").lower()

            new_dt = None
            if "yesterday" in date_kw or "เมื่อวาน" in date_kw:
                new_dt = current_time - timedelta(days=1)
            elif "2day" in date_kw or "2 วัน" in date_kw:
                new_dt = current_time - timedelta(days=2)
            elif "today" in date_kw or "วันนี้" in date_kw:
                new_dt = current_time
            elif date_kw and re.match(r"^\d{4}-\d{2}-\d{2}", date_kw):
                try:
                    new_dt = datetime.fromisoformat(date_kw).replace(tzinfo=tz)
                except Exception:
                    pass

            updated_tx = await expense_service.update_transaction_details(
                session=session,
                transaction_id=latest_tx.id,
                new_category=new_cat,
                new_note=new_note,
                new_amount=new_amt,
                new_payment_method=new_pay,
                new_datetime=new_dt
            )
            if updated_tx:
                fin_status = await expense_service.get_quick_financial_status(session, user_id=user_id, current_time=current_time)
                flex = create_transaction_success_flex(updated_tx, dashboard_url, financial_status=fin_status)
                changes = []
                if new_amt: changes.append(f"ยอดเงิน: ฿{updated_tx.amount:,.2f}")
                if new_cat: changes.append(f"หมวดหมู่: {updated_tx.category}")
                if new_pay: changes.append(f"ช่องทาง: {updated_tx.payment_method}")
                if new_dt: changes.append(f"วันที่: {format_thai_datetime(updated_tx.transaction_datetime)}")
                if new_note: changes.append(f"โน้ต: {updated_tx.note}")
                change_str = ", ".join(changes) if changes else "ข้อมูลรายการ"
                await reply_message(
                    event.reply_token,
                    [
                        TextMessage(text=f"✏️ แก้ไข{change_str} รายการล่าสุดเรียบร้อยครับ!"),
                        FlexMessage(alt_text=f"อัปเดต {updated_tx.category} ฿{updated_tx.amount:,.2f}", contents=flex)
                    ]
                )
            else:
                await reply_message(event.reply_token, [TextMessage(text="❌ ไม่สามารถแก้ไขรายการได้ กรุณาลองใหม่อีกครั้งครับ")])
            return

        elif intent == "transfer":
            amount = float(ai_res.get("amount") or 0.0)
            from_w = ai_res.get("from_wallet") or "bank"
            to_w = ai_res.get("to_wallet") or "cash"
            note = ai_res.get("note") or ("ถอนเงินสดเข้ากระเป๋า" if to_w == "cash" else "ฝากเงินสดเข้าบัญชี")
            if amount > 0:
                await expense_service.transfer_between_wallets(session, user_id, amount, from_w, to_w, note=note, dt=current_time)
                wallets = await expense_service.get_wallet_balances(session, user_id=user_id)
                flex = create_wallet_transfer_success_flex(amount, from_w, to_w, note, wallets, dashboard_url)
                action_name = "ถอนเงินสด" if to_w == "cash" else "ฝากเงินสด"
                await reply_message(event.reply_token, [
                    FlexMessage(alt_text=f"{action_name} ฿{amount:,.2f} เรียบร้อยครับ", contents=flex)
                ])
                return

        elif intent == "bill_split":
            total = float(ai_res.get("total_amount") or 0.0)
            num = int(ai_res.get("num_people") or 2)
            per_person = round(total / num, 2) if num > 0 else total
            participants = ai_res.get("participants", [])
            note = ai_res.get("note", "ค่าใช้จ่ายร่วมกัน")
            flex = create_bill_split_flex(total, num, per_person, note, participants)
            await reply_message(event.reply_token, [
                FlexMessage(alt_text=f"สรุปหารบิล คนละ ฿{per_person:,.2f}", contents=flex)
            ])
            return

        elif intent == "savings_deposit":
            goal_name = ai_res.get("goal_name") or "ออมเงินทั่วไป"
            amount = float(ai_res.get("amount") or 0.0)
            goal = await expense_service.deposit_to_savings_goal(session, user_id, goal_name, amount)
            if not goal:
                goal = await expense_service.create_savings_goal(session, user_id, goal_name, target_amount=50000.0, current_amount=amount)
            flex = create_savings_goal_flex(goal, amount)
            await reply_message(event.reply_token, [
                FlexMessage(alt_text=f"ออมเงินเข้าเป้าหมาย {goal.name} +฿{amount:,.2f}", contents=flex)
            ])
            return

        elif intent == "set_budget":
            amount = float(ai_res.get("amount") or 0.0)
            cat = ai_res.get("category")
            period_type = (ai_res.get("period_type") or "").lower()
            is_weekly = (period_type == "weekly") or any(kw in text for kw in ["สัปดาห์", "อาทิตย์", "week", "รายสัปดาห์"])

            if is_weekly:
                week_key, _, _ = expense_service.get_current_week_range(current_time, tz)
                await expense_service.set_weekly_budget(session, user_id, week_key, amount, cat)
                b_status = await expense_service.get_weekly_budget_status(session, user_id, week_key, current_time=current_time)
                flex = create_budget_status_flex(b_status, dashboard_url, period_type="weekly")
                period_label = b_status.get("week_period_text") or week_key
                alt_txt = f"ตั้งงบประมาณรายสัปดาห์ ({period_label}) เรียบร้อย ฿{amount:,.2f}"
            else:
                month_year = current_time.strftime("%Y-%m")
                await expense_service.set_monthly_budget(session, user_id, month_year, amount, cat)
                b_status = await expense_service.get_budget_status(session, user_id, month_year)
                flex = create_budget_status_flex(b_status, dashboard_url, period_type="monthly")
                alt_txt = f"ตั้งงบประมาณเดือน {month_year} เรียบร้อย ฿{amount:,.2f}"

            await reply_message(event.reply_token, [
                FlexMessage(alt_text=alt_txt, contents=flex)
            ])
            return

        elif intent == "financial_query":
            start_dt = datetime(current_time.year, current_time.month, 1, tzinfo=tz)
            summary = await expense_service.get_summary(session, user_id=user_id, start_date=start_dt, end_date=current_time)
            b_status = await expense_service.get_budget_status(session, user_id, current_time.strftime("%Y-%m"))
            
            # ค้นหารายการที่เกี่ยวข้องกับคำถามในประวัติ (Itemized Smart Search)
            search_kw = ai_res.get("query_topic") or ""
            if not search_kw or search_kw in ["วิเคราะห์รายจ่าย", "คำแนะนำ", "ภาพรวม"]:
                cleaned_kw = re.sub(r"(เดือนนี้|สัปดาห์นี้|วันนี้|กิน|ซื้อ|จ่าย|ไปกี่บาท|เท่าไหร่|มีอะไรบ้าง|ใช้อะไร|เปลืองสุด|ช่วยดู|หา|เช็ค|กี่บาท|หน่อย)", "", text).strip()
                if cleaned_kw and len(cleaned_kw) >= 2:
                    search_kw = cleaned_kw

            matched_txs = []
            if search_kw:
                matched_raw = await expense_service.search_user_expenses(
                    session, user_id=user_id, keyword=search_kw, start_date=start_dt, end_date=current_time, limit=20
                )
                matched_txs = [
                    {
                        "date": t.transaction_datetime.strftime("%d/%m/%Y"),
                        "category": t.category,
                        "note": t.note,
                        "amount": t.amount,
                        "type": t.type
                    }
                    for t in matched_raw
                ]

            fin_context = {
                "period": f"เดือน {current_time.strftime('%m/%Y')}",
                "total_income": summary.get("total_income", 0.0),
                "total_expense": summary.get("total_expense", 0.0),
                "balance": summary.get("balance", 0.0),
                "budget": b_status,
                "top_categories": summary.get("category_breakdown", [])[:5],
                "search_keyword": search_kw,
                "matched_transactions": matched_txs,
                "matched_count": len(matched_txs),
                "matched_total_amount": sum(m["amount"] for m in matched_txs) if matched_txs else 0.0
            }
            advice = await ai_service.answer_financial_query(text, fin_context)
            await reply_message(event.reply_token, [TextMessage(text=advice)])
            return

        elif intent == "summary":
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
            reply_msg = ai_res.get("reply_message") or "รับทราบครับ หากต้องการบันทึกรายรับหรือรายจ่าย สามารถพิมพ์จำนวนเงิน เช่น 'กินข้าว 60' ส่งรูปสลิป หรืออัดเสียงพูดบอกบอทได้เลยครับ"
            await reply_message(event.reply_token, [TextMessage(text=reply_msg)])
            return

    # ========================================================
    # 2. รูปภาพสลิปโอนเงิน (Image OCR)
    # ========================================================
    elif isinstance(event, MessageEvent) and isinstance(event.message, ImageMessageContent):
        try:
            msg_id = event.message.id
            image_bytes = await download_line_image(msg_id)

            # ตรวจสอบว่าผู้ใช้กำลังอยู่ในโหมด "แนบรูปสลิป" กับรายการเดิมหรือไม่
            if user_id in user_pending_attach_slip:
                target_tx_id = user_pending_attach_slip.pop(user_id)
                file_name = f"slip_tx_{target_tx_id}_{int(current_time.timestamp())}.jpg"
                file_path = os.path.join(settings.SLIP_STORAGE_DIR, file_name)
                os.makedirs(settings.SLIP_STORAGE_DIR, exist_ok=True)
                with open(file_path, "wb") as f:
                    f.write(image_bytes)

                alt_dir = os.path.join("app", "static", "slips")
                os.makedirs(alt_dir, exist_ok=True)
                with open(os.path.join(alt_dir, file_name), "wb") as f:
                    f.write(image_bytes)

                slip_web_url = f"{base_url}/static/slips/{file_name}"
                updated_tx = await expense_service.update_transaction_details(
                    session, target_tx_id, new_slip_url=slip_web_url
                )
                if updated_tx:
                    fin_status = await expense_service.get_quick_financial_status(session, user_id=user_id, current_time=current_time)
                    flex = create_transaction_success_flex(updated_tx, dashboard_url, financial_status=fin_status)
                    await reply_message(event.reply_token, [
                        TextMessage(text=f"📎 แนบรูปสลิปให้กับรายการ #{target_tx_id} ({updated_tx.category} ฿{updated_tx.amount:,.2f}) สำเร็จเรียบร้อยครับ!"),
                        FlexMessage(alt_text=f"รายการ #{target_tx_id} แนบสลิปเรียบร้อย", contents=flex)
                    ])
                else:
                    await reply_message(event.reply_token, [
                        TextMessage(text=f"⚠️ ไม่พบรายการ #{target_tx_id} เพื่อแนบสลิปครับ")
                    ])
                return

            doc_result = await process_financial_image_bytes(image_bytes, msg_id, base_url, current_time)
            save_res = await save_parsed_document_transaction(doc_result, user_id, session, base_url)

            st = save_res.get("status")
            if st == "invalid":
                await reply_message(event.reply_token, [
                    TextMessage(text="📷 ขออภัยครับ รูปนี้อาจไม่ใช่สลิปโอนเงินหรือใบเสร็จรับเงินที่ชัดเจน กรุณาลองส่งรูปใหม่อีกครั้ง หรือพิมพ์บันทึกเป็นข้อความแทนได้ครับ")
                ])
                return
            elif st == "duplicate":
                dup_flex = create_duplicate_slip_flex(save_res["duplicate_tx"], dashboard_url)
                await reply_message(event.reply_token, [
                    FlexMessage(alt_text="เอกสารนี้ถูกบันทึกไปแล้ว", contents=dup_flex)
                ])
                return
            elif st == "success":
                tx = save_res["tx"]
                if save_res.get("doc_type") == "receipt":
                    flex = create_receipt_success_flex(save_res.get("store_name", "ร้านค้า"), tx.amount, save_res.get("items", []), tx.category, dashboard_url)
                    await reply_message(event.reply_token, [
                        FlexMessage(alt_text=f"บันทึกใบเสร็จ {save_res.get('store_name', '')} ฿{tx.amount:,.2f}", contents=flex)
                    ])
                else:
                    fin_status = await expense_service.get_quick_financial_status(session, user_id=user_id, current_time=current_time)
                    flex = create_transaction_success_flex(tx, dashboard_url, financial_status=fin_status)
                    await reply_message(event.reply_token, [
                        FlexMessage(alt_text=f"บันทึกสลิป {tx.category} ฿{tx.amount:,.2f} เรียบร้อย", contents=flex)
                    ])
                return
            else:
                await reply_message(event.reply_token, [
                    TextMessage(text="⚠️ ขออภัยครับ ระบบพบข้อผิดพลาดในการประมวลผลรูปภาพนี้ กรุณาลองส่งใหม่อีกครั้ง หรือพิมพ์บันทึกเป็นข้อความแทนได้ครับ")
                ])
                return
        except Exception as e:
            logger.error(f"Error handling image slip message: {e}", exc_info=True)
            await reply_message(event.reply_token, [
                TextMessage(text="⚠️ ขออภัยครับ ระบบพบข้อผิดพลาดในการประมวลผลรูปภาพนี้ กรุณาลองส่งใหม่อีกครั้ง หรือพิมพ์บันทึกเป็นข้อความแทนได้ครับ")
            ])
            return

    # ========================================================
    # 3. ข้อความเสียง (Voice-to-Expense Multimodal AI)
    # ========================================================
    elif isinstance(event, MessageEvent) and isinstance(event.message, AudioMessageContent):
        msg_id = event.message.id
        with ApiClient(configuration) as api_client:
            blob_api = MessagingApiBlob(api_client)
            audio_bytes = blob_api.get_message_content(msg_id)

        voice_res = await ai_service.parse_voice_message(audio_bytes, mime_type="audio/m4a", current_time=current_time)
        transcription = voice_res.get("transcription", "")
        transactions = voice_res.get("transactions", [])

        if not transactions:
            await reply_message(event.reply_token, [
                TextMessage(text=f"🎙️ ได้ยินว่า: \"{transcription}\"\nแต่ไม่พบจำนวนเงินหรือรายการรายรับ-รายจ่ายที่ชัดเจน กรุณาลองพูดอีกครั้ง เช่น 'เติมน้ำมัน 800 บาท' หรือ 'กินข้าว 60' ครับ")
            ])
            return

        saved_txs = []
        for item in transactions:
            tx_data = {
                "user_id": user_id,
                "type": item.get("type", "expense"),
                "category": item.get("category", "อื่นๆ"),
                "amount": float(item.get("amount", 0.0)),
                "note": item.get("note", transcription),
                "payment_method": item.get("payment_method", "โอนเงิน"),
                "transaction_datetime": item.get("transaction_datetime") or current_time.isoformat(),
                "source": "voice"
            }
            tx = await expense_service.create_transaction(session, tx_data)
            saved_txs.append(tx)

        if len(saved_txs) == 1:
            fin_status = await expense_service.get_quick_financial_status(session, user_id=user_id, current_time=current_time)
            flex = create_transaction_success_flex(saved_txs[0], dashboard_url, financial_status=fin_status)
            await reply_message(event.reply_token, [
                TextMessage(text=f"🎙️ ถอดเสียง: \"{transcription}\""),
                FlexMessage(alt_text=f"บันทึกเสียง {saved_txs[0].category} ฿{saved_txs[0].amount:,.2f}", contents=flex)
            ])
        else:
            lines = [f"🎙️ ถอดเสียง: \"{transcription}\"", f"บันทึกสำเร็จ {len(saved_txs)} รายการ:"]
            for idx, tx in enumerate(saved_txs, 1):
                sign = "+" if tx.type == "income" else "-"
                lines.append(f"{idx}. {tx.category} ({tx.note}): {sign}฿{tx.amount:,.2f}")
            lines.append(f"\n📊 ดูสรุปทั้งหมด: {dashboard_url}")
            await reply_message(event.reply_token, [TextMessage(text="\n".join(lines))])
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

        elif action == "edit_tx_menu":
            tx_id = params.get("tx_id")
            items = [
                QuickReplyItem(
                    action=PostbackAction(
                        label="🏷️ เปลี่ยนหมวด",
                        data=f"action=change_cat_menu&tx_id={tx_id}",
                        display_text="🏷️ เปลี่ยนหมวดหมู่"
                    )
                ),
                QuickReplyItem(
                    action=PostbackAction(
                        label="💳 แก้ช่องทางชำระ",
                        data=f"action=edit_pay_menu&tx_id={tx_id}",
                        display_text="💳 แก้ช่องทางชำระเงิน"
                    )
                ),
                QuickReplyItem(
                    action=PostbackAction(
                        label="📅 แก้วันที่/เวลา",
                        data=f"action=edit_date_menu&tx_id={tx_id}",
                        display_text="📅 แก้วันที่/เวลา"
                    )
                ),
                QuickReplyItem(
                    action=PostbackAction(
                        label="📎 แนบรูปสลิป",
                        data=f"action=prompt_attach_slip&tx_id={tx_id}",
                        display_text="📎 แนบรูปสลิป"
                    )
                ),
                QuickReplyItem(
                    action=PostbackAction(
                        label="🗑️ ลบรายการนี้",
                        data=f"action=delete_tx&tx_id={tx_id}",
                        display_text="🗑️ ลบรายการ"
                    )
                )
            ]
            quick_reply = QuickReply(items=items)
            msg = TextMessage(
                text=(
                    f"✏️ ต้องการแก้ไขข้อมูลส่วนใดของรายการ #{tx_id} ครับ?\n\n"
                    "• กดเลือกเมนูด้านล่าง หรือ\n"
                    "• พิมพ์สั่งได้ทันที เช่น:\n"
                    "  - 'แก้เป็น 120'\n"
                    "  - 'แก้หมวดเป็น เดินทาง'\n"
                    "  - 'แก้ช่องทางเป็น เงินสด'\n"
                    "  - 'แก้วันที่เป็น เมื่อวาน'"
                ),
                quick_reply=quick_reply
            )
            await reply_message(event.reply_token, [msg])
            return

        elif action == "edit_pay_menu":
            tx_id = params.get("tx_id")
            pay_methods = ["โอนเงิน", "เงินสด", "บัตรเครดิต", "พร้อมเพย์", "TrueMoney"]
            items = []
            for pm in pay_methods:
                items.append(
                    QuickReplyItem(
                        action=PostbackAction(
                            label=pm,
                            data=f"action=set_pay_method&tx_id={tx_id}&method={pm}",
                            display_text=f"เปลี่ยนช่องทางเป็น: {pm}"
                        )
                    )
                )
            quick_reply = QuickReply(items=items)
            msg = TextMessage(
                text=f"💳 กรุณาเลือกช่องทางชำระเงินใหม่สำหรับรายการ #{tx_id}:",
                quick_reply=quick_reply
            )
            await reply_message(event.reply_token, [msg])
            return

        elif action == "set_pay_method":
            tx_id = int(params.get("tx_id", 0))
            new_pay = params.get("method", "โอนเงิน")
            updated_tx = await expense_service.update_transaction_payment_method(session, tx_id, new_pay)
            if updated_tx:
                await reply_message(event.reply_token, [
                    TextMessage(text=f"✅ เปลี่ยนช่องทางชำระเงินของรายการ #{tx_id} เป็น '{new_pay}' เรียบร้อยแล้วครับ")
                ])
            else:
                await reply_message(event.reply_token, [
                    TextMessage(text="⚠️ ไม่สามารถอัปเดตรายการได้")
                ])
            return

        elif action == "edit_date_menu":
            tx_id = params.get("tx_id")
            date_options = [
                ("📅 วันนี้", 0),
                ("📅 เมื่อวาน", -1),
                ("📅 2 วันก่อน", -2),
                ("📅 3 วันก่อน", -3),
                ("📅 7 วันก่อน", -7)
            ]
            items = []
            for label, offset in date_options:
                items.append(
                    QuickReplyItem(
                        action=PostbackAction(
                            label=label,
                            data=f"action=set_date&tx_id={tx_id}&days_offset={offset}",
                            display_text=f"เปลี่ยนวันที่เป็น: {label}"
                        )
                    )
                )
            quick_reply = QuickReply(items=items)
            msg = TextMessage(
                text=f"📅 กรุณาเลือกวันที่ใหม่สำหรับรายการ #{tx_id} (หรือพิมพ์ เช่น 'แก้วันที่เป็น 25/10/2026'):",
                quick_reply=quick_reply
            )
            await reply_message(event.reply_token, [msg])
            return

        elif action == "set_date":
            tx_id = int(params.get("tx_id", 0))
            offset = int(params.get("days_offset", 0))
            new_dt = current_time + timedelta(days=offset)
            updated_tx = await expense_service.update_transaction_datetime(session, tx_id, new_dt)
            if updated_tx:
                await reply_message(event.reply_token, [
                    TextMessage(text=f"✅ เปลี่ยนวันที่ของรายการ #{tx_id} เป็น {format_thai_datetime(new_dt)} เรียบร้อยแล้วครับ")
                ])
            else:
                await reply_message(event.reply_token, [
                    TextMessage(text="⚠️ ไม่สามารถอัปเดตรายการได้")
                ])
            return

        elif action == "prompt_attach_slip":
            tx_id = int(params.get("tx_id", 0))
            user_pending_attach_slip[user_id] = tx_id
            await reply_message(event.reply_token, [
                TextMessage(text=f"📎 กรุณาส่งรูปภาพสลิปหรือใบเสร็จเข้ามาในแชทนี้ได้เลยครับ ระบบจะนำรูปไปผูกกับรายการ #{tx_id} ให้อัตโนมัติทันที 📸")
            ])
            return

# ========================================================
# 4. LINE Rich Menu Auto-Setup
# ========================================================

def draw_shaped_text(img, draw, x, y, text, font_path, size_px, fill_color, fallback_font, anchor='mm'):
    """Draw text with HarfBuzz OpenType shaping & FreeType rasterization, with fallback to PIL draw.text."""
    try:
        import io
        import uharfbuzz as hb
        import freetype
        from PIL import Image

        with open(font_path, 'rb') as f:
            font_data = f.read()

        ft_face = freetype.Face(io.BytesIO(font_data))
        ft_face.set_pixel_sizes(0, size_px)

        hb_face = hb.Face(font_data)
        hb_font = hb.Font(hb_face)
        hb_font.scale = (size_px * 64, size_px * 64)

        buf = hb.Buffer()
        buf.add_str(text)
        buf.guess_segment_properties()
        hb.shape(hb_font, buf)

        infos = buf.glyph_infos
        positions = buf.glyph_positions

        total_w = sum(pos.x_advance for pos in positions) / 64.0

        cur_x = x
        if 'm' in anchor or 'c' in anchor:
            cur_x -= total_w / 2.0
        elif 'r' in anchor:
            cur_x -= total_w

        cur_y = y
        if 'm' in anchor:
            cur_y += size_px * 0.32

        rgba_color = (*fill_color, 255) if len(fill_color) == 3 else fill_color

        for info, pos in zip(infos, positions):
            gid = info.codepoint
            ft_face.load_glyph(gid, freetype.FT_LOAD_RENDER | freetype.FT_LOAD_TARGET_NORMAL)
            slot = ft_face.glyph
            bitmap = slot.bitmap

            gx = int(cur_x + (pos.x_offset / 64.0) + slot.bitmap_left)
            gy = int(cur_y - (pos.y_offset / 64.0) - slot.bitmap_top)

            if bitmap.width > 0 and bitmap.rows > 0:
                glyph_img = Image.frombytes('L', (bitmap.width, bitmap.rows), bytes(bitmap.buffer))
                color_img = Image.new('RGBA', (bitmap.width, bitmap.rows), rgba_color)
                color_img.putalpha(glyph_img)
                img.paste(color_img, (gx, gy), color_img)

            cur_x += pos.x_advance / 64.0
            cur_y -= pos.y_advance / 64.0
    except Exception as e:
        logger.warning(f"HarfBuzz shaping failed for '{text}': {e}, falling back to PIL text")
        draw.text((x, y), text, font=fallback_font, fill=fill_color, anchor=anchor)

def generate_rich_menu_image() -> bytes:
    """สร้างภาพ Rich Menu ขนาด 2500x1686 สไตล์ Hallmark Dark Modern-Minimal ขนาดตัวหนังสือใหญ่ คมชัดพิเศษ"""
    import io
    import os
    from PIL import Image, ImageDraw, ImageFont

    width, height = 2500, 1686
    img = Image.new("RGB", (width, height), color=(10, 14, 22))  # Hallmark Deep Obsidian
    draw = ImageDraw.Draw(img)

    # Resolve fonts from app/static/fonts
    base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    font_bold_path = os.path.join(base_dir, "static", "fonts", "Prompt-Bold.ttf")
    font_med_path = os.path.join(base_dir, "static", "fonts", "Prompt-Medium.ttf")

    try:
        font_title = ImageFont.truetype(font_bold_path, 108)
        font_sub = ImageFont.truetype(font_med_path, 50)
        font_tag = ImageFont.truetype(font_bold_path, 40)
    except Exception as e:
        logger.warning(f"Could not load custom TrueType font: {e}, falling back to default")
        font_title = ImageFont.load_default()
        font_sub = ImageFont.load_default()
        font_tag = ImageFont.load_default()

    cells = [
        {
            "col": 0, "row": 0,
            "title": "สรุปวันนี้",
            "sub": "ยอดใช้จ่ายและรายรับวันนี้",
            "action_text": "แตะดูสรุปวันนี้ ›",
            "color": (59, 130, 246),  # Cobalt #3B82F6
            "icon": "today"
        },
        {
            "col": 1, "row": 0,
            "title": "สรุปเดือนนี้",
            "sub": "สถิติภาพรวมทั้งเดือน",
            "action_text": "แตะดูภาพรวม ›",
            "color": (16, 185, 129),  # Emerald #10B981
            "icon": "month"
        },
        {
            "col": 2, "row": 0,
            "title": "Dashboard",
            "sub": "กราฟและวิเคราะห์การเงิน",
            "action_text": "เปิดแดชบอร์ดเว็บ ›",
            "color": (99, 102, 241),  # Indigo #6366F1
            "icon": "web"
        },
        {
            "col": 0, "row": 1,
            "title": "เงินตั้งต้น",
            "sub": "ยอดยกมา / กระเป๋าเงิน",
            "action_text": "ตั้งค่ายอดเริ่มต้น ›",
            "color": (245, 158, 11),  # Amber #F59E0B
            "icon": "balance"
        },
        {
            "col": 1, "row": 1,
            "title": "ยอดคงเหลือ",
            "sub": "ยอดเงิน & งบประมาณ",
            "action_text": "เช็กยอดคงเหลือ ›",
            "color": (14, 165, 233),  # Sky #0EA5E9
            "icon": "balance"
        },
        {
            "col": 2, "row": 1,
            "title": "AI Coach",
            "sub": "วิเคราะห์และวางแผนการเงิน",
            "action_text": "ขอคำปรึกษา AI ›",
            "color": (139, 92, 246),  # Violet #8B5CF6
            "icon": "coach"
        }
    ]

    col_w = width // 3
    row_h = height // 2

    def draw_icon(draw, cx, cy, icon_type, color):
        # Multi-layer glowing halo badge
        r_halo = 138
        halo_c = (color[0] // 8 + 14, color[1] // 8 + 18, color[2] // 8 + 28)
        draw.ellipse([cx - r_halo, cy - r_halo, cx + r_halo, cy + r_halo], fill=halo_c)
        
        r_outer = 114
        outer_border = (color[0] // 3 + 30, color[1] // 3 + 38, color[2] // 3 + 55)
        draw.ellipse([cx - r_outer, cy - r_outer, cx + r_outer, cy + r_outer], fill=(18, 26, 42), outline=outer_border, width=4)
        
        r_inner = 96
        draw.ellipse([cx - r_inner, cy - r_inner, cx + r_inner, cy + r_inner], fill=(13, 19, 32), outline=color, width=5)
        
        if icon_type == 'today':
            draw.rounded_rectangle([cx - 46, cy - 36, cx + 46, cy + 46], radius=10, outline=color, width=6)
            draw.line([cx - 46, cy - 10, cx + 46, cy - 10], fill=color, width=5)
            draw.rounded_rectangle([cx - 28, cy - 48, cx - 20, cy - 32], radius=3, fill=(255, 255, 255))
            draw.rounded_rectangle([cx + 20, cy - 48, cx + 28, cy - 32], radius=3, fill=(255, 255, 255))
            draw.ellipse([cx - 16, cy + 6, cx + 16, cy + 30], fill=color)
            draw.line([cx, cy + 11, cx, cy + 18], fill=(255, 255, 255), width=3)
            draw.line([cx, cy + 18, cx + 6, cy + 18], fill=(255, 255, 255), width=3)
            
        elif icon_type == 'month':
            draw.rounded_rectangle([cx - 48, cy + 12, cx - 20, cy + 46], radius=5, fill=(color[0]//2, color[1]//2, color[2]//2))
            draw.rounded_rectangle([cx - 14, cy - 14, cx + 14, cy + 46], radius=5, fill=color)
            draw.rounded_rectangle([cx + 20, cy - 40, cx + 48, cy + 46], radius=5, fill=(255, 255, 255))
            draw.line([cx - 34, cy - 8, cx + 2, cy - 34], fill=(255, 255, 255), width=5)
            draw.line([cx + 2, cy - 34, cx + 42, cy - 54], fill=(255, 255, 255), width=5)
            draw.polygon([(cx + 46, cy - 58), (cx + 30, cy - 58), (cx + 46, cy - 42)], fill=(255, 255, 255))
            
        elif icon_type == 'web':
            draw.rounded_rectangle([cx - 52, cy - 42, cx + 52, cy + 42], radius=10, outline=color, width=6)
            draw.line([cx - 52, cy - 16, cx + 52, cy - 16], fill=color, width=5)
            draw.line([cx - 14, cy - 16, cx - 14, cy + 42], fill=color, width=4)
            for dot_x in [-38, -26, -14]:
                draw.ellipse([cx + dot_x - 3, cy - 30, cx + dot_x + 3, cy - 24], fill=(255, 255, 255))
            draw.rounded_rectangle([cx + 2, cy - 4, cx + 38, cy + 12], radius=4, fill=(color[0]//2, color[1]//2, color[2]//2))
            draw.rounded_rectangle([cx + 2, cy + 20, cx + 38, cy + 32], radius=4, fill=color)
            
        elif icon_type == 'balance':
            draw.rounded_rectangle([cx - 52, cy - 32, cx + 52, cy + 42], radius=12, outline=color, width=6)
            draw.arc([cx - 32, cy - 56, cx + 32, cy - 10], start=180, end=360, fill=color, width=6)
            draw.ellipse([cx + 12, cy - 2, cx + 36, cy + 22], fill=color)
            draw.line([cx + 24, cy + 4, cx + 24, cy + 16], fill=(255, 255, 255), width=3)
            draw.line([cx + 18, cy + 10, cx + 30, cy + 10], fill=(255, 255, 255), width=3)
            
        elif icon_type == 'savings':
            draw.rounded_rectangle([cx - 52, cy - 24, cx + 52, cy + 44], radius=14, outline=color, width=6)
            draw.rounded_rectangle([cx - 32, cy - 34, cx + 32, cy - 22], radius=4, fill=color)
            draw.ellipse([cx - 16, cy - 62, cx + 16, cy - 38], outline=(255, 255, 255), width=4, fill=color)
            draw.line([cx, cy - 54, cx, cy - 46], fill=(255, 255, 255), width=3)
            draw.ellipse([cx - 20, cy - 2, cx + 20, cy + 26], fill=(color[0]//3+10, color[1]//3+10, color[2]//3+10), outline=color, width=4)
            draw.ellipse([cx - 7, cy + 6, cx + 7, cy + 18], fill=(255, 255, 255))
            
        elif icon_type == 'coach':
            draw.polygon([
                (cx, cy - 62), (cx + 16, cy - 16),
                (cx + 62, cy), (cx + 16, cy + 16),
                (cx, cy + 62), (cx - 16, cy + 16),
                (cx - 62, cy), (cx - 16, cy - 16)
            ], fill=color)
            draw.polygon([
                (cx + 36, cy - 48), (cx + 42, cy - 36),
                (cx + 54, cy - 30), (cx + 42, cy - 24),
                (cx + 36, cy - 12), (cx + 30, cy - 24),
                (cx + 18, cy - 30), (cx + 30, cy - 36)
            ], fill=(255, 255, 255))
            draw.ellipse([cx - 12, cy - 12, cx + 12, cy + 12], fill=(255, 255, 255))

    pad_x = 22
    pad_y = 20

    for cell in cells:
        x1 = cell['col'] * col_w + pad_x
        y1 = cell['row'] * row_h + pad_y
        x2 = (cell['col'] + 1) * col_w - pad_x
        y2 = (cell['row'] + 1) * row_h - pad_y

        # Outer Card Surface
        draw.rounded_rectangle([x1, y1, x2, y2], radius=34, fill=(17, 24, 38), outline=(34, 48, 74), width=4)
        # Inner subtle rim
        draw.rounded_rectangle([x1 + 4, y1 + 4, x2 - 4, y2 - 4], radius=30, outline=(25, 35, 54), width=2)
        # Top accent bar with rounded pill
        draw.rounded_rectangle([x1 + 36, y1 + 16, x2 - 36, y1 + 28], radius=6, fill=cell['color'])

        cx = (x1 + x2) // 2
        icon_y = y1 + 250
        draw_icon(draw, cx, icon_y, cell['icon'], cell['color'])

        # Bottom tactile action pill
        btn_w = 410
        btn_h = 82
        btn_y = y2 - 76
        btn_bg = (cell['color'][0] // 8 + 16, cell['color'][1] // 8 + 22, cell['color'][2] // 8 + 36)
        btn_border = (cell['color'][0] // 3 + 30, cell['color'][1] // 3 + 38, cell['color'][2] // 3 + 55)
        draw.rounded_rectangle(
            [cx - btn_w//2, btn_y - btn_h//2, cx + btn_w//2, btn_y + btn_h//2],
            radius=26,
            fill=btn_bg,
            outline=btn_border,
            width=2
        )

        draw_shaped_text(img, draw, cx, y1 + 488, cell['title'], font_bold_path, 108, (255, 255, 255), font_title, anchor='mm')
        draw_shaped_text(img, draw, cx, y1 + 616, cell['sub'], font_med_path, 50, (158, 174, 200), font_sub, anchor='mm')
        draw_shaped_text(img, draw, cx, btn_y - 2, cell['action_text'], font_bold_path, 40, cell['color'], font_tag, anchor='mm')

    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()

async def setup_default_rich_menu(base_url: str) -> dict:
    """สร้าง ล้างเมนูเก่า และผูก Rich Menu สไตล์ Hallmark เข้ากับ LINE Bot โดยอัตโนมัติ"""
    try:
        with ApiClient(configuration) as api_client:
            line_bot_api = MessagingApi(api_client)
            blob_api = MessagingApiBlob(api_client)

            # 1. ล้าง Rich Menu เดิมทั้งหมดเพื่อไม่ให้แคชเก่าค้างหรือชนขีดจำกัด
            try:
                old_menus = line_bot_api.get_rich_menu_list()
                for m in old_menus.richmenus:
                    try:
                        line_bot_api.delete_rich_menu(m.rich_menu_id)
                        logger.info(f"Deleted old rich menu: {m.rich_menu_id}")
                    except Exception:
                        pass
            except Exception as e:
                logger.warning(f"Could not list old rich menus: {e}")

            # 2. กำหนดพื้นที่ปุ่ม 6 ช่อง
            areas = [
                RichMenuArea(
                    bounds=RichMenuBounds(x=0, y=0, width=833, height=843),
                    action=MessageAction(text="สรุปวันนี้")
                ),
                RichMenuArea(
                    bounds=RichMenuBounds(x=833, y=0, width=833, height=843),
                    action=MessageAction(text="สรุปเดือนนี้")
                ),
                RichMenuArea(
                    bounds=RichMenuBounds(x=1666, y=0, width=834, height=843),
                    action=URIAction(uri=f"{base_url}/dashboard")
                ),
                RichMenuArea(
                    bounds=RichMenuBounds(x=0, y=843, width=833, height=843),
                    action=MessageAction(text="เงินตั้งต้น")
                ),
                RichMenuArea(
                    bounds=RichMenuBounds(x=833, y=843, width=833, height=843),
                    action=MessageAction(text="ดูยอดคงเหลือ")
                ),
                RichMenuArea(
                    bounds=RichMenuBounds(x=1666, y=843, width=834, height=843),
                    action=MessageAction(text="AI Coach")
                )
            ]

            rich_menu_req = RichMenuRequest(
                size=RichMenuSize(width=2500, height=1686),
                selected=True,
                name="MoneyTrackerHallmarkMenuV2",
                chat_bar_text="💰 เมนูการเงิน",
                areas=areas
            )

            res = line_bot_api.create_rich_menu(rich_menu_req)
            rich_menu_id = res.rich_menu_id

            # 3. อัปโหลดภาพ Hallmark Rich Menu ไปยัง LINE
            image_bytes = generate_rich_menu_image()
            blob_api.set_rich_menu_image(
                rich_menu_id=rich_menu_id,
                body=image_bytes,
                _headers={'Content-Type': 'image/png'}
            )

            # 4. ตั้งเป็นเมนูเริ่มต้นของ Bot
            line_bot_api.set_default_rich_menu(rich_menu_id)
            logger.info(f"Hallmark Rich Menu setup successfully: {rich_menu_id}")
            return {"success": True, "rich_menu_id": rich_menu_id}
    except Exception as e:
        logger.error(f"Failed to setup Rich Menu: {e}", exc_info=True)
        return {"success": False, "error": str(e)}

