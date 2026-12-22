"""Offline test suite: no internet, no real tokens.

A local mock server plays both Telegram and OpenAI-compatible providers, so the
whole path (polling -> agent -> tools -> reply) runs for real.

    python3 tests/offline_test.py
"""
from __future__ import annotations

import inspect
import json
import shutil
import sys
import tempfile
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.agent.loop import Agent, parse_text_tool_call  # noqa: E402
from app.bot.api import TelegramAPI  # noqa: E402
from app.bot.poller import TelegramBot  # noqa: E402
from app.config import Config, EmailConfig, load_config  # noqa: E402
from app.llm.providers import ProviderConfig  # noqa: E402
from app.llm.router import ProviderRouter  # noqa: E402
from app.memory.store import MemoryStore  # noqa: E402
from app.tools import build_registry  # noqa: E402
from app.tools.base import ToolContext  # noqa: E402
from app.tools.web import clean_ddg_url, html_to_text  # noqa: E402
from app.util.text import split_message  # noqa: E402

BASE = ""


# --------------------------------------------------------------------- mocks


class State:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.sent: list[dict] = []
        self.actions: list[dict] = []
        self.updates: list[dict] = []
        self.model_calls: list[dict] = []
        self.behaviors: dict[str, callable] = {}


STATE = State()


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args) -> None:  # keep test output clean
        pass

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b""
        try:
            payload = json.loads(raw or b"{}")
        except ValueError:
            payload = {}
        auth = self.headers.get("Authorization", "")
        if self.path.startswith("/bot"):
            status, obj = self._telegram(self.path.rsplit("/", 1)[-1], payload)
        else:
            prefix = max(
                (p for p in STATE.behaviors if self.path.startswith(p)),
                key=len,
                default=None,
            )
            if prefix is None:
                status, obj = 404, {"error": {"message": f"no behavior for {self.path}"}}
            else:
                with STATE.lock:
                    STATE.model_calls.append({"path": self.path, "payload": payload, "auth": auth})
                status, obj = STATE.behaviors[prefix](payload, auth)
        body = json.dumps(obj).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _telegram(self, method: str, payload: dict):
        if method == "getMe":
            return 200, {"ok": True, "result": {"id": 1, "username": "test_bot", "first_name": "Test"}}
        if method == "deleteWebhook":
            return 200, {"ok": True, "result": True}
        if method == "getUpdates":
            time.sleep(0.05)
            with STATE.lock:
                updates, STATE.updates = STATE.updates, []
            return 200, {"ok": True, "result": updates}
        if method == "sendMessage":
            with STATE.lock:
                STATE.sent.append(payload)
            return 200, {"ok": True, "result": {"message_id": len(STATE.sent)}}
        if method == "sendChatAction":
            with STATE.lock:
                STATE.actions.append(payload)
            return 200, {"ok": True, "result": True}
        return 404, {"ok": False, "description": f"unknown method {method}"}


def start_server() -> ThreadingHTTPServer:
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server


def completion(text: str = "", tool_calls: list[dict] | None = None, finish: str = "stop") -> dict:
    message: dict = {"role": "assistant", "content": text}
    if tool_calls:
        message["tool_calls"] = tool_calls
        finish = "tool_calls"
    return {
        "id": "cmpl-test",
        "object": "chat.completion",
        "choices": [{"index": 0, "message": message, "finish_reason": finish}],
        "usage": {"total_tokens": 42},
    }


def tool_call(name: str, args: dict, call_id: str = "call_1") -> dict:
    return {
        "id": call_id,
        "type": "function",
        "function": {"name": name, "arguments": json.dumps(args, ensure_ascii=False)},
    }


# ------------------------------------------------------------------- helpers


def make_config(tmp: Path, providers: list[ProviderConfig], allowed=(42,)) -> Config:
    return Config(
        telegram_token="TEST_TOKEN",
        allowed_user_ids=set(allowed),
        providers=providers,
        data_dir=tmp,
        files_dir=tmp / "files",
        db_path=tmp / "memory.sqlite3",
        router_state_path=tmp / "router_state.json",
        email=EmailConfig(),
        telegram_api_base=BASE,
        timezone="Africa/Cairo",
        system_prompt="انت مساعد تجريبي. رد باختصار.",
        max_steps=4,
        history_messages=10,
        history_max_chars=4000,
        code_timeout=8,
        poll_timeout=1,
        request_timeout=10,
    )


