"""长期记忆：跨会话抽取用户事实、偏好与结论，并在提问前召回注入上下文。

与会话记忆（``app.services.memory``）的分工：

- 会话记忆决定「这一轮带多少历史」，随会话结束而失效；
- 长期记忆把「换会话也成立」的信息单独存档，按语义相似度召回。

写入是异步的（每轮问答结束后交给后台单线程队列），读取是同步的（提问前召回：
向量粗排取候选、交叉编码器精排），
两条链路都做了降级：模型或向量服务不可用时当作没有长期记忆，不影响正常问答。
"""

from __future__ import annotations

import json
import logging
import math
import queue
import threading
from datetime import UTC, datetime
from functools import lru_cache
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage
from opentelemetry.metrics import Observation
from opentelemetry.trace import Status, StatusCode
from sqlalchemy import delete as sa_delete
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.exceptions import NotFoundError
from app.core.telemetry import (
    get_meter,
    get_tracer,
    inject_trace_context,
    set_span_io,
    use_trace_context,
)
from app.db.session import get_session_factory
from app.models.long_term_memory import DEFAULT_USER_ID, MEMORY_KINDS, UserMemory
from app.models.message import Message
from app.models.settings import AppSettings
from app.services.agent import get_llm
from app.services.memory import get_app_settings
from app.services.rag.rerank import rerank_scores as _rerank_scores

logger = logging.getLogger(__name__)
tracer = get_tracer(__name__)

EXTRACT_PROMPT = (
    "你是长期记忆抽取器。从「用户问题」和「助手回答」中提取值得长期记住的信息，"
    "标准是：换到以后任何一次对话里仍然成立，且再次用得上。包括：\n"
    "- 用户的身份、职业、所在地、语言与表达偏好；\n"
    "- 稳定的习惯、做事方式、明确提出的长期要求；\n"
    "- 长期目标、正在推进的长期事项；\n"
    "- 用户明确要求记住的内容；\n"
    "- 已经确认且以后仍然适用的结论。\n"
    "不要提取：一次性的具体问题、临时信息（天气、股价、当天日程）、"
    "助手回答里的通用知识、密码或证件号等敏感凭证。\n"
    '只输出 JSON 数组，每项形如 {"kind": "fact|preference|profile|decision", '
    '"content": "一句话中文事实", "importance": 1-5}；'
    "没有值得记的就输出 []。不要输出任何解释或 Markdown。"
)

MEMORY_HEADER = "以下是关于用户的长期记忆，回答时自然使用，不要逐条复述："

# 相似度 >= DUP：视为同一条记忆，跳过；>= SUPERSEDE：视为同一事实的新说法，替换旧的
DUP_THRESHOLD = 0.96
SUPERSEDE_THRESHOLD = 0.86
MAX_ITEMS_PER_TURN = 5
MAX_CONTENT_LENGTH = 120
# 精排前先用向量粗排取候选：候选越多越慢，交叉编码器是逐对推理
MAX_CANDIDATES = 15


@lru_cache(maxsize=1)
def _embedder() -> Any:
    """向量模型是重资源，按需加载（与检索层一致，避免启动即加载）。"""
    from app.services.rag.embedder import Embedder

    return Embedder()


def _cosine(left: list[float], right: list[float]) -> float:
    if not left or not right or len(left) != len(right):
        return 0.0
    dot = sum(a * b for a, b in zip(left, right))
    left_norm = math.sqrt(sum(a * a for a in left))
    right_norm = math.sqrt(sum(b * b for b in right))
    if left_norm == 0 or right_norm == 0:
        return 0.0
    return dot / (left_norm * right_norm)


def _active_memories(db: Session, user_id: str = DEFAULT_USER_ID) -> list[UserMemory]:
    return list(
        db.scalars(
            select(UserMemory).where(
                UserMemory.user_id == user_id,
                UserMemory.status == "active",
            )
        ).all()
    )


