import logging
import subprocess
import sys
import threading
import time
from datetime import datetime
from zoneinfo import ZoneInfo

from . import clicker, sources, webhook
from .config import Config
from .store import Store

KST = ZoneInfo("Asia/Seoul")
log = logging.getLogger("npoint")
LOGIN_TIMEOUT = 15 * 60


def now_kst() -> datetime:
    return datetime.now(KST)


class Runner:
    """Owns the single Chrome profile. Only one of run / login / check at a time."""

    def __init__(self, store: Store):
        self.store = store
        self.lock = threading.Lock()
        self.mode = "idle"  # idle | running | checking | login
        self.progress: list[dict] = []
        self.current: dict | None = None
        self.login_started = 0.0
        self._procs: list[subprocess.Popen] = []

    @property
    def cfg(self) -> Config:
        return Config.load()

    # ---- run -------------------------------------------------------------
    def start_run(self, dry_run: bool, trigger: str) -> bool:
        if not self.lock.acquire(blocking=False):
            return False
        self.mode, self.progress = "running", []
        self.current = {"dry_run": dry_run, "trigger": trigger, "started": now_kst().isoformat(timespec="seconds")}
        threading.Thread(target=self._run, args=(dry_run, trigger), daemon=True).start()
        return True

    def _run(self, dry_run: bool, trigger: str) -> None:
        try:
            self._run_inner(dry_run, trigger)
        except Exception as e:  # never leave the lock held
            log.exception("실행 중 처리되지 않은 오류: %s", e)
        finally:
            self.mode, self.current = "idle", None
            self.lock.release()

    def _run_inner(self, dry_run: bool, trigger: str) -> None:
        started = now_kst().isoformat(timespec="seconds")
        tag = now_kst().strftime("%m%d-%H%M%S")
        cfg = self.cfg
        date = now_kst().strftime("%m/%d")
        log.info("=== 실행 시작 (%s%s) ===", "자동" if trigger == "schedule" else "수동", ", dry-run" if dry_run else "")
        try:
            date, post, links = sources.fetch_today(now_kst())
            log.info("어미새 글: %s, 링크 %d개", post or "없음", len(links))
            summary = {"date": date, "post": post}
            if not links:
                summary.update(total=0, success=0, already=0, ended=0, blocked=0, unknown=0, available=0,
                               login_required=False, points=None, dry_run=dry_run,
                               no_post=post is None, details=[])
            else:
                self.current["total"] = len(links)
                summary.update(clicker.run(cfg, links, dry_run, self.progress.append, run_tag=tag))
            if summary["login_required"]:
                self.store.set("session", {"ok": False, "at": started})
            elif summary["total"]:
                self.store.set("session", {"ok": True, "at": started})
        except Exception as e:
            log.exception("실행 실패: %s", e)
            summary = {"date": date, "error": str(e), "total": 0, "success": 0, "already": 0,
                       "ended": 0, "blocked": 0, "unknown": 0, "available": 0, "login_required": False,
                       "points": None, "dry_run": dry_run, "details": []}
        log.info("=== 실행 끝: 성공 %s, 이미 %s, 종료 %s, 차단 %s, ? %s, 포인트 %s%s ===", summary.get("success"),
                 summary.get("already"), summary.get("ended"), summary.get("blocked"), summary.get("unknown"),
                 summary.get("points"), ", 로그인 필요" if summary.get("login_required") else "")
        run_id = self.store.add_run(started, now_kst().isoformat(timespec="seconds"), trigger, dry_run,
                                    summary["date"], summary, "pending" if (not dry_run and cfg.webhook_url) else "skipped")
        if not dry_run and cfg.webhook_url:
            self.store.set_webhook(run_id, self.send_webhook(summary, trigger))
        elif not dry_run:
            log.info("웹훅 URL이 없어 전송하지 않음")

    def send_webhook(self, summary: dict, trigger: str, key: str | None = None) -> str:
        cfg = self.cfg
        payload = {k: v for k, v in summary.items() if k != "details"}
        payload["trigger"] = trigger
        d = summary["date"].replace("/", "")
        key = key or (f"npoint-{d}" if trigger == "schedule" else f"npoint-{d}-{int(time.time())}")
        ok = webhook.send(cfg.webhook_url, cfg.webhook_secret, payload, cfg.data_dir, key=key)
        log.info("웹훅 전송: %s", "ok" if ok else "failed")
        return "ok" if ok else "failed"

    # ---- session check -----------------------------------------------------
    def start_check(self) -> bool:
        if not self.lock.acquire(blocking=False):
            return False
        self.mode = "checking"
        threading.Thread(target=self._check, daemon=True).start()
        return True

    def _check(self) -> None:
        try:
            ok = clicker.check_session(self.cfg)
            log.info("세션 확인: %s", "로그인됨" if ok else "로그인 필요")
            self.store.set("session", {"ok": ok, "at": now_kst().isoformat(timespec="seconds")})
        except Exception as e:
            self.store.set("session", {"ok": None, "error": str(e), "at": now_kst().isoformat(timespec="seconds")})
        finally:
            self.mode = "idle"
            self.lock.release()

    # ---- interactive login (noVNC) ----------------------------------------
    def start_login(self) -> bool:
        if not self.lock.acquire(blocking=False):
            return False
        env = {"DISPLAY": ":99", "PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": "/root",
               "NPOINT_DATA_DIR": str(self.cfg.data_dir), "NPOINT_PROFILE_DIR": str(self.cfg.profile_dir)}
        self._procs = [
            subprocess.Popen(["x11vnc", "-display", ":99", "-localhost", "-nopw", "-forever",
                              "-quiet", "-rfbport", "5900"], env=env),
            subprocess.Popen([sys.executable, "-m", "npoint.loginproc"], env=env,
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True),
        ]
        self.mode, self.login_started = "login", time.time()
        log.info("로그인 모드 시작")
        return True

    def stop_login(self) -> bool:
        if self.mode != "login":
            return False
        for p in reversed(self._procs):
            p.terminate()
        for p in self._procs:
            try:
                out, _ = p.communicate(timeout=15)
            except subprocess.TimeoutExpired:
                p.kill()
                out, _ = p.communicate()
            for line in (out or "").splitlines():
                if line.strip():
                    log.info("로그인 창: %s", line.strip()[:300])
        self._procs = []
        log.info("로그인 모드 종료")
        self.mode = "checking"
        threading.Thread(target=self._check_after_login, daemon=True).start()
        return True

    def type_text(self, text: str) -> bool:
        """Put text on the X clipboard and press Ctrl+V in the focused remote field (handles Korean)."""
        if self.mode != "login" or not text or len(text) > 500:
            return False
        env = {"DISPLAY": ":99", "PATH": "/usr/local/bin:/usr/bin:/bin"}
        subprocess.run(["xclip", "-selection", "clipboard", "-i"], input=text.encode(), env=env,
                       timeout=5, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        subprocess.run(["xdotool", "key", "--clearmodifiers", "ctrl+v"], env=env, timeout=5)
        return True

    def _check_after_login(self) -> None:
        self._check()  # releases the lock

    # ---- scheduler ---------------------------------------------------------
    def tick(self) -> None:
        if self.mode == "login" and time.time() - self.login_started > LOGIN_TIMEOUT:
            self.stop_login()
            return
        cfg = self.cfg
        if not cfg.schedule_enabled or self.mode != "idle":
            return
        now = now_kst()
        hh, mm = (int(x) for x in cfg.run_time.split(":"))
        due = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
        today = now.strftime("%m/%d")
        # catch up if the service was down at run time, but only within 6 hours
        if due <= now <= due.replace(hour=min(hh + 6, 23)) and not self.store.has_real_run(today):
            self.start_run(False, "schedule")

    def scheduler_loop(self) -> None:
        while True:
            try:
                self.tick()
            except Exception as e:
                log.exception("스케줄러 오류: %s", e)
            time.sleep(30)
