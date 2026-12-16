"""对话编排：LangGraph ReAct 循环 + DeepSeek 生成。

模型自己决定「直接回答」还是「调用工具」，最多
:attr:`Settings.agent_max_loops` 轮（默认 5）::

    agent（模型决策） ──调用工具──> confirm（自动放行） ──> tools ──> agent
        │
        │直接回答 / 达到轮数上限
        v
       END / finalize（兜底作答）

``confirm`` 节点保留在图里，但工具调用不再暂停等人工确认，一律自动放行进入
``tools`` 节点执行。

可用工具：``search_docs``（知识库检索）、``web_search``（联网搜索）。
提示词引导模型优先知识库，没有匹配时再联网；常识问题直接回答。

对外入口保持不变：

- :func:`answer_question`：一次性返回完整答案，供 HTTP 接口使用；
- :func:`stream_answer`：流式增量，供 Gradio 等交互页面使用。
"""

from __future__ import annotations

import json
import logging
import time
from collections.abc import Callable, Iterator
from functools import lru_cache
from typing import Annotated, Any, TypedDict

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.runnables import Runnable
from langchain_openai import ChatOpenAI
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from langgraph.types import Command
from openai import OpenAIError
from opentelemetry.trace import Span, Status, StatusCode
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from app.core.config import get_settings
from app.core.exceptions import UpstreamError
from app.core.telemetry import get_meter, get_tracer, set_span_io
from app.services.retrieval import search_documents
from app.tools.search_docs import search_docs
from app.tools.weather import format_weather, get_weather, run_get_weather
from app.tools.web_search import run_web_search, web_search

logger = logging.getLogger(__name__)
tracer = get_tracer(__name__)

AGENT_PROMPT = (
    "你是一个可以调用工具的助手。工具使用规则：\n"
    "1. 闲聊、写作、翻译、纯逻辑或计算类请求，可以直接回答，不必调用工具；\n"
    "2. 其他事实类问题（法规政策、业务制度、文档内容、专业概念等）先调用 search_docs "
    "检索知识库，不要凭记忆回答知识库中可能已有的内容；\n"
    "3. 实时天气、气温、下雨、穿衣带伞这类问题，优先调用 get_weather（用中文城市名）；\n"
    "4. search_docs 回复“知识库没有匹配结果”时：需要最新或语料之外的信息就调用 web_search；"
    "属于通用常识可以基于自身知识直接回答，并说明没有引用知识库；\n"
    "5. 需要实时信息或天气成因、天气新闻等工具给不了的内容，直接调用 web_search；\n"
    "6. 使用了检索资料时，用 [1]、[2] 标注来源编号，不要编造资料之外的信息。"
)

NO_KB_HITS_MESSAGE = "知识库没有匹配结果，可以换个关键词再试，或改用 web_search 联网搜索。"
NO_WEB_RESULTS_MESSAGE = (
    "联网搜索没有返回结果（可能暂时不可用），请基于已有信息回答或说明无法获取。"
)
NO_RESULTS_MESSAGE = "知识库和联网搜索都没有找到相关内容，请换一种问法或先确认语料是否已经入库。"
MAX_SOURCE_CHARS = 300

_ROLE_TO_MESSAGE = {
    "system": SystemMessage,
    "assistant": AIMessage,
    "user": HumanMessage,
}

# 可用工具列表：新增工具时加到这里即可
TOOLS = [search_docs, get_weather, web_search]


class AgentState(TypedDict, total=False):
    """LangGraph 在节点之间传递的状态。"""

    messages: Annotated[list[BaseMessage], add_messages]
    top_k: int
    category: str | None
    loops: int
    kb_sources: list[dict[str, Any]]
    external_sources: list[dict[str, Any]]
    sources: list[dict[str, Any]]
    answer: str
    # 本轮对话的 trace 上下文与起始时间
    trace_context: dict[str, str]
    turn_started_ns: int


