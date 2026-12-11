"""Gradio 问答页面（独立入口，复用 app.services.agent）。

启动::

    python scripts/gradio_app.py
"""

from __future__ import annotations

import sys
from collections.abc import Iterator
from pathlib import Path

import gradio as gr

if __package__ in (None, ""):
    # 允许直接 python scripts/gradio_app.py 运行
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.services.agent import format_sources_markdown, stream_answer


def answer(query: str) -> Iterator[tuple[str, str]]:
    """检索 + 流式生成，返回 (回答, 检索片段) 的增量。"""
    query = (query or "").strip()
    if not query:
        yield "请输入问题。", ""
        return

    try:
        for partial, hits in stream_answer(query):
            yield partial, format_sources_markdown(hits) if hits else ""
    except Exception as exc:  # 页面层兜底，避免无响应
        yield f"生成失败：{exc}", ""


def build_demo() -> gr.Blocks:
    with gr.Blocks(title="知识库问答") as demo:
        gr.Markdown(
            "# 知识库问答\n混合检索（BM25 + 向量）后由 DeepSeek 生成答案，展开下方可查看检索片段。"
        )
        with gr.Row():
            query_box = gr.Textbox(
                label="问题",
                placeholder="例如：向人民法院请求保护民事权利的诉讼时效是多久？",
                lines=2,
                scale=4,
            )
            submit = gr.Button("提问", variant="primary", scale=1)

        answer_box = gr.Markdown()
        with gr.Accordion("检索到的片段", open=False):
            sources_box = gr.Markdown()
        clear = gr.Button("清空")

        gr.Examples(
            examples=[
                ["向人民法院请求保护民事权利的诉讼时效是多久？"],
                ["公司欠钱不还怎么办？"],
                ["TCP 三次握手的过程是什么？"],
            ],
            inputs=query_box,
        )

        submit.click(answer, inputs=query_box, outputs=[answer_box, sources_box])
        query_box.submit(answer, inputs=query_box, outputs=[answer_box, sources_box])
        clear.click(lambda: ("", "", ""), outputs=[query_box, answer_box, sources_box])
    return demo


def main() -> None:
    build_demo().launch()


if __name__ == "__main__":
    main()
