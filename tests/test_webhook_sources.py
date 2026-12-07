from npoint.sources import extract_links
from npoint.webhook import sign


def test_sign_is_stable():
    assert sign("s", "1", b"{}") == sign("s", "1", b"{}")
    assert sign("s", "1", b"{}") != sign("s", "2", b"{}")

def test_extract_links_dedup_and_skip_purchase():
    html = ('<a href="https://campaign2.naver.com/npay/v2/click-point/?eventId=A&amp;x=1">a</a>'
            '<a href="https://campaign2.naver.com/npay/v2/click-point/?eventId=A&x=1">a</a>'
            '<a href="https://ofw.adison.co/x">buy</a>')
    assert extract_links(html) == ["https://campaign2.naver.com/npay/v2/click-point/?eventId=A&x=1"]


def test_find_post_url_unpadded():
    from npoint.sources import find_post_url
    html = '<a href="/214761048" class="title">12/7 네이버포인트</a><a href="/1">11/22 네이버포인트</a>'
    assert find_post_url(html, "12/07") == "https://eomisae.co.kr/214761048"
    assert find_post_url(html, "12/08") is None


def test_extract_links_prefers_untruncated():
    base = "https://campaign2.naver.com/npay/v2/click-point/?eventId=A"
    html = f'<a href="{base}&request_id=1&aot_source=x">{base}&request_id=1&aot_so...</a>'
    assert extract_links(html) == [f"{base}&request_id=1&aot_source=x"]