def recall(
    db: Session,
    query: str,
    *,
    top_k: int = 5,
    min_score: float = 0.3,
    user_id: str = DEFAULT_USER_ID,
) -> list[UserMemory]:
    """按语义相似度召回相关长期记忆；模型不可用时依次降级到向量分。"""
    _, _, recall_counter, _ = _instruments()
    recall_counter.add(1)
    with tracer.start_as_current_span("memory.recall") as span:
        # 计数属性只记数量与长度，召回详情由 span.input / span.output 记录（超长截断）
        span.set_attribute("memory.query_chars", len(query))
        span.set_attribute("memory.top_k", top_k)
        span.set_attribute("enduser.id", user_id)
        if not query.strip():
            span.set_attribute("memory.picked", 0)
            set_span_io(span, input_text=query, output_text="查询为空，跳过召回")
            return []
        memories = [item for item in _active_memories(db, user_id) if item.embedding]
        span.set_attribute("memory.candidates_total", len(memories))
        if not memories:
            span.set_attribute("memory.picked", 0)
            set_span_io(span, input_text=query, output_text="无可召回记忆（候选 0 条）")
            return []

        vector = _embedder().encode_query(query)
        scored = sorted(
            ((_cosine(vector, item.embedding or []), item) for item in memories),
            key=lambda pair: (pair[0], pair[1].importance),
            reverse=True,
        )
        # 向量分只用来粗排取候选：短句的向量分集中在窄区间，直接当门槛会误召回
        candidates = scored[: min(MAX_CANDIDATES, max(top_k * 3, top_k))]

        probs = _rerank_scores(query, [item.content for _, item in candidates])
        span.set_attribute("memory.reranked", probs is not None)
        if probs is None:
            ranked_scores = [(score, item) for score, item in candidates]
            picked = [item for score, item in ranked_scores if score >= min_score][:top_k]
        else:
            ranked = sorted(
                zip(probs, candidates, strict=True),
                key=lambda pair: (pair[0], pair[1][1].importance),
                reverse=True,
            )
            ranked_scores = [(prob, item) for prob, (_, item) in ranked]
            picked = [item for prob, item in ranked_scores if prob >= min_score][:top_k]

        picked_ids = {id(item) for item in picked}
        score_kind = "精排" if probs is not None else "向量"
        lines = [
            f"命中 {len(picked)}/{len(ranked_scores)} 条"
            f"（min_score={min_score}，{score_kind}分）"
        ]
        lines.extend(
            f"{'✓' if id(item) in picked_ids else '✗'} [{score:.3f}] {item.content}"
            for score, item in ranked_scores
        )
        set_span_io(span, input_text=query, output_text="\n".join(lines))

        if picked:
            now = datetime.now(UTC)
            for item in picked:
                item.last_used_at = now
        span.set_attribute("memory.picked", len(picked))
        return picked


def memory_prompt_block(memories: list[UserMemory]) -> dict[str, str] | None:
    """把召回结果拼成一条 system 消息；没有记忆时返回 None。"""
    if not memories:
        return None
    lines = "\n".join(f"- {item.content}" for item in memories)
    return {"role": "system", "content": f"{MEMORY_HEADER}\n{lines}"}


def inject_long_term_memory(
    db: Session,
    history: list[dict[str, str]],
    query: str,
    *,
    user_id: str = DEFAULT_USER_ID,
    config: AppSettings | None = None,
) -> list[dict[str, str]]:
    """在历史消息最前面插入长期记忆（位于 Agent 系统提示之后、本轮问题之前）。"""
    config = config or get_app_settings(db, user_id)
    if not config.long_term_memory_enabled:
        return history
    try:
        memories = recall(
            db,
            query,
            top_k=config.memory_recall_top_k,
            min_score=config.memory_min_score,
            user_id=user_id,
        )
    except Exception:
        # 向量模型缺失/下载失败都退化成「没有长期记忆」
        return history

    block = memory_prompt_block(memories)
    if block is None:
        return history
    return [block, *history]


