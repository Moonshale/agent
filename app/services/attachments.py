"""附件服务：图片归一化、文档文本抽取、扫描版 PDF 渲染与对话上下文物化。"""

from __future__ import annotations

import base64
import hashlib
import io
import logging
import uuid
from pathlib import Path
from typing import Any

from fastapi import UploadFile
from PIL import Image, ImageOps, UnidentifiedImageError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.exceptions import BadRequestError, NotFoundError
from app.models.attachment import Attachment
from app.utils import document_parser

logger = logging.getLogger(__name__)

IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".gif", ".webp"}
DOC_SUFFIXES = {".pdf", ".docx", ".xlsx", ".pptx", ".txt"}
TEXT_PREVIEW_CHARS = 500
HISTORY_DOC_EXCERPT_CHARS = 4000

_IMAGE_PIL_FORMATS = {"JPEG", "PNG", "GIF", "WEBP"}
_DOC_MIME = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ".txt": "text/plain",
}


def resolve_path(relative: str) -> Path:
    path = Path(relative)
    if path.is_absolute():
        return path
    return get_settings().upload_dir / path


def _user_dir(user_id: str) -> Path:
    directory = get_settings().upload_dir / str(user_id)
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def _kind_for(filename: str) -> tuple[str, str]:
    suffix = Path(filename or "").suffix.lower()
    if suffix in IMAGE_SUFFIXES:
        return "image", suffix
    if suffix in DOC_SUFFIXES:
        return "file", suffix
    raise BadRequestError(f"不支持的文件类型：{suffix or '未知'}")


def _read_upload(file: UploadFile, limit: int) -> bytes:
    data = file.file.read(limit + 1)
    if len(data) > limit:
        raise BadRequestError(f"文件过大，最大支持 {limit // (1024 * 1024)}MB")
    if not data:
        raise BadRequestError("文件为空")
    return data


def _process_image(data: bytes, filename: str, user_id: str) -> dict[str, Any]:
    try:
        image = Image.open(io.BytesIO(data))
        fmt = (image.format or "").upper()
        if fmt not in _IMAGE_PIL_FORMATS:
            raise BadRequestError("仅支持 JPEG、PNG、GIF、WebP 图片")
        image.load()
    except BadRequestError:
        raise
    except (UnidentifiedImageError, OSError) as exc:
        raise BadRequestError("图片内容无法识别或已损坏") from exc

    image = ImageOps.exif_transpose(image)
    if getattr(image, "is_animated", False):
        image.seek(0)
    if image.mode in ("RGBA", "LA", "P"):
        rgba = image.convert("RGBA")
        background = Image.new("RGB", rgba.size, (255, 255, 255))
        background.paste(rgba, mask=rgba.split()[-1])
        image = background
    elif image.mode != "RGB":
        image = image.convert("RGB")

    settings = get_settings()
    image.thumbnail((settings.image_max_side, settings.image_max_side), Image.LANCZOS)
    stored = _user_dir(user_id) / f"{uuid.uuid4().hex}.jpg"
    image.save(stored, format="JPEG", quality=settings.image_jpeg_quality, optimize=True)
    stored_bytes = stored.read_bytes()
    return {
        "kind": "image",
        "filename": filename,
        "mime": "image/jpeg",
        "size": len(stored_bytes),
        "sha256": hashlib.sha256(data).hexdigest(),
        "width": image.width,
        "height": image.height,
        "storage_path": str(stored.relative_to(settings.upload_dir)),
        "extracted_text": None,
        "page_count": None,
        "page_images": None,
    }


def _process_doc(data: bytes, filename: str, suffix: str, user_id: str) -> dict[str, Any]:
    document_parser.validate_document_magic(suffix, data)
    settings = get_settings()
    stored = _user_dir(user_id) / f"{uuid.uuid4().hex}{suffix}"
    stored.write_bytes(data)
    try:
        text, page_count, page_files = document_parser.extract_document(
            stored,
            suffix,
            data,
            stored.parent,
            min_chars_per_page=settings.pdf_vision_min_chars_per_page,
            max_pages=settings.pdf_vision_max_pages,
        )
    except BadRequestError:
        stored.unlink(missing_ok=True)
        raise
    except Exception as exc:
        stored.unlink(missing_ok=True)
        logger.warning(
            "document extract failed",
            extra={"extra_fields": {"suffix": suffix, "error_type": type(exc).__name__}},
        )
        raise BadRequestError(f"文档解析失败：{type(exc).__name__}") from exc
    text = text.strip()[: settings.document_max_chars]
    page_images = (
        [str(item.relative_to(settings.upload_dir)) for item in page_files]
        if page_files
        else None
    )
    return {
        "kind": "file",
        "filename": filename,
        "mime": _DOC_MIME.get(suffix, "application/octet-stream"),
        "size": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
        "width": None,
        "height": None,
        "storage_path": str(stored.relative_to(settings.upload_dir)),
        "extracted_text": text or None,
        "page_count": page_count,
        "page_images": page_images,
    }


