"""多模态附件测试：上传校验、文本抽取、PDF 页面截图、对话消息构造与视觉路由。"""

from __future__ import annotations

import io
from pathlib import Path

import fitz
import pytest
from docx import Document
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage, HumanMessage
from openpyxl import Workbook
from PIL import Image
from pptx import Presentation


@pytest.fixture
def upload_dir(tmp_path: Path, monkeypatch):
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "upload_dir", tmp_path)
    return tmp_path


def _png_bytes(size: tuple[int, int] = (120, 80)) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGBA", size, (30, 120, 220, 180)).save(buffer, format="PNG")
    return buffer.getvalue()


def _docx_bytes() -> bytes:
    buffer = io.BytesIO()
    document = Document()
    document.add_paragraph("季度报告：营收同比增长 20%")
    table = document.add_table(rows=1, cols=2)
    table.rows[0].cells[0].text = "部门"
    table.rows[0].cells[1].text = "研发"
    document.save(buffer)
    return buffer.getvalue()


def _xlsx_bytes() -> bytes:
    buffer = io.BytesIO()
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "成绩"
    sheet.append(["姓名", "得分"])
    sheet.append(["张三", 95])
    workbook.save(buffer)
    return buffer.getvalue()


def _pptx_bytes() -> bytes:
    buffer = io.BytesIO()
    presentation = Presentation()
    slide = presentation.slides.add_slide(presentation.slide_layouts[1])
    slide.shapes.title.text = "项目汇报"
    slide.placeholders[1].text = "进度正常"
    presentation.save(buffer)
    return buffer.getvalue()


def _pdf_bytes(text: str | None) -> bytes:
    document = fitz.open()
    page = document.new_page()
    if text:
        # 内置 latin 字体无法渲染中文，测试文本用 ASCII 校验提取链路
        page.insert_text((72, 72), text)
    data = document.tobytes()
    document.close()
    return data


