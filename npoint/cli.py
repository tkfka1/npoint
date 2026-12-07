import argparse
import json
import sys
from pathlib import Path

from . import clicker, sources, webhook
from .config import Config


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="npoint")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="링크 수집 → 클릭 → 웹훅 전송")
    r.add_argument("--dry-run", action="store_true", help="버튼을 누르지 않고 판정만")
    r.add_argument("--links-file", help="링크 목록 파일(한 줄에 하나). 지정하면 수집 생략")
    r.add_argument("--no-webhook", action="store_true")
    sub.add_parser("login", help="영구 프로필에 수동 로그인")
    sub.add_parser("serve", help="웹 서비스 실행")
    l = sub.add_parser("links", help="오늘 링크만 출력")
    l.add_argument("--links-file", default=None)
    a = ap.parse_args(argv)
    cfg = Config.load()

    if a.cmd == "serve":
        from .web import serve
        serve()
        return 0

    if a.cmd == "login":
        from . import loginproc
        loginproc.main()
        return 0

    if getattr(a, "links_file", None):
        from datetime import datetime
        date, post = datetime.now().strftime("%m/%d"), None
        links = [l.strip() for l in Path(a.links_file).read_text().splitlines() if l.strip()]
    else:
        date, post, links = sources.fetch_today()

    if a.cmd == "links":
        print("\n".join(links))
        return 0

    summary = {"date": date, "post": post}
    if not links:
        summary.update(total=0, success=0, already=0, ended=0, blocked=0, unknown=0,
                       login_required=False, points=None, dry_run=getattr(a, "dry_run", False), no_post=post is None)
    else:
        summary.update({k: v for k, v in clicker.run(cfg, links, getattr(a, "dry_run", False)).items() if k != "details"})
    print(json.dumps(summary, ensure_ascii=False))
    if cfg.webhook_url and not a.no_webhook:
        if not webhook.send(cfg.webhook_url, cfg.webhook_secret, summary, cfg.data_dir):
            print("webhook 전송 실패, data/에 저장함", file=sys.stderr)
            return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