@lru_cache
def get_llm() -> ChatOpenAI:
    """进程内复用同一个模型客户端（连接池不会反复重建）。"""
    settings = get_settings()
    api_key = settings.deepseek_api_key.get_secret_value()
    if not api_key:
        raise UpstreamError("未配置 DEEPSEEK_API_KEY，请在 .env 或环境变量中设置")
    return ChatOpenAI(
        model=settings.deepseek_model,
        api_key=api_key,
        base_url=settings.deepseek_base_url or "https://api.deepseek.com",
        temperature=0.3,
        stream_usage=False,  # DeepSeek 兼容接口不返回流式 token 用量
    )


@lru_cache
def get_llm_with_tools() -> Runnable:
    """绑定工具的模型对象，模型可自行决定是否发起工具调用。"""
    return get_llm().bind_tools(TOOLS)


def _to_messages(history: list[dict[str, str]]) -> list[BaseMessage]:
    """把接口传来的 ``[{"role", "content"}]`` 转成 LangChain 消息对象。"""
    return [
        _ROLE_TO_MESSAGE.get(item["role"], HumanMessage)(content=item["content"])
        for item in history
    ]


def format_context(hits: list[dict[str, Any]]) -> str:
    blocks = [
        f"[{i}] 来源：{hit['category']} / {hit['title']}（块 {hit['chunk']}）\n{hit['text']}"
        for i, hit in enumerate(hits, 1)
    ]
    return "\n\n".join(blocks)


def _snippet(text: str) -> str:
    text = str(text).replace("\n", " ").strip()
    return text[:MAX_SOURCE_CHARS] + "…" if len(text) > MAX_SOURCE_CHARS else text


def format_sources(hits: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """把检索结果转成接口响应用的来源列表。"""
    return [
        {
            "rank": hit["rank"],
            "title": hit["title"],
            "category": hit["category"],
            "chunk": hit["chunk"],
            "score": hit.get("score"),
            "text": _snippet(hit["text"]),
        }
        for hit in hits
    ]


def format_sources_markdown(hits: list[dict[str, Any]]) -> str:
    """把检索结果转成 Markdown，供 Gradio 页面展示。"""
    return "\n\n".join(
        f"**[{hit['rank']}] {hit['title']}** · {hit['category']} · 块 {hit['chunk']}\n\n"
        f"> {_snippet(hit['text'])}"
        for hit in hits
    )


def _resolve_top_k(top_k: int | None) -> int:
    return top_k or get_settings().retrieval_top_k


def _kb_sources(hits: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            "rank": i,
            "title": hit["title"],
            "category": hit["category"],
            "chunk": hit["chunk"],
            "score": hit.get("score"),
            "text": hit["text"],
        }
        for i, hit in enumerate(hits, 1)
    ]


def _web_sources(results: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            "rank": item["rank"],
            "title": item["title"],
            "category": "联网搜索",
            "chunk": item["url"],
            "score": None,
            "text": item["snippet"],
        }
        for item in results
    ]


def _format_web_context(results: list[dict[str, Any]]) -> str:
    return "\n\n".join(
        f"[{item['rank']}] 来源：联网搜索 / {item['title']}（{item['url']}）\n{item['snippet']}"
        for item in results
    )


def _weather_sources(weather: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        {
            "rank": 1,
            "title": f"{weather['city']} 实时天气",
            "category": "天气 API",
            "chunk": weather["obs_time"],
            "score": None,
            "text": format_weather(weather),
        }
    ]


