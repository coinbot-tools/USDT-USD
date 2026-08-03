import aiohttp
import asyncio
import logging
from typing import Optional

from config import TELEGRAM_TOKEN, TELEGRAM_CHAT_ID


async def telegram_alert(message: str, chat_id: str = TELEGRAM_CHAT_ID, token: str = TELEGRAM_TOKEN) -> Optional[None]:
    """Send a Telegram message asynchronously.

    If token or chat id is not configured, log and skip sending.
    """
    if not token or not chat_id:
        logging.warning("Telegram credentials not set; skipping alert: %s", message)
        return None

    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = {"chat_id": chat_id, "text": message}

    try:
        async with aiohttp.ClientSession() as session:
            async with session.post(url, json=payload, timeout=aiohttp.ClientTimeout(total=5)) as response:
                if response.status == 429:
                    # Telegram tells us how long to back off; one retry is enough at 1 msg/min.
                    retry_after = response.headers.get("Retry-After")
                    if retry_after is None:
                        body = await response.json(content_type=None)
                        retry_after = (body or {}).get("parameters", {}).get("retry_after")
                    delay = float(retry_after or 1)
                    logging.warning("Telegram rate limited; retrying in %ss", delay)
                    await asyncio.sleep(delay)
                    async with session.post(url, json=payload, timeout=aiohttp.ClientTimeout(total=5)) as retry:
                        if retry.status != 200:
                            logging.error("Failed to send Telegram message after retry: %s", retry.status)
                elif response.status == 401:
                    fingerprint = f"{token[:3]}...{token[-4:]}" if len(token) > 7 else "???"
                    logging.error("Telegram rejected the token (401). Check TELEGRAM_TOKEN in .env: %s", fingerprint)
                elif response.status != 200:
                    logging.error("Failed to send Telegram message: %s", response.status)
    except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
        logging.error("Telegram API request failed: %s", exc)

    return None
