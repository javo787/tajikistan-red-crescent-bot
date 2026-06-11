import asyncio
import httpx
import logging
from datetime import datetime
from google import genai as google_genai
from google.genai import types as genai_types
from groq import AsyncGroq
from cerebras.cloud.sdk import AsyncCerebras
from config import (
    GEMINI_API_KEY, NVIDIA_API_KEY,
    CEREBRAS_API_KEY, GROQ_API_KEY,
    RETRY_503_DELAYS
)

logger = logging.getLogger(__name__)

LAST_RESET_DATE = datetime.now().date()

# ─── Провайдеры в порядке приоритета ────────────────────
AI_PROVIDERS = [
    {
        "name":        "Gemini 2.5 Flash",
        "type":        "gemini",
        "model":       "gemini-2.5-flash",
        "daily_limit": 1500,
        "used_today":  0,
        "available":   True,
    },
    {
        "name":        "NVIDIA Llama 3.3 70B",
        "type":        "nvidia",
        "model":       "meta/llama-3.3-70b-instruct",
        "base_url":    "https://integrate.api.nvidia.com/v1",
        "daily_limit": 40,
        "used_today":  0,
        "available":   True,
    },
    {
        "name":        "Cerebras Qwen3 32B",
        "type":        "cerebras",
        "model":       "qwen3-32b",
        "daily_limit": 999999,
        "used_today":  0,
        "available":   True,
    },
    {
        "name":        "Groq Llama 3.3 70B",
        "type":        "groq",
        "model":       "llama-3.3-70b-versatile",
        "daily_limit": 1000,
        "used_today":  0,
        "available":   True,
    },
]


# ─── Единый вызов AI с retry логикой ────────────────────
async def call_ai(system_prompt: str, user_message: str) -> str:
    """
    Перебирает провайдеров по приоритету.
    503 → ждёт 10с, потом 15с, потом следующий провайдер.
    429 → сразу следующий провайдер.
    """
    global LAST_RESET_DATE
    today = datetime.now().date()
    if today > LAST_RESET_DATE:
        logger.info(f"[AI] Midnight reset: {LAST_RESET_DATE} -> {today}")
        for p in AI_PROVIDERS:
            p["used_today"] = 0
        LAST_RESET_DATE = today

    for provider in AI_PROVIDERS:
        if not provider["available"]:
            continue
        if provider["used_today"] >= provider["daily_limit"]:
            continue

        attempts = 0
        max_attempts = len(RETRY_503_DELAYS) + 1  # 3 попытки на провайдер

        while attempts < max_attempts:
            try:
                response = await _dispatch(provider, system_prompt, user_message)
                provider["used_today"] += 1
                return response

            except RateLimitError:
                # 429 — сразу на следующего провайдера
                logger.warning(f"[AI] {provider['name']} → 429 Rate Limit, switching...")
                break

            except ServiceUnavailableError as e:
                # 503 — ждём по расписанию
                if attempts < len(RETRY_503_DELAYS):
                    delay = RETRY_503_DELAYS[attempts]
                    logger.info(f"[AI] {provider['name']} → 503, retry in {delay}s...")
                    await asyncio.sleep(delay)
                    attempts += 1
                else:
                    # Исчерпали попытки — следующий провайдер
                    logger.warning(f"[AI] {provider['name']} → 503 exhausted, switching...")
                    break

            except Exception as e:
                logger.error(f"[AI] {provider['name']} → unexpected error: {e}")
                break

    raise AllProvidersFailedError("Ҳамаи хизматрасонҳои AI дастнорас мебошанд.")


# ─── Диспетчер по типу провайдера ───────────────────────
async def _dispatch(provider: dict, system: str, user: str) -> str:
    t = provider["type"]

    if t == "gemini":
        return await _call_gemini(provider, system, user)
    elif t == "nvidia":
        return await _call_openai_compat(provider, NVIDIA_API_KEY, system, user)
    elif t == "cerebras":
        return await _call_cerebras(provider, system, user)
    elif t == "groq":
        return await _call_groq(provider, system, user)

    raise ValueError(f"Unknown provider type: {t}")


async def _call_gemini(provider, system, user):
    client = google_genai.Client(api_key=GEMINI_API_KEY, http_options={"api_version": "v1alpha"})
    try:
        response = await client.aio.models.generate_content(
            model=provider["model"],
            contents=user,
            config=genai_types.GenerateContentConfig(
                system_instruction=system,
                temperature=0.3,
                max_output_tokens=2048,
            ),
        )
        return response.text
    except Exception as e:
        _rethrow(e)


async def _call_openai_compat(provider, api_key, system, user):
    """Работает для NVIDIA NIM (OpenAI-совместимый API)."""
    async with httpx.AsyncClient() as client:
        resp = await client.post(
            f"{provider['base_url']}/chat/completions",
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            json={
                "model": provider["model"],
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user",   "content": user},
                ],
                "temperature": 0.3,
                "max_tokens": 2048,
            },
            timeout=60.0,
        )
        if resp.status_code == 503:
            raise ServiceUnavailableError(resp.status_code)
        if resp.status_code == 429:
            raise RateLimitError(resp.status_code)
        resp.raise_for_status()
        return resp.json()["choices"][0]["message"]["content"]


async def _call_cerebras(provider, system, user):
    client = AsyncCerebras(api_key=CEREBRAS_API_KEY)
    try:
        resp = await client.chat.completions.create(
            model=provider["model"],
            messages=[
                {"role": "system", "content": system},
                {"role": "user",   "content": user},
            ],
            max_tokens=2048,
        )
        return resp.choices[0].message.content
    except Exception as e:
        _rethrow(e)


async def _call_groq(provider, system, user):
    client = AsyncGroq(api_key=GROQ_API_KEY)
    try:
        resp = await client.chat.completions.create(
            model=provider["model"],
            messages=[
                {"role": "system", "content": system},
                {"role": "user",   "content": user},
            ],
            max_tokens=2048,
            temperature=0.3,
        )
        return resp.choices[0].message.content
    except Exception as e:
        _rethrow(e)


# ─── Ошибки и их нормализация ────────────────────────────
class RateLimitError(Exception):
    pass

class ServiceUnavailableError(Exception):
    pass

class AllProvidersFailedError(Exception):
    pass

def _rethrow(e: Exception):
    msg = str(e).lower()
    code = getattr(e, "status_code", None) or getattr(e, "code", None)
    if code == 429 or "rate limit" in msg or "429" in msg:
        raise RateLimitError(str(e))
    if code == 503 or "503" in msg or "unavailable" in msg:
        raise ServiceUnavailableError(str(e))
    raise e
