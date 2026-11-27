"""Vercel serverless function serving the USD/KRW leg of the dashboard. Served at /api.

Only the FX leg lives here. The browser subscribes to Bithumb's public websocket for
USDT directly and does the subtraction itself, so this is called once every 30s per
edge cache window rather than on every tick.

Naver is the reason this function exists at all: 빗썸·KB send
Access-Control-Allow-Origin: *, but 하나은행's quote via Naver does not, so it cannot be
fetched from a browser. Yahoo took over Pyth's slot here when Hermes went behind an API
key, and it is fetched server-side too — partly for the same reason, partly because its
rate-limit throttle only works if the calls come from one place.

The filename matters. Vercel only looks for a Python entrypoint in app/index/server/
main/wsgi/asgi.py, at the root or inside src/, app/ or api/. As api/fx.py this failed to
deploy with "No python entrypoint found in default locations" even though the build log
listed it as a candidate, so do not rename it back to something descriptive.
"""
import asyncio
import json
import os
import sys
import time
from http.server import BaseHTTPRequestHandler

# The function runs from api/, so the repo root has to be on the path before
# config/fx_packages can be imported. Python bundles include every reachable project
# file by default, so those ship without any vercel.json entry.
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fx_packages.usd_krw import get_all_usd_krw  # noqa: E402


async def _probe_yahoo():
    """TEMPORARY. Report what Yahoo actually answers from inside the function.

    /api showed Yahoo absent on every production call while the identical code served it
    fine locally, and the three candidate causes (429, a datacenter-IP block, or the 5s
    client timeout) need different fixes. The resolver only ever sees None, so this
    reaches past it to the raw response. Remove once the cause is known.
    """
    import aiohttp
    from fx_packages.yahoo_fx import URL, HEADERS

    out = {"url": URL}
    start = time.monotonic()
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(
                URL, headers=HEADERS, timeout=aiohttp.ClientTimeout(total=15)
            ) as response:
                body = await response.text()
                out["status"] = response.status
                out["body_head"] = body[:300]
                out["retry_after"] = response.headers.get("Retry-After")
                out["server"] = response.headers.get("Server")
    except Exception as exc:
        out["exception"] = f"{type(exc).__name__}: {exc}"
    out["elapsed_s"] = round(time.monotonic() - start, 2)
    # 15s here vs the 5s the resolver uses: if this succeeds slowly, the timeout is the
    # cause; if it fails fast with a status, the status is.
    out["resolver_timeout_s"] = 5
    return out


def _payload():
    # get_all_usd_krw rather than get_usd_krw: the page shows 하나은행, KB and Yahoo side
    # by side, and it already serialises `at`.
    usd = asyncio.run(get_all_usd_krw())

    if usd["adopted"] is None:
        return 503, {"error": "no USD/KRW source available"}

    return 200, usd


class handler(BaseHTTPRequestHandler):
    def do_GET(self):
        try:
            if "debug=yahoo" in self.path:  # TEMPORARY, see _probe_yahoo
                status, body = 200, asyncio.run(_probe_yahoo())
            else:
                status, body = _payload()
        except Exception as exc:  # never 500 with a stack trace at the browser
            status, body = 503, {"error": f"{type(exc).__name__}: {exc}"}

        raw = json.dumps(body, ensure_ascii=False).encode("utf-8")

        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        # Let the edge absorb the polling so upstream load does not scale with viewers.
        self.send_header("Cache-Control", "s-maxage=20, stale-while-revalidate=60")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, *args):
        pass
