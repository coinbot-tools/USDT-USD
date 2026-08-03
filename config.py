import os
from pathlib import Path


def _load_env(path: Path) -> None:
    """Minimal .env loader. Real environment variables win over the file."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip())


_load_env(Path(__file__).resolve().parent / ".env")

# Fill these in .env, never here. See README.
TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN", "").strip()
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "").strip()

SLEEP_INTERVAL = 60

MAX_RETRIES = 5
RETRY_DELAY = 1

# A quote older than this is treated as frozen and we fall through to the next source.
# 하나은행 updates ~2x/min while quoting, so 10 minutes is generous headroom.
STALE_AFTER_SECONDS = 600

# Yahoo is a cross-check only and is never averaged into the rate.
# Calling it every minute burns its rate limit, so only every 15 minutes.
YAHOO_CHECK_INTERVAL = 900
YAHOO_DIVERGENCE_THRESHOLD = 3.0

# Pyth FX.USD/KRW spot feed
PYTH_USDKRW_FEED_ID = "e539120487c29b4defdf9a53d337316ea022a2688978a468f9efd847201be7e3"

USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)
