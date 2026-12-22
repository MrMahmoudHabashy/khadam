"""OpenAI-compatible provider definitions.

Every supported provider speaks the same /chat/completions shape, so the only
per-provider knowledge is: base URL, default model, key env var and headers.

Defaults were checked against each provider's public API and docs in December
2026. Model names change often: they are all overridable from .env.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Mapping


@dataclass
class ProviderConfig:
    key: str
    label: str
    base_url: str
    model: str
    keys: list[str] = field(default_factory=list)
    extra_headers: dict[str, str] = field(default_factory=dict)
    timeout: int = 60
    supports_tools: bool = True

    @property
    def configured(self) -> bool:
        return bool(self.keys and self.base_url and self.model)

    @property
    def chat_url(self) -> str:
        return self.base_url.rstrip("/") + "/chat/completions"

    def masked_keys(self) -> list[str]:
        return [mask_key(k) for k in self.keys]


def mask_key(key: str) -> str:
    key = (key or "").strip()
    if not key:
        return ""
    if len(key) <= 8:
        return key[:2] + "***"
    return key[:4] + "…" + key[-4:]


def _split(value: str) -> list[str]:
    return [p.strip() for p in (value or "").replace(";", ",").split(",") if p.strip()]


@dataclass(frozen=True)
class ProviderSpec:
    key: str
    label: str
    default_base_url: str
    default_model: str
    keys_env: str
    model_env: str
    base_env: str = ""
    extra_headers: tuple[tuple[str, str], ...] = ()
    signup: str = ""
    notes: str = ""


SPECS: dict[str, ProviderSpec] = {
    "groq": ProviderSpec(
        key="groq",
        label="Groq",
        default_base_url="https://api.groq.com/openai/v1",
        default_model="openai/gpt-oss-120b",
        keys_env="GROQ_API_KEYS",
        model_env="GROQ_MODEL",
        base_env="GROQ_BASE_URL",
        signup="https://console.groq.com/keys",
        notes="أسرع مزود في الرد. موديلات بديلة: openai/gpt-oss-20b، llama-3.1-8b-instant",
    ),
    "gemini": ProviderSpec(
        key="gemini",
        label="Google Gemini",
        default_base_url="https://generativelanguage.googleapis.com/v1beta/openai",
        default_model="gemini-helium",
        keys_env="GEMINI_API_KEYS",
        model_env="GEMINI_MODEL",
        base_env="GEMINI_BASE_URL",
        signup="https://aistudio.google.com/apikey",
        notes="أحسن عربي في المجموعة. طبقة مجانية من AI Studio. بدائل: gemini-4-neon، gemini-4-carbon",
    ),
    "openrouter": ProviderSpec(
        key="openrouter",
        label="OpenRouter",
        default_base_url="https://openrouter.ai/api/v1",
        default_model="z-ai/glm-5.3:free",
        keys_env="OPENROUTER_API_KEYS",
        model_env="OPENROUTER_MODEL",
        base_env="OPENROUTER_BASE_URL",
        extra_headers=(
            ("HTTP-Referer", "https://github.com/local/telegram-assistant"),
            ("X-Title", "Telegram Assistant"),
        ),
        signup="https://openrouter.ai/keys",
        notes="موديلات :free مجانية. شوف القائمة من openrouter.ai/models?max_price=0",
    ),
    "nvidia": ProviderSpec(
        key="nvidia",
        label="NVIDIA NIM",
        default_base_url="https://integrate.api.nvidia.com/v1",
        default_model="nvidia/nemotron-3-ultra-550b-a55b",
        keys_env="NVIDIA_API_KEYS",
        model_env="NVIDIA_MODEL",
        base_env="NVIDIA_BASE_URL",
        signup="https://build.nvidia.com",
        notes="كريديت مجاني عند التسجيل. بدائل: qwen/qwen4-35b-a3b، nvidia/nemotron-3.5-lightning-30b-a3b",
    ),
    "cerebras": ProviderSpec(
        key="cerebras",
        label="Cerebras",
        default_base_url="https://api.cerebras.ai/v1",
        default_model="gpt-oss-120b",
        keys_env="CEREBRAS_API_KEYS",
        model_env="CEREBRAS_MODEL",
        base_env="CEREBRAS_BASE_URL",
        signup="https://cloud.cerebras.ai",
        notes="طبقة تجريبية مجانية. بدائل: qwen-3.8-27b، inkling-2-small",
    ),
    "github": ProviderSpec(
        key="github",
        label="GitHub Models",
        default_base_url="https://models.github.ai/inference",
        default_model="openai/gpt-4o-mini",
        keys_env="GITHUB_MODELS_KEYS",
        model_env="GITHUB_MODELS_MODEL",
        base_env="GITHUB_MODELS_BASE_URL",
        extra_headers=(("Accept", "application/json"),),
        signup="https://github.com/settings/tokens",
        notes="متوقف! GitHub Models اتقفل نهائي 30 يوليو 2026. سايبنه هنا لو رجع تاني أو لو عندك بديل متوافق.",
    ),
    "custom": ProviderSpec(
        key="custom",
        label="Custom (OpenAI-compatible)",
        default_base_url="",
        default_model="",
        keys_env="CUSTOM_API_KEYS",
        model_env="CUSTOM_MODEL",
        base_env="CUSTOM_BASE_URL",
        notes="أي مزود تاني متوافق: Ollama محلي، LM Studio، Azure، غيرهم.",
    ),
}

# Priority order when PROVIDERS is not set. GitHub Models is left out on purpose.
DEFAULT_ORDER = ["groq", "gemini", "openrouter", "nvidia", "cerebras", "custom"]


def build_providers(env: Mapping[str, str], order: list[str] | None = None) -> list[ProviderConfig]:
    """Build the provider list in the order the user asked for, skipping unset ones."""
    order = order or [k.strip() for k in _split(env.get("PROVIDERS", ""))] or DEFAULT_ORDER
    try:
        timeout = int(env.get("PROVIDER_TIMEOUT") or 60)
    except (TypeError, ValueError):
        timeout = 60
    providers: list[ProviderConfig] = []
    seen: set[str] = set()
    for key in order:
        if key in seen or key not in SPECS:
            continue
        seen.add(key)
        spec = SPECS[key]
        base_url = (env.get(spec.base_env, "") or "").strip() or spec.default_base_url
        model = (env.get(spec.model_env, "") or "").strip() or spec.default_model
        keys = _split(env.get(spec.keys_env, ""))
        providers.append(
            ProviderConfig(
                key=spec.key,
                label=spec.label,
                base_url=base_url,
                model=model,
                keys=keys,
                extra_headers=dict(spec.extra_headers),
                timeout=timeout,
            )
        )
    return providers