def _relevant_hits(hits: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """只保留真正相关的结果：向量分够高，或 BM25 分数够高。

    混合检索会稳定返回 top_k 条，而无关问题也能拿到 0.55~0.6 的向量分，
    因此「有结果」不等于「有匹配」。这里按配置的阈值再筛一遍，
    避免无关块被当成命中。
    """
    settings = get_settings()
    return [
        hit
        for hit in hits
        if float(hit.get("vector_score") or 0) >= settings.retrieval_min_vector_score
        or float(hit.get("bm25_score") or 0) >= settings.retrieval_min_bm25_score
    ]


def _message_text(message: Any) -> str:
    """取出消息里的纯文本（兼容 list 形式的 content）。"""
    content = getattr(message, "content", "")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(
            part.get("text", "") if isinstance(part, dict) else str(part) for part in content
        )
    return str(content or "")


def _format_tool_calls(tool_calls: list[dict[str, Any]]) -> str:
    return "\n".join(
        f"- {call.get('name')}({json.dumps(call.get('args') or {}, ensure_ascii=False)})"
        for call in tool_calls
    )


def _format_llm_input(messages: list[BaseMessage]) -> str:
    blocks: list[str] = []
    for message in messages:
        role = getattr(message, "type", "message")
        text = _message_text(message).strip()
        block = f"[{role}]\n{text}" if text else f"[{role}]"
        tool_calls = getattr(message, "tool_calls", None) or []
        if tool_calls:
            block += f"\n[工具调用]\n{_format_tool_calls(tool_calls)}"
        blocks.append(block)
    return "\n\n".join(blocks)


def _format_llm_output(response: Any) -> str:
    parts: list[str] = []
    text = _message_text(response).strip()
    if text:
        parts.append(text)
    tool_calls = getattr(response, "tool_calls", None) or []
    if tool_calls:
        parts.append(f"[工具调用]\n{_format_tool_calls(tool_calls)}")
    return "\n\n".join(parts)


def _raw_llm_output(response: Any) -> str:
    """模型返回的完整原始响应（content、tool_calls、metadata 等）序列化为 JSON。"""
    dump = getattr(response, "model_dump", None)
    if callable(dump):
        data = dump()
    else:
        data = {
            "type": getattr(response, "type", "message"),
            "content": getattr(response, "content", ""),
            "tool_calls": getattr(response, "tool_calls", None) or [],
            "additional_kwargs": getattr(response, "additional_kwargs", None) or {},
            "response_metadata": getattr(response, "response_metadata", None) or {},
            "usage_metadata": getattr(response, "usage_metadata", None),
        }
    return json.dumps(data, ensure_ascii=False, default=str)


# ------------------------------------------------------------ LangGraph 节点


@lru_cache(maxsize=1)
def _instruments() -> tuple[Any, Any, Any]:
    meter = get_meter(__name__)
    return (
        meter.create_counter("agent.steps", unit="1", description="Agent 决策轮次"),
        meter.create_counter("agent.tool.calls", unit="1", description="工具调用次数"),
        meter.create_histogram("llm.call.duration", unit="s", description="模型调用耗时"),
    )


def _record_llm_usage(span: Span, response: Any) -> None:
    """记录 token 用量（只记数字，不记消息内容）。"""
    usage = getattr(response, "usage_metadata", None)
    if isinstance(usage, dict):
        span.set_attribute("llm.usage.input_tokens", int(usage.get("input_tokens") or 0))
        span.set_attribute("llm.usage.output_tokens", int(usage.get("output_tokens") or 0))
        return
    metadata = getattr(response, "response_metadata", None) or {}
    token_usage = metadata.get("token_usage") if isinstance(metadata, dict) else None
    if isinstance(token_usage, dict):
        span.set_attribute("llm.usage.input_tokens", int(token_usage.get("prompt_tokens") or 0))
        span.set_attribute(
            "llm.usage.output_tokens", int(token_usage.get("completion_tokens") or 0)
        )


MISSING_TOOL_RESULT = "工具调用未执行（已取消或中断）。"


def _sanitize_messages(messages: list[BaseMessage]) -> list[BaseMessage]:
    """修正消息序列，保证 ``tool_calls`` 与 ``ToolMessage`` 严格配对。

    OpenAI/DeepSeek 要求带 ``tool_calls`` 的助手消息后面紧跟覆盖全部
    ``tool_call_id`` 的 ``ToolMessage``。异常中断等场景可能在检查点里
    留下悬空的助手工具调用，这里为缺失的结果补一条占位 ``ToolMessage``，
    并丢弃没有对应调用的孤立 ``ToolMessage``。
    """
    sanitized: list[BaseMessage] = []
    i = 0
    total = len(messages)
    while i < total:
        message = messages[i]
        tool_calls = getattr(message, "tool_calls", None) or []
        if getattr(message, "type", None) == "ai" and tool_calls:
            call_ids = [str(call.get("id") or "") for call in tool_calls]
            j = i + 1
            following: list[BaseMessage] = []
            while j < total and getattr(messages[j], "type", None) == "tool":
                following.append(messages[j])
                j += 1
            answered: set[str] = set()
            tool_results: list[BaseMessage] = []
            for result in following:
                result_id = str(getattr(result, "tool_call_id", "") or "")
                if result_id in call_ids and result_id not in answered:
                    answered.add(result_id)
                    tool_results.append(result)
            sanitized.append(message)
            sanitized.extend(tool_results)
            for call_id in call_ids:
                if call_id and call_id not in answered:
                    sanitized.append(ToolMessage(content=MISSING_TOOL_RESULT, tool_call_id=call_id))
            i = j
            continue
        if getattr(message, "type", None) == "tool":
            # 没有紧邻的助手工具调用，这条结果是孤立消息，丢弃
            i += 1
            continue
        sanitized.append(message)
        i += 1
    return sanitized


def _call_llm(messages: list[BaseMessage], *, with_tools: bool, node: str) -> Any:
    """统一包一层 ``llm.call`` span 与耗时指标，屏蔽模型客户端差异。"""
    _, _, duration = _instruments()
    model = get_settings().deepseek_model
    messages = _sanitize_messages(messages)
    started = time.perf_counter()
    with tracer.start_as_current_span("llm.call") as span:
        span.set_attribute("llm.model", model)
        span.set_attribute("llm.node", node)
        span.set_attribute("llm.with_tools", with_tools)
        span.set_attribute("llm.message_count", len(messages))
        set_span_io(span, input_text=_format_llm_input(messages))
        try:
            llm = get_llm_with_tools() if with_tools else get_llm()
            response = llm.invoke(messages)
        except Exception as exc:
            span.record_exception(exc)
            span.set_status(Status(StatusCode.ERROR))
            raise
        _record_llm_usage(span, response)
        span.set_attribute("llm.tool_calls", len(getattr(response, "tool_calls", None) or []))
        set_span_io(
            span,
            output_text=_format_llm_output(response),
            raw_output_text=_raw_llm_output(response),
        )
        duration.record(time.perf_counter() - started, {"model": model, "node": node})
        return response


def _agent_node(state: AgentState) -> AgentState:
    """模型决策节点：直接回答，或发起一次/多次工具调用。"""
    steps, _, _ = _instruments()
    loops = state.get("loops", 0) + 1
    with tracer.start_as_current_span("agent.step") as span:
        span.set_attribute("agent.loop", loops)
        span.set_attribute("agent.message_count", len(state["messages"]))
        steps.add(1)
        try:
            response = _call_llm(state["messages"], with_tools=True, node="agent")
        except OpenAIError as exc:
            span.set_status(Status(StatusCode.ERROR))
            logger.warning(
                "agent llm call failed",
                extra={"extra_fields": {"node": "agent", "error_type": type(exc).__name__}},
            )
            raise UpstreamError("生成答案失败，请稍后重试") from exc

        update: AgentState = {"messages": [response], "loops": loops}
        text = _message_text(response).strip()
        tool_calls = getattr(response, "tool_calls", None) or []
        span.set_attribute("agent.tool_calls", len(tool_calls))
        if tool_calls:
            span.set_attribute("agent.tool_names", ",".join(call["name"] for call in tool_calls))
        if text and not tool_calls:
            update["answer"] = text
            span.set_attribute("agent.answer_chars", len(text))
        return update


def _tools_node(state: AgentState) -> AgentState:
    """执行模型发起的工具调用，把结果作为 ToolMessage 回填，并记录来源。

    知识库结果按 :func:`_relevant_hits` 过滤；知识库有结果时前端优先展示
    知识库来源，否则展示外部工具（天气 API / 联网搜索）来源。
    """
    last = state["messages"][-1]
    settings = get_settings()
    _, tool_counter, _ = _instruments()
    kb_sources = list(state.get("kb_sources") or [])
    external_sources = list(state.get("external_sources") or [])
    tool_messages: list[BaseMessage] = []

    for call in last.tool_calls:
        name = call["name"]
        args = call.get("args") or {}
        query = str(args.get("query") or "").strip()
        city = str(args.get("city") or "").strip()
        with tracer.start_as_current_span("tool.call") as span:
            span.set_attribute("tool.name", name)
            span.set_attribute("tool.args_keys", ",".join(sorted(args)))
            if name in ("search_docs", "web_search"):
                # 计数属性只记长度，正文由 span.input / span.output 统一记录
                span.set_attribute("tool.query_chars", len(query))
            if name == "search_docs":
                span.set_attribute(
                    "tool.category", str(args.get("category") or state.get("category") or "")
                )
            outcome = "ok"
            try:
                if name == "search_docs":
                    hits = _relevant_hits(
                        search_documents(
                            query,
                            top_k=int(args.get("top_k") or state["top_k"]),
                            category=args.get("category") or state.get("category"),
                        )
                    )
                    span.set_attribute("retrieval.hits", len(hits))
                    if hits:
                        kb_sources = _kb_sources(hits)
                        content = format_context(hits)
                    else:
                        content = NO_KB_HITS_MESSAGE
                elif name == "get_weather":
                    if not city:
                        outcome = "missing_arg"
                        content = "缺少城市参数，请传中文城市名，例如“北京”。"
                    else:
                        weather = run_get_weather(city)
                        external_sources = _weather_sources(weather)
                        content = format_weather(weather)
                elif name == "web_search":
                    results = run_web_search(query, max_results=settings.web_search_max_results)
                    span.set_attribute("web.results", len(results))
                    if results:
                        external_sources = _web_sources(results)
                        content = _format_web_context(results)
                    else:
                        content = NO_WEB_RESULTS_MESSAGE
                else:
                    outcome = "unknown_tool"
                    content = f"未知工具：{name}"
            except Exception as exc:  # 工具异常回填给模型，不中断整条链路
                outcome = "error"
                span.record_exception(exc)
                span.set_status(Status(StatusCode.ERROR))
                span.set_attribute("tool.error_type", type(exc).__name__)
                content = f"工具调用失败：{exc}"
            span.set_attribute("tool.outcome", outcome)
            span.set_attribute("tool.result_chars", len(content))
            set_span_io(
                span,
                input_text=f"{name}({json.dumps(args, ensure_ascii=False)})",
                output_text=content,
            )
            tool_counter.add(1, {"tool.name": name, "outcome": outcome})
            tool_messages.append(ToolMessage(content=content, tool_call_id=call["id"]))
        logger.debug(
            "tool call finished",
            extra={
                "extra_fields": {
                    "tool": name,
                    "outcome": outcome,
                    "result_chars": len(content),
                }
            },
        )

    update: AgentState = {"messages": tool_messages}
    if kb_sources:
        update["kb_sources"] = kb_sources
    if external_sources:
        update["external_sources"] = external_sources
    if kb_sources or external_sources:
        update["sources"] = kb_sources or external_sources
    return update


def _finalize_node(state: AgentState) -> AgentState:
    """达到轮数上限仍在调工具：不再提供工具，要求模型基于已有信息作答。"""
    # 去掉最后一条带 tool_calls 的回复，避免出现没有对应 ToolMessage 的悬空调用
    messages = [
        *state["messages"][:-1],
        HumanMessage(content="请基于以上信息直接回答用户问题，不要再调用工具。"),
    ]
    with tracer.start_as_current_span("agent.finalize") as span:
        span.set_attribute("agent.loop", state.get("loops", 0))
        try:
            response = _call_llm(messages, with_tools=False, node="finalize")
        except OpenAIError as exc:
            span.set_status(Status(StatusCode.ERROR))
            logger.warning(
                "agent llm call failed",
                extra={"extra_fields": {"node": "finalize", "error_type": type(exc).__name__}},
            )
            raise UpstreamError("生成答案失败，请稍后重试") from exc
        answer = _message_text(response).strip() or NO_RESULTS_MESSAGE
        span.set_attribute("agent.answer_chars", len(answer))
        return {"messages": [response], "answer": answer}


def _confirm_node(state: AgentState) -> AgentState:
    """确认节点：保留在图里但不再暂停人工确认，工具请求一律自动放行。"""
    return {}


def _after_confirm(state: AgentState) -> str:
    """自动放行后去执行工具。"""
    return "tools" if getattr(state["messages"][-1], "tool_calls", None) else "agent"


def _after_agent(state: AgentState) -> str:
    """有工具调用就进入确认节点并自动执行；到轮数上限则强制作答；否则直接结束。"""
    last = state["messages"][-1]
    if not getattr(last, "tool_calls", None):
        return END
    if state.get("loops", 0) >= get_settings().agent_max_loops:
        return "finalize"
    return "confirm"


def _build_graph() -> StateGraph:
    graph = StateGraph(AgentState)
    graph.add_node("agent", _agent_node)
    graph.add_node("confirm", _confirm_node)
    graph.add_node("tools", _tools_node)
    graph.add_node("finalize", _finalize_node)

    graph.add_edge(START, "agent")
    graph.add_conditional_edges(
        "agent",
        _after_agent,
        {"confirm": "confirm", "tools": "tools", "finalize": "finalize", END: END},
    )
    graph.add_conditional_edges("confirm", _after_confirm, {"tools": "tools", "agent": "agent"})
    graph.add_edge("tools", "agent")
    graph.add_edge("finalize", END)
    return graph


def _is_postgres() -> bool:
    return get_settings().database_url.startswith("postgresql")


def checkpointer_available() -> bool:
    """当前数据库能否持久化暂停点（只有 Postgres 支持 ``interrupt``）。"""
    return _is_postgres()


def _checkpoint_conninfo() -> str:
    """SQLAlchemy 的 ``postgresql+psycopg://`` 换成 psycopg 直连串。"""
    return get_settings().database_url.replace("postgresql+psycopg://", "postgresql://")


@lru_cache
def get_checkpointer() -> PostgresSaver:
    """进程内复用一个连接池，checkpointer 负责把暂停点写进 Postgres。"""
    if not _is_postgres():
        raise UpstreamError("人工确认节点需要 PostgreSQL 数据库，当前 DATABASE_URL 不是 Postgres")
    pool = ConnectionPool(
        conninfo=_checkpoint_conninfo(),
        max_size=4,
        kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row},
    )
    return PostgresSaver(pool)


