from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Protocol


class ToolRegistry(Protocol):
    def tool_schemas(self) -> list[dict[str, Any]]: ...

    def is_write_tool(self, name: str) -> bool: ...

    def run_tool(self, tool_runtime: Any, *, name: str, payload: dict[str, Any]) -> dict[str, Any]: ...


ToolSchemasFn = Callable[[], list[dict[str, Any]]]
IsWriteToolFn = Callable[[str], bool]
RunToolFn = Callable[[Any], Callable[[str, dict[str, Any]], dict[str, Any]]]


@dataclass(frozen=True)
class SimpleToolRegistry:
    tool_schemas_fn: Callable[[], list[dict[str, Any]]]
    is_write_tool_fn: Callable[[str], bool]
    run_tool_fn: Callable[[Any, str, dict[str, Any]], dict[str, Any]]

    def tool_schemas(self) -> list[dict[str, Any]]:
        return self.tool_schemas_fn()

    def is_write_tool(self, name: str) -> bool:
        return self.is_write_tool_fn(name)

    def run_tool(self, tool_runtime: Any, *, name: str, payload: dict[str, Any]) -> dict[str, Any]:
        return self.run_tool_fn(tool_runtime, name, payload)

