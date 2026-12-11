"""库版分块：用 ``langchain-text-splitters`` 替代手写逻辑。

对比 ``chunker.py``（自写：段落 → 句子 → 硬切 → 装箱）：

- 自写版：完全可控，能精确记录 ``start_char``，但边界规则要自己维护；
- 库版：``RecursiveCharacterTextSplitter`` 按「分隔符优先级递归下探」，
  先试 ``\\n\\n``，切不动就试 ``\\n``，再试句号、逗号、空格，最后硬切。
  少写代码、行为经过大量项目验证，代价是多一个依赖（langchain-core）。

两者输出的 ``Chunk`` 结构一致，下游 embedder/store 完全不用改。
"""

from __future__ import annotations

from langchain_text_splitters import RecursiveCharacterTextSplitter
from torch import chunk

from app.services.rag.chunker import Chunk
from app.services.rag.config import TEST_TEXT, ChunkConfig

# 分隔符按「从粗到细」排列：段落 → 换行 → 中英文句末 → 逗号 → 空格 → 硬切
SEPARATORS = [
    "\n\n",
    "\n",
    "。",
    "！",
    "？",
    "；",
    "…",
    ". ",
    "! ",
    "? ",
    "; ",
    "，",
    ", ",
    " ",
    "",
]


def make_splitter(cfg: ChunkConfig | None = None) -> RecursiveCharacterTextSplitter:
    """构造一个保持标点在句末的递归分块器。"""
    cfg = cfg or ChunkConfig()
    return RecursiveCharacterTextSplitter(
        chunk_size=cfg.chunk_size,
        chunk_overlap=cfg.overlap,
        length_function=len,  # 按字符数，不是 token 数
        separators=SEPARATORS,
        keep_separator="end",  # 关键：否则 "。" 会被当分隔符丢掉
        is_separator_regex=False,
    )


def chunk_text_lib(text: str, cfg: ChunkConfig | None = None) -> list[Chunk]:
    """用库把正文切块，返回与自写版相同的 ``Chunk`` 列表。

    Note:
        ``start`` / ``end`` 由 ``str.find`` 回推，在有 ``overlap`` 的情况下
        是近似值（库本身不返回偏移）。
    """
    cfg = cfg or ChunkConfig()
    if not text.strip():
        return []

    splitter = make_splitter(cfg)
    pieces = [piece.strip() for piece in splitter.split_text(text) if piece.strip()]

    chunks: list[Chunk] = []
    cursor = 0
    for index, piece in enumerate(pieces):
        start = text.find(piece, cursor)
        if start < 0:  # 重叠段可能已被跳过，退化到游标位置
            start = cursor
        end = start + len(piece)
        cursor = end
        chunks.append(Chunk(text=piece, index=index, start=start, end=end))
    return chunks

if __name__ == "__main__":
    res = chunk_text_lib(TEST_TEXT)
    for i,chunk in enumerate(res):
        print(i, chunk)
