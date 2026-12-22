# مساعد شخصي على تيليجرام

بوت تيليجرام بيدردش معاك بالعربي، وعنده أدوات حقيقية: بحث في الويب، قراءة إيميل،
قراءة وكتابة ملفات، وتشغيل كود بايثون. بيشتغل بمزودين مجانيين متوافقين مع
OpenAI API، بيدور بين مفاتيحهم أوتوماتيك، ولو مزود وقع بينتقل لغيره لوحده.

كله مكتبة بايثون القياسية. مفيش `pip install` ومفيش اعتماديات خارجية.

---

## ١. المتطلبات

- Python 3.10 أو أحدث.
- توكن بوت من @BotFather (مجاني، دقيقة واحدة).
- مفتاح واحد على الأقل من مزود مجاني (Groq أو Gemini أو OpenRouter أو NVIDIA أو Cerebras).
- اختياري: باسورد تطبيق للإيميل لو عايز البوت يقرا بريدك.

---

## ٢. تشغيل في ٣ خطوات

```bash
cd telegram-assistant
./run.sh            # أول مرة بيعمل .env من .env.example ويقف
nano .env           # حط التوكن + مفتاح مزود واحد
./run.sh            # شغّل
```

أول رسالة تبعتلها للبوت هترد عليك بالـ user id بتاعك (لأن `ALLOWED_USER_IDS` فاضي).
حطّه في `.env`:

```env
ALLOWED_USER_IDS=123456789
```

وأعد التشغيل. كده البوت شغال ومقفول عليك انت بس.

فحص سريع للإعدادات قبل التشغيل:

```bash
python3 -m app.main --check
# أو
python3 scripts/check_config.py
```

---

## ٣. اللي محمود لازم يعمله (مرة واحدة)

### أ) توكن البوت