def _register(client: TestClient, username: str) -> dict[str, str]:
    response = client.post(
        "/api/v1/auth/register",
        json={"username": username, "password": "secret123"},
    )
    assert response.status_code == 201
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def test_upload_image_normalized_and_download(
    client: TestClient, auth_headers: dict[str, str], upload_dir: Path
) -> None:
    response = client.post(
        "/api/v1/files/upload",
        files={"file": ("photo.png", _png_bytes((3000, 2000)), "image/png")},
        headers=auth_headers,
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["kind"] == "image"
    assert body["mime"] == "image/jpeg"
    assert body["width"] == 2048
    assert body["height"] <= 2048

    downloaded = client.get(f"/api/v1/files/{body['id']}", headers=auth_headers)
    assert downloaded.status_code == 200
    assert downloaded.headers["content-type"].startswith("image/jpeg")
    # 归一化后确实是 JPEG
    Image.open(io.BytesIO(downloaded.content)).verify()

    # 其他用户不能下载
    other_headers = _register(client, "other_image")
    assert (
        client.get(f"/api/v1/files/{body['id']}", headers=other_headers).status_code
        == 404
    )


def test_upload_rejects_invalid_image_and_extension(
    client: TestClient, auth_headers: dict[str, str], upload_dir: Path
) -> None:
    fake = client.post(
        "/api/v1/files/upload",
        files={"file": ("fake.png", b"not an image", "image/png")},
        headers=auth_headers,
    )
    assert fake.status_code == 400

    executable = client.post(
        "/api/v1/files/upload",
        files={"file": ("tool.exe", b"MZ", "application/octet-stream")},
        headers=auth_headers,
    )
    assert executable.status_code == 400

    disguised = client.post(
        "/api/v1/files/upload",
        files={"file": ("fake.docx", b"plain text", "application/octet-stream")},
        headers=auth_headers,
    )
    assert disguised.status_code == 400


def test_upload_text_documents_extract_text(
    client: TestClient, auth_headers: dict[str, str], upload_dir: Path
) -> None:
    cases = [
        ("note.txt", "你好，知识库".encode(), "你好"),
        ("report.docx", _docx_bytes(), "营收同比增长"),
        ("score.xlsx", _xlsx_bytes(), "张三"),
        ("deck.pptx", _pptx_bytes(), "项目汇报"),
        ("law.pdf", _pdf_bytes("Statute of limitations is three years"), "Statute"),
    ]
    for filename, data, expected in cases:
        response = client.post(
            "/api/v1/files/upload",
            files={"file": (filename, data, "application/octet-stream")},
            headers=auth_headers,
        )
        assert response.status_code == 200, f"{filename}: {response.text}"
        body = response.json()
        assert body["kind"] == "file"
        assert body["has_text"] is True
        assert expected in body["text_preview"]
        if filename.endswith(".pdf"):
            assert body["page_count"] == 1


def test_scanned_pdf_renders_page_images(
    client: TestClient, auth_headers: dict[str, str], upload_dir: Path
) -> None:
    response = client.post(
        "/api/v1/files/upload",
        files={"file": ("scan.pdf", _pdf_bytes(None), "application/pdf")},
        headers=auth_headers,
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["kind"] == "file"
    assert body["page_count"] == 1
    assert body["has_page_images"] is True
    assert body["text_preview"] and "扫描件" in body["text_preview"]


def test_chat_persists_attachments_and_passes_to_agent(
    client: TestClient, auth_headers: dict[str, str], upload_dir: Path, monkeypatch
) -> None:
    from app.api.v1 import chat as chat_api

    uploaded = client.post(
        "/api/v1/files/upload",
        files={"file": ("note.txt", "合同约定：付款周期 30 天".encode(), "text/plain")},
        headers=auth_headers,
    ).json()

    captured: dict = {}

    def fake_answer(message, **kwargs):
        captured["message"] = message
        captured["attachments"] = kwargs.get("attachments")
        return "已读取文档", []

    monkeypatch.setattr(chat_api, "answer_question", fake_answer)

    response = client.post(
        "/api/v1/chat",
        json={"message": "总结一下", "attachment_ids": [uploaded["id"]]},
        headers=auth_headers,
    )
    assert response.status_code == 200, response.text
    assert captured["attachments"][0]["id"] == uploaded["id"]
    assert "付款周期 30 天" in captured["attachments"][0]["text"]

    conversation_id = response.json()["conversation_id"]
    detail = client.get(
        f"/api/v1/conversations/{conversation_id}", headers=auth_headers
    ).json()
    user_message = detail["messages"][0]
    assert user_message["attachments"][0]["filename"] == "note.txt"
    assert user_message["attachments"][0]["kind"] == "file"

    # 不带文字只带附件也可以发送
    empty_text = client.post(
        "/api/v1/chat",
        json={"message": "", "attachment_ids": [uploaded["id"]]},
        headers=auth_headers,
    )
    assert empty_text.status_code == 200, empty_text.text

    # 别人的附件不能用于对话
    other_headers = _register(client, "other_chat")
    denied = client.post(
        "/api/v1/chat",
        json={"message": "总结", "attachment_ids": [uploaded["id"]]},
        headers=other_headers,
    )
    assert denied.status_code == 404


def test_build_user_content_multimodal_and_limits(tmp_path: Path) -> None:
    from app.services import agent

    image_path = tmp_path / "a.jpg"
    Image.new("RGB", (20, 20), (255, 0, 0)).save(image_path, format="JPEG")

    content, used = agent._build_user_content(
        "看看这两张图",
        [
            {"kind": "image", "filename": "a.jpg", "path": str(image_path)},
            {"kind": "image", "filename": "b.jpg", "path": str(image_path)},
        ],
        is_current=True,
        max_images=1,
    )
    assert used == 1
    assert isinstance(content, list)
    image_blocks = [part for part in content if part.get("type") == "image_url"]
    assert len(image_blocks) == 1
    assert image_blocks[0]["image_url"]["url"].startswith("data:image/jpeg;base64,")
    texts = "\n".join(part["text"] for part in content if part.get("type") == "text")
    assert "[图片: a.jpg]" in texts
    assert "[图片: b.jpg（未重新发送原图）]" in texts


def test_initial_state_current_images_take_priority(tmp_path: Path) -> None:
    from app.core.config import get_settings
    from app.services import agent

    image_path = tmp_path / "a.jpg"
    Image.new("RGB", (20, 20), (255, 0, 0)).save(image_path, format="JPEG")
    attachment = {"kind": "image", "filename": "a.jpg", "path": str(image_path)}
    old_image = {"kind": "image", "filename": "old.jpg", "path": str(image_path)}
    settings = get_settings()
    previous = settings.vision_max_images
    settings.vision_max_images = 1
    try:
        state = agent._initial_state(
            "当前问题",
            [{"role": "user", "content": "上一轮", "attachments": [old_image]}],
            None,
            None,
            attachments=[attachment],
        )
    finally:
        settings.vision_max_images = previous

    messages = state["messages"]
    current = messages[-1]
    assert agent._count_images([current]) == 1
    history = messages[-2]
    assert agent._count_images([history]) == 0
    assert "未重新发送原图" in agent._message_text(history)


def test_document_text_does_not_trigger_vision(tmp_path: Path) -> None:
    from app.services import agent

    content, used = agent._build_user_content(
        "总结",
        [
            {
                "kind": "file",
                "filename": "note.txt",
                "mime": "text/plain",
                "text": "合同约定：付款周期 30 天",
            }
        ],
        is_current=True,
        max_images=6,
    )
    assert used == 0
    assert isinstance(content, str)
    assert "付款周期 30 天" in content


def test_scanned_pdf_pages_trigger_vision(tmp_path: Path) -> None:
    from app.services import agent

    page_path = tmp_path / "p1.jpg"
    Image.new("RGB", (20, 20), (255, 255, 255)).save(page_path, format="JPEG")
    content, used = agent._build_user_content(
        "图里写了什么",
        [
            {
                "kind": "file",
                "filename": "scan.pdf",
                "mime": "application/pdf",
                "page_count": 1,
                "page_images": [str(page_path)],
                "text": "（扫描件）",
            }
        ],
        is_current=True,
        max_images=6,
    )
    assert used == 1
    assert isinstance(content, list)
    assert any(part.get("type") == "image_url" for part in content)


def test_vision_routing_and_tool_binding(tmp_path: Path, monkeypatch) -> None:
    from app.services import agent

    image_path = tmp_path / "a.jpg"
    Image.new("RGB", (20, 20), (255, 0, 0)).save(image_path, format="JPEG")

    class FakeLLM:
        def __init__(self) -> None:
            self.calls: list[list] = []

        def invoke(self, messages):
            self.calls.append(list(messages))
            return AIMessage(content="图里是一只红色方块。")

    vision = FakeLLM()
    text = FakeLLM()
    monkeypatch.setattr(agent, "get_vision_llm_with_tools", lambda: vision)
    monkeypatch.setattr(agent, "get_llm_with_tools", lambda: text)
    monkeypatch.setattr(agent, "search_documents", lambda *a, **k: [])

    answer, _ = agent.answer_question(
        "图里是什么",
        attachments=[{"kind": "image", "filename": "a.jpg", "path": str(image_path)}],
    )
    assert answer == "图里是一只红色方块。"
    assert len(vision.calls) == 1
    assert text.calls == []


def test_sanitize_strips_non_human_images(tmp_path: Path) -> None:
    from app.services import agent

    image_block = {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64,AAA"}}
    human = HumanMessage(content=[{"type": "text", "text": "看图"}, image_block])
    assistant = AIMessage(content=[{"type": "text", "text": "已看到"}, image_block])
    sanitized = agent._sanitize_messages([human, assistant])
    assert agent._count_images([sanitized[0]]) == 1
    assert agent._count_images([sanitized[1]]) == 0


def test_trace_llm_input_redacts_base64(tmp_path: Path) -> None:
    from app.services import agent

    image_path = tmp_path / "a.jpg"
    Image.new("RGB", (20, 20), (255, 0, 0)).save(image_path, format="JPEG")
    content, _ = agent._build_user_content(
        "看图",
        [{"kind": "image", "filename": "a.jpg", "path": str(image_path)}],
        is_current=True,
        max_images=1,
    )
    formatted = agent._format_llm_input([HumanMessage(content=content)])
    assert "[图片: a.jpg]" in formatted
    assert "[图片 1 张，base64 已省略]" in formatted
    assert "data:image/jpeg;base64," not in formatted
    assert len(formatted) < 500
