"""文件上传与下载接口：支持图片与常见文档，全部要求登录并按用户隔离。"""

from __future__ import annotations

from fastapi import APIRouter, File, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import select

from app.api.deps import CurrentUser, DbSession
from app.core.exceptions import NotFoundError
from app.models.attachment import Attachment
from app.schemas.chat import UploadOut
from app.services import attachments as attachment_service

router = APIRouter()


@router.post("/upload", response_model=UploadOut)
def upload_file(
    user: CurrentUser, db: DbSession, file: UploadFile = File(...)
) -> UploadOut:
    """上传图片或文档：图片会归一化，文档会提取文本，扫描版 PDF 会渲染页面图。"""
    attachment = attachment_service.save_upload(db, file=file, user_id=user.id)
    return UploadOut(
        id=attachment.id,
        kind=attachment.kind,
        filename=attachment.filename,
        mime=attachment.mime,
        size=attachment.size,
        width=attachment.width,
        height=attachment.height,
        page_count=attachment.page_count,
        has_text=bool(attachment.extracted_text),
        has_page_images=bool(attachment.page_images),
        text_preview=attachment_service.preview_text(attachment),
    )


@router.get("/{attachment_id}")
def download_file(
    attachment_id: int, db: DbSession, user: CurrentUser
) -> FileResponse:
    """取附件原文件/归一化图片；只能取自己的附件。"""
    attachment = db.scalars(
        select(Attachment).where(
            Attachment.id == attachment_id, Attachment.user_id == user.id
        )
    ).first()
    if attachment is None:
        raise NotFoundError("附件不存在")
    path = attachment_service.resolve_path(attachment.storage_path)
    if not path.is_file():
        raise NotFoundError("附件文件不存在")
    return FileResponse(
        path,
        media_type=attachment.mime,
        filename=attachment.filename,
        content_disposition_type="inline",
    )
