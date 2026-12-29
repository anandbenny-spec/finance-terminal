"""`GET /api/admin/phone-alerts` and `POST /api/admin/phone-alerts` (Brief §8, ideas row 1; Anand, 30 Dec 2026): the admin
switches alerts on or off for the phone they are holding. The messages themselves are sent by the `alerts` workflow
(web/ops/alerts/), never from here.

- **The gate:** `require_admin` on the whole router (signature, expiry, `app_metadata.role = 'admin'`), as every admin route.
- **The store:** the command bar's own (`ft.api.cmdbar.live_store`), calling migration 0062's `api.phone_alerts_admin()` and
  `api.phone_alerts_set(...)` as RPC with the secret key. Until 0062 is on the project these routes answer 503.
- An address is accepted only if the browser gave a complete one; 0062 also refuses any host that isn't a known push service.
- The answer never holds an address: `devices` are SHA-256s, which the page compares with its own phone's.
- `Cache-Control: no-store`. A failing store is a bare 503; the server log gets the failure's class only.
"""
from __future__ import annotations

import json
import re
import sys
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse

from ft.api import cmdbar as cmdbar_api
from ft.api.admin_auth import require_admin
from ft.api.cmdbar_admin import NO_STORE, examples_store
from ft.cmdbar import route as route_mod

MAX_BODY_CHARS = 4_000
MAX_ENDPOINT_CHARS = 2_000
KEY = re.compile(r"[A-Za-z0-9_-]{87}")                   # a P-256 public key: 65 bytes, base64url
AUTH = re.compile(r"[A-Za-z0-9_-]{22}")                  # the device's 16-byte secret


def _answer(call) -> JSONResponse:
    """The state 0062's functions return, its shape checked."""
    try:
        got = call()
    except route_mod.StoreError as e:
        print(f"phone alerts: {e}", file=sys.stderr)                        # the function and status only
        raise HTTPException(status_code=503) from None
    key, devices = (got.get("public_key"), got.get("devices")) if isinstance(got, dict) else (None, None)
    if not isinstance(devices, list) or not all(isinstance(d, str) for d in devices) \
            or not (key is None or isinstance(key, str) and KEY.fullmatch(key)):
        print("phone alerts: unexpected answer", file=sys.stderr)
        raise HTTPException(status_code=503)
    return JSONResponse({"public_key": key, "devices": devices}, headers=NO_STORE)


router = APIRouter(prefix="/api/admin/phone-alerts", dependencies=[Depends(require_admin)])


@router.get("")
def read_state(store: Annotated[cmdbar_api.FunctionStore, Depends(examples_store)]):
    return _answer(lambda: store._rpc("phone_alerts_admin", {}))


@router.post("")
async def switch(request: Request, store: Annotated[cmdbar_api.FunctionStore, Depends(examples_store)]):
    raw = (await request.body()).decode("utf-8", errors="replace")
    try:
        body = json.loads(raw) if len(raw) <= MAX_BODY_CHARS else None
    except ValueError:
        body = None
    if not isinstance(body, dict) or not isinstance(body.get("on"), bool):
        raise HTTPException(status_code=400)
    endpoint, p256dh, auth = body.get("endpoint"), body.get("p256dh"), body.get("auth")
    if not isinstance(endpoint, str) or not endpoint.startswith("https://") or len(endpoint) > MAX_ENDPOINT_CHARS:
        raise HTTPException(status_code=400)
    if body["on"] and not (isinstance(p256dh, str) and KEY.fullmatch(p256dh) and isinstance(auth, str) and AUTH.fullmatch(auth)):
        raise HTTPException(status_code=400)
    keys = {"p_p256dh": p256dh, "p_auth": auth} if body["on"] else {"p_p256dh": None, "p_auth": None}
    return _answer(lambda: store._rpc("phone_alerts_set", {"p_endpoint": endpoint, **keys, "p_on": body["on"]}))
