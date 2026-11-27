import aiohttp
import asyncio
import logging
import time
from datetime import datetime, timezone
from typing import Dict, Optional

from config import USER_AGENT, YAHOO_REFRESH_INTERVAL

URL = "https://query1.finance.yahoo.com/v8/finance/chart/KRW=X?interval=1m&range=1d"
HEADERS = {"User-Agent": USER_AGENT}

_state = {
    "quote": None,     # last quote Yahoo actually served, with Yahoo's own `at`
    "last_try": None,  # time.monotonic() of the last refresh attempt
}


async def fetch_yahoo_usdkrw() -> Optional[Dict[str, object]]:
    """Fetch USD/KRW (KRW=X) from Yahoo Finance. One attempt, no retries.

    Deliberately single-attempt: Yahoo rate limits hard and stays limited for a
    while once tripped, so retrying makes the next call likelier to fail too.
    A 429 is an expected outcome here, not an error — callers treat None as
    "no Yahoo this round" and carry on unchanged.

    Prefer get_yahoo_usdkrw() over this. Yahoo 429s at roughly one call per 20s
    (measured: at a 10s cadence every other call came back empty), so calling this
    on every tick throws away most of its answers.
    """
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(URL, headers=HEADERS, timeout=aiohttp.ClientTimeout(total=5)) as response:
                if response.status == 429:
                    logging.info("Yahoo FX rate limited (429); keeping the cached quote")
                    return None
                if response.status != 200:
                    logging.info("Yahoo FX response status: %s; keeping the cached quote", response.status)
                    return None

                data = await response.json(content_type=None)
                results = ((data or {}).get("chart") or {}).get("result") or []
                if not results:
                    logging.info("Yahoo FX returned no result payload")
                    return None

                meta = results[0]["meta"]

                return {
                    "rate": float(meta["regularMarketPrice"]),
                    # regularMarketTime is Yahoo's own quote time, not the response
                    # time. Everything below assumes it FREEZES when the FX market shuts,
                    # the way Pyth's publish_time did — that assumption is what lets this
                    # source stand in for Pyth, and it has NOT been observed yet: the
                    # market was open throughout the swap, and an attempt to confirm the
                    # semantics on a closed market (AAPL) was blocked by 429. Confirm at
                    # the next 06:00-07:00 KST or weekend that this ages out and the view
                    # goes STALE. If it instead tracks the response clock, a dead market
                    # will read as live — the one failure this design calls worse than
                    # any other.
                    "at": datetime.fromtimestamp(meta["regularMarketTime"], timezone.utc),
                    "source": "Yahoo",
                }

    except (aiohttp.ClientError, asyncio.TimeoutError, KeyError, TypeError, ValueError) as exc:
        logging.info("Yahoo FX request failed: %s; keeping the cached quote", exc)
        return None


async def get_yahoo_usdkrw() -> Optional[Dict[str, object]]:
    """Yahoo's latest quote, refreshed at most once per YAHOO_REFRESH_INTERVAL.

    Yahoo cannot take a call on every tick (see fetch_yahoo_usdkrw), but it is now both
    the night source and the reference KB's liveness is judged against, so it has to
    answer every tick. The throttle resolves that: between refreshes the last quote
    Yahoo actually served is returned unchanged.

    **The cached quote keeps Yahoo's own `at`, never a fresh stamp.** That is what makes
    caching safe here: a frozen or rate-limited Yahoo goes stale on its own once
    STALE_AFTER_SECONDS passes, so the 06:00-07:00 and weekend STALE windows the README
    documents still close themselves, and a cached quote can never present a dead market
    as live. A transient 429 no longer closes the KB gate either, which Pyth's version of
    this path could not manage.

    How long a 429 can be ridden out is bounded by STALE_AFTER_SECONDS (600s), and that
    bound is tighter than it looks: a hard-tripped rate limit was measured still refusing
    every call 7 minutes later. Steady 60s polling did not trip it (3/3 fetches), so this
    is a recovery concern after a burst, not normal operation — but a lockout past ~10
    minutes does take the view to STALE.
    """
    now = time.monotonic()
    last = _state["last_try"]

    if last is not None and (now - last) < YAHOO_REFRESH_INTERVAL:
        return _state["quote"]

    # Stamp before the call so a 429 costs the full interval rather than retrying every
    # tick and digging the rate limit deeper.
    _state["last_try"] = now

    quote = await fetch_yahoo_usdkrw()
    if quote is not None:
        _state["quote"] = quote

    return _state["quote"]
