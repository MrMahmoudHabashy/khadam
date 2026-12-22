"""Tool registry assembly."""
from __future__ import annotations

from . import code_exec, email_imap, files, notes, web
from .base import Tool, ToolContext, ToolRegistry


def build_registry() -> ToolRegistry:
    registry = ToolRegistry()
    for module in (web, email_imap, files, code_exec, notes):
        for tool in module.build_tools():
            registry.register(tool)
    return registry


__all__ = ["build_registry", "Tool", "ToolContext", "ToolRegistry"]
