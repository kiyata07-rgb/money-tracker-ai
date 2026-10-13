import asyncio
import json
import logging
from typing import Dict, Any, List, Optional, Callable

logger = logging.getLogger("money_tracker.broadcaster")

# รายการ Queue ของ Client ที่เปิดหน้า Dashboard อยู่
_dashboard_subscribers: List[asyncio.Queue] = []
_cache_clear_callbacks: List[Callable[[], None]] = []

def register_cache_clear_callback(cb: Callable[[], None]):
    """ลงทะเบียนฟังก์ชันสำหรับล้าง Cache เมื่อมีข้อมูลเปลี่ยนแปลง"""
    if cb not in _cache_clear_callbacks:
        _cache_clear_callbacks.append(cb)

def subscribe_dashboard() -> asyncio.Queue:
    """ลงทะเบียนรับ SSE Event เมื่อเปิดหน้าเว็บ Dashboard"""
    queue = asyncio.Queue(maxsize=50)
    _dashboard_subscribers.append(queue)
    logger.info(f"Dashboard client connected. Total subscribers: {len(_dashboard_subscribers)}")
    return queue

def unsubscribe_dashboard(queue: asyncio.Queue):
    """ยกเลิกการรับเมื่อปิดหน้าเว็บ Dashboard"""
    if queue in _dashboard_subscribers:
        _dashboard_subscribers.remove(queue)
        logger.info(f"Dashboard client disconnected. Remaining subscribers: {len(_dashboard_subscribers)}")

async def broadcast_event(event_type: str = "transaction_updated", data: Optional[Dict[str, Any]] = None):
    """
    ส่งสัญญาณแจ้งเตือนไปยังหน้า Dashboard ทุกหน้าที่เปิดอยู่แบบ Real-Time ทันที
    และสั่งล้าง In-memory cache อัตโนมัติ
    """
    # 1. ล้าง Cache ที่เกี่ยวข้อง
    for cb in _cache_clear_callbacks:
        try:
            cb()
        except Exception as e:
            logger.error(f"Error executing cache clear callback: {e}")

    # 2. แจ้งเตือน Clients ที่เชื่อมต่ออยู่
    if not _dashboard_subscribers:
        return

    payload = json.dumps({"event": event_type, "data": data or {}})
    dead_queues = []
    for q in _dashboard_subscribers:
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
