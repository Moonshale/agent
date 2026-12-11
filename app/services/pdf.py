"""PDF 文本提取（上传后预处理，供后续入库/问答使用）。"""

from __future__ import annotations

from pathlib import Path


def extract_text(path: Path) -> str:
    from pypdf import PdfReader

    reader = PdfReader(str(path))
    return "\n".join((page.extract_text() or "") for page in reader.pages).strip()
