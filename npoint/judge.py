"""Classify a click-point page from its visible text and final URL."""

CLAIMED = "success"
ALREADY = "already"
ENDED = "ended"
BLOCKED = "blocked"
LOGIN = "login_required"
UNKNOWN = "unknown"
AVAILABLE = "available"  # dry-run: claim button present, not pressed


def judge(url: str, text: str) -> str:
    """Judge a page that was loaded *after* any claim button click."""
    if "nid.naver.com" in url or "login" in url.split("?")[0]:
        return LOGIN
    if "잘못된 접근" in text:
        return BLOCKED
    if "적립 기간이 아닙니다" in text:
        return ENDED
    if "1회만 적립" in text:
        return ALREADY
    if any(k in text for k in ("적립되었습니다", "적립 완료", "적립했어요", "적립됐어요", "적립되었어요")):
        return CLAIMED
    return UNKNOWN


def has_claim_button(text: str) -> bool:
    return "포인트 받기" in text
