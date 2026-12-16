"""长期记忆测试：抽取去重、相似事实替换、语义召回、上下文注入与删除接口。"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.models.conversation import Conversation
from app.models.long_term_memory import DEFAULT_USER_ID, UserMemory
from app.models.message import Message
from app.models.settings import AppSettings
from app.services import long_term_memory


class FakeLLM:
    """按顺序返回预置 JSON 的假模型，同时记录收到的提示词。"""

    def __init__(self, *payloads: str) -> None:
        self.payloads = list(payloads)
        self.calls: list[str] = []

    def invoke(self, messages):
        self.calls.append(messages[-1].content)
        payload = self.payloads.pop(0) if self.payloads else "[]"
        return SimpleNamespace(content=payload)


class FakeEmbedder:
    """按内容映射返回固定向量，避免测试加载真实向量模型。"""

    def __init__(
        self,
        *,
        vectors: dict[str, list[float]] | None = None,
        query: list[float] | None = None,
        default: list[float] | None = None,
        error: bool = False,
    ) -> None:
        self.vectors = vectors or {}
        self.query_vector = query or default or [1.0, 0.0, 0.0]
        self.default = default or [1.0, 0.0, 0.0]
        self.error = error

    def encode_documents(self, texts):
        if self.error:
            raise RuntimeError("向量服务不可用")
        return [self.vectors.get(text, self.default) for text in texts]

    def encode_query(self, query):
        if self.error:
            raise RuntimeError("向量服务不可用")
        return self.query_vector


def _patch_rerank(monkeypatch, scores: dict[str, float] | None) -> None:
    """替换精排打分：None 表示精排不可用，用于验证回退到向量分。"""
    if scores is None:
        monkeypatch.setattr(
            long_term_memory, "_rerank_scores", lambda query, contents: None
        )
        return
    monkeypatch.setattr(
        long_term_memory,
        "_rerank_scores",
        lambda query, contents: [scores.get(content, 0.0) for content in contents],
    )


@pytest.fixture
def session():
    from app.db.session import get_engine, get_session_factory
    from app.models import Base

    Base.metadata.drop_all(bind=get_engine())
    Base.metadata.create_all(bind=get_engine())
    with get_session_factory()() as db:
        yield db
    Base.metadata.drop_all(bind=get_engine())


def _enable(db, *, enabled: bool = True, top_k: int = 5, min_score: float = 0.3) -> None:
    db.merge(
        AppSettings(
            id=1,
            user_id=DEFAULT_USER_ID,
            memory_mode="window",
            memory_window_messages=10,
            memory_max_tokens=2000,
            long_term_memory_enabled=enabled,
            memory_recall_top_k=top_k,
            memory_min_score=min_score,
        )
    )
    db.commit()


def _seed_memory(
    db,
    content: str,
    vector: list[float],
    *,
    importance: int = 3,
    kind: str = "fact",
    status: str = "active",
) -> UserMemory:
    memory = UserMemory(
        content=content,
        embedding=vector,
        importance=importance,
        kind=kind,
        status=status,
    )
    db.add(memory)
    db.commit()
    db.refresh(memory)
    return memory


def test_extract_and_save_skips_duplicates(session, monkeypatch) -> None:
    _enable(session)
    payload = '[{"kind": "preference", "content": "用户偏好中文回答", "importance": 4}]'
    fake_llm = FakeLLM(payload, payload)
    monkeypatch.setattr(long_term_memory, "get_llm", lambda: fake_llm)
    monkeypatch.setattr(long_term_memory, "_embedder", lambda: FakeEmbedder())

    first = long_term_memory.extract_and_save(session, 1, "请用中文", "好的")
    second = long_term_memory.extract_and_save(session, 2, "请用中文", "好的")

    assert [item.content for item in first] == ["用户偏好中文回答"]
    assert first[0].kind == "preference"
    assert first[0].importance == 4
    # 相似度 1.0 超过去重阈值，第二条不再入库
    assert second == []
    assert len(long_term_memory.list_memories(session)) == 1


def test_extract_and_save_supersedes_similar_fact(session, monkeypatch) -> None:
    _enable(session)
    fake_llm = FakeLLM(
        '[{"kind": "profile", "content": "用户住在北京", "importance": 3}]',
        '[{"kind": "profile", "content": "用户现在住在上海", "importance": 4}]',
    )
    # 两个向量夹角余弦约 0.9：落在替代区间，不应算作重复
    embedder = FakeEmbedder(
        vectors={
            "用户住在北京": [1.0, 0.0, 0.0],
            "用户现在住在上海": [0.9, 0.4359, 0.0],
        }
    )
    monkeypatch.setattr(long_term_memory, "get_llm", lambda: fake_llm)
    monkeypatch.setattr(long_term_memory, "_embedder", lambda: embedder)

    long_term_memory.extract_and_save(session, 1, "我住在哪", "北京")
    long_term_memory.extract_and_save(session, 2, "我搬家了", "上海")

    active = long_term_memory.list_memories(session)
    assert [item.content for item in active] == ["用户现在住在上海"]
    all_items = long_term_memory.list_memories(session, include_superseded=True)
    old = next(item for item in all_items if item.content == "用户住在北京")
    assert old.status == "superseded"


def test_extract_skips_when_disabled(session, monkeypatch) -> None:
    _enable(session, enabled=False)
    fake_llm = FakeLLM('[{"kind": "fact", "content": "用户是后端工程师"}]')
    monkeypatch.setattr(long_term_memory, "get_llm", lambda: fake_llm)
    monkeypatch.setattr(long_term_memory, "_embedder", lambda: FakeEmbedder())

    assert long_term_memory.extract_and_save(session, 1, "我是后端", "了解") == []
    assert fake_llm.calls == []
    assert long_term_memory.list_memories(session) == []


def test_recall_reranks_candidates(session, monkeypatch) -> None:
    exact = _seed_memory(session, "用户住在北京", [1.0, 0.0, 0.0], importance=3)
    similar = _seed_memory(session, "用户常去北京出差", [0.8, 0.6, 0.0], importance=5)
    _seed_memory(session, "用户养了一只猫", [0.0, 1.0, 0.0])
    monkeypatch.setattr(
        long_term_memory, "_embedder", lambda: FakeEmbedder(query=[1.0, 0.0, 0.0])
    )
    _patch_rerank(
        monkeypatch,
        {"用户住在北京": 0.9, "用户常去北京出差": 0.75, "用户养了一只猫": 0.02},
    )

    picked = long_term_memory.recall(session, "我住哪里", top_k=1, min_score=0.5)

    assert [item.id for item in picked] == [exact.id]
    assert picked[0].last_used_at is not None

    picked = long_term_memory.recall(session, "我住哪里", top_k=5, min_score=0.5)

    # 精排概率按 0.9 / 0.75 排序，猫的 0.02 被门槛过滤
    assert [item.id for item in picked] == [exact.id, similar.id]


def test_recall_falls_back_to_vector_score(session, monkeypatch) -> None:
    exact = _seed_memory(session, "用户住在北京", [1.0, 0.0, 0.0])
    _seed_memory(session, "用户养了一只猫", [0.0, 1.0, 0.0])
    monkeypatch.setattr(
        long_term_memory, "_embedder", lambda: FakeEmbedder(query=[1.0, 0.0, 0.0])
    )
    # 精排模型缺失时退回向量分，行为和以前一致
    _patch_rerank(monkeypatch, None)

    picked = long_term_memory.recall(session, "我住哪里", top_k=5, min_score=0.7)

    assert [item.id for item in picked] == [exact.id]


def test_inject_prepends_memory_block(session, monkeypatch) -> None:
    _enable(session, min_score=0.0)
    _seed_memory(session, "用户偏好中文回答", [1.0, 0.0, 0.0], kind="preference")
    monkeypatch.setattr(
        long_term_memory, "_embedder", lambda: FakeEmbedder(query=[1.0, 0.0, 0.0])
    )
    _patch_rerank(monkeypatch, {"用户偏好中文回答": 0.9})
    history = [{"role": "user", "content": "你好"}]

    injected = long_term_memory.inject_long_term_memory(session, history, "你好")

    assert len(injected) == 2
    assert injected[0]["role"] == "system"
    assert long_term_memory.MEMORY_HEADER in injected[0]["content"]
    assert "用户偏好中文回答" in injected[0]["content"]
    assert injected[1] == history[0]


def test_inject_respects_switch(session, monkeypatch) -> None:
    _enable(session, enabled=False, min_score=0.0)
    _seed_memory(session, "用户偏好中文回答", [1.0, 0.0, 0.0])
    monkeypatch.setattr(
        long_term_memory, "_embedder", lambda: FakeEmbedder(query=[1.0, 0.0, 0.0])
    )
    history = [{"role": "user", "content": "你好"}]

    assert long_term_memory.inject_long_term_memory(session, history, "你好") == history


def test_inject_degrades_when_embedder_fails(session, monkeypatch) -> None:
    _enable(session, min_score=0.0)
    _seed_memory(session, "用户偏好中文回答", [1.0, 0.0, 0.0])
    monkeypatch.setattr(long_term_memory, "_embedder", lambda: FakeEmbedder(error=True))
    history = [{"role": "user", "content": "你好"}]

    assert long_term_memory.inject_long_term_memory(session, history, "你好") == history


def test_parse_items_tolerates_fences_and_bad_fields() -> None:
    raw = (
        "抽取结果如下：\n```json\n"
        '[{"kind": "preference", "content": "用户偏好中文回答", "importance": 9},'
        '{"kind": "unknown", "content": "用户是后端工程师", "importance": "x"},'
        '{"content": ""},'
        '{"kind": "fact", "content": "' + "长" * 200 + '"}]\n```'
    )

    items = long_term_memory._parse_items(raw)

    assert items == [
        {"kind": "preference", "content": "用户偏好中文回答", "importance": 5},
        {"kind": "fact", "content": "用户是后端工程师", "importance": 3},
    ]
    assert long_term_memory._parse_items("没有可提取的信息") == []
    assert long_term_memory._parse_items('[{"kind": "fact"') == []


def test_extract_worker_backfills_last_user_message(session, monkeypatch) -> None:
    conversation = Conversation(title="测试会话")
    session.add(conversation)
    session.commit()
    session.add(Message(conversation_id=conversation.id, role="user", content="我只用 Python"))
    session.add(Message(conversation_id=conversation.id, role="assistant", content="好的"))
    session.commit()
    _enable(session)
    fake_llm = FakeLLM('[{"kind": "preference", "content": "用户只使用 Python", "importance": 4}]')
    monkeypatch.setattr(long_term_memory, "get_llm", lambda: fake_llm)
    monkeypatch.setattr(long_term_memory, "_embedder", lambda: FakeEmbedder())

    # 恢复历史对话（SSE 续传）时没有原始问题，需要从库里回查
    long_term_memory._extract_worker(conversation.id, "", "好的")

    session.expire_all()
    memories = long_term_memory.list_memories(session)
    assert [item.content for item in memories] == ["用户只使用 Python"]
    assert "我只用 Python" in fake_llm.calls[0]


def _add_memory(content: str, **kwargs) -> int:
    from app.db.session import get_session_factory

    with get_session_factory()() as db:
        memory = UserMemory(content=content, embedding=[1.0, 0.0], **kwargs)
        db.add(memory)
        db.commit()
        db.refresh(memory)
        return memory.id


def _register(client) -> tuple[dict[str, str], str]:
    response = client.post(
        "/api/v1/auth/register",
        json={"username": "memory_user", "password": "secret123"},
    )
    assert response.status_code == 201
    body = response.json()
    headers = {"Authorization": f"Bearer {body['access_token']}"}
    return headers, body["user"]["id"]


def test_memory_api_list_and_delete(client) -> None:
    headers, user_id = _register(client)
    first = _add_memory("用户偏好中文回答", importance=5, user_id=user_id)
    _add_memory("用户是后端工程师", importance=2, user_id=user_id)
    _add_memory("用户住在北京", importance=4, status="superseded", user_id=user_id)

    response = client.get("/api/v1/memories", headers=headers)
    assert response.status_code == 200
    assert [item["content"] for item in response.json()] == [
        "用户偏好中文回答",
        "用户是后端工程师",
    ]

    response = client.get(
        "/api/v1/memories", params={"include_superseded": True}, headers=headers
    )
    assert len(response.json()) == 3

    assert client.delete(f"/api/v1/memories/{first}", headers=headers).status_code == 204
    assert [
        item["content"]
        for item in client.get("/api/v1/memories", headers=headers).json()
    ] == ["用户是后端工程师"]

    assert client.delete("/api/v1/memories/9999", headers=headers).status_code == 404


def test_memory_api_clear(client) -> None:
    headers, user_id = _register(client)
    _add_memory("用户偏好中文回答", user_id=user_id)
    _add_memory("用户是后端工程师", user_id=user_id)

    assert client.delete("/api/v1/memories", headers=headers).status_code == 204
    assert client.get("/api/v1/memories", headers=headers).json() == []
