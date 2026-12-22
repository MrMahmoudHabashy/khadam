"""Entry point: wire everything together and start long polling."""
from __future__ import annotations

import argparse
import logging
import os
import signal
import sys

from . import __version__
from .agent.loop import Agent
from .bot.api import TelegramAPI, TelegramError
from .bot.poller import TelegramBot
from .config import load_config
from .health import start_health_server
from .llm.providers import mask_key
from .llm.router import ProviderRouter
from .memory.store import MemoryStore
from .tools import build_registry


def setup_logging(level: str) -> None:
    logging.basicConfig(
        level=getattr(logging, level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )


def build_app(config):
    config.data_dir.mkdir(parents=True, exist_ok=True)
    config.files_dir.mkdir(parents=True, exist_ok=True)
    store = MemoryStore(config.db_path)
    router = ProviderRouter(config.providers, state_path=config.router_state_path)
    tools = build_registry()
    agent = Agent(router=router, tools=tools, store=store, config=config)
    api = TelegramAPI(config.telegram_token, config.telegram_api_base, timeout=config.request_timeout)
    bot = TelegramBot(config=config, agent=agent, store=store, api=api, router=router)
    return bot, api, router, store


def print_banner(config, router, api_me=None) -> None:
    print(f"telegram-assistant v{__version__}")
    if api_me:
        print(f"  bot: @{api_me.get('username')} ({api_me.get('first_name')})")
    print(f"  data: {config.data_dir}")
    print(f"  files: {config.files_dir}")
    print("  providers:")
    if not router.providers:
        print("    (لا يوجد مزود متضبط)")
    for provider in router.providers:
        print(f"    - {provider.label}: {provider.model} | keys: {', '.join(provider.masked_keys())}")
    print(f"  allowed users: {sorted(config.allowed_user_ids) or '(مقفول)'}")
    print(f"  email: {'متضبط' if config.email.configured else 'مش متضبط'}")
    sys.stdout.flush()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Telegram personal assistant")
    parser.add_argument("--check", action="store_true", help="تحقق من الإعدادات واخرج")
    parser.add_argument("--env", default=".env", help="مسار ملف الإعدادات")
    args = parser.parse_args(argv)

    config = load_config(args.env)
    setup_logging(config.log_level)
    log = logging.getLogger("app")

    problems = []
    if not config.telegram_token:
        problems.append("TELEGRAM_BOT_TOKEN مش موجود في .env (هاته من @BotFather)")
    if not config.providers:
        problems.append("مفيش أي مزود بمفتاح. ضيف مفتاح واحد على الأقل (GITHUB_MODELS_KEYS مثلاً)")
    if not config.allowed_user_ids:
        problems.append("ALLOWED_USER_IDS فاضي، البوت هيرفض كل الرسايل لحد ما تحط الـ id بتاعك")

    if args.check:
        print_banner(config, ProviderRouter(config.providers, state_path=config.router_state_path))
        for problem in problems:
            print(f"  ! {problem}")
        print("  الإعدادات سليمة." if not problems else "  ناقص حاجات فوق.")
        return 0 if not problems else 1

    if problems:
        for problem in problems:
            log.error(problem)
        if not config.telegram_token or not config.providers:
            return 2

    bot, api, router, store = build_app(config)

    try:
        me = api.get_me()
    except TelegramError as exc:
        log.error("تعذر الاتصال بتيليجرام: %s", exc)
        log.error("اتأكد إن التوكن صح وإن النت شغال.")
        store.close()
        return 3

    api.delete_webhook()
    print_banner(config, router, me)

    port = os.environ.get("PORT")
    if port:
        try:
            start_health_server(int(port))
        except Exception as exc:  # never let the health port stop the bot
            log.warning("تعذر تشغيل سيرفر الصحة على المنفذ %s: %s", port, exc)

    def handle_signal(signum, frame):
        log.info("signal %s received, shutting down", signum)
        bot.stop()

    signal.signal(signal.SIGINT, handle_signal)
    signal.signal(signal.SIGTERM, handle_signal)

    try:
        bot.run()
    except KeyboardInterrupt:
        log.info("stopped by user")
    finally:
        store.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
