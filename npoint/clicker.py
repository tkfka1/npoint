import logging
import random
import re
import time
from datetime import datetime
from typing import Callable, Optional

from playwright.sync_api import sync_playwright

from . import judge as J
from .config import Config

SESSION_PROBE = "https://new-m.pay.naver.com/"  # redirects to nid.naver.com when logged out


MOBILE_UA = ("Mozilla/5.0 (Linux; Android 14; SM-S921N) AppleWebKit/537.36 "
             "(KHTML, like Gecko) Chrome/131.0.0.0 Mobile Safari/537.36")
log = logging.getLogger("npoint")
STAY_SECONDS = 6  # page says "3초 이상 머물러야"; keep a margin


def _launch(p, cfg: Config, mobile: bool = False):
    cfg.profile_dir.mkdir(parents=True, exist_ok=True)
    # Headed Chrome; the display comes from Xvfb (DISPLAY), not headless mode.
    # Click-point pages answer desktop browsers with "잘못된 접근", so runs use mobile emulation.
    kw = dict(user_agent=MOBILE_UA, viewport={"width": 412, "height": 900}, is_mobile=True,
              has_touch=True, device_scale_factor=2.625) if mobile else dict(
              viewport={"width": 1240, "height": 860})
    return p.chromium.launch_persistent_context(
        str(cfg.profile_dir), channel="chrome", headless=False, locale="ko-KR", **kw)


def _claim(ctx, page) -> str:
    """Press 포인트 받기, stay on the next page, then come back to the event page.
    Returns the URL that was visited after the click."""
    event_url = page.url
    btn = page.get_by_text("포인트 받기").first
    try:
        with ctx.expect_page(timeout=4000) as new:
            btn.click()
        target = new.value
    except Exception:  # no popup: same-tab navigation
        target = page
    try:
        target.wait_for_load_state("domcontentloaded", timeout=20000)
    except Exception:
        pass
    visited = target.url
    log.info("  클릭 후 %s: %s", "새 탭" if target is not page else "같은 탭", visited[:120])
    target.wait_for_timeout(STAY_SECONDS * 1000)
    if target is not page:
        target.close()
    page.goto(event_url, wait_until="networkidle", timeout=30000)
    return visited


def check_session(cfg: Config) -> bool:
    with sync_playwright() as p:
        ctx = _launch(p, cfg)
        page = ctx.new_page()
        page.goto(SESSION_PROBE, wait_until="domcontentloaded", timeout=30000)
        page.wait_for_timeout(1500)
        names = {c["name"] for c in ctx.cookies("https://www.naver.com")}
        ok = "nid.naver.com" not in page.url and "NID_AUT" in names and "NID_SES" in names
        ctx.close()
    return ok


HISTORY_URL = "https://new-m.pay.naver.com/pointshistory/list?category=all"


def parse_history(text: str, mmdd: str, since_hhmm: str) -> dict:
    """Sum today's 이벤트적립 entries at or after since_hhmm from the point history page text."""
    flat = " ".join(text.split())
    bal = re.search(r"내 포인트 ([\d,]+)원", flat)
    m, d = mmdd.split("/")
    start = flat.find(f"날짜 {m}.{d}")
    total = count = 0
    if start >= 0:
        end = flat.find("날짜 ", start + 5)
        block = flat[start:end if end > 0 else None]
        for amt, hhmm in re.findall(r"\+([\d,]+)원 시간 (\d\d:\d\d) 이벤트적립", block):
            if hhmm >= since_hhmm:
                total += int(amt.replace(",", ""))
                count += 1
    return {"earned": total, "entries": count,
            "balance": int(bal.group(1).replace(",", "")) if bal else None}


def read_history(ctx, mmdd: str, since_hhmm: str, expect: int = 0) -> dict | None:
    """Read today's earnings from the point history page.

    The page keeps background requests open, so "networkidle" can time out. Wait for
    today's date header instead, and retry until at least `expect` entries show up
    (new entries can appear a few seconds after the claim). Returns None, not 0,
    when today's entries cannot be read, so callers never report a wrong 0원.
    """
    m, d = mmdd.split("/")
    marker = f"날짜 {m}.{d}"
    page = ctx.new_page()
    last = None
    try:
        for attempt in (1, 2, 3):
            try:
                page.goto(HISTORY_URL, wait_until="domcontentloaded", timeout=30000)
                try:
                    page.wait_for_function(
                        "m => document.body && document.body.innerText.replace(/\\s+/g, ' ').includes(m)",
                        arg=marker, timeout=20000)
                except Exception:
                    log.warning("포인트 내역에 오늘(%s) 항목이 안 보임 (시도 %d)", marker, attempt)
                    continue
                page.wait_for_timeout(1500)
                last = parse_history(page.inner_text("body"), mmdd, since_hhmm)
                if last["entries"] >= expect:
                    return last
                log.info("포인트 내역 %d건, 기대 %d건. 다시 읽음 (시도 %d)", last["entries"], expect, attempt)
                page.wait_for_timeout(5000)
            except Exception as e:
                log.warning("포인트 내역 읽기 실패 (시도 %d): %s", attempt, e)
        if last:
            log.warning("포인트 내역 건수가 적립 건수와 다름: %d/%d", last["entries"], expect)
        return last
    finally:
        page.close()


