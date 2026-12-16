"""会话记忆模式测试：滑动窗口、token 截断、摘要与摘要+窗口。"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.db.session import get_session_factory
from app.models.conversation import Conversation
from app.models.conversation_memory import ConversationMemory
from app.models.message import Message
from app.models.long_term_memory import DEFAULT_USER_ID
from app.models.settings import AppSettings
from app.services import memory


class FakeLLM:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def invoke(self, messages):
        self.calls.append(messages[-1].content)
        return SimpleNamespace(content=f"摘要第{len(self.calls)}版")


@pytest.fixture
def session():
    from app.db.session import get_engine
    from app.models import Base

    Base.metadata.drop_all(bind=get_engine())
    Base.metadata.create_all(bind=get_engine())
    with get_session_factory()() as db:
        yield db
    Base.metadata.drop_all(bind=get_engine())


def _seed(db, exchange: int = 3) -> int:
    conversation = Conversation(title="测试会话")
    db.add(conversation)
    db.commit()
    for index in range(exchange):
        db.add(Message(conversation_id=conversation.id, role="user", content=f"问题{index}"))
        db.add(Message(conversation_id=conversation.id, role="assistant", content=f"回答{index}"))
    db.commit()
    return conversation.id


def _set_mode(db, mode: str, window: int = 2, max_tokens: int = 2000) -> None:
    db.merge(
        AppSettings(
            id=1,
            user_id=DEFAULT_USER_ID,
            memory_mode=mode,
            memory_window_messages=window,
            memory_max_tokens=max_tokens,
        )
    )
    db.commit()


def test_window_mode_keeps_latest(session) -> None:
    conversation_id = _seed(session)
    _set_mode(session, "window", window=4)

    history = memory.build_history(session, conversation_id)

    assert [item["content"] for item in history] == ["问题1", "回答1", "问题2", "回答2"]
    assert all(item["role"] != "system" for item in history)


def test_token_mode_truncates_by_budget(session) -> None:
    conversation_id = _seed(session)
    _set_mode(session, "token", max_tokens=10)

    history = memory.build_history(session, conversation_id)

    # 每条短消息按估算约 6 token，预算 10 只够最后一条
    assert [item["content"] for item in history] == ["回答2"]


def test_summary_mode_compresses_all(session, monkeypatch) -> None:
    fake = FakeLLM()
    monkeypatch.setattr(memory, "get_llm", lambda: fake)
    conversation_id = _seed(session)
    _set_mode(session, "summary")

    history = memory.build_history(session, conversation_id)

    assert len(history) == 1
    assert history[0]["role"] == "system"
    assert "摘要第1版" in history[0]["content"]

    row = session.get(ConversationMemory, conversation_id)
    assert row is not None
    assert row.summary == "摘要第1版"
    assert row.upto_message_id == 6


def test_summary_buffer_keeps_recent_and_incremental_summary(session, monkeypatch) -> None:
    fake = FakeLLM()
    monkeypatch.setattr(memory, "get_llm", lambda: fake)
    conversation_id = _seed(session)
    _set_mode(session, "summary_buffer", window=2)

    history = memory.build_history(session, conversation_id)

    assert history[0]["role"] == "system"
    assert "摘要第1版" in history[0]["content"]
    assert [item["content"] for item in history[1:]] == ["问题2", "回答2"]

    # 新增一轮对话后只摘要新增部分，并且旧摘要作为输入传给模型
    session.add(Message(conversation_id=conversation_id, role="user", content="问题3"))
    session.add(Message(conversation_id=conversation_id, role="assistant", content="回答3"))
    session.commit()

    history = memory.build_history(session, conversation_id)

    assert "摘要第2版" in history[0]["content"]
    assert "摘要第1版" in fake.calls[-1]
    assert [item["content"] for item in history[1:]] == ["问题3", "回答3"]


def test_summary_failure_falls_back_to_window(session, monkeypatch) -> None:
    def boom():
        raise RuntimeError("模型不可用")

    monkeypatch.setattr(memory, "get_llm", boom)
    conversation_id = _seed(session)
    _set_mode(session, "summary_buffer", window=2)

    history = memory.build_history(session, conversation_id)

    assert [item["content"] for item in history] == ["问题2", "回答2"]
