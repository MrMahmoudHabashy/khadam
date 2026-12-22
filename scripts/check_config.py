"""فحص سريع للإعدادات قبل التشغيل: python3 scripts/check_config.py"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import load_config  # noqa: E402
from app.llm.router import ProviderRouter  # noqa: E402


def main() -> int:
    config = load_config(".env")
    problems = []
    print("فحص الإعدادات")
    print("-" * 40)
    print(f"تيليجرام: {'موجود' if config.telegram_token else 'ناقص'}")
    if not config.telegram_token:
        problems.append("TELEGRAM_BOT_TOKEN ناقص")

    router = ProviderRouter(config.providers)
    if not router.providers:
        problems.append("مفيش مزود بمفتاح")
    for provider in router.providers:
        print(f"مزود {provider.label}: {provider.model} | {len(provider.keys)} مفتاح")

    print(f"مستخدمين مسموحين: {sorted(config.allowed_user_ids) or 'مفيش'}")
    if not config.allowed_user_ids:
        problems.append("ALLOWED_USER_IDS فاضي")
    print(f"إيميل: {'متضبط' if config.email.configured else 'مش متضبط (اختياري)'}")
    print(f"مجلد البيانات: {config.data_dir}")
    print(f"مجلد الملفات: {config.files_dir}")

    print("-" * 40)
    if problems:
        for problem in problems:
            print(f"! {problem}")
        return 1
    print("كله تمام، شغل ./run.sh")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
