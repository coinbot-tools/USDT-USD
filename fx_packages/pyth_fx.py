import aiohttp
import asyncio
import logging
from datetime import datetime, timezone
from typing import Dict, Optional

from config import MAX_RETRIES, RETRY_DELAY, PYTH_USDKRW_FEED_ID

# Pyth Hermes. FX.USD/KRW is offshore spot and trades 24x5, so it covers the
# Korean night that 하나은행 does not.
URL = (
    "https://hermes.pyth.network/v2/updates/price/latest"
    f"?ids%5B%5D={PYTH_USDKRW_FEED_ID}&parsed=true"
)


async def fetch_pyth_usdkrw() -> Optional[Dict[str, object]]:
    """Fetch USD/KRW from the Pyth FX.USD/KRW spot feed.

    Hermes keeps serving the last price with a frozen publish_time when the FX
    market is closed rather than erroring, so the caller must check `at`.
    """
    for attempt in range(MAX_RETRIES):
        try:
            async with aiohttp.ClientSession() as session:
                async with session.get(URL, timeout=aiohttp.ClientTimeout(total=5)) as response:
                    if response.status != 200:
                        logging.warning("Pyth FX response status: %s", response.status)
                        raise aiohttp.ClientError(f"HTTP {response.status}")

                    data = await response.json(content_type=None)
                    parsed = (data or {}).get("parsed") or []
                    if not parsed:
                        logging.warning("Pyth FX returned no parsed payload")
                        raise aiohttp.ClientError("Empty parsed")

                    price = parsed[0]["price"]
                    rate = int(price["price"]) * (10 ** int(price["expo"]))

                    return {
                        "rate": rate,
                        "at": datetime.fromtimestamp(price["publish_time"], timezone.utc),
                        "source": "Pyth",
                    }

        except (aiohttp.ClientError, asyncio.TimeoutError, KeyError, TypeError, ValueError) as exc:
            delay = RETRY_DELAY * (2 ** attempt)
            logging.error("Pyth FX request failed (attempt %s/%s): %s", attempt + 1, MAX_RETRIES, exc)
            if attempt < MAX_RETRIES - 1:
                await asyncio.sleep(delay)
            else:
                logging.error("Pyth FX request failed after maximum retries")
                return None

    return None
