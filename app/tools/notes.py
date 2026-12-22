"""Long-term notes and clock, the two small tools every chat needs."""
from __future__ import annotations

from ..util.timeutil import human_now, now_in
from .base import Tool, ToolContext


def memory_save(args: dict, ctx: ToolContext) -> str:
    if ctx.memory is None:
        return "ERROR: الذاكرة مش متاحة"
    key = str(args.get("key") or "").strip()
    value = str(args.get("value") or "").strip()
    if not key or not value:
        return "ERROR: key و value مطلوبين"
    ctx.memory.set_note(ctx.chat_id, key, value)
    return f"تم الحفظ: {key}"


def memory_get(args: dict, ctx: ToolContext) -> str:
    if ctx.memory is None:
        return "ERROR: الذاكرة مش متاحة"
    key = str(args.get("key") or "").strip()
    if not key:
        return "ERROR: key مطلوب"
    value = ctx.memory.get_note(ctx.chat_id, key)
    return value if value is not None else f"مفيش حاجة محفوظة باسم «{key}»."


def memory_list(args: dict, ctx: ToolContext) -> str:
    if ctx.memory is None:
        return "ERROR: الذاكرة مش متاحة"
    notes = ctx.memory.list_notes(ctx.chat_id)
    if not notes:
        return "مفيش ملاحظات محفوظة."
    return "\n".join(f"- {n['key']}: {n['value']}" for n in notes)


def memory_forget(args: dict, ctx: ToolContext) -> str:
    if ctx.memory is None:
        return "ERROR: الذاكرة مش متاحة"
    key = str(args.get("key") or "").strip()
    if not key:
        return "ERROR: key مطلوب"
    return "تم الحذف" if ctx.memory.delete_note(ctx.chat_id, key) else f"مفيش ملاحظة باسم «{key}»."


def current_time(args: dict, ctx: ToolContext) -> str:
    tz = getattr(ctx.config, "timezone", "Africa/Cairo") if ctx.config else "Africa/Cairo"
    return f"{human_now(tz)} | ISO: {now_in(tz).isoformat(timespec='seconds')}"


def build_tools() -> list[Tool]:
    return [
        Tool(
            name="now",
            description="الساعة والتاريخ الحاليين في توقيت المستخدم.",
            parameters={"type": "object", "properties": {}},
            handler=current_time,
        ),
        Tool(
            name="memory_save",
            description="حفظ معلومة دائمة عن المستخدم (اسم، تفضيل، موعد) بترجع له بعدين.",
            parameters={
                "type": "object",
                "properties": {
                    "key": {"type": "string", "description": "اسم قصير للمعلومة"},
                    "value": {"type": "string", "description": "المعلومة نفسها"},
                },
                "required": ["key", "value"],
            },
            handler=memory_save,
        ),
        Tool(
            name="memory_get",
            description="قراءة معلومة محفوظة بالاسم.",
            parameters={
                "type": "object",
                "properties": {"key": {"type": "string"}},
                "required": ["key"],
            },
            handler=memory_get,
        ),
        Tool(
            name="memory_list",
            description="عرض كل الملاحظات المحفوظة عن المستخدم.",
            parameters={"type": "object", "properties": {}},
            handler=memory_list,
        ),
        Tool(
            name="memory_forget",
            description="حذف معلومة محفوظة.",
            parameters={
                "type": "object",
                "properties": {"key": {"type": "string"}},
                "required": ["key"],
            },
            handler=memory_forget,
        ),
    ]
