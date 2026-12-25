"""Posts the call outcome to the CRM webhook: HMAC-signed, idempotent, retried with backoff."""
import asyncio
import hashlib
import hmac
import json
import logging

import httpx

from app.config import get_settings

log = logging.getLogger("crm")


def sign(body: bytes, secret: str) -> str:
    return hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


async def post_outcome(outcome: dict, attempts: int = 5) -> bool:
    s = get_settings()
    body = json.dumps(outcome, default=str, sort_keys=True).encode()
    headers = {"Content-Type": "application/json", "Idempotency-Key": f"call-outcome:{outcome['call_id']}",
               "X-Signature": sign(body, s.crm_secret)}
    async with httpx.AsyncClient(timeout=5) as c:
        for i in range(attempts):
            try:
                r = await c.post(s.crm_webhook_url, content=body, headers=headers)
                if r.status_code < 300:
                    return True
                if r.status_code < 500 and r.status_code != 429:
                    log.error("crm rejected %s: %s", r.status_code, r.text[:200])
                    return False
            except httpx.HTTPError as e:
                log.warning("crm post failed (%s), retrying", e)
            await asyncio.sleep(0.2 * 2 ** i)
    return False
