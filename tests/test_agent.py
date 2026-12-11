"""LangGraph ReAct 编排测试：模型自主决定工具、知识库优先、轮数上限。"""

from __future__ import annotations

from typing import Any
from uuid import uuid4

from langchain_core.messages import AIMessage, ToolMessage

from app.services import agent

KB_HIT = {
    "rank": 1,
    "title": "民法典",
    "category": "04_法律法规",
    "chunk": "c1",
    "score": 0.0328,
    "vector_score": 0.77,
    "bm25_score": 107.7,
    "text": "诉讼时效期间为三年。",
}

IRRELEVANT_HIT = {
    "rank": 1,
    "title": "文艺复兴",
    "category": "08_历史人文",
    "chunk": "c1",
    "score": 0.0161,
    "vector_score": None,
    "bm25_score": 19.9,
    "text": "文艺复兴是欧洲思想文化运动。",
}

WEB_HIT = {
    "rank": 1,
    "title": "诉讼时效的官方解释",
    "url": "https://example.com/law",
    "snippet": "普通诉讼时效为三年。",
}


class FakeLLM:
    """按顺序返回预设回复；次数用完后重复最后一条，并记录每次输入。"""

    def __init__(self, replies: list[AIMessage]) -> None:
        self.replies = replies
        self.calls: list[list[Any]] = []

    def invoke(self, messages: list[Any]) -> AIMessage:
        self.calls.append(list(messages))
        index = min(len(self.calls) - 1, len(self.replies) - 1)
        # 真实模型每次回复都是新消息；这里复制一份并换新 id，
        # 否则 add_messages 会把同 id 的消息当成同一条而覆盖
        return self.replies[index].model_copy(update={"id": f"lc_{uuid4().hex}"})


def _tool_call(name: str, args: dict[str, Any], call_id: str) -> AIMessage:
    return AIMessage(
        content="",
        tool_calls=[{"name": name, "args": args, "id": call_id, "type": "tool_call"}],
    )


def _texts(messages: list[Any]) -> str:
    return "\n".join(agent._message_text(message) for message in messages)


def test_answers_without_tools(monkeypatch) -> None:
    """常识问题直接回答，不触碰工具。"""
    kb_calls: list[Any] = []
    monkeypatch.setattr(agent, "search_documents", lambda *a, **k: kb_calls.append(a) or [])
    monkeypatch.setattr(
        agent,
        "get_llm_with_tools",
        lambda: FakeLLM([AIMessage(content="TCP 是传输控制协议。")]),
    )

    answer, sources = agent.answer_question("tcp 是什么")

    assert answer == "TCP 是传输控制协议。"
    assert sources == []
    assert kb_calls == []


def test_model_calls_knowledge_tool(monkeypatch) -> None:
    """模型决定查知识库：来源为知识库，工具结果回填给模型。"""
    monkeypatch.setattr(agent, "search_documents", lambda *a, **k: [KB_HIT])
    web_calls: list[Any] = []
    monkeypatch.setattr(agent, "run_web_search", lambda *a, **k: web_calls.append(a) or [WEB_HIT])
    llm = FakeLLM(
        [
            _tool_call("search_docs", {"query": "诉讼时效"}, "call-1"),
            AIMessage(content="三年。[1]"),
        ]
    )
    monkeypatch.setattr(agent, "get_llm_with_tools", lambda: llm)

    answer, sources = agent.answer_question("诉讼时效是多久？")

    assert answer == "三年。[1]"
    assert sources[0]["title"] == "民法典"
    assert web_calls == []
    assert "诉讼时效期间为三年" in _texts(llm.calls[1])


def test_kb_miss_then_model_uses_web(monkeypatch) -> None:
    """知识库无匹配时，模型看到提示后改调联网搜索。"""
    monkeypatch.setattr(agent, "search_documents", lambda *a, **k: [IRRELEVANT_HIT])
    monkeypatch.setattr(agent, "run_web_search", lambda *a, **k: [WEB_HIT])
    llm = FakeLLM(
        [
            _tool_call("search_docs", {"query": "诺贝尔奖"}, "call-1"),
            _tool_call("web_search", {"query": "2024 诺贝尔物理学奖"}, "call-2"),
            AIMessage(content="授予霍普菲尔德和辛顿。[1]"),
        ]
    )
    monkeypatch.setattr(agent, "get_llm_with_tools", lambda: llm)

    answer, sources = agent.answer_question("2024年诺贝尔物理学奖授予了谁？")

    assert answer.startswith("授予霍普菲尔德")
    assert sources[0]["category"] == "联网搜索"
    assert sources[0]["chunk"] == "https://example.com/law"
    assert "知识库没有匹配结果" in _texts(llm.calls[1])


