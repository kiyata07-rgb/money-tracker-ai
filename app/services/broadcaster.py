import asyncio
import json
import logging
from typing import Dict, Any, List, Optional, Callable, Tuple

logger = logging.getLogger("money_tracker.broadcaster")

# รายการ Queue และเจ้าของสิทธิ์ของ Client ที่เปิดหน้า Dashboard อยู่: (queue, user_id, is_admin)
_dashboard_subscribers: List[Tuple[asyncio.Queue, Optional[str], bool]] = []
_cache_clear_callbacks: List[Callable[[], None]] = []

def register_cache_clear_callback(cb: Callable[[], None]):
    """ลงทะเบียนฟังก์ชันสำหรับล้าง Cache เมื่อมีข้อมูลเปลี่ยนแปลง"""
    if cb not in _cache_clear_callbacks:
        _cache_clear_callbacks.append(cb)

def subscribe_dashboard(user_id: Optional[str] = None, is_admin: bool = False) -> asyncio.Queue:
    """ลงทะเบียนรับ SSE Event เมื่อเปิดหน้าเว็บ Dashboard (แยกตาม user_id เพื่อความปลอดภัย)"""
    queue = asyncio.Queue(maxsize=50)
    _dashboard_subscribers.append((queue, user_id, is_admin))
    logger.info(f"Dashboard client connected. Total subscribers: {len(_dashboard_subscribers)}")
    return queue

def unsubscribe_dashboard(queue: asyncio.Queue):
    """ยกเลิกการรับเมื่อปิดหน้าเว็บ Dashboard"""
    for idx, (q, _, _) in enumerate(_dashboard_subscribers):
        if q is queue:
            _dashboard_subscribers.pop(idx)
            logger.info(f"Dashboard client disconnected. Remaining subscribers: {len(_dashboard_subscribers)}")
            break

async def broadcast_event(event_type: str = "transaction_updated", data: Optional[Dict[str, Any]] = None):
    """
    ส่งสัญญาณแจ้งเตือนไปยังหน้า Dashboard ที่ตรงกับสิทธิ์ของผู้ใช้แบบ Real-Time ทันที
    และสั่งล้าง In-memory cache อัตโนมัติ
    """
    # 1. ล้าง Cache ที่เกี่ยวข้อง
    for cb in _cache_clear_callbacks:
        try:
            cb()
        except Exception as e:
            logger.error(f"Error executing cache clear callback: {e}")

    # 2. แจ้งเตือน Clients ที่เชื่อมต่ออยู่ (กรองตาม user_id เพื่อไม่ให้ข้อมูลข้ามบัญชี)
    if not _dashboard_subscribers:
        return

    event_data = data or {}
    target_user_id = event_data.get("user_id")
    payload = json.dumps({"event": event_type, "data": event_data})
    dead_queues = []
    for q, sub_user_id, sub_is_admin in list(_dashboard_subscribers):
        if target_user_id and sub_user_id is not None and not sub_is_admin and sub_user_id != target_user_id:
            continue
        try:
            q.put_nowait(payload)
        except Exception:
            dead_queues.append(q)

    for dq in dead_queues:
        unsubscribe_dashboard(dq)

    logger.debug(f"Broadcasted event '{event_type}' to {len(_dashboard_subscribers)} dashboard clients")

def get_subscriber_count() -> int:
    """ส่งกลับจำนวน Subscriber ที่เปิดหน้าเว็บและเชื่อมต่อ SSE ในขณะนี้"""
    return len(_dashboard_subscribers)
