"""System prompt assembly."""
from __future__ import annotations

from ..util.timeutil import human_now

TEXT_TOOL_INSTRUCTION = """
## طريقة استخدام الأدوات في هذا المزود
الموديل الحالي مش بيدعم استدعاء الأدوات بشكل أصلي، فاتبع الطريقة دي:
لو محتاج أداة، اكتب ردك كله كـ JSON واحد بالشكل:
{{"tool": "اسم_الأداة", "args": {{...}}}}
من غير أي كلام تاني في نفس الرد. هتوصلك نتيجة الأداة في رسالة بعدها، وبعدين ترد على المستخدم بالعربي.
لو مش محتاج أداة، رد على المستخدم عادي من غير JSON.
"""


def build_system_prompt(base_prompt: str, tools_description: str, timezone: str, notes: list[dict] | None = None) -> str:
    prompt = (base_prompt or "").strip() or "انت مساعد شخصي مفيد ومختصر."
    prompt = prompt.replace("{tools}", tools_description or "(لا يوجد)").replace("{now}", human_now(timezone))
    if notes:
        lines = ["", "## معلومات محفوظة عن المستخدم"]
        for note in notes[:25]:
            value = str(note.get("value", "")).strip().replace("\n", " ")
            lines.append(f"- {note.get('key')}: {value[:200]}")
        prompt += "\n" + "\n".join(lines)
    return prompt.strip()


def text_tool_instruction(tools_description: str) -> str:
    return TEXT_TOOL_INSTRUCTION.format() + "\nالأدوات:\n" + tools_description
