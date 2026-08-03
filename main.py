import argparse
import asyncio
import logging
from datetime import datetime, timezone, timedelta
from typing import Dict, Optional

from bithumb_packages.bithumb_api import fetch_bithumb_usdt
from fx_packages.usd_krw import get_usd_krw
from telegram_alert import telegram_alert
from config import SLEEP_INTERVAL


logging.basicConfig(format='%(message)s', level=logging.INFO)

# Seoul is UTC+9
SEOUL_TZ = timezone(timedelta(hours=9))


def build_message(usd: Optional[Dict[str, object]], usdt: Optional[float], now_str: str) -> str:
    """Build the one string that goes to both the console and Telegram."""
    lines = [f"[{now_str}]"]

    if usd is None:
        lines.append("USD  : N/A")
    else:
        tags = [usd["source"]]
        if usd["stale"]:
            tags.append("STALE")
        if usd["note"]:
            tags.append(usd["note"])
        lines.append(f"USD  : {usd['rate']:,.2f} ({', '.join(tags)})")

    lines.append(f"USDT : {usdt:,.2f}" if usdt is not None else "USDT : N/A")

    if usd is not None and usdt is not None:
        lines.append(f"Gap  : {usdt - usd['rate']:+,.2f}")

    return "\n".join(lines)


async def tick() -> None:
    usd, bithumb = await asyncio.gather(get_usd_krw(), fetch_bithumb_usdt())
    now_str = datetime.now(SEOUL_TZ).strftime("%Y-%m-%d %H:%M:%S")

    message = build_message(usd, bithumb["price"] if bithumb else None, now_str)
    logging.info(message)
    await telegram_alert(message)


async def main(once: bool) -> None:
    while True:
        try:
            await tick()
        except Exception as exc:  # safeguard loop, log and continue
            logging.exception("Main loop iteration failed: %s", exc)

        if once:
            return

        await asyncio.sleep(SLEEP_INTERVAL)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Bithumb USDT/KRW minus USD/KRW gap alert")
    parser.add_argument("--once", action="store_true", help="run a single tick and exit")
    asyncio.run(main(parser.parse_args().once))