def init_checkpointer() -> None:
    """建 checkpointer 需要的表，应用启动时调一次（幂等）。

    单测用 SQLite 跑，没有 ``interrupt`` 所需的持久化能力，此处直接跳过。
    """
    if not _is_postgres():
        return
    get_checkpointer().setup()


@lru_cache
def get_graph():
    """带 checkpointer 的图：支持 ``interrupt`` 暂停与 ``Command(resume)`` 恢复。"""
    return _build_graph().compile(checkpointer=get_checkpointer())


@lru_cache
def get_plain_graph():
    """不挂 checkpointer 的图：一次性问答与单元测试用，不依赖数据库。"""
    return _build_graph().compile()


def _initial_state(
    query: str,
    history: list[dict[str, str]] | None,
    top_k: int | None,
    category: str | None,
    trace_context: dict[str, str] | None = None,
    turn_started_ns: int | None = None,
) -> AgentState:
    state: AgentState = {
        "messages": [
            SystemMessage(content=AGENT_PROMPT),
            *_to_messages(history or []),
            HumanMessage(content=query),
        ],
        "top_k": _resolve_top_k(top_k),
        "category": category,
        "loops": 0,
    }
    if trace_context:
        state["trace_context"] = trace_context
    if turn_started_ns:
        state["turn_started_ns"] = turn_started_ns
    return state


