import os
from dotenv import load_dotenv

load_dotenv()

TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN")
MONGODB_URI    = os.getenv("MONGODB_URI")

# AI Keys
GEMINI_API_KEY   = os.getenv("GEMINI_API_KEY")
NVIDIA_API_KEY   = os.getenv("NVIDIA_API_KEY")
CEREBRAS_API_KEY = os.getenv("CEREBRAS_API_KEY")
GROQ_API_KEY     = os.getenv("GROQ_API_KEY")

# Retry policy
RETRY_503_DELAYS = [10, 15]   # секунды между попытками при 503
RETRY_429_ACTION = "switch"   # при 429 сразу переключить провайдера

# Report output
OUTPUT_LANGUAGE = "tajik"     # документ всегда на таджикском

# Supported input languages
INPUT_LANGUAGES = ["tg", "uz", "ru"]  # таджикский, узбекский, русский