def provider(key: str, keys: list[str], path: str | None = None) -> ProviderConfig:
    return ProviderConfig(
        key=key,
        label=f"Mock-{key}",
        base_url=f"{BASE}/{path or key}/v1",
        model=f"model-{key}",
        keys=keys,
        timeout=10,
    )


def ok(text: str):
    return lambda payload, auth: (200, completion(text))


def wait_for(predicate, timeout: float = 5.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return True
        time.sleep(0.02)
    return False


RESULTS: list[tuple[str, bool, str]] = []


def test(name: str):
    def wrapper(fn):
        def runner():
            tmp = Path(tempfile.mkdtemp(prefix="assistant-test-"))
            try:
                if inspect.signature(fn).parameters:
                    fn(tmp)
                else:
                    fn()
                RESULTS.append((name, True, ""))
                print(f"  PASS  {name}")
            except Exception as exc:  # noqa: BLE001
                RESULTS.append((name, False, str(exc)))
                print(f"  FAIL  {name}: {exc}")
                traceback.print_exc()
            finally:
                shutil.rmtree(tmp, ignore_errors=True)
                STATE.behaviors.clear()
                STATE.updates.clear()
                STATE.sent.clear()
                STATE.model_calls.clear()

        runner.__name__ = fn.__name__
        return runner

    return wrapper


# --------------------------------------------------------------------- tests


@test("split_message keeps chunks under the Telegram limit")
def test_split(tmp: Path) -> None:
    text = "\n".join(f"سطر رقم {i} فيه كلام كتير عشان نوصل للحد" for i in range(400))
    chunks = split_message(text)
    assert len(chunks) > 1, "long text should split"
    assert all(len(c) <= 3800 for c in chunks), [len(c) for c in chunks]
    assert "سطر رقم 0" in chunks[0] and "سطر رقم 399" in chunks[-1]


@test("router rotates to the next key when one is rate limited")
def test_key_rotation(tmp: Path) -> None:
    def behavior(payload, auth):
        if auth.endswith("bad"):
            return 429, {"error": {"message": "rate limit exceeded"}}
        return 200, completion("أهلاً بيك")

    STATE.behaviors["/rot"] = behavior
    router = ProviderRouter([provider("rot", ["bad", "good"])], state_path=tmp / "state.json")
    result = router.chat([{"role": "user", "content": "hi"}])
    assert result.text == "أهلاً بيك", result.text
    status = {row["slot"]: row for row in router.status()}
    assert status["rot#0"]["ready"] is False, status
    assert status["rot#1"]["ok"] == 1, status
    saved = json.loads((tmp / "state.json").read_text())
    assert saved["slots"]["rot#0"]["cooldown_until"] > 0


@test("router falls back to the next provider when a key is rejected")
def test_provider_fallback(tmp: Path) -> None:
    STATE.behaviors["/dead"] = lambda p, a: (401, {"error": {"message": "bad credentials"}})
    STATE.behaviors["/live"] = ok("من المزود التاني")
    router = ProviderRouter(
        [provider("dead", ["k1"]), provider("live", ["k2"])], state_path=tmp / "state.json"
    )
    result = router.chat([{"role": "user", "content": "hi"}])
    assert result.provider == "live", result.provider
    assert result.text == "من المزود التاني"


@test("router raises a clear error when every provider fails")
def test_all_fail(tmp: Path) -> None:
    STATE.behaviors["/nope"] = lambda p, a: (500, {"error": {"message": "boom"}})
    router = ProviderRouter([provider("nope", ["k1"])], state_path=None)
    try:
        router.chat([{"role": "user", "content": "hi"}])
    except Exception as exc:
        assert "كل المزودين فشلوا" in str(exc)
        return
    raise AssertionError("expected ProviderError")


@test("router explains when every key is cooling down")
def test_all_cooling(tmp: Path) -> None:
    STATE.behaviors["/cool"] = lambda p, a: (429, {"error": {"message": "rate limit"}})
    router = ProviderRouter([provider("cool", ["k1"])], state_path=None)
    try:
        router.chat([{"role": "user", "content": "hi"}])
    except Exception as exc:
        assert "كل المزودين فشلوا" in str(exc), exc
    try:
        router.chat([{"role": "user", "content": "hi again"}])
    except Exception as exc:
        assert "استبعاد" in str(exc), exc
        return
    raise AssertionError("expected the second call to be refused while cooling down")


@test("agent runs a native tool call and answers with the result")
def test_agent_native_tools(tmp: Path) -> None:
    def behavior(payload, auth):
        messages = payload["messages"]
        assert payload.get("tools"), "tools should be sent to the provider"
        if any(m.get("role") == "tool" for m in messages):
            tool_message = [m for m in messages if m.get("role") == "tool"][-1]
            return 200, completion(f"الساعة عندك: {tool_message['content'][:40]}")
        return 200, completion(tool_calls=[tool_call("now", {})])

    STATE.behaviors["/tools"] = behavior
    config = make_config(tmp, [provider("tools", ["k1"])])
    store = MemoryStore(config.db_path)
    router = ProviderRouter(config.providers, state_path=config.router_state_path)
    agent = Agent(router, build_registry(), store, config)
    reply = agent.handle(42, "الساعة كام؟")
    assert "الساعة عندك" in reply, reply
    assert store.message_count(42) == 2, store.message_count(42)
    history = store.history(42)
    assert history[0] == {"role": "user", "content": "الساعة كام؟"}, history
    store.close()


@test("agent falls back to the text tool protocol when tools are unsupported")
def test_agent_text_tools(tmp: Path) -> None:
    def behavior(payload, auth):
        if payload.get("tools"):
            return 400, {"error": {"message": "tools are not supported by this model"}}
        messages = payload["messages"]
        if any("نتيجة الأداة" in str(m.get("content", "")) for m in messages):
            return 200, completion("الوقت اتجاب من الأداة.")
        return 200, completion('{"tool": "now", "args": {}}')

    STATE.behaviors["/txt"] = behavior
    config = make_config(tmp, [provider("txt", ["k1"])])
    store = MemoryStore(config.db_path)
    router = ProviderRouter(config.providers, state_path=config.router_state_path)
    agent = Agent(router, build_registry(), store, config)
    reply = agent.handle(42, "الوقت كام؟")
    assert "اتجاب من الأداة" in reply, reply
    assert "txt" in router._no_tools
    # the text-mode conversation must not carry tool_calls back to the model
    for call in STATE.model_calls:
        for message in call["payload"]["messages"]:
            assert "tool_calls" not in message, message
    store.close()


@test("parse_text_tool_call reads fenced and bare JSON")
def test_parse_text_tool() -> None:
    fenced = 'هستخدم الأداة\n```json\n{"tool": "web_search", "args": {"query": "القاهرة"}}\n```'
    call = parse_text_tool_call(fenced)
    assert call and call.name == "web_search" and call.arguments["query"] == "القاهرة"
    bare = '{"tool": "now", "args": {}}'
    assert parse_text_tool_call(bare).name == "now"
    assert parse_text_tool_call("رد عادي من غير أدوات") is None


@test("memory stores history, trims it and resets")
def test_memory(tmp: Path) -> None:
    store = MemoryStore(tmp / "m.sqlite3")
    for i in range(30):
        store.add_message(7, "user" if i % 2 == 0 else "assistant", f"رسالة {i}")
    history = store.history(7, limit=10, max_chars=10000)
    assert len(history) == 10, len(history)
    assert history[0]["role"] == "user"
    assert history[-1]["content"] == "رسالة 29"
    assert store.message_count(7) == 30
    store.set_note(7, "المدينة", "الفيوم")
    assert store.get_note(7, "المدينة") == "الفيوم"
    assert store.list_notes(7)[0]["key"] == "المدينة"
    assert store.delete_note(7, "المدينة") is True
    assert store.get_note(7, "المدينة") is None
    assert store.clear(7) == 30
    store.close()


@test("file tools stay inside the sandbox")
def test_file_tools(tmp: Path) -> None:
    config = make_config(tmp, [])
    registry = build_registry()
    ctx = ToolContext(chat_id=1, config=config, files_dir=config.files_dir)
    assert "تم حفظ" in registry.call("file_write", {"name": "notes/todo.md", "content": "اشتري لبن"}, ctx)
    assert "اشتري لبن" in registry.call("file_read", {"name": "notes/todo.md"}, ctx)
    assert "todo.md" in registry.call("file_list", {}, ctx)
    escape = registry.call("file_read", {"name": "../../etc/passwd"}, ctx)
    assert escape.startswith("ERROR"), escape
    missing = registry.call("file_read", {"name": "nope.txt"}, ctx)
    assert missing.startswith("ERROR"), missing
    assert registry.call("file_delete", {"name": "notes/todo.md"}, ctx) == "تم الحذف"


@test("code_exec runs python and respects the timeout")
def test_code_exec(tmp: Path) -> None:
    config = make_config(tmp, [])
    registry = build_registry()
    ctx = ToolContext(chat_id=1, config=config, files_dir=config.files_dir)
    out = registry.call("code_exec", {"code": "print(2 + 2)"}, ctx)
    assert "4" in out, out
    slow = registry.call("code_exec", {"code": "import time; time.sleep(5)", "timeout": 1}, ctx)
    assert "اتوقف" in slow, slow


@test("email tools explain how to configure them")
def test_email_unconfigured(tmp: Path) -> None:
    config = make_config(tmp, [])
    registry = build_registry()
    ctx = ToolContext(chat_id=1, config=config, files_dir=config.files_dir)
    out = registry.call("email_list", {}, ctx)
    assert "IMAP_HOST" in out, out


@test("html helpers extract readable text and real urls")
def test_html_helpers() -> None:
    html = "<html><style>x{}</style><body><h1>عنوان</h1><p>فقرة أولى</p><script>bad()</script><p>فقرة تانية</p></body></html>"
    text = html_to_text(html)
    assert "عنوان" in text and "فقرة تانية" in text and "bad()" not in text
    url = clean_ddg_url("//duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.com%2Fa%3Fb%3D1&rut=x")
    assert url == "https://example.com/a?b=1", url


@test("bot replies to an allowed user through the real polling loop")
def test_bot_end_to_end(tmp: Path) -> None:
    STATE.behaviors["/e2e"] = ok("رد تجريبي من الموديل")
    config = make_config(tmp, [provider("e2e", ["k1"])])
    store = MemoryStore(config.db_path)
    router = ProviderRouter(config.providers, state_path=config.router_state_path)
    agent = Agent(router, build_registry(), store, config)
    api = TelegramAPI(config.telegram_token, BASE, timeout=10)
    bot = TelegramBot(config, agent, store, api, router)
    STATE.updates.append(
        {
            "update_id": 1,
            "message": {
                "message_id": 11,
                "chat": {"id": 42, "type": "private"},
                "from": {"id": 42, "first_name": "Mahmoud"},
                "text": "ازيك",
            },
        }
    )
    thread = threading.Thread(target=bot.run, daemon=True)
    thread.start()
    try:
        assert wait_for(lambda: len(STATE.sent) >= 1), "bot never replied"
    finally:
        bot.stop()
        thread.join(timeout=3)
        store.close()
    assert STATE.sent[0]["text"] == "رد تجريبي من الموديل", STATE.sent
    assert STATE.sent[0]["chat_id"] == 42
    assert STATE.sent[0]["reply_to_message_id"] == 11
    assert STATE.actions and STATE.actions[0]["action"] == "typing"


@test("bot refuses strangers and shows them their id")
def test_bot_rejects_stranger(tmp: Path) -> None:
    STATE.behaviors["/guard"] = ok("مش المفروض توصل هنا")
    config = make_config(tmp, [provider("guard", ["k1"])], allowed=(42,))
    store = MemoryStore(config.db_path)
    router = ProviderRouter(config.providers, state_path=config.router_state_path)
    agent = Agent(router, build_registry(), store, config)
    api = TelegramAPI(config.telegram_token, BASE, timeout=10)
    bot = TelegramBot(config, agent, store, api, router)
    bot.handle_update(
        {
            "update_id": 2,
            "message": {"message_id": 12, "chat": {"id": 99}, "from": {"id": 99}, "text": "هاي"},
        }
    )
    assert STATE.sent and "99" in STATE.sent[0]["text"], STATE.sent
    assert not STATE.model_calls, "no model call for a stranger"
    store.close()


@test("commands work: /start /help /status /reset")
def test_commands(tmp: Path) -> None:
    STATE.behaviors["/cmd"] = ok("تمام")
    config = make_config(tmp, [provider("cmd", ["k1"])])
    store = MemoryStore(config.db_path)
    store.add_message(42, "user", "قديم")
    router = ProviderRouter(config.providers, state_path=config.router_state_path)
    agent = Agent(router, build_registry(), store, config)
    api = TelegramAPI(config.telegram_token, BASE, timeout=10)
    bot = TelegramBot(config, agent, store, api, router)
    for command in ("/start", "/help", "/status", "/reset"):
        bot.handle_update(
            {
                "update_id": 3,
                "message": {"message_id": 13, "chat": {"id": 42}, "from": {"id": 42}, "text": command},
            }
        )
    texts = [m["text"] for m in STATE.sent]
    assert "أهلاً بيك" in texts[0], texts
    assert "الأدوات" in texts[1], texts
    assert "cmd#0" in texts[2], texts
    assert "تم مسح" in texts[3], texts
    assert store.message_count(42) == 0
    store.close()


@test("config parses .env with comments, quotes and multiple keys")
def test_env_parsing(tmp: Path) -> None:
    env_file = tmp / "test.env"
    env_file.write_text(
        "\n".join(
            [
                "# تعليق",
                "TELEGRAM_BOT_TOKEN=123:ABC",
                "ALLOWED_USER_IDS=42, 43",
                'GROQ_API_KEYS="k1,k2"',
                "PROVIDERS=groq,github",
                "IMAP_HOST=imap.gmail.com",
                "IMAP_USER=me@example.com",
                "IMAP_PASSWORD='abcd efgh'",
            ]
        ),
        encoding="utf-8",
    )
    for key in (
        "TELEGRAM_BOT_TOKEN", "ALLOWED_USER_IDS", "GROQ_API_KEYS", "PROVIDERS",
        "IMAP_HOST", "IMAP_USER", "IMAP_PASSWORD", "GITHUB_MODELS_KEYS",
    ):
        import os

        os.environ.pop(key, None)
    config = load_config(env_file)
    assert config.telegram_token == "123:ABC"
    assert config.allowed_user_ids == {42, 43}
    assert [p.key for p in config.providers][0] == "groq", [p.key for p in config.providers]
    groq = config.providers[0]
    assert groq.keys == ["k1", "k2"], groq.keys
    assert groq.base_url == "https://api.groq.com/openai/v1"
    assert config.email.configured and config.email.password == "abcd efgh"


@test("CLI check mode reports missing settings")
def test_cli_check(tmp: Path) -> None:
    import os
    import subprocess

    good = tmp / "good.env"
    good.write_text(
        "TELEGRAM_BOT_TOKEN=1:x\nALLOWED_USER_IDS=42\nGROQ_API_KEYS=k1\n", encoding="utf-8"
    )
    env = {k: v for k, v in os.environ.items() if not k.startswith(("TELEGRAM", "GROQ", "ALLOWED"))}
    result = subprocess.run(
        [sys.executable, "-m", "app.main", "--check", "--env", str(good)],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        env=env,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "Groq" in result.stdout

    bad = tmp / "bad.env"
    bad.write_text("ALLOWED_USER_IDS=\n", encoding="utf-8")
    result = subprocess.run(
        [sys.executable, "-m", "app.main", "--check", "--env", str(bad)],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        env=env,
    )
    assert result.returncode == 1, result.stdout
    assert "TELEGRAM_BOT_TOKEN" in result.stdout


# ---------------------------------------------------------------------- main


def main() -> int:
    global BASE
    server = start_server()
    BASE = f"http://127.0.0.1:{server.server_address[1]}"
    print(f"mock server on {BASE}\n")
    tests = [
        test_split,
        test_key_rotation,
        test_provider_fallback,
        test_all_cooling,
        test_all_fail,
        test_agent_native_tools,
        test_agent_text_tools,
        test_parse_text_tool,
        test_memory,
        test_file_tools,
        test_code_exec,
        test_email_unconfigured,
        test_html_helpers,
        test_bot_end_to_end,
        test_bot_rejects_stranger,
        test_commands,
        test_env_parsing,
        test_cli_check,
    ]
    for fn in tests:
        fn()
    server.shutdown()
    passed = sum(1 for _, ok_, _ in RESULTS if ok_)
    failed = len(RESULTS) - passed
    print(f"\n{passed} passed, {failed} failed")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