def _chunk_text(chunk: Any) -> str:
    """从 ``AIMessageChunk`` 中取出文本增量。"""
    content = getattr(chunk, "content", chunk)
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(
            part.get("text", "") if isinstance(part, dict) else str(part) for part in content
        )
    return str(content or "")


def _final_answer(state: AgentState) -> str:
    """优先取节点写入的 answer，其次取最后一条有正文的 AI 消息。"""
    answer = (state.get("answer") or "").strip()
    if answer:
        return answer
    for message in reversed(state.get("messages") or []):
        if isinstance(message, AIMessage):
            text = _message_text(message).strip()
            if text:
                return text
    return NO_RESULTS_MESSAGE


def answer_question(
    query: str,
    *,
    history: list[dict[str, str]] | None = None,
    top_k: int | None = None,
    category: str | None = None,
) -> tuple[str, list[dict[str, Any]]]:
    """跑完整张图，返回 ``(答案, 来源列表)``。一次性接口不做人工确认。"""
    result = get_plain_graph().invoke(_initial_state(query, history, top_k, category))
    return _final_answer(result), result.get("sources") or []


def _thread_config(thread_id: str) -> dict[str, Any]:
    return {"configurable": {"thread_id": thread_id}}


def _reset_thread_checkpoint(graph: Any, thread_id: str) -> None:
    """清空该线程的旧检查点，避免上一轮状态污染新提问。

    检查点会在 ``add_messages`` 下把新一轮输入的完整历史追加到旧消息上，
    不清空会导致消息重复累积，旧检查点里残留的悬空 ``tool_calls``
    也会一直留在上下文里，让模型接口返回 400。
    同一轮内的中断与恢复仍复用本线程检查点，不受影响。
    """
    checkpointer = getattr(graph, "checkpointer", None)
    delete_thread = getattr(checkpointer, "delete_thread", None)
    if delete_thread is None:
        return
    try:
        delete_thread(thread_id)
    except Exception:
        logger.warning(
            "failed to reset thread checkpoint",
            exc_info=True,
            extra={"extra_fields": {"thread_id": thread_id}},
        )


