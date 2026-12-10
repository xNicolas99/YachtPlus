"""Enforce the originating request's authorization throughout an SSE stream."""
import asyncio
from contextlib import suppress

import anyio
from fastapi import HTTPException
from sse_starlette.sse import EventSourceResponse

from api.auth.auth import auth_check, check_permission, require_session_admin
from api.auth.jwt import get_auth_wrapper
from api.db.database import SessionLocal
from api.utils.access_policy import access_error
from api.utils.security import _resolve_client_ip


CHECK_INTERVAL = 5
MAX_STREAM_SECONDS = 3600


async def _recheck(request, administrator):
    client_ip = _resolve_client_ip(request)
    if await asyncio.to_thread(access_error, request.scope, client_ip):
        return False

    authorize = get_auth_wrapper(request)
    try:
        async with SessionLocal() as db:
            if administrator:
                await require_session_admin(authorize, db)
            else:
                await auth_check(authorize)
                await check_permission("perm_start", authorize, db)
    except HTTPException:
        return False
    return True


async def _authorized_events(request, source, administrator):
    loop = asyncio.get_running_loop()
    deadline = loop.time() + MAX_STREAM_SECONDS
    next_check = loop.time() + CHECK_INTERVAL
    pending = None
    try:
        while loop.time() < deadline:
            if loop.time() >= next_check:
                if not await _recheck(request, administrator):
                    yield {"event": "end", "data": "Stream authorization ended"}
                    return
                next_check = loop.time() + CHECK_INTERVAL
            if pending is None:
                pending = asyncio.create_task(anext(source))
            remaining = max(0, min(deadline, next_check) - loop.time())
            done, _ = await asyncio.wait((pending,), timeout=remaining)
            if done and loop.time() < min(next_check, deadline):
                try:
                    event = pending.result()
                except StopAsyncIteration:
                    return
                pending = None
                yield event
    finally:
        # sse-starlette cancels its task group on disconnect. Shield only
        # cleanup so the Docker response is closed even in that cancel scope.
        with anyio.move_on_after(5, shield=True):
            try:
                if pending is not None:
                    pending.cancel()
                    with suppress(asyncio.CancelledError, StopAsyncIteration):
                        await pending
            finally:
                await source.aclose()


def protected_event_source(request, source, *, administrator=False):
    return EventSourceResponse(_authorized_events(request, source, administrator), send_timeout=15)
