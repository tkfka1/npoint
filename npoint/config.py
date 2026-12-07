import json
import os
from dataclasses import dataclass, replace
from pathlib import Path


@dataclass(frozen=True)
class Config:
    webhook_url: str
    webhook_secret: str
    profile_dir: Path
    data_dir: Path
    delay_min: float
    delay_max: float
    run_time: str = "08:05"
    schedule_enabled: bool = True
    web_token: str = ""
    web_host: str = "0.0.0.0"
    web_port: int = 8740

    @classmethod
    def from_env(cls) -> "Config":
        data_dir = Path(os.getenv("NPOINT_DATA_DIR", "./data"))
        return cls(
            webhook_url=os.getenv("NPOINT_WEBHOOK_URL", ""),
            webhook_secret=os.getenv("NPOINT_WEBHOOK_SECRET", ""),
            profile_dir=Path(os.getenv("NPOINT_PROFILE_DIR", str(data_dir / "profile"))),
            data_dir=data_dir,
            delay_min=float(os.getenv("NPOINT_DELAY_MIN", "2")),
            delay_max=float(os.getenv("NPOINT_DELAY_MAX", "5")),
            run_time=os.getenv("NPOINT_RUN_TIME", "08:05"),
            web_token=os.getenv("NPOINT_WEB_TOKEN", ""),
            web_host=os.getenv("NPOINT_WEB_HOST", "0.0.0.0"),
            web_port=int(os.getenv("NPOINT_WEB_PORT", "8740")),
        )

    @classmethod
    def load(cls) -> "Config":
        """Env defaults, overridden by values saved from the web settings page."""
        cfg = cls.from_env()
        f = cfg.data_dir / "settings.json"
        if f.exists():
            s = json.loads(f.read_text())
            allowed = {k: s[k] for k in ("webhook_url", "webhook_secret", "run_time", "schedule_enabled") if k in s}
            cfg = replace(cfg, **allowed)
        return cfg


def save_settings(data_dir: Path, patch: dict) -> None:
    data_dir.mkdir(parents=True, exist_ok=True)
    f = data_dir / "settings.json"
    cur = json.loads(f.read_text()) if f.exists() else {}
    cur.update(patch)
    f.write_text(json.dumps(cur, ensure_ascii=False))
    f.chmod(0o600)