def _stream_frames(
    graph: Any,
    graph_input: Any,
    config: dict[str, Any] | None,
    *,
    on_interrupt: Callable[[dict[str, Any]], None] | None,
) -> Iterator[tuple[str, list[dict[str, Any]]]]:
    """跑一次图，透出正文增量与来源；暂停时把待确认信息交给回调。"""
    sources: list[dict[str, Any]] = []
    parts: list[str] = []
    state: AgentState = {}
    thread_id = ((config or {}).get("configurable") or {}).get("thread_id")

    for mode, payload in graph.stream(
        graph_input, config=config, stream_mode=["values", "messages"]
    ):
        if mode == "messages":
            chunk, metadata = payload
            # 只透出作答节点的正文；工具调用参数、中间决策不发给前端
            if metadata.get("langgraph_node") not in ("agent", "finalize"):
                continue
            if getattr(chunk, "tool_call_chunks", None):
                continue
            delta = _chunk_text(chunk)
            if not delta:
                continue
            parts.append(delta)
            yield "".join(parts), sources
            continue

        raw = payload
        state = raw
        # values 帧在节点暂停时带 __interrupt__，取出来作为独立事件抛给上层
        pending = raw.get("__interrupt__") or ()
        if pending:
            value = getattr(pending[0], "value", None)
            interrupt_payload = dict(value) if isinstance(value, dict) else {"value": value}
            if thread_id is not None:
                interrupt_payload["thread_id"] = thread_id
            if on_interrupt is not None:
                on_interrupt(interrupt_payload)
            return

        if state.get("sources") and not sources:
            sources = state["sources"]
            yield "", sources

    if not parts:
        answer = _final_answer(state)
        if answer:
            yield answer, sources