def _parse_items(raw: str) -> list[dict[str, Any]]:
    """解析模型输出；容忍代码围栏和前后多余文字。"""
    text = raw.strip()
    if text.startswith("```"):
        text = text.strip("`").strip()
        if text.lower().startswith("json"):
            text = text[4:].strip()

    start, end = text.find("["), text.rfind("]")
    if start == -1 or end <= start:
        return []
    try:
        data = json.loads(text[start : end + 1])
    except json.JSONDecodeError:
        return []
    if not isinstance(data, list):
        return []

    items: list[dict[str, Any]] = []
    for entry in data:
        if not isinstance(entry, dict):
            continue
        content = str(entry.get("content") or "").strip()
        if not content or len(content) > MAX_CONTENT_LENGTH:
            continue
        kind = str(entry.get("kind") or "fact")
        if kind not in MEMORY_KINDS:
            kind = "fact"
        try:
            importance = int(entry.get("importance") or 3)
        except (TypeError, ValueError):
            importance = 3
        items.append(
            {
                "kind": kind,
                "content": content,
                "importance": max(1, min(5, importance)),
            }
        )
    return items[:MAX_ITEMS_PER_TURN]


def _extract(user_text: str, answer: str) -> list[dict[str, Any]]:
    prompt = f"用户问题：\n{user_text or '（无）'}\n\n助手回答：\n{answer[:2000]}"
    response = get_llm().invoke(
        [SystemMessage(content=EXTRACT_PROMPT), HumanMessage(content=prompt)]
    )
    return _parse_items(str(response.content))


def extract_and_save(
    db: Session,
    conversation_id: int,
    user_text: str,
    answer: str,
    *,
    user_id: str = DEFAULT_USER_ID,
    config: AppSettings | None = None,
) -> list[UserMemory]:
    """从一轮问答里抽取长期记忆并入库；相似内容按阈值跳过或替代旧记录。"""
    config = config or get_app_settings(db, user_id)
    if not config.long_term_memory_enabled:
        return []

    candidates = _extract(user_text, answer)
    if not candidates:
        return []

    known = [item for item in _active_memories(db, user_id) if item.embedding]
    known_contents = {item.content for item in _active_memories(db, user_id)}
    saved: list[UserMemory] = []
    for candidate in candidates:
        content = candidate["content"]
        if content in known_contents:
            continue
        vector = _embedder().encode_documents([content])[0]

        best: UserMemory | None = None
        best_score = 0.0
        for item in known:
            score = _cosine(vector, item.embedding or [])
            if score > best_score:
                best, best_score = item, score

        if best is not None and best_score >= DUP_THRESHOLD:
            continue
        if best is not None and best_score >= SUPERSEDE_THRESHOLD:
            best.status = "superseded"

        memory = UserMemory(
            user_id=user_id,
            kind=candidate["kind"],
            content=content,
            embedding=vector,
            importance=candidate["importance"],
            source_conversation_id=conversation_id,
        )
        db.add(memory)
        known.append(memory)
        known_contents.add(content)
        saved.append(memory)

    db.commit()
    return saved


def _last_user_message(db: Session, conversation_id: int) -> str:
    row = db.scalars(
        select(Message)
        .where(Message.conversation_id == conversation_id, Message.role == "user")
        .order_by(Message.id.desc())
        .limit(1)
    ).first()
    return row.content if row is not None else ""


def _extract_worker(
    conversation_id: int,
    user_text: str,
    answer: str,
    user_id: str = DEFAULT_USER_ID,
) -> None:
    runs, saved_counter, _, _ = _instruments()
    with tracer.start_as_current_span("memory.extract") as span:
        span.set_attribute("memory.conversation_id", conversation_id)
        span.set_attribute("enduser.id", user_id)
        span.set_attribute("memory.answer_chars", len(answer))
        try:
            with get_session_factory()() as session:
                if not user_text:
                    user_text = _last_user_message(session, conversation_id)
                span.set_attribute("memory.user_text_chars", len(user_text))
                set_span_io(
                    span,
                    input_text=(
                        f"用户问题：\n{user_text or '（无）'}\n\n助手回答：\n{answer}"
                    ),
                )
                saved = (
                    extract_and_save(
                        session, conversation_id, user_text, answer, user_id=user_id
                    )
                    or []
                )
        except Exception as exc:
            # 后台任务不该把异常抛回请求线程；失败就这轮不记
            span.record_exception(exc)
            span.set_status(Status(StatusCode.ERROR))
            span.set_attribute("memory.outcome", "error")
            span.set_attribute("memory.error_type", type(exc).__name__)
            set_span_io(span, output_text=f"抽取失败：{type(exc).__name__}: {exc}")
            runs.add(1, {"outcome": "error"})
            logger.warning(
                "memory extraction failed",
                extra={
                    "extra_fields": {
                        "conversation_id": conversation_id,
                        "outcome": "error",
                        "error_type": type(exc).__name__,
                    }
                },
            )
            return
        span.set_attribute("memory.outcome", "ok")
        span.set_attribute("memory.saved", len(saved))
        set_span_io(
            span,
            output_text=(
                "\n".join(
                    f"[{item.kind}] {item.content}（重要性 {item.importance}）"
                    for item in saved
                )
                if saved
                else "无新增记忆"
            ),
        )
        runs.add(1, {"outcome": "ok"})
        saved_counter.add(len(saved))


