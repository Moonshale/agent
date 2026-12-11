"""文本分块：段落 → 句子 → 硬切，末尾带重叠。

设计取舍：

- 先按空行切段落，保留语义边界；语料里诗词/法律条文常常没有空行，
  于是退化为按句号切句，再逐句装箱。
- 单句仍然超长（RFC 里的长段落、无标点的表格行）时硬切，
  保证任意 chunk 不超过 ``chunk_size``。
- 相邻 chunk 之间用上一块的尾部 ``overlap`` 个字符做前缀，
  避免答案正好被切断在边界上。
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.services.rag.config import TEST_TEXT, ChunkConfig

PARA_SPLIT_RE = re.compile(r"\n\s*\n")
# 在中文/英文句末标点之后、或换行处切句
SENTENCE_SPLIT_RE = re.compile(r"(?<=[。！？；…!?;.])\s*|\n+")
# 「第X条」条首，必须在行首，避免命中正文里的“依照第一百二十七条”这类引用
ARTICLE_HEAD_RE = re.compile(r"(?m)^[ \t]*第[零〇一二三四五六七八九十百千万两]+条(?=[\s　])")


@dataclass(frozen=True, slots=True)
class Chunk:
    """一个待入库的文本块。"""

    text: str
    index: int
    start: int  # 在原文中的起始字符偏移
    end: int  # 在原文中的结束字符偏移


def _paragraph_spans(text: str) -> list[tuple[int, int]]:
    """按空行切出段落区间。"""
    spans: list[tuple[int, int]] = []
    pos = 0
    for match in PARA_SPLIT_RE.finditer(text):
        spans.append((pos, match.start()))
        pos = match.end()
    spans.append((pos, len(text)))
    return [(s, e) for s, e in spans if text[s:e].strip()]


def _sentence_spans(segment: str, base: int) -> list[tuple[int, int]]:
    """在 ``segment`` 内按句切分，返回加上 ``base`` 偏移后的绝对区间。"""
    spans: list[tuple[int, int]] = []
    pos = 0
    for match in SENTENCE_SPLIT_RE.finditer(segment):
        if match.end() > pos:
            spans.append((base + pos, base + match.end()))
        pos = max(pos, match.end())
    if pos < len(segment):
        spans.append((base + pos, base + len(segment)))
    return [(s, e) for s, e in spans if segment[s - base : e - base].strip()]


def _split_units(text: str, chunk_size: int) -> list[tuple[int, int]]:
    """把正文拆成不超过 ``chunk_size`` 的最小单元。"""
    units: list[tuple[int, int]] = []
    for start, end in _paragraph_spans(text):
        segment = text[start:end]
        if len(segment.strip()) <= chunk_size:
            units.append((start, end))
            continue

        for s, e in _sentence_spans(segment, start):
            if e - s <= chunk_size:
                units.append((s, e))
            else:  # 单句仍超长：硬切
                for hs in range(s, e, chunk_size):
                    units.append((hs, min(hs + chunk_size, e)))
    return units


def _pack(units: list[tuple[int, int]], chunk_size: int) -> list[tuple[int, int]]:
    """贪心装箱：尽量把相邻单元合并到不超过 ``chunk_size``。"""
    packed: list[tuple[int, int]] = []
    i = 0
    while i < len(units):
        start, end = units[i]
        j = i + 1
        while j < len(units) and units[j][1] - start <= chunk_size:
            end = units[j][1]
            j += 1
        packed.append((start, end))
        i = j
    return packed


def chunk_text(text: str, cfg: ChunkConfig | None = None) -> list[Chunk]:
    """把一整篇正文切成若干块。

    Args:
        text: 已去掉 front matter 的正文。
        cfg: 分块参数，默认 ``ChunkConfig()``（500 字 / 80 字重叠）。
            ``chunk_size`` 是**最终块长度上限**（含重叠前缀）。

    Returns:
        按顺序排列的 :class:`Chunk` 列表；空正文返回空列表。
    """
    cfg = cfg or ChunkConfig()
    if not text.strip():
        return []

    # 重叠前缀会拼进块里，所以正文预算要扣掉它，保证最终长度 <= chunk_size
    overlap = max(0, min(cfg.overlap, cfg.chunk_size // 2))
    budget = max(cfg.chunk_size - overlap - 1, 1)

    chunks: list[Chunk] = []
    tail = ""
    for start, end in _pack(_split_units(text, budget), budget):
        body = text[start:end].strip()
        if not body:
            continue
        # 过短的尾块丢掉，除非它是全文唯一一块
        if len(body) < cfg.min_chunk and chunks:
            continue

        content = f"{tail}\n{body}" if tail else body
        chunks.append(Chunk(text=content, index=len(chunks), start=start, end=end))
        tail = body[-overlap:] if overlap else ""

    return chunks


def _article_spans(text: str) -> list[tuple[int, int]]:
    """按「第X条」条首切出区间：每条从自己的条首到下一处条首。"""
    heads = [match.start() for match in ARTICLE_HEAD_RE.finditer(text)]
    if not heads:
        return []

    spans: list[tuple[int, int]] = []
    if heads[0] > 0 and text[: heads[0]].strip():  # 第一条之前的编/章标题等
        spans.append((0, heads[0]))
    for i, start in enumerate(heads):
        end = heads[i + 1] if i + 1 < len(heads) else len(text)
        spans.append((start, end))
    return spans


def chunk_by_article(text: str, cfg: ChunkConfig | None = None) -> list[Chunk]:
    """按「第X条」切块：一条一块，绝不让一条跨块。

    适合法律条文这类「条」本身就是最小检索单元、答案常常整条出现的文本。
    没有条首的文本回落到 :func:`chunk_text`；单条超过 ``chunk_size`` 时
    才在该条内部按段落/句子再切，仍然不跨条。

    Args:
        text: 已去掉 front matter 的正文。
        cfg: 分块参数，默认 ``ChunkConfig()``。
    """
    cfg = cfg or ChunkConfig()
    if not text.strip():
        return []

    spans = _article_spans(text)
    if not spans:
        return chunk_text(text, cfg)

    chunks: list[Chunk] = []
    for start, end in spans:
        body = text[start:end].strip()
        if not body:
            continue
        if len(body) <= cfg.chunk_size:
            chunks.append(Chunk(text=body, index=len(chunks), start=start, end=end))
            continue

        inner_cfg = ChunkConfig(chunk_size=cfg.chunk_size, overlap=0, min_chunk=1)
        for piece in chunk_text(body, inner_cfg):
            chunks.append(
                Chunk(
                    text=piece.text,
                    index=len(chunks),
                    start=start + piece.start,
                    end=start + piece.end,
                )
            )
    return chunks


if __name__ == "__main__":
    res = chunk_text(TEST_TEXT)
    for i in range(len(res)):
        print(res[i])
