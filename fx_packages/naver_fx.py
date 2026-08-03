import aiohttp
import asyncio
import logging
from datetime import datetime
from typing import Dict, Optional

from config import MAX_RETRIES, RETRY_DELAY, USER_AGENT

# 네이버페이 증권 market index. The underlying quote is 하나은행 매매기준율,
# which is the standard USD/KRW reference for Korean 김프 calculations.
URL = (
    "https://m.stock.naver.com/front-api/marketIndex/productDetail"
    "?category=exchange&reutersCode=FX_USDKRW"
)
HEADERS = {"User-Agent": USER_AGENT, "Referer": "https://m.stock.naver.com/"}


async def fetch_naver_usdkrw() -> Optional[Dict[str, object]]:
    """Fetch 하나은행 매매기준율 USD/KRW from 네이버페이 증권.

    Returns None on failure after retries. `market_status` and `at` let the caller
    detect that the bank has stopped quoting (nights, weekends).
    """
    for attempt in range(MAX_RETRIES):
        try:
            async with aiohttp.ClientSession() as session:
                async with session.get(URL, headers=HEADERS, timeout=aiohttp.ClientTimeout(total=5)) as response:
                    if response.status != 200:
                        logging.warning("Naver FX response status: %s", response.status)
                        raise aiohttp.ClientError(f"HTTP {response.status}")

                    data = await response.json(content_type=None)
                    result = (data or {}).get("result")
                    if not result:
                        logging.warning("Naver FX returned no result payload")
                        raise aiohttp.ClientError("Empty result")

                    # closePrice arrives comma-formatted, e.g. "1,429.80"
                    rate = float(str(result["closePrice"]).replace(",", ""))

                    return {
                        "rate": rate,
                        "at": datetime.fromisoformat(result["localTradedAt"]),
                        "source": "하나은행",
                        "market_status": result.get("marketStatus"),
                    }

        except (aiohttp.ClientError, asyncio.TimeoutError, KeyError, TypeError, ValueError) as exc:
            delay = RETRY_DELAY * (2 ** attempt)
            logging.error("Naver FX request failed (attempt %s/%s): %s", attempt + 1, MAX_RETRIES, exc)
            if attempt < MAX_RETRIES - 1:
                await asyncio.sleep(delay)
            else:
                logging.error("Naver FX request failed after maximum retries")
                return None

    return None
