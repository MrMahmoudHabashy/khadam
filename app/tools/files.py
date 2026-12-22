"""Sandboxed file read/write inside FILES_DIR."""
from __future__ import annotations

from pathlib import Path

from .base import Tool, ToolContext

MAX_READ = 200_000
MAX_WRITE = 200_000


def _root(ctx: ToolContext) -> Path:
    root = Path(ctx.files_dir) if ctx.files_dir else Path("data/files")
    root.mkdir(parents=True, exist_ok=True)
    return root.resolve()


def _resolve(ctx: ToolContext, name: str, must_exist: bool = False) -> Path:
    name = (name or "").strip().lstrip("/")
    if not name:
        raise ValueError("اسم الملف مطلوب")
    root = _root(ctx)
    target = (root / name).resolve()
    if root != target and root not in target.parents:
        raise ValueError("المسار خارج مجلد الملفات المسموح")
    if must_exist and not target.is_file():
        raise FileNotFoundError(f"مفيش ملف اسمه {name}")
    return target


def file_list(args: dict, ctx: ToolContext) -> str:
    root = _root(ctx)
    rows = []
    for path in sorted(root.rglob("*")):
        if path.is_dir():
            continue
        rel = path.relative_to(root)
        rows.append(f"- {rel} ({path.stat().st_size} بايت)")
        if len(rows) >= 200:
            rows.append("- …(في ملفات أكتر)")
            break
    return "\n".join(rows) if rows else "مجلد الملفات فاضي."


def file_read(args: dict, ctx: ToolContext) -> str:
    path = _resolve(ctx, str(args.get("name") or ""), must_exist=True)
    if path.stat().st_size > MAX_READ:
        return f"ERROR: الملف كبير أكتر من {MAX_READ} بايت"
    text = path.read_text(encoding="utf-8", errors="replace")
    return text if text.strip() else "(الملف فاضي)"


def file_write(args: dict, ctx: ToolContext) -> str:
    name = str(args.get("name") or "")
    content = args.get("content")
    if content is None:
        return "ERROR: content مطلوب"
    content = str(content)
    if len(content.encode("utf-8")) > MAX_WRITE:
        return f"ERROR: المحتوى أكبر من {MAX_WRITE} بايت"
    path = _resolve(ctx, name)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return f"تم حفظ {path.relative_to(_root(ctx))} ({len(content)} حرف)"


def file_append(args: dict, ctx: ToolContext) -> str:
    name = str(args.get("name") or "")
    content = str(args.get("content") or "")
    if not content:
        return "ERROR: content مطلوب"
    path = _resolve(ctx, name)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(content)
    return f"تمت الإضافة لـ {path.relative_to(_root(ctx))}"


def file_delete(args: dict, ctx: ToolContext) -> str:
    path = _resolve(ctx, str(args.get("name") or ""), must_exist=True)
    path.unlink()
    return "تم الحذف"


def build_tools() -> list[Tool]:
    return [
        Tool(
            name="file_list",
            description="عرض الملفات الموجودة في مجلد عمل المساعد.",
            parameters={"type": "object", "properties": {}},
            handler=file_list,
        ),
        Tool(
            name="file_read",
            description="قراءة ملف نصي من مجلد عمل المساعد.",
            parameters={
                "type": "object",
                "properties": {"name": {"type": "string", "description": "اسم الملف أو مساره النسبي"}},
                "required": ["name"],
            },
            handler=file_read,
        ),
        Tool(
            name="file_write",
            description="كتابة أو استبدال ملف نصي في مجلد عمل المساعد.",
            parameters={
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "اسم الملف أو مساره النسبي"},
                    "content": {"type": "string", "description": "المحتوى الكامل"},
                },
                "required": ["name", "content"],
            },
            handler=file_write,
        ),
        Tool(
            name="file_append",
            description="إضافة نص لآخر ملف موجود (أو إنشاؤه).",
            parameters={
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "اسم الملف"},
                    "content": {"type": "string", "description": "النص المضاف"},
                },
                "required": ["name", "content"],
            },
            handler=file_append,
        ),
        Tool(
            name="file_delete",
            description="حذف ملف من مجلد عمل المساعد.",
            parameters={
                "type": "object",
                "properties": {"name": {"type": "string", "description": "اسم الملف"}},
                "required": ["name"],
            },
            handler=file_delete,
        ),
    ]
