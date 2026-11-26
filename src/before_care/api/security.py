"""Bound local requests before parsing authenticated application data."""

import json
from collections.abc import Iterable
from dataclasses import dataclass
from uuid import uuid4

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from before_care.api import envelope

READ_METHODS = frozenset({"GET", "HEAD"})
MAX_BODY = 32 * 1024
SECURITY_HEADERS = {
    b"cache-control": b"no-store",
    b"x-content-type-options": b"nosniff",
    b"referrer-policy": b"no-referrer",
    b"cross-origin-resource-policy": b"same-origin",
    b"x-frame-options": b"DENY",
    b"content-security-policy": (
        b"default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; "
        b"form-action 'self'; connect-src 'self'; img-src 'self' data:"
    ),
}


@dataclass(frozen=True)
class LocalAddress:
    port: int = 4310

    def __post_init__(self) -> None:
        if type(self.port) is not int or not 1024 <= self.port <= 65535:
            raise ValueError("invalid local listen port")

    @property
    def host(self) -> bytes:
        return f"127.0.0.1:{self.port}".encode()

    @property
    def origin(self) -> bytes:
        return b"http://" + self.host


def _values(headers: Iterable[tuple[bytes, bytes]], key: bytes) -> list[bytes]:
    return [value for name, value in headers if name.lower() == key]


class LocalBoundary:
    def __init__(self, app: ASGIApp, address: LocalAddress) -> None:
        self.app, self.address = app, address

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "websocket":
            await send({"type": "websocket.close", "code": 1008})
            return
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request_id = uuid4().hex
        response_start: Message | None = None
        body_chunks: list[bytes] = []

        async def protected_send(message: Message) -> None:
            nonlocal response_start
            if message["type"] == "http.response.start":
                combined = [
                    pair for pair in message.get("headers", ()) if pair[0] not in SECURITY_HEADERS
                ]
                message = {
                    **message,
                    "headers": [
                        *combined,
                        *SECURITY_HEADERS.items(),
                        (b"x-request-id", request_id.encode()),
                    ],
                }
                content = _values(combined, b"content-type")
                if envelope.includes(scope["path"]) and content == [b"application/json"]:
                    response_start = message
                    return
            if message["type"] == "http.response.body" and response_start is not None:
                body_chunks.append(message.get("body", b""))
                if message.get("more_body", False):
                    return
                encoded = envelope.encode(
                    json.loads(b"".join(body_chunks)), response_start["status"], request_id
                )
                headers_out = [
                    pair for pair in response_start["headers"] if pair[0] != b"content-length"
                ]
                headers_out.append((b"content-length", str(len(encoded)).encode()))
                await send({**response_start, "headers": headers_out})
                message = {**message, "body": encoded}
            await send(message)

        async def reject(status: int, detail: str) -> None:
            await JSONResponse({"detail": detail}, status)(scope, receive, protected_send)

        headers = scope["headers"]
        if _values(headers, b"host") != [self.address.host]:
            await reject(400, "Invalid local host")
            return
        origin = _values(headers, b"origin")
        unsafe = scope["method"] not in READ_METHODS
        if (unsafe or origin) and origin != [self.address.origin]:
            await reject(403, "Origin denied")
            return
        lengths = _values(headers, b"content-length")
        if lengths and (len(lengths) != 1 or not lengths[0].isdigit() or len(lengths[0]) > 10):
            await reject(400, "Invalid request size")
            return
        if lengths and int(lengths[0]) > MAX_BODY:
            await reject(413, "Request body is too large")
            return
        if not unsafe:
            if lengths and int(lengths[0]):
                await reject(400, "Unexpected request body")
                return
            await self.app(scope, receive, protected_send)
            return
        types = _values(headers, b"content-type")
        if types and (len(types) != 1 or types[0].split(b";", 1)[0].strip() != b"application/json"):
            await reject(415, "Only JSON is supported")
            return

        body = bytearray()
        while True:
            chunk = await receive()
            if chunk["type"] == "http.disconnect":
                return
            body.extend(chunk.get("body", b""))
            if len(body) > MAX_BODY:
                await reject(413, "Request body is too large")
                return
            if not chunk.get("more_body", False):
                break
        if body and not types:
            await reject(415, "Only JSON is supported")
            return
        sent = False

        async def buffered() -> Message:
            nonlocal sent
            if sent:
                return await receive()
            sent = True
            return {"type": "http.request", "body": bytes(body), "more_body": False}

        await self.app(scope, buffered, protected_send)
