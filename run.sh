#!/usr/bin/env bash
# تشغيل المساعد بأمر واحد: ./run.sh
set -euo pipefail
cd "$(dirname "$0")"

PY="${PYTHON:-python3}"

if ! command -v "$PY" >/dev/null 2>&1; then
  echo "محتاج Python 3.10 أو أحدث. نزّله من python.org أو من مدير الحزم."
  exit 1
fi

if ! "$PY" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)'; then
  echo "نسخة بايثون قديمة: $("$PY" -V 2>&1). محتاج 3.10+."
  exit 1
fi

if [ ! -f .env ]; then
  cp .env.example .env
  chmod 600 .env
  cat <<'MSG'
اتعمل ملف .env جديد. افتحه واملا الحاجتين دول وبعدين شغل ./run.sh تاني:

  1) TELEGRAM_BOT_TOKEN   من @BotFather
  2) مفتاح مزود واحد على الأقل، مثل GROQ_API_KEYS أو GEMINI_API_KEYS

بعد أول رسالة للبوت هيقولك الـ user id بتاعك، حطه في ALLOWED_USER_IDS.
MSG
  exit 0
fi

exec "$PY" -m app.main "$@"
