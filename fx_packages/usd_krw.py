import asyncio
import logging
import time
from datetime import datetime, timezone
from typing import Dict, Optional

from config import STALE_AFTER_SECONDS, YAHOO_CHECK_INTERVAL, YAHOO_DIVERGENCE_THRESHOLD
from fx_packages.naver_fx import fetch_naver_usdkrw
from fx_packages.pyth_fx import fetch_pyth_usdkrw
from fx_packages.yahoo_fx import fetch_yahoo_usdkrw

_state = {
    "last_good": None,         # most recent fresh quote we ever adopted
    "last_yahoo_check": None,  # time.monotonic() of the last cross-check
}


def _age_seconds(quote: Dict[str, object]) -> float:
    return (datetime.now(timezone.utc) - quote["at"]).total_seconds()


def _is_usable(quote: Optional[Dict[str, object]]) -> bool:
    """A quote is usable only if the market behind it is still quoting."""
    if quote is None:
        return False
    if quote["source"] == "하나은행" and quote.get("market_status") != "OPEN":
        return False
    return _age_seconds(quote) <= STALE_AFTER_SECONDS


async def _cross_check(rate: float) -> Optional[str]:
    """Compare an adopted Pyth rate against Yahoo.

    This never changes the rate. Yahoo is noisier than Pyth and only intermittently
    reachable, so averaging it in would inject phantom movement into the gap. It is
    useful purely as an independent sanity check on the oracle feed.
    """
    now = time.monotonic()
    last = _state["last_yahoo_check"]
    if last is not None and (now - last) < YAHOO_CHECK_INTERVAL:
        return None

    # Stamp before the call so a 429 still costs us the full interval rather than
    # retrying every minute and digging the rate limit deeper.
    _state["last_yahoo_check"] = now

    yahoo = await fetch_yahoo_usdkrw()
    if yahoo is None or _age_seconds(yahoo) > STALE_AFTER_SECONDS:
        return None

    divergence = abs(rate - yahoo["rate"])
    if divergence > YAHOO_DIVERGENCE_THRESHOLD:
        logging.warning(
            "Pyth/Yahoo divergence %.2f (Pyth %.2f, Yahoo %.2f)", divergence, rate, yahoo["rate"]
        )
        return f"Yahoo괴리 {divergence:.1f}"

    return None


async def get_usd_krw() -> Optional[Dict[str, object]]:
    """Resolve USD/KRW from 하나은행 first, then Pyth, then Yahoo.

    Returns {"rate", "source", "at", "stale", "note"} or None if no source has ever
    produced a value. A stale result is normal at night (06:00-07:00 KST) and on
    weekends, when the FX market itself is closed.
    """
    naver, pyth = await asyncio.gather(fetch_naver_usdkrw(), fetch_pyth_usdkrw())

    candidates = [quote for quote in (naver, pyth) if quote is not None]

    for quote in (naver, pyth):  # priority order
        if _is_usable(quote):
            result = {**quote, "stale": False, "note": None}
            if quote["source"] == "Pyth":
                result["note"] = await _cross_check(quote["rate"])
            _state["last_good"] = result
            return result

    # 하나은행 and Pyth are both frozen or unreachable, so Yahoo earns its call.
    yahoo = await fetch_yahoo_usdkrw()
    if yahoo is not None:
        candidates.append(yahoo)
        if _is_usable(yahoo):
            result = {**yahoo, "stale": False, "note": None}
            _state["last_good"] = result
            return result

    # Everything is frozen. Use whichever quote was published most recently: on a
    # weekend that is Pyth (froze Sat 06:00 KST), not 하나은행 (froze Friday evening).
    stale_pool = list(candidates)
    if _state["last_good"] is not None:
        stale_pool.append(_state["last_good"])
    if not stale_pool:
        return None

    freshest = max(stale_pool, key=lambda quote: quote["at"])
    return {**freshest, "stale": True, "note": None}
