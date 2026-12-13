"""S2: a small client of the approval screen.

The test guard (``tests/conftest.py``) allows no network socket, so a request goes over
a socket pair to ``ApprovalWeb.serve_connection`` (the screen's own request handler).
``loopback_request`` uses a real socket to the screen's loopback address: only R12, under
its own fixture that allows this machine's addresses only.

``approve_on`` plays the owner's phone: it reads the challenge and the text's SHA-256 the
page showed, has the Fake device sign the challenge, and posts the device's answer.
"""

from __future__ import annotations

import http.client
import json
import re
import socket
import threading
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode

from agent_core_harness.web import ApprovalWeb
from sns_support.device import FakeOwnerDevice, answer_json

_TOKEN = re.compile(r'name="token" value="([^"]+)"')
_SHA = re.compile(r'name="text_sha256" value="([0-9a-f]{64})"')
_CHALLENGE = re.compile(r'<script type="application/json" id="challenge">(.*?)</script>', re.S)


@dataclass(frozen=True)
class Page:
    status: int
    text: str


def _host(web: ApprovalWeb) -> str:
    host, port = web.address
    return f"{host}:{port}"


def _raw(method: str, path: str, body: bytes, headers: dict[str, str]) -> bytes:
    lines = [f"{method} {path} HTTP/1.1"]
    lines += [f"{k}: {v}" for k, v in headers.items()]
    lines += [f"Content-Length: {len(body)}", "Connection: close", "", ""]
    return "\r\n".join(lines).encode("latin-1") + body


def _answer(sock: socket.socket) -> Page:
    answer = http.client.HTTPResponse(sock)
    answer.begin()
    return Page(answer.status, answer.read().decode("utf-8"))


def request(
    web: ApprovalWeb,
    method: str,
    path: str,
    *,
    body: bytes = b"",
    headers: dict[str, str] | None = None,
) -> Page:
    """One request over a socket pair, answered by the screen's handler."""
    mine, theirs = socket.socketpair()
    server = threading.Thread(target=web.serve_connection, args=(theirs,))
    server.start()
    try:
        mine.sendall(_raw(method, path, body, headers or {}))
        return _answer(mine)
    finally:
        mine.close()
        server.join(timeout=10)
        assert not server.is_alive(), "the screen did not finish the request"


def loopback_request(web: ApprovalWeb, address: tuple[str, int], host: str) -> Page:
    """A GET of ``/`` over a real socket to ``address``."""
    family = socket.AF_INET6 if ":" in address[0] else socket.AF_INET
    with socket.socket(family, socket.SOCK_STREAM) as sock:
        sock.settimeout(10)
        sock.connect(address)
        sock.sendall(_raw("GET", "/", b"", {"Host": host}))
        return _answer(sock)


def get(web: ApprovalWeb, path: str, *, host: str | None = None) -> Page:
    return request(web, "GET", path, headers={"Host": host or _host(web)})


def post_form(
    web: ApprovalWeb,
    page: Page,
    path: str,
    *,
    token: str | None = None,
    origin: str | None = None,
    **fields: str,
) -> Page:
    found = _TOKEN.search(page.text)
    form = {"token": token if token is not None else (found.group(1) if found else ""), **fields}
    headers = {
        "Host": _host(web),
        "Content-Type": "application/x-www-form-urlencoded",
        "Origin": origin or f"http://{_host(web)}",
    }
    return request(web, "POST", path, body=urlencode(form).encode("ascii"), headers=headers)


def challenge_of(page: Page) -> dict[str, Any]:
    found = _CHALLENGE.search(page.text)
    assert found is not None, "the page has no challenge"
    document: dict[str, Any] = json.loads(found.group(1))
    return document


def approve_on(web: ApprovalWeb, page: Page, device: FakeOwnerDevice) -> Page:
    challenge = challenge_of(page)
    shown = _SHA.search(page.text)
    assert shown is not None
    answer = device.sign(challenge)
    return post_form(
        web,
        page,
        f"/draft/{challenge['proposal_id']}/approve",
        text_sha256=shown.group(1),
        device=answer_json(answer),
    )