def stream_answer(
    query: str,
    *,
    history: list[dict[str, str]] | None = None,
    top_k: int | None = None,
    category: str | None = None,
    thread_id: str | None = None,
    on_interrupt: Callable[[dict[str, Any]], None] | None = None,
    trace_context: dict[str, str] | None = None,
    turn_started_ns: int | None = None,
) -> Iterator[tuple[str, list[dict[str, Any]]]]:
    """流式版本：yield ``(累计答案, 来源列表)``，来源在首帧返回。

    传了 ``thread_id`` 时会挂 checkpointer 保存本轮状态；工具请求经过 ``confirm``
    节点自动放行，不再暂停等人工确认。``trace_context`` / ``turn_started_ns``
    会随检查点保存。
    """
    graph = get_graph() if thread_id else get_plain_graph()
    config = _thread_config(thread_id) if thread_id else None
    if thread_id:
        _reset_thread_checkpoint(graph, thread_id)
    state = _initial_state(
        query,
        history,
        top_k,
        category,
        trace_context=trace_context,
        turn_started_ns=turn_started_ns,
    )
    yield from _stream_frames(graph, state, config, on_interrupt=on_interrupt)


def resume_answer(
    *,
    thread_id: str,
    approved: bool,
    on_interrupt: Callable[[dict[str, Any]], None] | None = None,
) -> Iterator[tuple[str, list[dict[str, Any]]]]:
    """用人工确认结果恢复被 ``interrupt`` 暂停的图，继续流式输出。"""
    yield from _stream_frames(
        get_graph(),
        Command(resume={"approved": approved}),
        _thread_config(thread_id),
        on_interrupt=on_interrupt,
    )


