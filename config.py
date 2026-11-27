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

# Yahoo is the reference KB's liveness is judged against and the source that covers the
# Korean night, so it has to answer on every tick — but it 429s at roughly one call per
# 20s (measured: at a 10s cadence every other call came back empty). So it is fetched at
# most this often and the last quote is reused in between. Well under
# STALE_AFTER_SECONDS, so a cached quote is still inside its age budget; above Yahoo's
# limit, so the refresh itself does not trip it.
YAHOO_REFRESH_INTERVAL = 60

# KB's response carries no quote timestamp, so an age check is impossible. Liveness is
# judged instead by agreement with Yahoo, which does publish a real quote time. Too
# loose and a frozen KB passes as live, too tight and it flaps to Yahoo on every fast
# move. Showing a frozen rate as live is the worse failure, so this errs tight.
#
# This was 2.0 against Pyth, whose tracking error measured mean 0.20 / max 0.86. Yahoo
# sits in Pyth's slot since the 2026-08-26 Pyth Core upgrade put Hermes behind an API
# key. Measured against Yahoo over 6 samples: mean 0.39 / max 0.63 — comparable, so the
# instantaneous error is not why this is looser than 2.0.
#
# The staleness is. Yahoo's quote is already 3-13s old when served (measured) and is then
# reused for up to YAHOO_REFRESH_INTERVAL, so on a fast move KB is being compared against
# a reference that has stopped moving. At ~1원/min that alone contributes ~1.0, on top of
# the 0.63 tracking peak. 2.5 covers both with headroom; the sample above was taken in a
# quiet market and does not include a fast move, so revisit this if KB starts flapping.
KB_REF_MAX_DIVERGENCE = 2.5

# KB is a secondary source that Yahoo already covers, so a dead KB must not eat the tick.
# MAX_RETRIES would cost 5x5s timeouts plus 15s of backoff; two attempts caps it at ~11s.
KB_MAX_RETRIES = 2

USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)
