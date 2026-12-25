"""Paths and settings. Secrets come only from the environment or a local .env file."""
import os
import socket
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

KB_DIR = ROOT / "knowledge_base"
DATA_DIR = ROOT / "data"
STATIC_DIR = ROOT / "static"

MODELS = [m.strip() for m in os.getenv(
    "LLM_MODELS", "gemini-3.5-flash-lite,gemini-3.1-flash-lite,gemini-3.5-flash"
).split(",") if m.strip()]

EMBED_MODEL = "BAAI/bge-small-en-v1.5"
RERANK_MODEL = "Xenova/ms-marco-MiniLM-L-6-v2"



def timeout_for(model: str) -> int:
    """Lite models answer in seconds, so a stalled call should fail over quickly."""
    return 12 if "lite" in model else 60


TOP_K = 5
MAX_MODEL_CALLS = 8       # bounded execution per agent run
MAX_TOOL_CALLS = 10
MAX_UPLOAD_BYTES = 8 * 1024 * 1024
REQUESTS_PER_MINUTE = int(os.getenv("REQUESTS_PER_MINUTE", "20"))


def api_key() -> str:
    key = os.getenv("GOOGLE_API_KEY") or os.getenv("GEMINI_API_KEY") or ""
    if not key:
        raise RuntimeError("GOOGLE_API_KEY is not set. Copy .env.example to .env and add your key.")
    return key


# Some networks advertise IPv6 but drop the traffic, which makes every API call
# hang until it times out. Trying IPv4 first avoids that and is harmless elsewhere.
_getaddrinfo = socket.getaddrinfo


def _ipv4_first(*args, **kwargs):
    return sorted(_getaddrinfo(*args, **kwargs), key=lambda r: r[0] != socket.AF_INET)


socket.getaddrinfo = _ipv4_first
