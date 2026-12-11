import contextlib
import json
import sqlite3
from pathlib import Path


class Store:
    def __init__(self, data_dir: Path):
        data_dir.mkdir(parents=True, exist_ok=True)
        self.path = data_dir / "npoint.db"
        with self._c() as c:
            c.execute("""CREATE TABLE IF NOT EXISTS runs(
                id INTEGER PRIMARY KEY AUTOINCREMENT, started TEXT, finished TEXT,
                trigger TEXT, dry_run INTEGER, date TEXT, summary TEXT, webhook TEXT)""")
            c.execute("CREATE TABLE IF NOT EXISTS kv(k TEXT PRIMARY KEY, v TEXT)")

    @contextlib.contextmanager
    def _c(self):
        """One short-lived connection: commit on success, roll back on error, always close."""
        c = sqlite3.connect(self.path)
        c.row_factory = sqlite3.Row
        try:
            with c:
                yield c
        finally:
            c.close()

    def add_run(self, started, finished, trigger, dry_run, date, summary, webhook) -> int:
        with self._c() as c:
            cur = c.execute(
                "INSERT INTO runs(started,finished,trigger,dry_run,date,summary,webhook) VALUES(?,?,?,?,?,?,?)",
                (started, finished, trigger, int(dry_run), date, json.dumps(summary, ensure_ascii=False), webhook))
            return cur.lastrowid

    def set_webhook(self, run_id: int, status: str) -> None:
        with self._c() as c:
            c.execute("UPDATE runs SET webhook=? WHERE id=?", (status, run_id))

    def get_run(self, run_id: int) -> dict | None:
        with self._c() as c:
            r = c.execute("SELECT * FROM runs WHERE id=?", (run_id,)).fetchone()
        return {**dict(r), "summary": json.loads(r["summary"])} if r else None

    def runs(self, limit=30) -> list[dict]:
        with self._c() as c:
            rows = c.execute("SELECT * FROM runs ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return [{**dict(r), "summary": json.loads(r["summary"])} for r in rows]

    def has_real_run(self, date: str) -> bool:
        with self._c() as c:
            return c.execute("SELECT 1 FROM runs WHERE date=? AND dry_run=0 LIMIT 1", (date,)).fetchone() is not None

    def get(self, k, default=None):
        with self._c() as c:
            r = c.execute("SELECT v FROM kv WHERE k=?", (k,)).fetchone()
        return json.loads(r["v"]) if r else default

    def set(self, k, v) -> None:
        with self._c() as c:
            c.execute("INSERT OR REPLACE INTO kv(k,v) VALUES(?,?)", (k, json.dumps(v)))
