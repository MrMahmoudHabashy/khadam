"""Run short Python snippets in a throwaway directory with limits.

This is process-level isolation (fresh temp dir, CPU/memory/time limits, clean
env, no inherited stdin), not a real security sandbox. See README before running
code from people you do not trust.
"""
from __future__ import annotations

import os
import resource
import subprocess
import sys
import tempfile
from pathlib import Path

from .base import Tool, ToolContext

MAX_OUTPUT = 6000
MEMORY_LIMIT = 512 * 1024 * 1024


def _limits(cpu_seconds: int):
    def apply() -> None:
        try:
            resource.setrlimit(resource.RLIMIT_CPU, (cpu_seconds, cpu_seconds))
        except (ValueError, OSError):
            pass
        try:
            resource.setrlimit(resource.RLIMIT_AS, (MEMORY_LIMIT, MEMORY_LIMIT))
        except (ValueError, OSError):
            pass
        try:
            resource.setrlimit(resource.RLIMIT_NOFILE, (64, 64))
        except (ValueError, OSError):
            pass

    return apply


def code_exec(args: dict, ctx: ToolContext) -> str:
    code = args.get("code")
    if not isinstance(code, str) or not code.strip():
        return "ERROR: code مطلوب"
    timeout = getattr(ctx.config, "code_timeout", 15) if ctx.config else 15
    try:
        timeout = int(args.get("timeout") or timeout)
    except (TypeError, ValueError):
        pass
    timeout = max(1, min(timeout, 60))

    with tempfile.TemporaryDirectory(prefix="assistant-code-") as workdir:
        script = Path(workdir) / "snippet.py"
        script.write_text(code, encoding="utf-8")
        env = {
            "PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
            "HOME": workdir,
            "TMPDIR": workdir,
            "PYTHONIOENCODING": "utf-8",
            "PYTHONDONTWRITEBYTECODE": "1",
            "LANG": "C.UTF-8",
        }
        try:
            completed = subprocess.run(
                [sys.executable, "-I", str(script)],
                cwd=workdir,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=timeout,
                preexec_fn=_limits(timeout) if os.name == "posix" else None,
            )
        except subprocess.TimeoutExpired:
            return f"ERROR: الكود عدّى {timeout} ثانية واتوقف."
        except OSError as exc:
            return f"ERROR: مش قادر أشغل الكود: {exc}"

    stdout = completed.stdout.decode("utf-8", "replace")
    stderr = completed.stderr.decode("utf-8", "replace")
    parts = [f"exit code: {completed.returncode}"]
    if stdout.strip():
        parts.append("stdout:\n" + stdout.rstrip())
    if stderr.strip():
        parts.append("stderr:\n" + stderr.rstrip())
    if not stdout.strip() and not stderr.strip():
        parts.append("(مفيش مخرجات)")
    output = "\n\n".join(parts)
    if len(output) > MAX_OUTPUT:
        output = output[:MAX_OUTPUT] + "\n…(تم اختصار المخرجات)"
    return output


def build_tools() -> list[Tool]:
    return [
        Tool(
            name="code_exec",
            description="تشغيل كود Python قصير في مجلد مؤقت معزول وإرجاع المخرجات.",
            parameters={
                "type": "object",
                "properties": {
                    "code": {"type": "string", "description": "كود Python كامل"},
                    "timeout": {"type": "integer", "description": "أقصى مدة بالثواني (1-60)"},
                },
                "required": ["code"],
            },
            handler=code_exec,
        )
    ]
