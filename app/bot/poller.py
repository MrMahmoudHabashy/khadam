"""Long-polling bot: update dispatch, commands and authorization."""
from __future__ import annotations

import logging
import threading
import time

from ..util.text import one_line
from .api import TelegramAPI, TelegramError

log = logging.getLogger(__name__)

WELCOME = (
    "أهلاً بيك 👋\n"
    "أنا مساعدك الشخصي. ابعتلي أي حاجة: سؤال، بحث، قراءة إيميل، ملف، أو كود.\n\n"
    "الأوامر:\n"
    "/help كل الأوامر\n"
    "/reset مسح سياق المحادثة\n"
    "/status حالة الموديلين والذاكرة"
)


class TypingIndicator:
    """Keeps the 'typing…' bubble alive while a slow tool chain runs."""

    def __init__(self, api: TelegramAPI, chat_id: int, interval: float = 4.5):
        self.api = api
        self.chat_id = chat_id
        self.interval = interval
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def __enter__(self):
        self.api.send_typing(self.chat_id)
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()
        return self

    def _run(self) -> None:
        while not self._stop.wait(self.interval):
            self.api.send_typing(self.chat_id)

    def __exit__(self, *exc_info):
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=1)


class TelegramBot:
    def __init__(self, config, agent, store, api: TelegramAPI, router=None, logger=None):
        self.config = config
        self.agent = agent
        self.store = store
        self.api = api
        self.router = router
        self.log = logger or log
        self._running = False

    # -------------------------------------------------------------- main loop

    def run(self) -> None:
        self._running = True
        offset: int | None = None
        backoff = 1.0
        self.log.info("polling started (timeout=%ss)", self.config.poll_timeout)
        while self._running:
            try:
                updates = self.api.get_updates(offset=offset, timeout=self.config.poll_timeout)
                backoff = 1.0
            except TelegramError as exc:
                if exc.status == 409:
                    self.log.error("conflict: another instance is polling this token (409). Stop it and retry.")
                    time.sleep(10)
                    continue
                if exc.retry_after:
                    time.sleep(float(exc.retry_after))
                    continue
                self.log.warning("getUpdates failed: %s (retry in %.0fs)", exc, backoff)
                time.sleep(backoff)
                backoff = min(backoff * 2, 60)
                continue
            for update in updates:
                offset = int(update["update_id"]) + 1
                try:
                    self.handle_update(update)
                except Exception:
                    self.log.exception("failed to handle update %s", update.get("update_id"))

    def stop(self) -> None:
        self._running = False

    # ---------------------------------------------------------------- updates

    def handle_update(self, update: dict) -> None:
        message = update.get("message") or update.get("edited_message")
        if not message:
            return
        chat = message.get("chat") or {}
        chat_id = chat.get("id")
        user = message.get("from") or {}
        user_id = user.get("id")
        if chat_id is None or user_id is None:
            return

        if not self._authorized(user_id):
            self._reject(chat_id, user_id, user)
            return

        text = message.get("text") or message.get("caption") or ""
        if not text:
            self._safe_send(chat_id, "أقدر أقرا النص بس دلوقتي. اكتبلي اللي محتاجه.")
            return

        reply_to = message.get("message_id")
        if self._handle_command(chat_id, user_id, text):
            return

        self.log.info("chat %s user %s: %s", chat_id, user_id, one_line(text, 160))
        try:
            with TypingIndicator(self.api, chat_id):
                reply = self.agent.handle(chat_id, text)
        except Exception:
            self.log.exception("agent failed")
            self._safe_send(chat_id, "حصل خطأ غير متوقع وأنا بجهز الرد. جرب تاني.")
            return
        self._safe_send(chat_id, reply, reply_to=reply_to)

    # --------------------------------------------------------------- commands

    def _handle_command(self, chat_id: int, user_id: int, text: str) -> bool:
        stripped = text.strip()
        if not stripped.startswith("/"):
            return False
        command = stripped.split()[0].split("@")[0].lower()
        if command == "/start":
            self._safe_send(chat_id, WELCOME)
        elif command == "/help":
            self._safe_send(chat_id, self._help_text(user_id))
        elif command == "/id":
            self._safe_send(chat_id, f"user id: {user_id}\nchat id: {chat_id}")
        elif command in ("/reset", "/clear"):
            removed = self.store.clear(chat_id) if self.store else 0
            self._safe_send(chat_id, f"تم مسح سياق المحادثة ({removed} رسالة).")
        elif command == "/status":
            self._safe_send(chat_id, self._status_text(chat_id))
        elif command == "/notes":
            notes = self.store.list_notes(chat_id) if self.store else []
            if not notes:
                self._safe_send(chat_id, "مفيش ملاحظات محفوظة.")
            else:
                lines = [f"- {n['key']}: {n['value']}" for n in notes[:30]]
                self._safe_send(chat_id, "الملاحظات المحفوظة:\n" + "\n".join(lines))
        else:
            self._safe_send(chat_id, "الأمر ده مش موجود. /help يشوف المتاح.")
        return True

    def _help_text(self, user_id: int) -> str:
        tools = ", ".join(self.agent.tools.names())
        return (
            "أنا مساعد شخصي على تيليجرام.\n\n"
            "الأوامر:\n"
            "/start بداية\n"
            "/help الرسالة دي\n"
            "/reset مسح سياق المحادثة\n"
            "/status حالة المزودين والذاكرة\n"
            "/notes الملاحظات المحفوظة\n"
            "/id معرّفك\n\n"
            f"الأدوات: {tools}\n\n"
            "أمثلة: «ابحثلي عن أسعار اللابتوب في مصر»، «اقرا آخر ٣ إيميلات»، "
            "«اكتب ملف اسمه notes.md فيه ...»، «احسب لي ... بكود»."
        )

    def _status_text(self, chat_id: int) -> str:
        lines = ["الحالة:"]
        if self.router:
            for row in self.router.status():
                if row["ready"]:
                    state = "جاهز"
                else:
                    state = f"مستبعد {row['cooldown_left']}ث"
                lines.append(
                    f"- {row['slot']} ({row['model']}): {state} | نجح {row['ok']} | فشل {row['failures']}"
                    + ("" if row["tools"] else " | بدون أدوات أصلية")
                )
            if not self.router.providers:
                lines.append("- مفيش مزود متضبط في .env")
        if self.store:
            lines.append(f"رسايل محفوظة في المحادثة: {self.store.message_count(chat_id)}")
            lines.append(f"ملاحظات: {len(self.store.list_notes(chat_id))}")
        email_cfg = getattr(self.config, "email", None)
        lines.append("إيميل: " + ("متضبط" if email_cfg and email_cfg.configured else "مش متضبط"))
        return "\n".join(lines)

    # ----------------------------------------------------------------- guards

    def _authorized(self, user_id: int) -> bool:
        allowed = getattr(self.config, "allowed_user_ids", set())
        if not allowed:
            return False
        return user_id in allowed

    def _reject(self, chat_id: int, user_id: int, user: dict) -> None:
        name = user.get("username") or user.get("first_name") or ""
        allowed = getattr(self.config, "allowed_user_ids", set())
        if not allowed:
            text = (
                "البوت ده مقفول لحد ما تحدد مين صاحبه.\n"
                f"user id بتاعك: {user_id}\n\n"
                "افتح ملف .env وضيف السطر ده:\n"
                f"ALLOWED_USER_IDS={user_id}\n"
                "وبعدين شغل البوت تاني."
            )
        else:
            text = f"البوت ده مش متاح لك ({user_id})."
        self.log.warning("rejected user %s (%s)", user_id, name)
        self._safe_send(chat_id, text)

    def _safe_send(self, chat_id: int, text: str, reply_to: int | None = None) -> None:
        try:
            self.api.send_message(chat_id, text, reply_to=reply_to)
        except TelegramError as exc:
            self.log.error("sendMessage failed: %s", exc)
