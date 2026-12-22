"""Tool registry: JSON schemas for the model plus safe dispatch."""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

log = logging.getLogger(__name__)


@dataclass
class ToolContext:
    chat_id: int
    memory: Any = None
    config: Any = None
    files_dir: Path | None = None


@dataclass
class Tool:
    name: str
    description: str
    parameters: dict
    handler: Callable[[dict, ToolContext], str]
    enabled: bool = True

    def schema(self) -> dict:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }


@dataclass
class ToolRegistry:
    tools: dict[str, Tool] = field(default_factory=dict)

    def register(self, tool: Tool) -> None:
        self.tools[tool.name] = tool

    def enabled_tools(self) -> list[Tool]:
        return [t for t in self.tools.values() if t.enabled]

    def schemas(self) -> list[dict]:
        return [t.schema() for t in self.enabled_tools()]

    def names(self) -> list[str]:
        return [t.name for t in self.enabled_tools()]

    def describe(self) -> str:
        """Short human readable list, used in /status and the text-mode prompt."""
        lines = []
        for tool in self.enabled_tools():
            first_line = (tool.description or "").strip().splitlines()[0]
            lines.append(f"- {tool.name}: {first_line}")
        return "\n".join(lines)

    def call(self, name: str, args: dict, ctx: ToolContext) -> str:
        tool = self.tools.get(name)
        if tool is None or not tool.enabled:
            available = ", ".join(self.names()) or "(none)"
            return f"ERROR: unknown tool '{name}'. Available tools: {available}"
        if not isinstance(args, dict):
            return "ERROR: tool arguments must be a JSON object"
        try:
            result = tool.handler(args, ctx)
        except (ValueError, FileNotFoundError, PermissionError, IsADirectoryError) as exc:
            # Expected, user-facing failures: no traceback needed.
            log.debug("tool %s rejected: %s", name, exc)
            return f"ERROR: {exc}"
        except Exception as exc:  # a tool must never kill the conversation
            log.exception("tool %s failed", name)
            return f"ERROR: tool '{name}' failed: {type(exc).__name__}: {exc}"
        if result is None:
            return "OK"
        return str(result)
