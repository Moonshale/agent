"""极简工具注册表：供编排层或后续 function calling 使用。"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

ToolFunc = Callable[..., Any]


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, tuple[ToolFunc, str]] = {}

    def register(self, name: str, description: str = "") -> Callable[[ToolFunc], ToolFunc]:
        def decorator(func: ToolFunc) -> ToolFunc:
            self._tools[name] = (func, description)
            return func

        return decorator

    def get(self, name: str) -> ToolFunc:
        return self._tools[name][0]

    def list_tools(self) -> list[dict[str, str]]:
        return [
            {"name": name, "description": description}
            for name, (_, description) in self._tools.items()
        ]


registry = ToolRegistry()
