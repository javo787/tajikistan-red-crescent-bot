import io
from groq import AsyncGroq
from config import GROQ_API_KEY, INPUT_LANGUAGES

groq_client = AsyncGroq(api_key=GROQ_API_KEY)

async def transcribe_voice(ogg_bytes: bytes) -> dict:
    """
    Принимает OGG аудио из Telegram.
    Возвращает { "text": "...", "language": "tg"|"uz"|"ru" }
    Whisper сам определяет язык — таджикский, узбекский, русский.
    """
    audio_file = io.BytesIO(ogg_bytes)
    audio_file.name = "voice.ogg"

    response = await groq_client.audio.transcriptions.create(
        file=audio_file,
        model="whisper-large-v3",
        response_format="verbose_json",  # вернёт language тоже
        temperature=0.0,
    )

    detected_lang = getattr(response, "language", "unknown")

    return {
        "text": response.text,
        "language": detected_lang,
    }