def save_upload(db: Session, *, file: UploadFile, user_id: str) -> Attachment:
    """校验并保存上传文件，完成文本抽取 / 图片归一化后落库。"""
    filename = Path(file.filename or "未命名").name
    kind, suffix = _kind_for(filename)
    settings = get_settings()
    if kind == "image":
        data = _read_upload(file, settings.image_max_upload_bytes)
        payload = _process_image(data, filename, user_id)
    else:
        data = _read_upload(file, settings.file_max_upload_bytes)
        payload = _process_doc(data, filename, suffix, user_id)

    attachment = Attachment(user_id=user_id, **payload)
    db.add(attachment)
    db.commit()
    db.refresh(attachment)
    return attachment


def snapshot(attachment: Attachment) -> dict[str, Any]:
    """存进消息/返回给前端的轻量快照。"""
    return {
        "id": attachment.id,
        "kind": attachment.kind,
        "filename": attachment.filename,
        "mime": attachment.mime,
        "size": attachment.size,
        "width": attachment.width,
        "height": attachment.height,
        "page_count": attachment.page_count,
        "has_text": bool(attachment.extracted_text),
        "has_page_images": bool(attachment.page_images),
    }


def materialize(attachment: Attachment) -> dict[str, Any]:
    """把附件展开成对话构造所需的完整内容（文本、图片路径）。"""
    return {
        **snapshot(attachment),
        "text": attachment.extracted_text or "",
        "path": str(resolve_path(attachment.storage_path)) if attachment.storage_path else None,
        "page_images": [str(resolve_path(item)) for item in (attachment.page_images or [])],
    }


def load_owned(
    db: Session, attachment_ids: list[int], user_id: str
) -> list[Attachment]:
    """按顺序取当前用户拥有的附件；任一缺失都按不存在处理。"""
    if not attachment_ids:
        return []
    unique_ids = list(dict.fromkeys(attachment_ids))
    rows = list(
        db.scalars(
            select(Attachment).where(
                Attachment.id.in_(unique_ids), Attachment.user_id == user_id
            )
        ).all()
    )
    by_id = {row.id: row for row in rows}
    if len(by_id) != len(unique_ids):
        raise NotFoundError("附件不存在或无权访问")
    return [by_id[item_id] for item_id in unique_ids]


def hydrate_history(
    db: Session, history: list[dict[str, Any]], user_id: str
) -> list[dict[str, Any]]:
    """给历史消息里的附件快照补齐文本与路径，供模型理解前几轮上传的内容。"""
    ids = {
        int(item["id"])
        for message in history
        for item in (message.get("attachments") or [])
        if isinstance(item, dict) and item.get("id") is not None
    }
    if not ids:
        return history
    rows = {
        row.id: row
        for row in db.scalars(
            select(Attachment).where(
                Attachment.id.in_(ids), Attachment.user_id == user_id
            )
        ).all()
    }
    hydrated: list[dict[str, Any]] = []
    for message in history:
        attachments = message.get("attachments") or []
        if not attachments:
            hydrated.append(message)
            continue
        enriched = []
        for item in attachments:
            row = rows.get(int(item.get("id") or 0)) if isinstance(item, dict) else None
            enriched.append(materialize(row) if row is not None else item)
        hydrated.append({**message, "attachments": enriched})
    return hydrated


def image_data_url(path: str | Path) -> str:
    """读取归一化后的 JPEG 图片并编码成 data URL。"""
    data = Path(path).read_bytes()
    return f"data:image/jpeg;base64,{base64.b64encode(data).decode('ascii')}"


def preview_text(attachment: Attachment) -> str | None:
    if attachment.kind == "image":
        return None
    if attachment.extracted_text:
        return attachment.extracted_text[:TEXT_PREVIEW_CHARS]
    if attachment.page_images:
        return f"扫描版文档，共 {attachment.page_count or len(attachment.page_images)} 页，已转图片识别"
    return None
