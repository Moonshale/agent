"""扫描 ``data/rag_corpus``，解析「YAML front matter + 正文」。

语料目录约定::

    rag_corpus/
    ├── 01_中国古典诗文/
    │   ├── 01_诗经.txt
    │   └── ...
    ├── manifest.csv
    └── README.md

每个 .txt 的头部是::

    ---
    title: 诗经
    source: https://...
    license: public-domain
    fetched: 2026-12-04
    chars: 41416
    ---
    <正文>
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from .config import CORPUS_DIR

FRONT_MATTER_RE = re.compile(r"\A---\r?\n(.*?)\r?\n---[ \t]*\r?\n?", re.DOTALL)
KEY_VALUE_RE = re.compile(r"^([A-Za-z_][\w-]*)\s*:\s*(.*)$")

# 语料根目录下这些文件不是文档
_SKIP_NAMES = {"README.md", "manifest.csv", "failures.csv"}


@dataclass(frozen=True, slots=True)
class Document:
    """一篇原始语料。"""

    doc_id: str
    title: str
    category: str
    source: str
    license: str
    path: Path
    body: str


def parse_front_matter(raw: str) -> tuple[dict[str, str], str]:
    """拆出头部元数据与正文。没有 front matter 时返回空字典 + 原文。"""
    match = FRONT_MATTER_RE.match(raw)
    if not match:
        return {}, raw

    meta: dict[str, str] = {}
    for line in match.group(1).splitlines():
        kv = KEY_VALUE_RE.match(line.strip())
        if kv:
            meta[kv.group(1).lower()] = kv.group(2).strip()

    return meta, raw[match.end() :]


def iter_documents(
    corpus_dir: Path | None = None,
    *,
    category: str | None = None,
    limit: int | None = None,
) -> Iterator[Document]:
    """按类别、文件名顺序遍历语料。

    Args:
        corpus_dir: 语料根目录，默认 ``data/rag_corpus``。
        category: 只处理某个类别目录（目录名前缀，如 ``04``）。
        limit: 最多返回多少篇，用于快速试跑。
    """
    root = corpus_dir or CORPUS_DIR
    if not root.is_dir():
        raise FileNotFoundError(f"语料目录不存在：{root}")

    emitted = 0
    for path in sorted(root.rglob("*.txt")):
        if path.name in _SKIP_NAMES:
            continue
        rel = path.relative_to(root)
        if len(rel.parts) < 2:  # 只认「类别目录/文件.txt」
            continue
        cat = rel.parts[0]
        if category and not cat.startswith(category):
            continue

        raw = path.read_text(encoding="utf-8")
        meta, body = parse_front_matter(raw)
        body = body.strip()
        if not body:
            continue

        doc_id = rel.with_suffix("").as_posix()
        yield Document(
            doc_id=doc_id,
            title=meta.get("title") or path.stem,
            category=cat,
            source=meta.get("source", ""),
            license=meta.get("license", ""),
            path=path,
            body=body,
        )

        emitted += 1
        if limit is not None and emitted >= limit:
            return