def _snip(text: str, n: int = 120) -> str:
    return " ".join(text.split())[:n]


def run(cfg: Config, links: list[str], dry_run: bool = False,
        on_progress: Optional[Callable[[dict], None]] = None, run_tag: str = "") -> dict:
    started_hhmm = datetime.now().strftime("%H:%M")
    counts = {J.CLAIMED: 0, J.ALREADY: 0, J.ENDED: 0, J.BLOCKED: 0, J.UNKNOWN: 0, J.AVAILABLE: 0}
    details, login_required = [], False
    shots = cfg.data_dir / "shots"
    with sync_playwright() as p:
        ctx = _launch(p, cfg, mobile=True)
        page = ctx.new_page()
        for i, url in enumerate(links):
            ev = url.split("eventId=")[-1].split("&")[0]
            log.info("[%d/%d] %s 열기", i + 1, len(links), ev)
            try:
                page.goto(url, wait_until="networkidle", timeout=30000)
                text = page.inner_text("body")
                log.info("  화면: %s", _snip(text))
                # Safety: only ever press a button on the Naver click-point page itself.
                on_event_page = page.url.startswith("https://campaign2.naver.com/npay/v2/click-point/")
                pending = on_event_page and J.has_claim_button(text)
                if pending and dry_run:
                    result = J.AVAILABLE
                else:
                    if pending:
                        _claim(ctx, page)
                        page.wait_for_timeout(1500)
                        text = page.inner_text("body")
                        log.info("  복귀 후 화면: %s", _snip(text))
                    result = J.judge(page.url, text)
                    # Before: 포인트 받기. After the visit the page says "1회만 적립" → we just got it.
                    if pending and (result == J.ALREADY or
                                    (result == J.UNKNOWN and not J.has_claim_button(text))):
                        result = J.CLAIMED
                d_text = text[:300]
            except Exception as e:  # one bad page must not kill the run
                result, text = J.UNKNOWN, f"error: {e}"
                log.warning("  오류: %s", e)
                d_text = text[:300]
            log.info("  → %s", result)
            if result == J.LOGIN:
                login_required = True
                log.warning("로그인이 끊겼습니다. 실행을 멈춥니다.")
                break
            shot = None
            if result in (J.UNKNOWN, J.BLOCKED) or (result == J.CLAIMED and not dry_run):
                shots.mkdir(parents=True, exist_ok=True)
                shot = f"{run_tag or int(time.time())}-{i:02d}-{result}.png"
                try:
                    page.screenshot(path=str(shots / shot))
                except Exception:
                    shot = None
            counts[result] += 1
            d = {"i": i, "event": ev, "result": result}
            if shot:
                d["shot"] = shot
            if result in (J.UNKNOWN, J.CLAIMED):
                d["text"] = d_text
            details.append(d)
            if on_progress:
                on_progress(d)
            if i < len(links) - 1:
                time.sleep(random.uniform(cfg.delay_min, cfg.delay_max))
        history = None
        if not dry_run and counts[J.CLAIMED] and not login_required:
            history = read_history(ctx, datetime.now().strftime("%m/%d"), started_hhmm, expect=counts[J.CLAIMED])
            if history:
                log.info("포인트 내역: 이번 실행 +%d원 (%d건), 잔액 %s원",
                         history["earned"], history["entries"], history["balance"])
        ctx.close()
    return {
        "total": len(links), "success": counts[J.CLAIMED], "already": counts[J.ALREADY],
        "ended": counts[J.ENDED], "blocked": counts[J.BLOCKED], "unknown": counts[J.UNKNOWN],
        "available": counts[J.AVAILABLE],
        "login_required": login_required, "points": history["earned"] if history else (0 if not dry_run and not counts[J.CLAIMED] else None),
        "points_entries": history["entries"] if history else None,
        "balance": history["balance"] if history else None, "dry_run": dry_run, "details": details,
    }