_QUEUE: queue.Queue[tuple[int, str, str, str, dict[str, str]]] = queue.Queue(maxsize=64)
_worker_lock = threading.Lock()
_worker_started = False


def _queue_size(_: Any) -> list[Observation]:
    return [Observation(_QUEUE.qsize(), {"queue": "memory_extract"})]


@lru_cache(maxsize=1)
def _instruments() -> tuple[Any, Any, Any, Any]:
    meter = get_meter(__name__)
    return (
        meter.create_counter("memory.extract.runs", unit="1", description="长期记忆抽取任务数"),
        meter.create_counter("memory.extract.saved", unit="1", description="写入的长期记忆条数"),
        meter.create_counter("memory.recall.runs", unit="1", description="长期记忆召回次数"),
        meter.create_observable_gauge(
            "memory.extract.queue_size",
            callbacks=[_queue_size],
            unit="1",
            description="长期记忆抽取队列积压",
        ),
    )


def _worker_loop() -> None:
    while True:
        conversation_id, user_text, answer, user_id, carrier = _QUEUE.get()
        try:
            # 后台线程没有请求上下文，显式恢复入队时的 trace context
            with use_trace_context(carrier):
                _extract_worker(conversation_id, user_text, answer, user_id)
        finally:
            _QUEUE.task_done()


def _ensure_worker() -> None:
    global _worker_started
    if _worker_started:
        return
    with _worker_lock:
        if _worker_started:
            return
        threading.Thread(
            target=_worker_loop, name="long-term-memory", daemon=True
        ).start()
        _worker_started = True


def schedule_extraction(
    conversation_id: int,
    user_text: str,
    answer: str,
    *,
    user_id: str = DEFAULT_USER_ID,
) -> None:
    """一轮问答结束后异步抽取记忆，不阻塞 SSE 的 done 事件。

    用单消费者队列而不是每轮起一个线程：两个抽取任务并发时各自读不到对方尚未提交的
    写入，会把同一条事实重复入库。
    """
    if not answer.strip():
        return
    _ensure_worker()
    try:
        _QUEUE.put_nowait(
            (conversation_id, user_text, answer, user_id, inject_trace_context())
        )
    except queue.Full:
        # 队列满说明抽取严重落后，丢弃本轮比拖住请求线程更安全
        return


def list_memories(
    db: Session, *, include_superseded: bool = False, user_id: str = DEFAULT_USER_ID
) -> list[UserMemory]:
    stmt = select(UserMemory).where(UserMemory.user_id == user_id)
    if not include_superseded:
        stmt = stmt.where(UserMemory.status == "active")
    stmt = stmt.order_by(UserMemory.importance.desc(), UserMemory.id.desc())
    return list(db.scalars(stmt).all())


def delete_memory(
    db: Session, memory_id: int, *, user_id: str = DEFAULT_USER_ID
) -> None:
    memory = db.get(UserMemory, memory_id)
    if memory is None or memory.user_id != user_id:
        raise NotFoundError("记忆不存在")
    db.delete(memory)
    db.commit()


def clear_memories(db: Session, user_id: str = DEFAULT_USER_ID) -> None:
    db.execute(sa_delete(UserMemory).where(UserMemory.user_id == user_id))
    db.commit()
