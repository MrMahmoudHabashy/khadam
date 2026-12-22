"""Read-only email access over IMAP.

Only read operations exist on purpose: list, search and read one message.
Nothing here can send, delete, move or mark as read (all fetches use BODY.PEEK).
"""
from __future__ import annotations

import email
import imaplib
import re
import ssl
from email.header import decode_header, make_header
from email.message import Message
from email.utils import parsedate_to_datetime

from .base import Tool, ToolContext

MAX_BODY = 6000
DEFAULT_COUNT = 8


def _decode(value) -> str:
    if value is None:
        return ""
    try:
        return str(make_header(decode_header(str(value))))
    except Exception:
        return str(value)


def _connect(cfg):
    context = ssl.create_default_context()
    conn = imaplib.IMAP4_SSL(cfg.host, cfg.port, ssl_context=context)
    conn.login(cfg.user, cfg.password)
    return conn


def _select(conn, mailbox: str):
    status, _ = conn.select(mailbox or "INBOX", readonly=True)
    if status != "OK":
        status, _ = conn.select("INBOX", readonly=True)
    return status


def _search_uids(conn, term: str | None) -> list[bytes]:
    if not term:
        status, data = conn.uid("SEARCH", None, "ALL")
    else:
        try:
            term.encode("ascii")
            status, data = conn.uid("SEARCH", None, "TEXT", f'"{term}"')
        except UnicodeEncodeError:
            status, data = conn.uid("SEARCH", "CHARSET", "UTF-8", "TEXT", term.encode("utf-8"))
    if status != "OK" or not data or not data[0]:
        return []
    return data[0].split()


def _fetch_headers(conn, uid: bytes) -> dict:
    status, data = conn.uid(
        "FETCH", uid, "(BODY.PEEK[HEADER.FIELDS (FROM TO SUBJECT DATE)])"
    )
    if status != "OK" or not data:
        return {}
    raw = b""
    for part in data:
        if isinstance(part, tuple) and len(part) >= 2:
            raw += part[1]
    if not raw:
        return {}
    message = email.message_from_bytes(raw)
    return {
        "from": _decode(message.get("From")),
        "to": _decode(message.get("To")),
        "subject": _decode(message.get("Subject")),
        "date": _decode(message.get("Date")),
    }


def _format_date(value: str) -> str:
    try:
        return parsedate_to_datetime(value).strftime("%Y-%m-%d %H:%M")
    except Exception:
        return value or "?"


def _extract_body(message: Message) -> str:
    if message.is_multipart():
        plain = ""
        html = ""
        for part in message.walk():
            ctype = part.get_content_type()
            if part.get_content_disposition() == "attachment":
                continue
            if ctype == "text/plain" and not plain:
                plain = _part_text(part)
            elif ctype == "text/html" and not html:
                html = _part_text(part)
        if plain.strip():
            return plain
        if html.strip():
            from .web import html_to_text

            return html_to_text(html)
        return ""
    return _part_text(message)


def _part_text(part: Message) -> str:
    payload = part.get_payload(decode=True)
    if payload is None:
        return ""
    charset = part.get_content_charset() or "utf-8"
    try:
        return payload.decode(charset, "replace")
    except LookupError:
        return payload.decode("utf-8", "replace")


def _not_configured() -> str:
    return (
        "إيميل مش متضبط. ضيف IMAP_HOST و IMAP_USER و IMAP_PASSWORD في .env. "
        "لـ Gmail لازم App Password مش الباسورد العادي."
    )


def email_list(args: dict, ctx: ToolContext) -> str:
    cfg = getattr(ctx.config, "email", None) if ctx.config else None
    if cfg is None or not cfg.configured:
        return _not_configured()
    try:
        count = int(args.get("count") or DEFAULT_COUNT)
    except (TypeError, ValueError):
        count = DEFAULT_COUNT
    count = max(1, min(count, 25))
    conn = None
    try:
        conn = _connect(cfg)
        if _select(conn, cfg.mailbox) != "OK":
            return "ERROR: مش قادر أفتح صندوق البريد"
        uids = _search_uids(conn, None)
        if not uids:
            return "صندوق البريد فاضي."
        lines = [f"آخر {min(count, len(uids))} رسالة في {cfg.mailbox}:"]
        for uid in list(reversed(uids))[:count]:
            headers = _fetch_headers(conn, uid)
            if not headers:
                continue
            lines.append("")
            lines.append(f"[uid {uid.decode()}] {_format_date(headers.get('date', ''))}")
            lines.append(f"من: {headers.get('from', '?')}")
            lines.append(f"الموضوع: {headers.get('subject', '(بدون موضوع)')}")
        return "\n".join(lines)
    except imaplib.IMAP4.error as exc:
        return f"ERROR: IMAP رفض العملية: {exc}"
    except (OSError, ssl.SSLError) as exc:
        return f"ERROR: مش قادر أوصل لسيرفر الإيميل: {exc}"
    finally:
        if conn is not None:
            try:
                conn.logout()
            except Exception:
                pass


