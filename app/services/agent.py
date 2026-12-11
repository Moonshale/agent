"""对话编排：检索 → 组装提示词 → 调用 DeepSeek（LangChain 实现）。

对上层暴露两个入口：

- :func:`answer_question`：一次性返回完整答案，供 HTTP 接口使用；
- :func:`stream_answer`：流式增量，供 Gradio 等交互页面使用。

提示词模板、消息对象与流式输出交给 LangChain（LCEL），模型仍走 DeepSeek
的 OpenAI 兼容接口，由 ``langchain-openai`` 提供。
"""

from __future__ import annotations

from collections.abc import Iterator
from functools import lru_cache
from typing import Any

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage
from langchain_core.output_parsers import StrOutputParser
from langchain_core.prompts import ChatPromptTemplate, MessagesPlaceholder
from langchain_core.runnables import Runnable
from langchain_openai import ChatOpenAI
from openai import OpenAIError

from app.core.config import get_settings
from app.core.exceptions import UpstreamError
from app.services.retrieval import search_documents
from app.tools.search_docs import search_docs

SYSTEM_PROMPT = (
    "你是知识库问答助手。只能依据用户提供的【参考资料】回答问题，不要编造资料之外的信息。"
    "回答时在句末用 [1]、[2] 这样的编号标注依据。"
    "如果资料不足以回答，直接说“资料中没有相关内容”。"
)

NO_HITS_MESSAGE = "知识库里没有检索到相关内容，先确认是否已经入库。"
MAX_SOURCE_CHARS = 300

# 参考资料里的花括号不会被执行，只有模板串本身会被解析成变量
PROMPT = ChatPromptTemplate.from_messages(
    [
        ("system", SYSTEM_PROMPT),
        MessagesPlaceholder("history", optional=True),
        ("human", "【参考资料】\n{context}\n\n【问题】\n{question}"),
    ]
)

_ROLE_TO_MESSAGE = {
    "system": SystemMessage,
    "assistant": AIMessage,
    "user": HumanMessage,
}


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


# 可用工具列表：新增工具时加到这里即可
TOOLS = [search_docs]


@lru_cache
def get_llm_with_tools() -> Runnable:
    """绑定工具的模型对象。

    与 :func:`get_llm` 共用同一个客户端，只是多挂了 ``tools`` 参数。
    注意：这里只负责让模型「能发起工具调用」，返回的 ``AIMessage``
    可能带 ``tool_calls``；真正执行工具并把结果回填给模型，需要由
    调用方（如 ToolNode / agent 循环）处理，普通问答链路不要用它。
    """
    return get_llm().bind_tools(TOOLS)


@lru_cache
def get_chain():
    """LCEL 链：提示词模板 → 模型 → 纯文本，可复用且无状态。"""
    return PROMPT | get_llm() | StrOutputParser()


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


def answer_question(
    query: str,
    *,
    history: list[dict[str, str]] | None = None,
    top_k: int | None = None,
    category: str | None = None,
) -> tuple[str, list[dict[str, Any]]]:
    """检索并生成完整答案，返回 ``(答案, 来源列表)``。"""
    hits = search_documents(query, top_k=_resolve_top_k(top_k), category=category)
    if not hits:
        return NO_HITS_MESSAGE, []

    try:
        answer = get_chain().invoke(
            {
                "context": format_context(hits),
                "question": query,
                "history": _to_messages(history or []),
            }
        )
    except OpenAIError as exc:
        raise UpstreamError(f"生成答案失败：{exc}") from exc

    return answer.strip(), format_sources(hits)


def stream_answer(
    query: str,
    *,
    history: list[dict[str, str]] | None = None,
    top_k: int | None = None,
    category: str | None = None,
) -> Iterator[tuple[str, list[dict[str, Any]]]]:
    """流式版本：yield ``(累计答案, 来源列表)``，来源在首帧返回。"""
    hits = search_documents(query, top_k=_resolve_top_k(top_k), category=category)
    if not hits:
        yield NO_HITS_MESSAGE, []
        return

    yield "", hits
    parts: list[str] = []
    try:
        stream = get_chain().stream(
            {
                "context": format_context(hits),
                "question": query,
                "history": _to_messages(history or []),
            }
        )
        for delta in stream:
            if not delta:
                continue
            parts.append(delta)
            yield "".join(parts), hits
    except OpenAIError as exc:
        raise UpstreamError(f"生成答案失败：{exc}") from exc