def test_loop_limit_forces_answer(monkeypatch) -> None:
    """模型一直要求调工具时，到上限改为不带工具作答。"""
    kb_calls: list[Any] = []
    monkeypatch.setattr(agent, "search_documents", lambda *a, **k: kb_calls.append(a) or [])
    monkeypatch.setattr(agent, "run_web_search", lambda *a, **k: [])
    bound = FakeLLM([_tool_call("search_docs", {"query": "q"}, "call-1")])
    plain = FakeLLM([AIMessage(content="抱歉，没有找到。")])
    monkeypatch.setattr(agent, "get_llm_with_tools", lambda: bound)
    monkeypatch.setattr(agent, "get_llm", lambda: plain)

    answer, sources = agent.answer_question("没有答案的问题")

    assert answer == "抱歉，没有找到。"
    assert sources == []
    # 第 max_loops 次决策直接进 finalize，不再执行工具
    assert len(kb_calls) == agent.get_settings().agent_max_loops - 1


def test_tool_failure_degrades_gracefully(monkeypatch) -> None:
    monkeypatch.setattr(agent, "search_documents", lambda *a, **k: [])

    def boom(*_: Any, **__: Any):
        raise RuntimeError("网络不可用")

    monkeypatch.setattr(agent, "run_web_search", boom)
    llm = FakeLLM(
        [
            _tool_call("web_search", {"query": "最新消息"}, "call-1"),
            AIMessage(content="暂时无法联网，请稍后再试。"),
        ]
    )
    monkeypatch.setattr(agent, "get_llm_with_tools", lambda: llm)

    answer, sources = agent.answer_question("最新消息是什么？")

    assert answer == "暂时无法联网，请稍后再试。"
    assert sources == []
    assert "工具调用失败：网络不可用" in _texts(llm.calls[1])


def test_model_calls_weather_tool(monkeypatch) -> None:
    """天气问题走 get_weather，来源标为「天气 API」。"""
    weather = {
        "city": "中国 北京市 北京",
        "location_id": "101010100",
        "latitude": "39.92",
        "longitude": "116.42",
        "obs_time": "2026-12-11T20:00+08:00",
        "condition": "晴",
        "temp": "8",
        "temp_unit": "°C",
        "feels_like": "6",
        "wind_dir": "西北风",
        "wind_scale": 3,
        "wind_speed": "4.7",
        "humidity": "45",
        "precip_type": "无降水",
        "precip": "0",
        "pressure": "1023.4",
        "visibility": "20",
    }
    monkeypatch.setattr(agent, "run_get_weather", lambda city: weather)
    llm = FakeLLM(
        [
            _tool_call("get_weather", {"city": "北京"}, "call-w"),
            AIMessage(content="北京现在晴，8℃。[1]"),
        ]
    )
    monkeypatch.setattr(agent, "get_llm_with_tools", lambda: llm)

    answer, sources = agent.answer_question("北京现在天气怎么样？")

    assert answer == "北京现在晴，8℃。[1]"
    assert sources[0]["category"] == "天气 API"
    assert sources[0]["title"] == "中国 北京市 北京 实时天气"
    assert "气温 8°C" in _texts(llm.calls[1])


def test_weather_tool_rejects_empty_city(monkeypatch) -> None:
    called: list[Any] = []
    monkeypatch.setattr(agent, "run_get_weather", lambda city: called.append(city) or {})
    llm = FakeLLM(
        [
            _tool_call("get_weather", {}, "call-w"),
            AIMessage(content="请告诉我要查询的城市。"),
        ]
    )
    monkeypatch.setattr(agent, "get_llm_with_tools", lambda: llm)

    agent.answer_question("天气怎么样？")

    assert called == []
    assert "缺少城市参数" in _texts(llm.calls[1])


def test_relevant_hits_thresholds() -> None:
    assert agent._relevant_hits([KB_HIT]) == [KB_HIT]
    assert agent._relevant_hits([IRRELEVANT_HIT]) == []


def test_stream_answer_falls_back_to_final_answer(monkeypatch) -> None:
    monkeypatch.setattr(
        agent, "get_llm_with_tools", lambda: FakeLLM([AIMessage(content="四十二。")])
    )

    frames = list(agent.stream_answer("生命、宇宙以及一切的意义是什么？"))

    assert frames[-1] == ("四十二。", [])


def test_tool_message_keeps_call_id(monkeypatch) -> None:
    """回填的 ToolMessage 必须带对应 tool_call_id，否则模型接口会报错。"""
    monkeypatch.setattr(agent, "search_documents", lambda *a, **k: [KB_HIT])
    monkeypatch.setattr(agent, "run_web_search", lambda *a, **k: [])
    llm = FakeLLM(
        [
            _tool_call("search_docs", {"query": "诉讼时效"}, "call-42"),
            AIMessage(content="三年。[1]"),
        ]
    )
    monkeypatch.setattr(agent, "get_llm_with_tools", lambda: llm)

    agent.answer_question("诉讼时效是多久？")

    tool_messages = [m for m in llm.calls[1] if isinstance(m, ToolMessage)]
    assert tool_messages
    assert tool_messages[0].tool_call_id == "call-42"
