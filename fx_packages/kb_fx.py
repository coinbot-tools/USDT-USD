import aiohttp
import asyncio
import logging
from typing import Dict, Optional

from config import KB_MAX_RETRIES, RETRY_DELAY, USER_AGENT

# KB Star FX 최종고시환율. The quote is KB국민은행 매매기준율, the same kind of number as
# 하나은행's, so it keeps the gap on an onshore bank basis through the Korean night.
# Public endpoint: no login, no cookies, no headers required.
URL = "https://fx.kbstar.com/quics?QAction=1261293&QSL=F"
HEADERS = {"User-Agent": USER_AGENT}


def _parse_usd_rate(data: Optional[Dict[str, object]]) -> float:
    """Pull the USD 매매기준율 out of a 최종고시환율 payload.

    Raises ValueError on anything unexpected so the caller's retry loop handles it.
    """
    msg = (data or {}).get("msg") or {}

    status = (msg.get("common") or {}).get("status")
    if status != "S":
        raise ValueError(f"KB status {status}: {(msg.get('common') or {}).get('errormessage')}")

    # A sibling endpoint returns status "S" with an empty servicedata, so "S" alone does
    # not imply a payload.
    rows = (msg.get("servicedata") or {}).get("mergeList") or []
    if not rows:
        raise ValueError("KB returned no mergeList")

    # Select by 통화코드, never by index. The row order is not contractual and picking the
    # wrong one silently yields JPY at ~907 or SGD at ~1,116 as the USD rate.
    for row in rows:
        if row.get("통화코드") == "USD":
            return float(str(row["기준환율"]).replace(",", ""))

    raise ValueError("KB mergeList has no USD row")


async def fetch_kb_usdkrw() -> Optional[Dict[str, object]]:
    """Fetch KB국민은행 매매기준율 USD/KRW from KB Star FX.

    Returns a rate with **no `at` key**, unlike every other source here. That is
    deliberate, and the two fields that look like they would supply one do not:

    - `기준년월일시` is the server's own clock, not a publish time. Polled at 10s
      intervals it echoed the request time second for second (18:49:53 -> 18:50:21 ->
      18:50:49) while 기준환율 sat frozen at 1432.90. Feeding it to an age check would
      make a dead KB quote look permanently fresh — exactly the failure the README warns
      about. So it is not parsed.
    - `고시회차` does advance on each publication, but deriving an age from it means
      remembering when it last moved, and a fresh process has no such history.

    So this stays a pure function and `usd_krw.py` judges liveness by agreement with
    Pyth, which does carry a real publish timestamp.
    """
    for attempt in range(KB_MAX_RETRIES):
        try:
            async with aiohttp.ClientSession() as session:
                async with session.get(URL, headers=HEADERS, timeout=aiohttp.ClientTimeout(total=5)) as response:
                    if response.status != 200:
                        logging.warning("KB FX response status: %s", response.status)
                        raise aiohttp.ClientError(f"HTTP {response.status}")

                    # KB serves text/json, which aiohttp refuses to decode by default.
                    data = await response.json(content_type=None)

                    return {
                        "rate": _parse_usd_rate(data),
                        "source": "KB국민은행",
                    }

        except (aiohttp.ClientError, asyncio.TimeoutError, KeyError, TypeError, ValueError) as exc:
            delay = RETRY_DELAY * (2 ** attempt)
            logging.error("KB FX request failed (attempt %s/%s): %s", attempt + 1, KB_MAX_RETRIES, exc)
            if attempt < KB_MAX_RETRIES - 1:
                await asyncio.sleep(delay)
            else:
                logging.error("KB FX request failed after maximum retries")
                return None

    return None
