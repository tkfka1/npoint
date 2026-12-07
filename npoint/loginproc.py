"""Open a visible Chrome on the persistent profile and wait until SIGTERM."""
import signal
import time

from playwright.sync_api import sync_playwright

from .clicker import _launch
from .config import Config

stop = False


def _term(*_):
    global stop
    stop = True


def main() -> None:
    signal.signal(signal.SIGTERM, _term)
    signal.signal(signal.SIGINT, _term)
    cfg = Config.load()
    with sync_playwright() as p:
        ctx = _launch(p, cfg)
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        page.goto("https://nid.naver.com/nidlogin.login")
        try:
            while not stop:
                page.wait_for_timeout(500)
        except Exception:
            pass
        try:
            # Session-only cookies (e.g. login without "stay signed in") die when Chrome
            # closes. Give them an expiry so the profile keeps them for later runs.
            fix = [dict(c, expires=int(time.time()) + 30 * 86400)
                   for c in ctx.cookies() if c.get("expires", -1) == -1 and "naver" in c["domain"]]
            if fix:
                ctx.add_cookies(fix)
            print("네이버 쿠키:", sorted({c["name"] for c in ctx.cookies() if "naver" in c["domain"]}), flush=True)
        except Exception as e:
            print("cookie persist failed:", e, flush=True)
        try:
            ctx.close()
        except Exception:
            pass


if __name__ == "__main__":
    main()
