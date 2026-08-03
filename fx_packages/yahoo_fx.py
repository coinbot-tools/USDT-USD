import aiohttp
import asyncio
import logging
from datetime import datetime, timezone
from typing import Dict, Optional

from config import USER_AGENT

URL = "https://query1.finance.yahoo.com/v8/finance/chart/KRW=X?interval=1m&range=1d"
HEADERS = {"User-Agent": USER_AGENT}


async def fetch_yahoo_usdkrw() -> Optional[Dict[str, object]]:
    """Fetch USD/KRW (KRW=X) from Yahoo Finance.

    Deliberately single-attempt: Yahoo rate limits hard and stays limited for a
    while once tripped, so retrying makes the next call likelier to fail too.
    A 429 is an expected outcome here, not an error — callers treat None as
    "no cross-check available this round" and carry on unchanged.
    """
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(URL, headers=HEADERS, timeout=aiohttp.ClientTimeout(total=5)) as response:
                if response.status == 429:
                    logging.info("Yahoo FX rate limited (429); skipping cross-check this round")
                    return None
                if response.status != 200:
                    logging.info("Yahoo FX response status: %s; skipping cross-check", response.status)
                    return None

                data = await response.json(content_type=None)
                results = ((data or {}).get("chart") or {}).get("result") or []
                if not results:
                    logging.info("Yahoo FX returned no result payload; skipping cross-check")
                    return None

                meta = results[0]["meta"]

                return {
                    "rate": float(meta["regularMarketPrice"]),
                    "at": datetime.fromtimestamp(meta["regularMarketTime"], timezone.utc),
                    "source": "Yahoo",
                }

    except (aiohttp.ClientError, asyncio.TimeoutError, KeyError, TypeError, ValueError) as exc:
        logging.info("Yahoo FX request failed: %s; skipping cross-check", exc)
        return None
