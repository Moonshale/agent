"""文件上传接口。"""

from __future__ import annotations

import uuid
from pathlib import Path

from fastapi import APIRouter, File, UploadFile

from app.api.deps import CurrentUser
from app.core.config import get_settings
from app.core.exceptions import BadRequestError
from app.schemas.chat import UploadOut
from app.services.pdf import extract_text

router = APIRouter()

ALLOWED_SUFFIXES = {".pdf", ".txt", ".md"}
PREVIEW_CHARS = 500


@router.post("/upload", response_model=UploadOut)
def upload_file(user: CurrentUser, file: UploadFile = File(...)) -> UploadOut:
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in ALLOWED_SUFFIXES:
        raise BadRequestError(f"不支持的文件类型：{suffix or '未知'}")

    upload_dir = get_settings().upload_dir
    upload_dir.mkdir(parents=True, exist_ok=True)
    stored = upload_dir / f"{uuid.uuid4().hex}{suffix}"

    size = 0
    with stored.open("wb") as fh:
        while chunk := file.file.read(1024 * 1024):
            fh.write(chunk)
            size += len(chunk)

    preview = (
        extract_text(stored)
        if suffix == ".pdf"
        else stored.read_text(encoding="utf-8", errors="ignore")
    )
    return UploadOut(filename=stored.name, size=size, text_preview=preview[:PREVIEW_CHARS] or None)
