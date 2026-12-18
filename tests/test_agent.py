"""LangGraph ReAct 编排测试：模型自主决定工具、知识库优先、轮数上限。"""

from __future__ import annotations

from typing import Any
from uuid import uuid4

import httpx
import pytest
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage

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


def test_tool_failure_retries_without_confirm(monkeypatch) -> None:
    """工具失败后模型重试或降级调用时直接执行，不再人工确认。"""
    from langgraph.checkpoint.memory import InMemorySaver

    assert "confirm" in agent._build_graph().nodes
    graph = agent._build_graph().compile(checkpointer=InMemorySaver())
    monkeypatch.setattr(agent, "get_graph", lambda: graph)

    calls: list[Any] = []

    def boom(*args: Any, **__: Any):
        calls.append(args)
        raise RuntimeError("网络不可用")

    monkeypatch.setattr(agent, "run_web_search", boom)
    llm = FakeLLM(
        [
            _tool_call("web_search", {"query": "最新消息"}, "call-1"),
            _tool_call("web_search", {"query": "最新消息"}, "call-2"),
            AIMessage(content="暂时无法联网，请稍后再试。"),
        ]
    )
    monkeypatch.setattr(agent, "get_llm_with_tools", lambda: llm)

    interrupts: list[dict[str, Any]] = []
    frames = list(
        agent.stream_answer(
            "最新消息是什么？",
            thread_id="t-tool-failure",
            on_interrupt=interrupts.append,
        )
    )
    assert interrupts == []
    assert len(calls) == 2
    assert frames[-1][0] == "暂时无法联网，请稍后再试。"


def test_trace_context_persists_in_checkpoint(monkeypatch) -> None:
    """trace 上下文与起始时间随检查点保存，工具自动放行后仍能取回。"""
    from langgraph.checkpoint.memory import InMemorySaver

    graph = agent._build_graph().compile(checkpointer=InMemorySaver())
    monkeypatch.setattr(agent, "get_graph", lambda: graph)
    monkeypatch.setattr(agent, "checkpointer_available", lambda: True)
    monkeypatch.setattr(agent, "run_web_search", lambda *a, **k: [WEB_HIT])
    llm = FakeLLM(
        [
            _tool_call("web_search", {"query": "最新消息"}, "call-1"),
            AIMessage(content="已经查到。[1]"),
        ]
    )
    monkeypatch.setattr(agent, "get_llm_with_tools", lambda: llm)

    interrupts: list[dict[str, Any]] = []
    carrier = {"traceparent": "00-0af7651916cd43dd8448eb211c80319c-b7ad6b7169203331-01"}
    frames = list(
        agent.stream_answer(
            "最新消息是什么？",
            thread_id="t-trace-context",
            on_interrupt=interrupts.append,
            trace_context=carrier,
            turn_started_ns=1700000000000000000,
            category="law",
        )
    )
    assert interrupts == []
    assert frames[-1][0] == "已经查到。[1]"

    turn = agent.get_turn_trace_context("t-trace-context")
    assert turn == {
        "carrier": carrier,
        "started_ns": 1700000000000000000,
        "category": "law",
    }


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


def test_call_llm_repairs_dangling_tool_calls(monkeypatch) -> None:
    """悬空的 tool_calls 会被补上配对 ToolMessage，不把非法序列发给模型。"""
    llm = FakeLLM([AIMessage(content="好的")])
    monkeypatch.setattr(agent, "get_llm_with_tools", lambda: llm)
    dangling = _tool_call("get_weather", {"city": "北京"}, "call-dangling")
    messages = [
        SystemMessage(content="系统提示"),
        dangling,
        HumanMessage(content="你好"),
    ]

    agent._call_llm(messages, with_tools=True, node="agent")

    sent = llm.calls[0]
    call_index = next(i for i, m in enumerate(sent) if getattr(m, "tool_calls", None))
    assert isinstance(sent[call_index + 1], ToolMessage)
    assert sent[call_index + 1].tool_call_id == "call-dangling"
    assert sent[call_index + 1].content == agent.MISSING_TOOL_RESULT
    assert isinstance(sent[call_index + 2], HumanMessage)


def test_call_llm_drops_orphan_tool_message(monkeypatch) -> None:
    llm = FakeLLM([AIMessage(content="好的")])
    monkeypatch.setattr(agent, "get_llm_with_tools", lambda: llm)
    messages = [
        SystemMessage(content="系统提示"),
        ToolMessage(content="孤立结果", tool_call_id="call-orphan"),
        HumanMessage(content="你好"),
    ]

    agent._call_llm(messages, with_tools=True, node="agent")

    assert not any(isinstance(m, ToolMessage) for m in llm.calls[0])


