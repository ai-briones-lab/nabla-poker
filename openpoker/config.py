"""Runtime settings, all overridable through OPENPOKER_* environment variables."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _env(name: str, default: str) -> str:
    return os.environ.get(f"OPENPOKER_{name}", default)


HOST = _env("HOST", "127.0.0.1")
PORT = int(_env("PORT", "5187"))
# Set both to serve HTTPS directly; HTTP_REDIRECT_PORT then redirects plain HTTP to it.
SSL_CERTFILE = _env("SSL_CERTFILE", "")
SSL_KEYFILE = _env("SSL_KEYFILE", "")
HTTP_REDIRECT_PORT = int(_env("HTTP_REDIRECT_PORT", "0"))
DATA_DIR = Path(_env("DATA_DIR", str(ROOT / "instance")))
DB_PATH = DATA_DIR / "openpoker.db"
LIBRARY_DIR = Path(_env("LIBRARY_DIR", str(ROOT / "data" / "library")))
# Set to 0 to hide the study libraries (e.g. the Pluribus hands) from the hand history and the statistics.
STUDY_LIBRARY = _env("STUDY_LIBRARY", "1") == "1"
WEB_DIR = ROOT / "web"

STARTING_CHIPS = int(_env("STARTING_CHIPS", "10000"))
REFILL_BELOW = int(_env("REFILL_BELOW", "2000"))
REFILL_COOLDOWN = int(_env("REFILL_COOLDOWN", "3600"))
SESSION_DAYS = int(_env("SESSION_DAYS", "30"))
# Set to 0 to make registration invite-only (accounts are then created with the CLI).
OPEN_REGISTRATION = _env("OPEN_REGISTRATION", "1") == "1"
MAX_TABLES_PER_USER = int(_env("MAX_TABLES_PER_USER", "5"))
