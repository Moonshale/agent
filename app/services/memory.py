"""会话记忆：按设置的模式把历史消息裁剪/压缩成模型上下文。

支持四种模式（对应 LangChain 的几种 memory 思路）：

- ``window``：滑动窗口，只保留最近 N 条消息；
- ``token``：从最新消息往前累加，直到超过 token 预算；
- ``summary``：把全部历史压缩成一段摘要，不再带原始消息；
- ``summary_buffer``：最近 N 条保留原文，更早的消息压缩成摘要。

摘要按 ``conversation_memories.upto_message_id`` 增量更新，不会每次都重算整段对话。
"""

from __future__ import annotations

import math
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.conversation_memory import ConversationMemory
from app.models.long_term_memory import DEFAULT_USER_ID
from app.models.message import Message
from app.models.settings import AppSettings
from app.services.agent import get_llm

MEMORY_MODES = ("window", "token", "summary", "summary_buffer")

SUMMARY_PROMPT = (
    "你是对话摘要器。请把「已有摘要」和「新增对话」合并成一段简洁的中文摘要，"
    "保留：用户的目标与偏好、已经确认的事实与结论、未解决的问题和关键数字。"
    "不要编造，不要加入对话中没有的信息；只输出摘要正文，不要加标题或前缀。"
)


def get_app_settings(
    db: Session, user_id: str = DEFAULT_USER_ID
) -> AppSettings:
    """读取该用户的设置，不存在时按配置默认值建一行。"""
    row = db.scalars(
        select(AppSettings).where(AppSettings.user_id == user_id)
    ).first()
    if row is None:
        settings = get_settings()
        row = AppSettings(
            user_id=user_id,
            memory_mode="window",
            memory_window_messages=settings.memory_window_messages,
            memory_max_tokens=settings.memory_max_tokens,
            long_term_memory_enabled=settings.long_term_memory_enabled,
            memory_recall_top_k=settings.memory_recall_top_k,
            memory_min_score=settings.memory_min_score,
        )
        db.add(row)
        db.commit()
        db.refresh(row)
    return row


def estimate_tokens(text: str) -> int:
    """粗略估算 token 数：中文约 1.5 字符/token，英文约 4 字符/token，取中间值。"""
    return max(1, math.ceil(len(text) / 2))


def _as_history(rows: list[Message]) -> list[dict[str, Any]]:
    history: list[dict[str, Any]] = []
    for row in rows:
        item: dict[str, Any] = {"role": row.role, "content": row.content}
        if row.attachments:
            item["attachments"] = row.attachments
        history.append(item)
    return history


def _token_window(rows: list[Message], max_tokens: int) -> list[Message]:
    """从最新往前累加，超出预算就停止（至少保留最后一条）。"""
    picked: list[Message] = []
    used = 0
    for row in reversed(rows):
        cost = estimate_tokens(row.content) + 4
        if picked and used + cost > max_tokens:
            break
        picked.append(row)
        used += cost
    picked.reverse()
    return picked


def _summarize(existing: str | None, rows: list[Message]) -> str:
    """把已有摘要和新增消息合并成新摘要。"""
    transcript = "\n".join(
        f"{'用户' if row.role == 'user' else '助手'}：{row.content}" for row in rows
    )
    prompt = f"已有摘要：\n{existing or '（暂无）'}\n\n新增对话：\n{transcript}"
    response = get_llm().invoke(
        [SystemMessage(content=SUMMARY_PROMPT), HumanMessage(content=prompt)]
    )
    return str(response.content).strip()


def _refresh_summary(db: Session, conversation_id: int, rows: list[Message]) -> str | None:
    """增量更新摘要并落库；模型不可用时退回旧摘要，不影响正常问答。"""
    memory = db.get(ConversationMemory, conversation_id)
    if memory is None:
        memory = ConversationMemory(conversation_id=conversation_id)
        db.add(memory)
        db.commit()
        db.refresh(memory)

    pending = [
        row for row in rows if memory.upto_message_id is None or row.id > memory.upto_message_id
    ]
    if not pending:
        return memory.summary

    try:
        summary = _summarize(memory.summary, pending)
    except Exception:
        return memory.summary
    if not summary:
        return memory.summary

    memory.summary = summary
    memory.upto_message_id = pending[-1].id
    db.commit()
    return summary


def build_history(
    db: Session, conversation_id: int, *, user_id: str = DEFAULT_USER_ID
) -> list[dict[str, Any]]:
    """按当前记忆模式返回要带给模型的历史消息（不含本轮问题）。"""
    config = get_app_settings(db, user_id)
    rows = list(
        db.scalars(
            select(Message).where(Message.conversation_id == conversation_id).order_by(Message.id)
        ).all()
    )
    if not rows:
        return []

    mode = config.memory_mode
    if mode == "token":
        return _as_history(_token_window(rows, config.memory_max_tokens))

    window = config.memory_window_messages if mode != "summary" else 0
    if mode == "window":
        return _as_history(rows[-window:] if window > 0 else rows)

    older = rows[:-window] if window > 0 else rows
    recent = rows[-window:] if window > 0 else []
    summary = _refresh_summary(db, conversation_id, older)

    history: list[dict[str, Any]] = []
    if summary:
        history.append(
            {
                "role": "system",
                "content": f"以下是此前对话的摘要，请结合它理解上下文：\n{summary}",
            }
        )
    history.extend(_as_history(recent))
    return history


def settings_payload(config: AppSettings) -> dict[str, Any]:
    return {
        "memory_mode": config.memory_mode,
        "memory_window_messages": config.memory_window_messages,
        "memory_max_tokens": config.memory_max_tokens,
        "long_term_memory_enabled": config.long_term_memory_enabled,
        "memory_recall_top_k": config.memory_recall_top_k,
        "memory_min_score": config.memory_min_score,
    }
