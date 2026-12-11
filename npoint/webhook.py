import hashlib
import hmac
import json
import logging
import re
import time
from pathlib import Path

import httpx2

log = logging.getLogger("npoint")


def sign(secret: str, timestamp: str, body: bytes) -> str:
    msg = timestamp.encode() + b"." + body
    return hmac.new(secret.encode(), msg, hashlib.sha256).hexdigest()


def send(url: str, secret: str, payload: dict, fallback_dir: Path, retries: int = 4,
         key: str | None = None) -> bool:
    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode()
    key = re.sub(r"[^A-Za-z0-9_.-]", "", key or f"npoint-{payload.get('date', '')}")
    for attempt in range(retries):
        ts = str(int(time.time()))
        headers = {
            "Content-Type": "application/json",
            "X-Timestamp": ts,
            "X-Signature": sign(secret, ts, body),
            "Idempotency-Key": key,
            # Receivers like Cursor automations authenticate with a bearer key;
            # HMAC headers stay for receivers that verify signatures.
            "Authorization": f"Bearer {secret}",
        }
        try:
            r = httpx2.post(url, content=body, headers=headers, timeout=15)
            if r.status_code < 300:
                return True
            log.warning("웹훅 응답 %d (시도 %d): %s", r.status_code, attempt + 1, r.text[:200])
            if 400 <= r.status_code < 500 and r.status_code != 429:
                break  # client error: retrying will not help
        except httpx2.HTTPError as e:
            log.warning("웹훅 오류 (시도 %d): %s", attempt + 1, e)
        if attempt < retries - 1:
            time.sleep(2 ** attempt)
    try:
        fallback_dir.mkdir(parents=True, exist_ok=True)
        (fallback_dir / f"unsent-{key}.json").write_bytes(body)
    except OSError as e:
        log.warning("미전송 결과 저장 실패: %s", e)
    return False
