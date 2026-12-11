"""Find today's Naver Point post on eomisae and extract click-point links."""
import re
from datetime import datetime

import httpx2

LIST_URL = "https://eomisae.co.kr/ec"
LINK_RE = re.compile(r"https://campaign2\.naver\.com/npay/v2/click-point/\?[^\s\"'<>]*eventId=[^\s\"'<>]+")
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/124.0 Safari/537.36"


def extract_links(html: str) -> list[str]:
    """Unique by eventId, keeping the longest URL (link text is often truncated with "...")."""
    best: dict[str, str] = {}
    for m in LINK_RE.findall(html.replace("&amp;", "&")):
        m = m.rstrip(".")
        ev = re.search(r"eventId=([^&]+)", m).group(1)
        if len(m) > len(best.get(ev, "")):
            best[ev] = m
    return list(best.values())


def find_post_url(list_html: str, mmdd: str) -> str | None:
    """mmdd is "MM/DD". Titles may omit zero padding ("12/7")."""
    mm, dd = (str(int(x)) for x in mmdd.split("/"))
    pat = re.compile(
        r'<a[^>]+href="([^"]+)"[^>]*>\s*0?' + mm + r"/0?" + dd + r"\s*네이버\s*포인트", re.S
    )
    m = pat.search(list_html)
    if not m:
        return None
    href = m.group(1)
    return href if href.startswith("http") else "https://eomisae.co.kr" + href


def fetch_today(now: datetime | None = None) -> tuple[str, str | None, list[str]]:
    mmdd = (now or datetime.now()).strftime("%m/%d")
    with httpx2.Client(headers={"User-Agent": UA}, timeout=20, follow_redirects=True) as c:
        post = find_post_url(c.get(LIST_URL).text, mmdd)
        if not post:
            return mmdd, None, []
        return mmdd, post, extract_links(c.get(post).text)
