import asyncio
from datetime import datetime, timezone
from typing import Dict, Optional

from config import KB_REF_MAX_DIVERGENCE, STALE_AFTER_SECONDS
from fx_packages.kb_fx import fetch_kb_usdkrw
from fx_packages.naver_fx import fetch_naver_usdkrw
from fx_packages.yahoo_fx import get_yahoo_usdkrw

_state = {
    "last_good": None,  # most recent fresh quote we ever adopted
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


def _kb_is_usable(kb: Optional[Dict[str, object]], ref: Optional[Dict[str, object]]) -> bool:
    """KB carries no quote timestamp, so its liveness is judged against Yahoo.

    Yahoo publishes a real quote time (regularMarketTime) and tracks offshore spot 24x5,
    so if it is still fresh and KB agrees with it, KB is quoting. If only KB freezes the
    two drift apart and KB drops out on its own. And when the market itself is shut
    (06:00-07:00, weekends) Yahoo fails its own age check first, which closes this gate
    too — so the STALE windows the README documents survive without anything here
    knowing what time it is.

    This used to be Pyth's job. Pyth's Hermes endpoint started requiring an API key in
    the 2026-08-26 Pyth Core upgrade and now answers 401 to anyone without one, so the
    reference moved to Yahoo, which is the other source here carrying a real timestamp.
    """
    if kb is None or not _is_usable(ref):
        return False
    return abs(kb["rate"] - ref["rate"]) <= KB_REF_MAX_DIVERGENCE


def _adopt(quote: Dict[str, object], note: Optional[str] = None) -> Dict[str, object]:
    result = {**quote, "stale": False, "note": note}
    _state["last_good"] = result
    return result


def _pick(
    naver: Optional[Dict[str, object]],
    kb: Optional[Dict[str, object]],
    yahoo: Optional[Dict[str, object]],
) -> Optional[Dict[str, object]]:
    """하나은행 → KB국민은행 → Yahoo priority. None when all three are frozen."""
    if _is_usable(naver):
        return naver

    if _kb_is_usable(kb, yahoo):
        # Agreement with a live Yahoo is what just established this rate is current, so
        # stamping `at` here is an honest record of when we confirmed it.
        return {**kb, "at": datetime.now(timezone.utc)}

    if _is_usable(yahoo):
        return yahoo

    return None


async def get_usd_krw() -> Optional[Dict[str, object]]:
    """Resolve USD/KRW from 하나은행 first, then KB국민은행, then Yahoo.

    Returns {"rate", "source", "at", "stale", "note"} or None if no source has ever
    produced a value. A stale result is normal at night (06:00-07:00 KST) and on
    weekends, when the FX market itself is closed.

    `note` is always None now. It used to carry a Yahoo-vs-Pyth divergence tag, which
    cannot survive Yahoo becoming the feed itself — a source cannot cross-check against
    itself. The coverage did not really go away: KB is now checked against Yahoo on every
    tick through _kb_is_usable, which is far more often than the old 15-minute tag.
    """
    naver, kb, yahoo = await asyncio.gather(
        fetch_naver_usdkrw(), fetch_kb_usdkrw(), get_yahoo_usdkrw()
    )

    # KB is deliberately left out of the candidate pool: it has no `at`, so it would
    # blow up the max() below, and a quote of unknown vintage has no business winning a
    # contest over which frozen value was published most recently.
    candidates = [quote for quote in (naver, yahoo) if quote is not None]

    picked = _pick(naver, kb, yahoo)
    if picked is not None:
        return _adopt(picked)

    # Everything is frozen. Use whichever quote was published most recently: on a
    # weekend that is Yahoo (froze Sat 06:00 KST), not 하나은행 (froze Friday evening).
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

    Seeing 하나은행 frozen while KB and Yahoo keep moving is the point, so all three rows
    are always present — a source that failed to fetch keeps its slot with a null rate.

    Unlike the version this replaces, Yahoo is fetched here rather than skipped: it is
    now the night source and the reference KB is gated on, so the view cannot be built
    without it. Its throttle lives in yahoo_fx._state, which survives inside a warm
    serverless instance but not across cold starts, so steady polling is throttled as
    intended while every cold start spends one Yahoo call of its own. If that call 429s
    with nothing cached yet, Yahoo is absent for that request, the KB gate closes with
    it, and the response is STALE for that one request.

    Do not count on the edge cache to absorb this: the README records that Vercel
    overwrites Cache-Control with max-age=0, must-revalidate, so every poll reaches the
    function. What limits the damage is the throttle inside a warm instance, not the CDN.
    """
    naver, kb, yahoo = await asyncio.gather(
        fetch_naver_usdkrw(), fetch_kb_usdkrw(), get_yahoo_usdkrw()
    )

    picked = _pick(naver, kb, yahoo)
    stale = picked is None

    if stale:
        # Same rule as get_usd_krw's stale fallback: freshest publish time wins, and KB
        # sits it out because it has no `at` to compare.
        pool = [quote for quote in (naver, yahoo) if quote is not None]
        picked = max(pool, key=lambda quote: quote["at"]) if pool else None

    return {
        "adopted": picked["source"] if picked else None,
        "rate": picked["rate"] if picked else None,
        "stale": stale,
        "sources": [
            _describe("하나은행", naver, _is_usable(naver)),
            _describe("KB국민은행", kb, _kb_is_usable(kb, yahoo)),
            _describe("Yahoo", yahoo, _is_usable(yahoo)),
        ],
    }