def test_new_turn_resets_corrupted_checkpoint(monkeypatch) -> None:
    """旧检查点残留的消息或悬空 tool_calls 会在新提问时被清空，不污染上下文。"""
    from langgraph.checkpoint.memory import InMemorySaver

    graph = agent._build_graph().compile(checkpointer=InMemorySaver())
    monkeypatch.setattr(agent, "get_graph", lambda: graph)

    config = {"configurable": {"thread_id": "t-corrupt"}}
    graph.update_state(
        config,
        {
            "messages": [
                SystemMessage(content="旧系统提示"),
                _tool_call("get_weather", {"city": "北京"}, "call-dangling"),
            ]
        },
        as_node="agent",
    )
    assert len(graph.get_state(config).values["messages"]) == 2

    llm = FakeLLM([AIMessage(content="你好！")])
    monkeypatch.setattr(agent, "get_llm_with_tools", lambda: llm)
    frames = list(
        agent.stream_answer(
            "你好",
            history=[
                {"role": "user", "content": "旧问题"},
                {"role": "assistant", "content": "旧回答"},
            ],
            thread_id="t-corrupt",
        )
    )

    assert frames[-1][0] == "你好！"
    sent = llm.calls[0]
    assert len(sent) == 4
    assert [type(m) for m in sent] == [SystemMessage, HumanMessage, AIMessage, HumanMessage]
    assert not any(getattr(m, "tool_calls", None) for m in sent)

    snapshot = graph.get_state(config)
    state_messages = snapshot.values["messages"]
    assert len(state_messages) == 5
    assert not any(getattr(m, "tool_calls", None) for m in state_messages)
    assert not any(isinstance(m, ToolMessage) for m in state_messages)


def _span_exporter(monkeypatch):
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    monkeypatch.setattr(agent, "tracer", provider.get_tracer("agent-retry-test"))
    return exporter, provider


def test_call_llm_retries_transient_errors_and_records_retry(monkeypatch) -> None:
    """连接类异常会显式重试，重试次数与原因写入 llm.call span。"""
    from openai import APIConnectionError

    class FlakyLLM:
        def __init__(self) -> None:
            self.calls = 0

        def invoke(self, messages: list[Any]) -> AIMessage:
            self.calls += 1
            if self.calls < 3:
                raise APIConnectionError(
                    request=httpx.Request("POST", "https://api.deepseek.com/chat/completions")
                )
            return AIMessage(content="重试成功")

    flaky = FlakyLLM()
    monkeypatch.setattr(agent, "get_llm_with_tools", lambda: flaky)
    exporter, provider = _span_exporter(monkeypatch)

    response = agent._call_llm([HumanMessage(content="你好")], with_tools=True, node="agent")
    provider.shutdown()

    assert response.content == "重试成功"
    assert flaky.calls == 3
    spans = exporter.get_finished_spans()
    assert len(spans) == 1
    attrs = dict(spans[0].attributes or {})
    assert attrs["llm.attempt_count"] == 3
    assert attrs["llm.retry_count"] == 2
    assert attrs["llm.retry_reasons"] == "APIConnectionError,APIConnectionError"
    assert spans[0].status.status_code.name != "ERROR"


def test_call_llm_failure_records_error_root_cause(monkeypatch) -> None:
    """不可重试异常立即失败，并把错误类型/消息写入 span 属性与输出。"""

    class BoomLLM:
        def invoke(self, messages: list[Any]) -> AIMessage:
            raise ValueError("bad request")

    monkeypatch.setattr(agent, "get_llm_with_tools", lambda: BoomLLM())
    exporter, provider = _span_exporter(monkeypatch)

    with pytest.raises(ValueError, match="bad request"):
        agent._call_llm([HumanMessage(content="你好")], with_tools=True, node="agent")
    provider.shutdown()

    spans = exporter.get_finished_spans()
    assert len(spans) == 1
    attrs = dict(spans[0].attributes or {})
    assert spans[0].status.status_code.name == "ERROR"
    assert attrs["error.type"] == "ValueError"
    assert attrs["error.message"] == "ValueError: bad request"
    assert "模型调用失败" in attrs["span.output"]
