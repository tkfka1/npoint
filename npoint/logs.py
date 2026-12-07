"""App log: rotating file + in-memory ring buffer for the web UI."""
import collections
import logging
import logging.handlers
from pathlib import Path

RING: collections.deque = collections.deque(maxlen=2000)
_seq = 0


class _RingHandler(logging.Handler):
    def emit(self, record):
        global _seq
        _seq += 1
        RING.append({"seq": _seq, "t": self.formatter.formatTime(record, "%m-%d %H:%M:%S"),
                     "level": record.levelname, "msg": record.getMessage()})


def setup(data_dir: Path) -> logging.Logger:
    log = logging.getLogger("npoint")
    if log.handlers:
        return log
    log.setLevel(logging.INFO)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(message)s")
    (data_dir / "logs").mkdir(parents=True, exist_ok=True)
    fh = logging.handlers.RotatingFileHandler(data_dir / "logs" / "npoint.log", maxBytes=2_000_000,
                                              backupCount=5, encoding="utf-8")
    fh.setFormatter(fmt)
    rh = _RingHandler()
    rh.setFormatter(fmt)
    sh = logging.StreamHandler()
    sh.setFormatter(fmt)
    for h in (fh, rh, sh):
        log.addHandler(h)
    return log


def since(seq: int) -> list[dict]:
    return [r for r in RING if r["seq"] > seq]


def tail_file(data_dir: Path, n: int = 1000) -> str:
    f = data_dir / "logs" / "npoint.log"
    if not f.exists():
        return ""
    return "\n".join(f.read_text(encoding="utf-8", errors="replace").splitlines()[-n:])
