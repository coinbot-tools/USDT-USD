"""Vercel serverless function serving the USD/KRW leg of the dashboard. Served at /api.

Only the FX leg lives here. The browser subscribes to Bithumb's public websocket for
USDT directly and does the subtraction itself, so this is called once every 30s per
edge cache window rather than on every tick.

Naver is the reason this function exists at all: 빗썸·Pyth·KB all send
Access-Control-Allow-Origin: *, but 하나은행's quote via Naver does not, so it cannot be
fetched from a browser.

The filename matters. Vercel only looks for a Python entrypoint in app/index/server/
main/wsgi/asgi.py, at the root or inside src/, app/ or api/. As api/fx.py this failed to
deploy with "No python entrypoint found in default locations" even though the build log
listed it as a candidate, so do not rename it back to something descriptive.
"""
import asyncio
import json
import os
import sys
from http.server import BaseHTTPRequestHandler

# The function runs from api/, so the repo root has to be on the path before
# config/fx_packages can be imported. Python bundles include every reachable project
# file by default, so those ship without any vercel.json entry.
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fx_packages.usd_krw import get_usd_krw  # noqa: E402


def _payload():
    # cross_check=False: the Yahoo throttle lives in module state that does not survive
    # between invocations here. See get_usd_krw's docstring.
    usd = asyncio.run(get_usd_krw(cross_check=False))

    if usd is None:
        return 503, {"error": "no USD/KRW source available"}

    return 200, {
        "rate": usd["rate"],
        "source": usd["source"],
        "stale": usd["stale"],
        "note": usd["note"],
        "at": usd["at"].isoformat(),
    }


class handler(BaseHTTPRequestHandler):
    def do_GET(self):
        try:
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