1. افتح تيليجرام وكلّم [@BotFather](https://t.me/BotFather).
2. ابعت `/newbot`.
3. اختار اسم للبوت، وبعده username ينتهي بـ `bot` (مثال: `mahmoud_helper_bot`).
4. BotFather هيديك سطر زي `123456789:AAH...`. ده التوكن.
5. حطه في `.env`:
   ```env
   TELEGRAM_BOT_TOKEN=123456789:AAH...
   ```
6. لو عايز البوت ميتكلمش مع حد غيرك، متعملش Share لأي حد، وخلي `ALLOWED_USER_IDS` فيه رقمك بس.

### ب) مفتاح مزود واحد على الأقل

كلهم مجانيين، وكلهم نفس شكل الطلب. اختار واحد وابدأ، وتقدر تضيف الباقي بعدين
عشان الـfallback يشتغل.

| المزود | من فين المفتاح | ملاحظات |
| --- | --- | --- |
| **Groq** | https://console.groq.com/keys | أسرع رد. الافتراضي `openai/gpt-oss-120b` |
| **Google Gemini** | https://aistudio.google.com/apikey | أحسن عربي في المجموعة. طبقة مجانية |
| **OpenRouter** | https://openrouter.ai/keys | موديلات `:free` مجانية. الافتراضي `z-ai/glm-5.3:free` |
| **NVIDIA NIM** | https://build.nvidia.com | كريديت مجاني عند التسجيل |
| **Cerebras** | https://cloud.cerebras.ai | طبقة تجريبية مجانية |

```env
GROQ_API_KEYS=gsk_...
# أو
GEMINI_API_KEYS=AIza...
```

**ملاحظة مهمة:** GitHub Models كان في القايمة الأصلية، لكن اتقفل نهائي في
30 يوليو 2026 (البلايجراوند وواجهة الاستدلال اتشالوا خلاص). الكود سايبه موجود
في `app/llm/providers.py` لو رجع تاني، لكنه مش في الترتيب الافتراضي عشان البوت
ميضيعش وقت في محاولة مزود ميت.

تقدر تحط أكتر من مفتاح لنفس المزود، مفصول بفاصلة:

```env
GROQ_API_KEYS=gsk_first,gsk_second,gsk_third
```

### ج) إيميل للقراءة فقط (اختياري)

البوت بيقرا إيميل بس. مفيش إرسال ولا حذف ولا تعليم كمقروء.

- **Gmail**: فعّل التحقق بخطوتين، بعدين اعمل App Password من
  https://myaccount.google.com/apppasswords (16 حرف، مش باسورد حسابك).
  ```env
  IMAP_HOST=imap.gmail.com
  IMAP_PORT=993
  IMAP_USER=you@gmail.com
  IMAP_PASSWORD=abcdefghijklmnop
  ```
- **Outlook**: `IMAP_HOST=outlook.office365.com` (ممكن يحتاج App Password برضه).
- سيبها فاضية لو مش عايز الميزة، وأداة الإيميل هتقولك إنها مش متضبطة بدل ما تفشل.

---

## ٤. الأوامر

| الأمر | بيعمل إيه |
| --- | --- |
| `/start` | رسالة ترحيب |
| `/help` | كل الأوامر والأدوات |
| `/reset` | مسح سياق المحادثة (الملاحظات بتفضل) |
| `/status` | حالة كل مزود ومفتاح: جاهز ولا مستبعد، نجح كام، فشل كام |
| `/notes` | الملاحظات المحفوظة |
| `/id` | الـ user id والـ chat id |

أي رسالة تانية بتروح للموديل مع الأدوات.

---

## ٥. الأدوات

| الأداة | بتعمل إيه |
| --- | --- |
| `web_search` | بحث ويب. بيدور: SearXNG (لو متضبط) ثم DuckDuckGo ثم DuckDuckGo Lite ثم Bing |
| `web_fetch` | تحميل صفحة وقراءة نصها |
| `email_list` | آخر رسايل الإيميل (من، موضوع، تاريخ) |
| `email_search` | بحث في الإيميل بنص |
| `email_read` | قراءة رسالة كاملة بالـ uid |
| `file_list` / `file_read` / `file_write` / `file_append` / `file_delete` | ملفات جوه `data/files` بس |
| `code_exec` | تشغيل كود بايثون في مجلد مؤقت بحدود وقت وذاكرة |
| `now` | التاريخ والوقت الحاليين |
| `memory_save` / `memory_get` / `memory_list` / `memory_forget` | ملاحظات دائمة عنك |

الموديل بيستخدم الأدوات بنفسه لما يحتاجها. لو الموديل مش بيدعم استدعاء الأدوات
الأصلي، الكود بيحوّل تلقائي لبروتوكول نصي (`{"tool": "...", "args": {...}}`)
وبيكمل عادي.

---

## ٦. المزودين: التدوير والـfallback

الترتيب في `.env` هو ترتيب الأولوية:

```env
PROVIDERS=groq,gemini,openrouter,nvidia,cerebras
```

لكل طلب، الراوتر بيمشي كده:

```
groq[مفتاح1] → groq[مفتاح2] → gemini[مفتاح1] → openrouter[مفتاح1] → ...
```

- **429 / rate limit**: المفتاح بيتحط في استبعاد (120 ثانية، وبيزيد لو تكرر)، والطلب بيكمل على المفتاح اللي بعده.
- **401 / 403 / مفتاح غلط**: استبعاد 30 دقيقة، وبيكمل على مزود تاني.
- **5xx أو شبكة وقعت**: استبعاد قصير (30 لـ 45 ثانية).
- **موديل مش بيدعم أدوات**: بيتسجل `no_tools` للمزود، والكود بيكمل بالبروتوكول النصي.
- الاستبعادات بتتحفظ في `data/router_state.json`، يعني إعادة تشغيل البوت مش بترجع تجرب مفتاح ميت من أول وجديد.
- `/status` بيوريك كل ده لحظة بلحظة.

تغيير الموديل من غير كود:

```env
GROQ_MODEL=openai/gpt-oss-20b
GEMINI_MODEL=gemini-4-neon
```

مزود تاني متوافق مع OpenAI (Ollama محلي، LM Studio، Azure، أي حاجة):

```env
PROVIDERS=custom
CUSTOM_BASE_URL=http://localhost:11434/v1
CUSTOM_API_KEYS=ollama
CUSTOM_MODEL=llama3.1
```

---

## ٧. الذاكرة

SQLite في `data/memory.sqlite3`، فيه:

- **سياق المحادثة**: آخر 16 رسالة (أو لحد 12000 حرف) لكل شات، وبيتقص أوتوماتيك.
  `/reset` بيمسحه.
- **ملاحظات دائمة**: البوت بيحفظها لما تقوله حاجة عنه تستاهل تتذكر، أو لما تطلب منه.
  بتظهر في الـ system prompt كل رسالة، وبتفضل بعد `/reset`.
- بيتخزن نص الرسايل النهائية بس. تفاصيل الأدوات جوه الدور نفسه، عشان السياق يفضل
  صغير وصالح للإرسال للموديل.

---

## ٨. الأمان (اقرا ده)

- **البوت لك انت بس.** `ALLOWED_USER_IDS` فاضي = البوت بيرفض كل الرسايل ويقول للمرسل الـ id بتاعه. متحطش أرقام ناس مش واثق فيهم.
- **`code_exec` مش sandbox حقيقي.** هو مجلد مؤقت + حدود وقت وذاكرة + بيئة نضيفة + مفيش stdin، لكنه بيشتغل بنفس صلاحيات المستخدم اللي شغّل البوت. متخليش حد غريب يستخدم البوت، ولو عايز عزل حقيقي شغّل البوت جوه Docker.
- **الإيميل للقراءة بس.** كل fetch بيستخدم `BODY.PEEK` فمفيش تعليم كمقروء، ومفيش أي دالة إرسال أو حذف.
- **الملفات محصورة** في `data/files`. أي محاولة خروج بـ `../` بترجع خطأ.
- **الأسرار** بتتقرا من `.env` بس، ومش بتتطبع في اللوج (المفاتيح بتظهر مقنّعة زي `gsk_…abcd`). `.env` في `.gitignore`.

---

## ٩. تشغيل دايم (مش في الترمنال)

### systemd (لينكس)

```ini
# /etc/systemd/system/telegram-assistant.service
[Unit]
Description=Telegram personal assistant
After=network-online.target

[Service]
Type=simple
User=mahmoud
WorkingDirectory=/home/mahmoud/telegram-assistant
ExecStart=/usr/bin/python3 -m app.main
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now telegram-assistant
journalctl -u telegram-assistant -f
```

### على سيرفر بعيد

```bash
tmux new -s assistant
./run.sh
# Ctrl+b ثم d للخروج من غير ما تقفله
```

### Docker (اختياري)

```bash
docker build -t telegram-assistant .
docker run -d --name assistant --env-file .env -v "$PWD/data:/app/data" telegram-assistant
```

---

## ١٠. استكشاف الأخطاء

| المشكلة | السبب والحل |
| --- | --- |
| `409 Conflict` في اللوج | نسخة تانية من البوت شغالة بنفس التوكن. اقفلها. البوت بيحاول يمسح الـ webhook لوحده عند التشغيل |
| `401` من كل المزودين | المفاتيح غلط أو خلصت. جرّب مفتاح جديد، وشوف `/status` |
| `كل المزودين وصلوا حد الاستخدام` | كله اتضرب rate limit. استنى دقايق، أو ضيف مفتاح/مزود تاني |
| البحث بيرجع فاضي | DuckDuckGo بيعمل rate limit أحياناً. البوت بيجرب Bing لوحده، ولو كله فشل جرّب تاني بعد دقيقة أو ضيف `SEARXNG_URL` |
| `IMAP رفض العملية` | Gmail محتاج App Password، ومحتاج IMAP مفعّل في إعدادات الحساب |
| البوت مش بيرد خالص | شوف اللوج: توكن غلط، أو `ALLOWED_USER_IDS` مش فيه رقمك |
| الردود مقطوعة | الموديل وصل `max_tokens`. غيّر الموديل أو قلل الطلب |

اللوج على الشاشة على طول. لو عايز تحفظه:

```bash
./run.sh 2>&1 | tee -a assistant.log
```

---

## ١١. البنية

```
telegram-assistant/
├── app/
│   ├── main.py              # نقطة التشغيل
│   ├── config.py            # قراءة .env وإعدادات
│   ├── bot/
│   │   ├── api.py           # عميل Telegram Bot API (long polling)
│   │   └── poller.py        # استقبال الرسايل، الأوامر، الصلاحيات
│   ├── llm/
│   │   ├── providers.py     # تعريف المزودين الافتراضيات
│   │   ├── router.py        # تدوير المفاتيح + fallback + cooldowns
│   │   ├── http.py          # JSON over HTTP
│   │   └── types.py         # أنواع مشتركة
│   ├── agent/
│   │   ├── loop.py          # حلقة الموديل والأدوات
│   │   ├── prompts.py       # تجميع الـ system prompt
│   │   └── system_prompt.md # شخصية المساعد وقواعده
│   ├── memory/store.py      # SQLite: رسايل + ملاحظات
│   ├── tools/               # بحث، إيميل، ملفات، كود، وقت، ذاكرة
│   └── util/                # تقسيم النصوص، الوقت
├── scripts/check_config.py
├── tests/offline_test.py    # 18 اختبار من غير نت ومن غير توكنات
├── run.sh
├── .env.example
└── Dockerfile
```

---

## ١٢. الاختبارات

```bash
python3 tests/offline_test.py
```

بتشغل سيرفر وهمي بيلعب دور تيليجرام والمزودين، وبتختبر: تدوير المفاتيح،
الـfallback، استبعاد المفاتيح، حلقة الأدوات، البروتوكول النصي، الذاكرة،
صندوق الملفات، حدود الكود، الرد على المستخدم المصرح له، رفض الغرباء، الأوامر،
وقراءة `.env`.

---

## ١٣. التطوير

**أداة جديدة:** اعمل دالة `(args, ctx) -> str` في ملف جوه `app/tools/`،
وبعدين `Tool(name=..., description=..., parameters=<JSON schema>, handler=...)`
وضيفها في `build_tools()`. سطر واحد في `app/tools/__init__.py` وخلاص.

**مزود جديد:** ضيف `ProviderSpec` في `SPECS` جوه `app/llm/providers.py`
بالـ base URL والموديل الافتراضي واسم متغير المفتاح. الراوتر هياخده لوحده.

**شخصية المساعد:** عدّل `app/agent/system_prompt.md`، أو حط `SYSTEM_PROMPT`
في `.env` (بيتقرا من الملف ده بدلاً من الافتراضي).

---

## الترخيص

MIT. اعمل بيه اللي تحبه.
