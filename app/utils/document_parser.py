"""文档解析工具：格式校验、文本抽取与扫描版 PDF 页面渲染。"""

from __future__ import annotations

import io
import logging
import uuid
import zipfile
from pathlib import Path

from app.core.exceptions import BadRequestError

logger = logging.getLogger(__name__)

_ZIP_MARKERS = {
    ".docx": "word/document.xml",
    ".xlsx": "xl/workbook.xml",
    ".pptx": "ppt/presentation.xml",
}


def validate_document_magic(suffix: str, data: bytes) -> None:
    """按扩展名校验文件头，拦截伪装扩展名的无效文件。"""
    if suffix == ".pdf":
        if not data.startswith(b"%PDF-"):
            raise BadRequestError("PDF 文件内容无效")
        return
    if suffix in _ZIP_MARKERS:
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                names = set(archive.namelist())
        except zipfile.BadZipFile as exc:
            raise BadRequestError("文件内容无效或已损坏") from exc
        if _ZIP_MARKERS[suffix] not in names:
            raise BadRequestError("文件内容与扩展名不匹配")


def read_text_bytes(data: bytes) -> str:
    """按常见中文编码尝试解码文本文件。"""
    for encoding in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="ignore")


def extract_docx(path: Path) -> str:
    from docx import Document

    document = Document(str(path))
    lines = [p.text.strip() for p in document.paragraphs if p.text.strip()]
    for table in document.tables:
        for row in table.rows:
            cells = [cell.text.strip() for cell in row.cells]
            if any(cells):
                lines.append(" | ".join(cells))
    return "\n".join(lines)


def extract_xlsx(path: Path) -> str:
    from openpyxl import load_workbook

    workbook = load_workbook(str(path), read_only=True, data_only=True)
    lines: list[str] = []
    try:
        for sheet in workbook.worksheets:
            lines.append(f"## 工作表：{sheet.title}")
            for row in sheet.iter_rows(values_only=True):
                values = ["" if cell is None else str(cell) for cell in row]
                if any(value.strip() for value in values):
                    lines.append("\t".join(values))
    finally:
        workbook.close()
    return "\n".join(lines)


def extract_pptx(path: Path) -> str:
    from pptx import Presentation

    presentation = Presentation(str(path))
    lines: list[str] = []
    for index, slide in enumerate(presentation.slides, 1):
        lines.append(f"## 幻灯片 {index}")
        for shape in slide.shapes:
            if getattr(shape, "has_text_frame", False):
                for paragraph in shape.text_frame.paragraphs:
                    text = "".join(run.text for run in paragraph.runs).strip()
                    if text:
                        lines.append(text)
            if getattr(shape, "has_table", False):
                for row in shape.table.rows:
                    cells = [cell.text.strip() for cell in row.cells]
                    if any(cells):
                        lines.append(" | ".join(cells))
    return "\n".join(lines)


def render_pdf_pages(
    path: Path, output_dir: Path, pages: list[int], max_pages: int
) -> list[Path]:
    """把扫描版 PDF 页面渲染成 JPEG，返回渲染后的文件路径列表。"""
    import fitz

    output_dir.mkdir(parents=True, exist_ok=True)
    rendered: list[Path] = []
    document = fitz.open(str(path))
    try:
        for page_no in pages[:max_pages]:
            page = document[page_no]
            max_side = max(page.rect.width, page.rect.height) or 1
            zoom = min(2.0, 1600 / max_side)
            pixmap = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom))
            stored = output_dir / f"{uuid.uuid4().hex}-p{page_no + 1}.jpg"
            pixmap.save(str(stored), jpg_quality=80)
            rendered.append(stored)
    finally:
        document.close()
    return rendered


def extract_pdf(
    path: Path,
    output_dir: Path,
    *,
    min_chars_per_page: int,
    max_pages: int,
) -> tuple[str, int, list[Path] | None]:
    import fitz

    document = fitz.open(str(path))
    try:
        page_count = document.page_count
        texts: list[str] = []
        scan_pages: list[int] = []
        for index in range(page_count):
            text = (document[index].get_text("text") or "").strip()
            if len(text) < min_chars_per_page:
                scan_pages.append(index)
            elif text:
                texts.append(f"## 第 {index + 1} 页\n{text}")
    finally:
        document.close()

    page_images: list[Path] | None = None
    if scan_pages:
        page_images = render_pdf_pages(path, output_dir, scan_pages, max_pages) or None
        if len(scan_pages) > max_pages:
            logger.info(
                "pdf scan pages truncated",
                extra={
                    "extra_fields": {
                        "scan_pages": len(scan_pages),
                        "rendered": max_pages,
                    }
                },
            )
        texts.append(
            f"（该 PDF 有 {len(scan_pages)} 页为扫描件/无文本，已渲染前 "
            f"{len(page_images or [])} 页为图片供视觉理解）"
        )
    return "\n\n".join(texts), page_count, page_images


def extract_document(
    path: Path,
    suffix: str,
    data: bytes,
    output_dir: Path,
    *,
    min_chars_per_page: int,
    max_pages: int,
) -> tuple[str, int | None, list[Path] | None]:
    """按扩展名解析文档，返回 ``(文本, 页数, 扫描页图片路径)``。"""
    if suffix == ".txt":
        return read_text_bytes(data), None, None
    if suffix == ".docx":
        return extract_docx(path), None, None
    if suffix == ".xlsx":
        return extract_xlsx(path), None, None
    if suffix == ".pptx":
        return extract_pptx(path), None, None
    if suffix == ".pdf":
        return extract_pdf(
            path, output_dir, min_chars_per_page=min_chars_per_page, max_pages=max_pages
        )
    raise BadRequestError(f"不支持的文件类型：{suffix}")
