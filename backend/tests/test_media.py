"""用内存中的真实文档和模拟推理服务验证附件链路，测试不会上传素材。"""
import json
from io import BytesIO
from types import SimpleNamespace

import httpx
import pytest
from docx import Document
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from app.api import media
from app.core.exceptions import AppError
from app.gateway.adapters.openai_compatible import OpenAICompatibleAdapter


def test_documents():
    """验证带中文表格的 Word 与含文本层的单页 PDF。"""
    doc = Document()
    doc.add_paragraph("需求")
    doc.add_table(rows=1, cols=1).cell(0, 0).text = "登录"
    buf = BytesIO()
    doc.save(buf)
    assert media.document_text("docx", buf.getvalue()) == "需求\n登录"

    writer = PdfWriter()
    page = writer.add_blank_page(width=300, height=300)
    font = DictionaryObject({NameObject("/Type"): NameObject("/Font"),
                             NameObject("/Subtype"): NameObject("/Type1"),
                             NameObject("/BaseFont"): NameObject("/Helvetica")})
    page["/Resources"][NameObject("/Font")] = DictionaryObject({NameObject("/F1"): font})
    stream = DecodedStreamObject()
    stream.set_data(b"BT /F1 12 Tf 20 200 Td (Hello PDF) Tj ET")
    page[NameObject("/Contents")] = writer._add_object(stream)
    buf = BytesIO()
    writer.write(buf)
    assert media.document_text("pdf", buf.getvalue()) == "Hello PDF"


@pytest.mark.parametrize("frames", [[], ["https://example.org"], ["/9j/"] * 7, ["abc"]])
def test_invalid_frames(frames):
    """拒绝空列表、外链、超量画面及非法编码。"""
    with pytest.raises(AppError):
        media.visual_message(json.dumps(frames).encode())


def test_vision_route(monkeypatch):
    """模拟六帧的顺序传输，检查鉴权依赖与视觉模型消息封装。"""
    async def chat(uid, role, messages, **kwargs):
        assert uid == "1" and role == "dev"
        assert len(messages[0]["content"]) == 7
        assert messages[0]["content"][1]["image_url"]["url"].startswith("data:image/jpeg;")
        return "操作步骤"

    gateway = SimpleNamespace(require_configured=lambda: None, connection_status=lambda: {"mode": "lan"}, chat=chat)
    monkeypatch.setattr(media, "get_gateway_router", lambda: gateway)
    app = FastAPI()
    app.include_router(media.router)
    app.dependency_overrides[media.get_current_user] = lambda: SimpleNamespace(id=1, role="dev")
    with TestClient(app) as client:
        result = client.post("/api/media/extract?kind=vision&mode=lan", json=["/9j/"] * 6)
        assert result.json() == {"text": "操作步骤"}


@pytest.mark.asyncio
async def test_transcription(monkeypatch):
    """检查音频以文件字段提交，并从兼容接口读取结果。"""
    def handle(request):
        assert request.url.path == "/v1/audio/transcriptions"
        assert b"speech.wav" in request.content and b"test-model" in request.content
        return httpx.Response(200, json={"text": "测试语音"})

    adapter = OpenAICompatibleAdapter(None)
    monkeypatch.setattr(adapter, "_client", lambda: httpx.AsyncClient(
        base_url="https://example.org/v1/", transport=httpx.MockTransport(handle)))
    assert await adapter.transcribe("wav", b"audio", "test-model") == "测试语音"
