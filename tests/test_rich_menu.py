import pytest
from starlette.testclient import TestClient
from app.main import app
from app.services.line_service import generate_rich_menu_image
from PIL import Image
import io

def test_generate_rich_menu_image():
    """ทดสอบว่า generate_rich_menu_image() สร้างภาพ PNG 2500x1686 ได้ถูกต้อง"""
    img_bytes = generate_rich_menu_image()
    assert isinstance(img_bytes, bytes)
    assert len(img_bytes) > 10000

    img = Image.open(io.BytesIO(img_bytes))
    assert img.size == (2500, 1686)
    assert img.format == "PNG"

def test_get_rich_menu_image_endpoint():
    """ทดสอบ endpoint GET /api/rich-menu-image"""
    client = TestClient(app)
    response = client.get("/api/rich-menu-image")
    assert response.status_code == 200
    assert response.headers["content-type"] == "image/png"
    assert len(response.content) > 10000
