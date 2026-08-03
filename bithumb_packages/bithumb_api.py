import aiohttp
import asyncio
import logging
from typing import Dict, Optional

from config import MAX_RETRIES, RETRY_DELAY


async def fetch_bithumb_usdt() -> Optional[Dict[str, float]]:
    """Fetch Bithumb USDT/KRW last traded price with retries.

    API: https://api.bithumb.com/v1/ticker?markets=KRW-USDT
    Returns None on failure after retries.
    """
    url = "https://api.bithumb.com/v1/ticker?markets=KRW-USDT"

    for attempt in range(MAX_RETRIES):
        try:
            async with aiohttp.ClientSession() as session:
                async with session.get(url, timeout=aiohttp.ClientTimeout(total=5)) as response:
                    if response.status != 200:
                        logging.warning("Bithumb API response status: %s", response.status)
                        raise aiohttp.ClientError(f"HTTP {response.status}")

                    data = await response.json()
                    if not data:
                        logging.warning("Bithumb API returned empty ticker")
                        raise aiohttp.ClientError("Empty ticker")

                    return {
                        "exchange": "Bithumb",
                        "price": float(data[0]["trade_price"]),
                    }

        except (aiohttp.ClientError, asyncio.TimeoutError, KeyError, TypeError, ValueError) as exc:
            delay = RETRY_DELAY * (2 ** attempt)
            logging.error("Bithumb API request failed (attempt %s/%s): %s", attempt + 1, MAX_RETRIES, exc)
            if attempt < MAX_RETRIES - 1:
                await asyncio.sleep(delay)
            else:
                logging.error("Bithumb API request failed after maximum retries")
                return None

    return None