def get_pending_interrupt(thread_id: str) -> dict[str, Any] | None:
    """读检查点：该线程若停在人工确认上，返回 ``interrupt`` 的载荷，否则 None。

    刷新页面后前端靠它回显确认卡片——挂起信息只在检查点里，没有落成消息。
    """
    if not checkpointer_available():
        return None

    snapshot = get_graph().get_state(_thread_config(thread_id))
    for item in snapshot.interrupts:
        return dict(item.value) if isinstance(item.value, dict) else {"value": item.value}
    return None


def get_turn_trace_context(thread_id: str) -> dict[str, Any] | None:
    """读检查点：取回本轮挂在 checkpointer 上的 trace 上下文、起始时间与分类。

    人工确认后 resume 时用它把续跑的 span 挂回同一轮对话的 trace，
    避免一轮对话因确认被拆成多条 trace。
    """
    if not checkpointer_available():
        return None

    try:
        snapshot = get_graph().get_state(_thread_config(thread_id))
    except Exception:
        return None
    values = snapshot.values or {}
    carrier = values.get("trace_context")
    started_ns = values.get("turn_started_ns")
    if not isinstance(carrier, dict) and not isinstance(started_ns, int):
        return None
    return {
        "carrier": carrier if isinstance(carrier, dict) else None,
        "started_ns": started_ns if isinstance(started_ns, int) else None,
        "category": values.get("category"),
    }
