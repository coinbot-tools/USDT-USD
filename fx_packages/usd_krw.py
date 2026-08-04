import asyncio
import logging
import time
from datetime import datetime, timezone
from typing import Dict, Optional

from config import (
    KB_PYTH_MAX_DIVERGENCE,
    STALE_AFTER_SECONDS,
    YAHOO_CHECK_INTERVAL,
    YAHOO_DIVERGENCE_THRESHOLD,
)
from fx_packages.kb_fx import fetch_kb_usdkrw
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


def _kb_is_usable(kb: Optional[Dict[str, object]], pyth: Optional[Dict[str, object]]) -> bool:
    """KB carries no quote timestamp, so its liveness is judged against Pyth.

    Pyth publishes a real timestamp and trades 24x5, so if it is still fresh and KB
    agrees with it, KB is quoting. If only KB freezes the two drift apart and KB drops
    out on its own. And when the market itself is shut (06:00-07:00, weekends) Pyth
    fails its own age check first, which closes this gate too — so the STALE windows the
    README documents survive without anything here knowing what time it is.
    """
    if kb is None or not _is_usable(pyth):
        return False
    return abs(kb["rate"] - pyth["rate"]) <= KB_PYTH_MAX_DIVERGENCE


def _adopt(quote: Dict[str, object], note: Optional[str] = None) -> Dict[str, object]:
    result = {**quote, "stale": False, "note": note}
    _state["last_good"] = result
    return result


def _pick(
    naver: Optional[Dict[str, object]],
    kb: Optional[Dict[str, object]],
    pyth: Optional[Dict[str, object]],
) -> Optional[Dict[str, object]]:
    """하나은행 → KB국민은행 → Pyth priority. None when all three are frozen."""
    if _is_usable(naver):
        return naver

    if _kb_is_usable(kb, pyth):
        # Agreement with a live Pyth is what just established this rate is current, so
        # stamping `at` here is an honest record of when we confirmed it.
        return {**kb, "at": datetime.now(timezone.utc)}

    if _is_usable(pyth):
        return pyth

    return None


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


async def get_usd_krw(cross_check: bool = True) -> Optional[Dict[str, object]]:
    """Resolve USD/KRW from 하나은행 first, then KB국민은행, then Pyth, then Yahoo.

    Returns {"rate", "source", "at", "stale", "note"} or None if no source has ever
    produced a value. A stale result is normal at night (06:00-07:00 KST) and on
    weekends, when the FX market itself is closed.

    Pass cross_check=False from a serverless caller. The Yahoo cross-check throttles
    itself through _state, which does not survive between invocations there, so every
    call would look like the first one and hammer Yahoo into a 429. It only ever adds a
    display tag, so dropping it costs nothing outside the long-running loop.
    """
    naver, kb, pyth = await asyncio.gather(
        fetch_naver_usdkrw(), fetch_kb_usdkrw(), fetch_pyth_usdkrw()
    )

    # KB is deliberately left out of the candidate pool: it has no `at`, so it would
    # blow up the max() below, and a quote of unknown vintage has no business winning a
    # contest over which frozen value was published most recently.
    candidates = [quote for quote in (naver, pyth) if quote is not None]

    picked = _pick(naver, kb, pyth)
    if picked is not None:
        # Yahoo only ever cross-checks the oracle feed, never a bank's published rate.
        note = None
        if picked["source"] == "Pyth" and cross_check:
            note = await _cross_check(picked["rate"])
        return _adopt(picked, note=note)

    # 하나은행, KB and Pyth are all frozen or unreachable, so Yahoo earns its call.
    yahoo = await fetch_yahoo_usdkrw()
    if yahoo is not None:
        candidates.append(yahoo)
        if _is_usable(yahoo):
            return _adopt(yahoo)

    # Everything is frozen. Use whichever quote was published most recently: on a
    # weekend that is Pyth (froze Sat 06:00 KST), not 하나은행 (froze Friday evening).
    # KB is absent here by design — see the candidates comment above.
    stale_pool = list(candidates)
    if _state["last_good"] is not None:
        stale_pool.append(_state["last_good"])
    if not stale_pool:
        return None

    freshest = max(stale_pool, key=lambda quote: quote["at"])
    return {**freshest, "stale": True, "note": None}


def _describe(
    source: str, quote: Optional[Dict[str, object]], live: bool
) -> Dict[str, object]:
    """One row of the web view. Keeps its slot even when the fetch failed."""
    at = quote.get("at") if quote else None
    return {
        "source": source,
        "rate": quote["rate"] if quote else None,
        "at": at.isoformat() if at else None,
        "live": live,
    }


async def get_all_usd_krw() -> Dict[str, object]:
    """Every source at once, plus which one get_usd_krw would adopt. For the web view.

    Seeing 하나은행 frozen while KB and Pyth keep moving is the point, so all three rows
    are always present — a source that failed to fetch keeps its slot with a null rate.

    Unlike get_usd_krw this never calls Yahoo. Yahoo throttles itself through _state,
    which does not survive between serverless invocations, so it would be hit on every
    request; and in the windows where all three of these are frozen Yahoo is frozen too.
    """
    naver, kb, pyth = await asyncio.gather(
        fetch_naver_usdkrw(), fetch_kb_usdkrw(), fetch_pyth_usdkrw()
    )

    picked = _pick(naver, kb, pyth)
    stale = picked is None

    if stale:
        # Same rule as get_usd_krw's stale fallback: freshest publish time wins, and KB
        # sits it out because it has no `at` to compare.
        pool = [quote for quote in (naver, pyth) if quote is not None]
        picked = max(pool, key=lambda quote: quote["at"]) if pool else None

    return {
        "adopted": picked["source"] if picked else None,
        "rate": picked["rate"] if picked else None,
        "stale": stale,
        "sources": [
            _describe("하나은행", naver, _is_usable(naver)),
            _describe("KB국민은행", kb, _kb_is_usable(kb, pyth)),
            _describe("Pyth", pyth, _is_usable(pyth)),
        ],
    }