def email_search(args: dict, ctx: ToolContext) -> str:
    cfg = getattr(ctx.config, "email", None) if ctx.config else None
    if cfg is None or not cfg.configured:
        return _not_configured()
    term = str(args.get("query") or "").strip()
    if not term:
        return "ERROR: query مطلوب"
    try:
        limit = int(args.get("limit") or DEFAULT_COUNT)
    except (TypeError, ValueError):
        limit = DEFAULT_COUNT
    limit = max(1, min(limit, 25))
    conn = None
    try:
        conn = _connect(cfg)
        if _select(conn, cfg.mailbox) != "OK":
            return "ERROR: مش قادر أفتح صندوق البريد"
        uids = _search_uids(conn, term)
        if not uids:
            return f"مفيش رسايل فيها «{term}»."
        lines = [f"نتايج «{term}» ({len(uids)} رسالة، بعرض {min(limit, len(uids))}):"]
        for uid in list(reversed(uids))[:limit]:
            headers = _fetch_headers(conn, uid)
            lines.append("")
            lines.append(f"[uid {uid.decode()}] {_format_date(headers.get('date', ''))}")
            lines.append(f"من: {headers.get('from', '?')}")
            lines.append(f"الموضوع: {headers.get('subject', '(بدون موضوع)')}")
        return "\n".join(lines)
    except imaplib.IMAP4.error as exc:
        return f"ERROR: IMAP رفض البحث: {exc}"
    except (OSError, ssl.SSLError) as exc:
        return f"ERROR: مش قادر أوصل لسيرفر الإيميل: {exc}"
    finally:
        if conn is not None:
            try:
                conn.logout()
            except Exception:
                pass


def email_read(args: dict, ctx: ToolContext) -> str:
    cfg = getattr(ctx.config, "email", None) if ctx.config else None
    if cfg is None or not cfg.configured:
        return _not_configured()
    uid_raw = args.get("uid")
    if uid_raw in (None, ""):
        return "ERROR: uid مطلوب (هتلاقيه في نتيجة email_list)"
    uid = str(uid_raw).strip().encode("ascii", "ignore")
    conn = None
    try:
        conn = _connect(cfg)
        if _select(conn, cfg.mailbox) != "OK":
            return "ERROR: مش قادر أفتح صندوق البريد"
        status, data = conn.uid("FETCH", uid, "(BODY.PEEK[])")
        if status != "OK" or not data:
            return f"ERROR: مفيش رسالة بالـ uid {uid_raw}"
        raw = b""
        for part in data:
            if isinstance(part, tuple) and len(part) >= 2:
                raw += part[1]
        if not raw:
            return "ERROR: الرسالة فاضية أو مش قابلة للقراءة"
        message = email.message_from_bytes(raw)
        body = _extract_body(message)
        body = re.sub(r"\n{3,}", "\n\n", body).strip()
        if len(body) > MAX_BODY:
            body = body[:MAX_BODY] + "\n…(تم اختصار الرسالة)"
        header = [
            f"الموضوع: {_decode(message.get('Subject')) or '(بدون موضوع)'}",
            f"من: {_decode(message.get('From'))}",
            f"إلى: {_decode(message.get('To'))}",
            f"التاريخ: {_format_date(_decode(message.get('Date')))}",
        ]
        return "\n".join(header) + "\n\n" + (body or "(الرسالة ملهاش نص)")
    except imaplib.IMAP4.error as exc:
        return f"ERROR: IMAP رفض القراءة: {exc}"
    except (OSError, ssl.SSLError) as exc:
        return f"ERROR: مش قادر أوصل لسيرفر الإيميل: {exc}"
    finally:
        if conn is not None:
            try:
                conn.logout()
            except Exception:
                pass


def build_tools() -> list[Tool]:
    return [
        Tool(
            name="email_list",
            description="عرض آخر رسايل الإيميل (المرسل، الموضوع، التاريخ) من صندوق البريد.",
            parameters={
                "type": "object",
                "properties": {
                    "count": {"type": "integer", "description": "عدد الرسايل، الافتراضي 8"}
                },
            },
            handler=email_list,
        ),
        Tool(
            name="email_search",
            description="بحث في الإيميل بنص (الموضوع أو المحتوى).",
            parameters={
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "نص البحث"},
                    "limit": {"type": "integer", "description": "أقصى عدد نتايج، الافتراضي 8"},
                },
                "required": ["query"],
            },
            handler=email_search,
        ),
        Tool(
            name="email_read",
            description="قراءة رسالة إيميل كاملة بالـ uid اللي ظهر في email_list.",
            parameters={
                "type": "object",
                "properties": {"uid": {"type": "string", "description": "معرّف الرسالة uid"}},
                "required": ["uid"],
            },
            handler=email_read,
        ),
    ]
