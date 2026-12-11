"""对话编排：LangGraph ReAct 循环 + DeepSeek 生成。

模型自己决定「直接回答」还是「调用工具」，最多
:attr:`Settings.agent_max_loops` 轮（默认 5）::

    agent（模型决策） ──调用工具──> tools（执行工具） ──> agent
        │直接回答 / 达到轮数上限
        v
       END / finalize（兜底作答）

可用工具：``search_docs``（知识库检索）、``web_search``（联网搜索）。
提示词引导模型优先知识库，没有匹配时再联网；常识问题直接回答。

对外入口保持不变：

- :func:`answer_question`：一次性返回完整答案，供 HTTP 接口使用；
- :func:`stream_answer`：流式增量，供 Gradio 等交互页面使用。
"""

from __future__ import annotations

from collections.abc import Iterator
from functools import lru_cache
from typing import Annotated, Any, TypedDict

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.runnables import Runnable
from langchain_openai import ChatOpenAI
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from openai import OpenAIError

from app.core.config import get_settings
from app.core.exceptions import UpstreamError
from app.services.retrieval import search_documents
from app.tools.search_docs import search_docs
from app.tools.weather import format_weather, get_weather, run_get_weather
from app.tools.web_search import run_web_search, web_search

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


# ------------------------------------------------------------ LangGraph 节点


def _agent_node(state: AgentState) -> AgentState:
    """模型决策节点：直接回答，或发起一次/多次工具调用。"""
    try:
        response = get_llm_with_tools().invoke(state["messages"])
    except OpenAIError as exc:
        raise UpstreamError(f"生成答案失败：{exc}") from exc

    update: AgentState = {"messages": [response], "loops": state.get("loops", 0) + 1}
    text = _message_text(response).strip()
    if text and not response.tool_calls:
        update["answer"] = text
    return update


def _tools_node(state: AgentState) -> AgentState:
    """执行模型发起的工具调用，把结果作为 ToolMessage 回填，并记录来源。

    知识库结果按 :func:`_relevant_hits` 过滤；知识库有结果时前端优先展示
    知识库来源，否则展示外部工具（天气 API / 联网搜索）来源。
    """
    last = state["messages"][-1]
    settings = get_settings()
    kb_sources = list(state.get("kb_sources") or [])
    external_sources = list(state.get("external_sources") or [])
    tool_messages: list[BaseMessage] = []

    for call in last.tool_calls:
        name = call["name"]
        args = call.get("args") or {}
        query = str(args.get("query") or "").strip()
        city = str(args.get("city") or "").strip()
        try:
            if name == "search_docs":
                hits = _relevant_hits(
                    search_documents(
                        query,
                        top_k=int(args.get("top_k") or state["top_k"]),
                        category=args.get("category") or state.get("category"),
                    )
                )
                if hits:
                    kb_sources = _kb_sources(hits)
                    content = format_context(hits)
                else:
                    content = NO_KB_HITS_MESSAGE
            elif name == "get_weather":
                if not city:
                    content = "缺少城市参数，请传中文城市名，例如“北京”。"
                else:
                    weather = run_get_weather(city)
                    external_sources = _weather_sources(weather)
                    content = format_weather(weather)
            elif name == "web_search":
                results = run_web_search(query, max_results=settings.web_search_max_results)
                if results:
                    external_sources = _web_sources(results)
                    content = _format_web_context(results)
                else:
                    content = NO_WEB_RESULTS_MESSAGE
            else:
                content = f"未知工具：{name}"
        except Exception as exc:  # 工具异常回填给模型，不中断整条链路
            content = f"工具调用失败：{exc}"
        tool_messages.append(ToolMessage(content=content, tool_call_id=call["id"]))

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
    final_llm = get_llm()
    try:
        response = final_llm.invoke(messages)
    except OpenAIError as exc:
        raise UpstreamError(f"生成答案失败：{exc}") from exc
    answer = _message_text(response).strip() or NO_RESULTS_MESSAGE
    return {"messages": [response], "answer": answer}


def _after_agent(state: AgentState) -> str:
    """有工具调用就执行；到轮数上限则强制作答；否则直接结束。"""
    last = state["messages"][-1]
    if not getattr(last, "tool_calls", None):
        return END
    if state.get("loops", 0) >= get_settings().agent_max_loops:
        return "finalize"
    return "tools"


@lru_cache
def get_graph():
    """编译一次，进程内复用。"""
    graph = StateGraph(AgentState)
    graph.add_node("agent", _agent_node)
    graph.add_node("tools", _tools_node)
    graph.add_node("finalize", _finalize_node)

    graph.add_edge(START, "agent")
    graph.add_conditional_edges(
        "agent", _after_agent, {"tools": "tools", "finalize": "finalize", END: END}
    )
    graph.add_edge("tools", "agent")
    graph.add_edge("finalize", END)
    return graph.compile()


def _initial_state(
    query: str,
    history: list[dict[str, str]] | None,
    top_k: int | None,
    category: str | None,
) -> AgentState:
    return {
        "messages": [
            SystemMessage(content=AGENT_PROMPT),
            *_to_messages(history or []),
            HumanMessage(content=query),
        ],
        "top_k": _resolve_top_k(top_k),
        "category": category,
        "loops": 0,
    }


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
    """跑完整张图，返回 ``(答案, 来源列表)``。"""
    result = get_graph().invoke(_initial_state(query, history, top_k, category))
    return _final_answer(result), result.get("sources") or []


def stream_answer(
    query: str,
    *,
    history: list[dict[str, str]] | None = None,
    top_k: int | None = None,
    category: str | None = None,
) -> Iterator[tuple[str, list[dict[str, Any]]]]:
    """流式版本：yield ``(累计答案, 来源列表)``，来源在首帧返回。"""
    state: AgentState = _initial_state(query, history, top_k, category)
    sources: list[dict[str, Any]] = []
    parts: list[str] = []

    for mode, payload in get_graph().stream(state, stream_mode=["values", "messages"]):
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

        state = payload
        if state.get("sources") and not sources:
            sources = state["sources"]
            yield "", sources

    if not parts:
        answer = _final_answer(state)
        if answer:
            yield answer, sources
