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


def test_send_posts_signed_json(tmp_path):
    import http.server
    import json
    import threading

    from npoint.webhook import send

    got = {}

    class H(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            got["headers"] = dict(self.headers)
            got["body"] = self.rfile.read(int(self.headers["Content-Length"]))
            self.send_response(204)
            self.end_headers()

        def log_message(self, *a):
            pass

    srv = http.server.HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.handle_request, daemon=True).start()
    ok = send(f"http://127.0.0.1:{srv.server_port}/hook", "s3cret", {"date": "12/11", "points": 68},
              tmp_path, key="npoint-1211")
    srv.server_close()
    assert ok
    h = got["headers"]
    assert h["Authorization"] == "Bearer s3cret"
    assert h["Idempotency-Key"] == "npoint-1211"
    assert h["X-Signature"] == sign("s3cret", h["X-Timestamp"], got["body"])
    assert json.loads(got["body"]) == {"date": "12/11", "points": 68}


def test_send_gives_up_on_4xx_and_saves(tmp_path):
    import http.server
    import threading

    from npoint.webhook import send

    hits = []

    class H(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            hits.append(1)
            self.send_response(401)
            self.end_headers()

        def log_message(self, *a):
            pass

    srv = http.server.HTTPServer(("127.0.0.1", 0), H)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    ok = send(f"http://127.0.0.1:{srv.server_port}/", "k", {"date": "12/11"}, tmp_path, key="npoint-x")
    srv.shutdown()
    srv.server_close()
    assert not ok and len(hits) == 1
    assert (tmp_path / "unsent-npoint-x.json").exists()
