"""The approval screen (S2): a web page on this machine only.

It opens on a loopback address only (``127.0.0.1`` or ``::1``; anything else is
``NOT_LOOPBACK`` before a socket is made), and answers only requests whose ``Host`` is
that address and port (``421`` otherwise: a page of another site cannot reach it through
a name that points here). A form it answers must carry the screen's own token, made when
the screen starts, and an ``Origin``, when the browser sends one, of the screen itself
(``403`` otherwise).

Pages (fitted to a phone's browser):

- ``/``: the proposals waiting for the owner, with the account, the platform's
  destination and the checker's findings;
- ``/draft/<id>``: the text the post shows, the account, the destination, the AI label
  (present or not), the checker's findings, the text's SHA-256, and the challenge the
  owner's device signs; the forms ``approve``, ``revise`` (a corrected text: a new
  proposal) and ``reject``.

Approving: the owner's device signs the challenge (a Fake in the skeleton; later a
passkey, through the browser) and its answer is posted with the SHA-256 of the text the
page showed. The desk verifies it (``ApprovalDesk.accept``): the text must still be the
one shown (``TEXT_CHANGED`` otherwise) and the approval exactly the one proposed, signed
by the device. The screen holds no signing key. Logging in to the screen waits for the
owner's decision on keys: it is a port only (``AccessCheck``; open to anyone who can reach
the loopback address until then).

S3 (P140 note 2): a character that cannot be seen (a format or control character other
than a line end or a tab, a line or paragraph separator: U+200B, U+2060, U+FEFF, U+00AD,
tag characters, ...) is shown on the pages as a visible mark ``⟨U+XXXX⟩``, and the draft
page lists the ones found. Only what is shown changes: the text's SHA-256 stays that of
the text itself, and the revise form keeps the text as it is. Direction controls are
refused by the checker (``BIDI_CONTROL``).

S4: the draft page shows a tip's check record (tool, version, day, the steps' result) and,
for an old record, the mark 「古い」 asking for a new check; while the account's AI label is
not picked yet (empty), the page warns.

S5 (P141 low 1, note 5): the PEP removes format characters before the send (the same rule
as ``tips.canonical``). Every such character (variation selectors too) is shown as
``⟨U+XXXX⟩``, and the draft page says which ones the send removes (「送る時に除く字」, or
「なし」). The page also shows the hash of the tip's records, which the approved body
carries (``check_sha256``).
"""

from __future__ import annotations

import contextlib
import html
import json
import re
import secrets
import socket
import threading
import unicodedata
from collections import Counter
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from socketserver import BaseServer, TCPServer
from typing import Any, Protocol
from urllib.parse import parse_qs

from agent_core.spend.types import Signature
from agent_core.types.safety import SignedApproval
from agent_core_harness.approval import ApprovalDesk, DeviceApproval, Proposal
from agent_core_harness.errors import HarnessRefusedError
from agent_core_harness.tips import records_sha256
from agent_core_textscan.text import is_format_char

LOOPBACK = {"127.0.0.1": socket.AF_INET, "::1": socket.AF_INET6}
MAX_FORM_BYTES = 64 * 1024
_DRAFT = re.compile(r"^/draft/([A-Za-z0-9_.:-]{1,120})(?:/(approve|revise|reject))?$")
_CSP = "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'"
_STYLE = """
body{font-family:system-ui,sans-serif;margin:0;padding:12px;max-width:640px;line-height:1.5}
.card{border:1px solid #ccc;border-radius:8px;padding:12px;margin:12px 0}
pre{white-space:pre-wrap;word-break:break-word;background:#f6f6f6;padding:8px;border-radius:6px}
button{font-size:1.1em;padding:12px;width:100%;margin:6px 0;border-radius:8px}
textarea{width:100%;min-height:8em;font-size:1em;box-sizing:border-box}
.ng{color:#a00}.ok{color:#060}.hash{font-family:monospace;font-size:.8em;word-break:break-all}
"""


class AccessCheck(Protocol):
    """Logging in to the screen: a port until the owner decides on keys."""

    def allowed(self, headers: Any) -> bool: ...


class _Open:
    def allowed(self, headers: Any) -> bool:
        return True


class ApprovalWeb:
    """The screen (see the module text). ``with ApprovalWeb(desk) as web:`` serves it
    on ``web.address`` until the block ends."""

    def __init__(
        self,
        desk: ApprovalDesk,
        *,
        host: str = "127.0.0.1",
        port: int = 0,
        access: AccessCheck | None = None,
    ) -> None:
        family = LOOPBACK.get(host)
        if family is None:
            raise HarnessRefusedError("NOT_LOOPBACK")
        if type(port) is not int or not 0 <= port <= 65535:
            raise HarnessRefusedError("BAD_PORT")
        self._desk = desk
        self._access = access or _Open()
        self._token = secrets.token_urlsafe(32)
        self._family = family
        self._host, self._port = host, port
        self.handler_class = self._handler()
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    @property
    def address(self) -> tuple[str, int]:
        """The loopback address the screen is (or will be) served on."""
        if self._server is not None:
            host, port = self._server.server_address[:2]
            return str(host), int(port)
        return self._host, self._port

    def _hosts(self) -> set[str]:
        host, port = self.address
        shown = f"[{host}]" if ":" in host else host
        return {f"{shown}:{port}", f"localhost:{port}"}

    def serve_connection(
        self, connection: socket.socket, client: tuple[str, int] = ("127.0.0.1", 0)
    ) -> None:
        """Answer one request on ``connection`` (the server does this for each; the
        tests do it over a socket pair, the test guard allowing no other socket)."""
        server = self._server or BaseServer(self.address, self.handler_class)  # binds nothing
        try:
            self.handler_class(connection, client, server)
        finally:
            with contextlib.suppress(OSError):  # the peer may have closed already
                connection.shutdown(socket.SHUT_RDWR)
            connection.close()

    def start(self) -> None:
        """Bind the loopback address and serve until ``close``."""
        server_class = type("_Server", (_LoopbackServer,), {"address_family": self._family})
        self._server = server_class((self._host, self._port), self.handler_class)
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()

    def close(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
        if self._thread is not None:
            self._thread.join()

    def __enter__(self) -> ApprovalWeb:
        self.start()
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # ---------------------------------------------------------------- the pages

    def _handler(self) -> type[BaseHTTPRequestHandler]:
        web = self

        class Handler(BaseHTTPRequestHandler):
            server_version = "agent-core-sns"
            sys_version = ""

            def log_message(self, format: str, *args: Any) -> None:
                return  # requests are not written to stderr

            def do_GET(self) -> None:
                if not web._admit(self):
                    return
                if self.path == "/":
                    web._send(self, HTTPStatus.OK, web._list_page())
                    return
                match = _DRAFT.fullmatch(self.path)
                if match is None or match.group(2) is not None:
                    web._send(self, HTTPStatus.NOT_FOUND, web._page("見つかりません", ""))
                    return
                try:
                    proposal = web._desk.proposal(match.group(1))
                except HarnessRefusedError as exc:
                    web._send(self, HTTPStatus.NOT_FOUND, web._page("見つかりません", exc.reason))
                    return
                web._send(self, HTTPStatus.OK, web._draft_page(proposal))

            def do_POST(self) -> None:
                if not web._admit(self):
                    return
                match = _DRAFT.fullmatch(self.path)
                if match is None or match.group(2) is None:
                    web._send(self, HTTPStatus.NOT_FOUND, web._page("見つかりません", ""))
                    return
                fields = web._form(self)
                if fields is None:
                    return
                web._act(self, match.group(1), match.group(2), fields)

        return Handler

    def _admit(self, request: BaseHTTPRequestHandler) -> bool:
        if request.headers.get("Host", "") not in self._hosts():
            self._send(request, HTTPStatus.MISDIRECTED_REQUEST, self._page("421", "Host"))
            return False
        if not self._access.allowed(request.headers):
            self._send(request, HTTPStatus.UNAUTHORIZED, self._page("401", ""))
            return False
        return True

    def _form(self, request: BaseHTTPRequestHandler) -> dict[str, str] | None:
        origin = request.headers.get("Origin")
        if origin is not None and origin.removeprefix("http://") not in self._hosts():
            self._send(request, HTTPStatus.FORBIDDEN, self._page("403", "Origin"))
            return None
        try:
            length = int(request.headers.get("Content-Length", "0"))
        except ValueError:
            length = -1
        if not 0 <= length <= MAX_FORM_BYTES:
            self._send(request, HTTPStatus.BAD_REQUEST, self._page("400", "length"))
            return None
        raw = request.rfile.read(length).decode("utf-8", errors="strict")
        parsed = parse_qs(raw, keep_blank_values=True, strict_parsing=bool(raw))
        fields = {k: v[0] for k, v in parsed.items() if len(v) == 1}
        if len(fields) != len(parsed):
            self._send(request, HTTPStatus.BAD_REQUEST, self._page("400", "field twice"))
            return None
        if not secrets.compare_digest(fields.get("token", ""), self._token):
            self._send(request, HTTPStatus.FORBIDDEN, self._page("403", "token"))
            return None
        return fields

    def _act(
        self, request: BaseHTTPRequestHandler, proposal_id: str, action: str, fields: dict[str, str]
    ) -> None:
        desk = self._desk
        try:
            if action == "approve":
                device = _device_answer(fields.get("device", ""))
                desk.accept(proposal_id, device, shown_sha256=fields.get("text_sha256", ""))
                body = self._page("承認しました", "<p>送信の順番を待ちます。</p>")
            elif action == "revise":
                new = desk.revise(proposal_id, fields.get("text", ""))
                link = f'<p><a href="/draft/{html.escape(new.proposal_id)}">直した下書き</a></p>'
                body = self._page("直しました", link)
            else:
                desk.reject(proposal_id)
                body = self._page("却下しました", "")
        except _BadAnswerError as exc:
            self._send(request, HTTPStatus.BAD_REQUEST, self._page("400", html.escape(str(exc))))
            return
        except HarnessRefusedError as exc:
            reason = html.escape(exc.reason)
            self._send(request, HTTPStatus.CONFLICT, self._page("できません", reason))
            return
        self._send(request, HTTPStatus.OK, body)

    def _send(self, request: BaseHTTPRequestHandler, status: HTTPStatus, body: str) -> None:
        data = body.encode("utf-8")
        request.send_response(status)
        request.send_header("Content-Type", "text/html; charset=utf-8")
        request.send_header("Content-Length", str(len(data)))
        request.send_header("Content-Security-Policy", _CSP)
        request.send_header("X-Frame-Options", "DENY")
        request.send_header("X-Content-Type-Options", "nosniff")
        request.send_header("Referrer-Policy", "no-referrer")
        request.send_header("Cache-Control", "no-store")
        request.end_headers()
        request.wfile.write(data)

    def _page(self, title: str, inner: str) -> str:
        return (
            '<!DOCTYPE html><html lang="ja"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width, initial-scale=1">'
            f"<title>{html.escape(title)}</title><style>{_STYLE}</style></head>"
            f'<body><h1>{html.escape(title)}</h1>{inner}<p><a href="/">一覧へ</a></p></body></html>'
        )

    def _list_page(self) -> str:
        items = []
        for p in self._desk.pending():
            shown = visible(p.shown_text)
            first = shown.splitlines()[0] if shown else ""
            found = _findings(p)
            items.append(
                f'<div class="card"><a href="/draft/{html.escape(p.proposal_id)}">'
                f"{html.escape(p.proposal_id)}</a>"
                f"<br>アカウント: {html.escape(p.request.account_id)}"
                f"・宛先: {html.escape(p.request.destination_id)}<br>{html.escape(first)}"
                f"<br>{found}</div>"
            )
        inner = "".join(items) or "<p>承認を待つ下書きはありません。</p>"
        return self._page("承認を待つ下書き", inner)

    def _draft_page(self, p: Proposal) -> str:
        account = p.request.account_id
        label = self._label_line(p)
        token = html.escape(self._token)
        pid = html.escape(p.proposal_id)
        challenge = json.dumps(p.challenge(), ensure_ascii=True).replace("<", "\\u003c")
        inner = (
            f'<div class="card"><pre>{html.escape(visible(p.shown_text))}</pre>'
            f"{html.escape(_hidden_line(p.shown_text))}<br>"
            f"{html.escape(_removed_line(p.shown_text))}<br>"
            f"アカウント: {html.escape(account)}<br>宛先: {html.escape(p.request.destination_id)}"
            f"<br>{label}{_tip_line(p)}<br>検査: {_findings(p)}"
            f'<br>本文の SHA-256: <span class="hash">{html.escape(p.text_sha256)}</span></div>'
            f'<script type="application/json" id="challenge">{challenge}</script>'
            f'<form method="post" action="/draft/{pid}/approve" class="card">'
            f'<input type="hidden" name="token" value="{token}">'
            f'<input type="hidden" name="text_sha256" value="{html.escape(p.text_sha256)}">'
            "<p>承認はオーナーの端末で署名します(今は口だけ)。</p>"
            '<textarea name="device" aria-label="端末の答え"></textarea>'
            '<button type="submit">承認する</button></form>'
            f'<form method="post" action="/draft/{pid}/revise" class="card">'
            f'<input type="hidden" name="token" value="{token}">'
            f'<textarea name="text" aria-label="直した本文">{html.escape(p.draft.text)}</textarea>'
            '<button type="submit">直す</button></form>'
            f'<form method="post" action="/draft/{pid}/reject" class="card">'
            f'<input type="hidden" name="token" value="{token}">'
            '<button type="submit">却下する</button></form>'
        )
        return self._page("下書き", inner)

    def _label_line(self, p: Proposal) -> str:
        try:
            ai_label = self._desk_label(p.request.account_id)
        except HarnessRefusedError:
            return '<span class="ng">AI ラベル: アカウントが分かりません</span>'
        if not ai_label:  # S4: the owner has not picked one of the choices yet
            carried = "あり" if any(x in p.draft.text for x in self._desk_labels(p)) else "無い"
            return (
                '<span class="ng">AI ラベル: 文がまだ選ばれていません'
                f"(オーナーが候補から選んでください。候補の文は本文に{carried})</span>"
            )
        if ai_label in p.draft.text:
            return f'<span class="ok">AI ラベル: あり({html.escape(ai_label)})</span>'
        return f'<span class="ng">AI ラベル: 無い({html.escape(ai_label)})</span>'

    def _desk_label(self, account_id: str) -> str:
        return self._desk.account_label(account_id)

    def _desk_labels(self, p: Proposal) -> tuple[str, ...]:
        try:
            return self._desk.account_labels(p.request.account_id)
        except HarnessRefusedError:
            return ()


class _LoopbackServer(ThreadingHTTPServer):
    daemon_threads = True

    def server_bind(self) -> None:
        # HTTPServer would look its own name up (``getfqdn``); the screen needs none
        TCPServer.server_bind(self)
        host, port = self.server_address[:2]
        self.server_name, self.server_port = str(host), int(port)


class _BadAnswerError(ValueError):
    pass


def _tip_line(p: Proposal) -> str:
    """S4: the record of the tip's check, and the old mark."""
    record = p.draft.verification
    if record is None:
        return ""
    text = (
        f"確かめた記録: {record.tool} {record.version}・{record.checked_on.isoformat()}"
        f"・{record.steps}"
    )
    line = f"<br>{html.escape(visible(text))}"
    if p.draft.quotes:
        line += f"<br>引用する小技の記録: {len(p.draft.quotes)} 件"
    sha = records_sha256(p.draft)
    if sha is not None:  # S5: the approved body carries it
        line += f'<br>記録の SHA-256: <span class="hash">{html.escape(sha)}</span>'
    if "STALE" in p.checks:
        line += (
            '<br><span class="ng">古い: 確かめた日から日数が過ぎています。'
            "確かめ直しが要ります</span>"
        )
    return line


def _findings(p: Proposal) -> str:
    if not p.checks:
        return '<span class="ok">問題なし</span>'
    return '<span class="ng">' + html.escape(", ".join(p.checks)) + "</span>"


def _device_answer(text: str) -> DeviceApproval:
    """The device's answer as the form carries it (JSON)."""
    try:
        document = json.loads(text)
        raw = document["approver_signature"]
        signature = Signature(key_id=raw["key_id"], value=raw["value"])
        signed = SignedApproval.model_validate_json(json.dumps(document["signed"]))
    except (ValueError, KeyError, TypeError) as exc:
        raise _BadAnswerError("DEVICE_ANSWER") from exc
    return DeviceApproval(approver_signature=signature, signed=signed)


def _hidden(char: str) -> bool:
    if char in "\n\t":
        return False
    return unicodedata.category(char) in ("Cf", "Cc", "Zl", "Zp") or is_format_char(char)


def visible(text: str) -> str:
    """S3: ``text`` with each character that cannot be seen shown as ``⟨U+XXXX⟩``."""
    return "".join(f"⟨U+{ord(c):04X}⟩" if _hidden(c) else c for c in text)


def _removed_line(text: str) -> str:
    """S5: the characters the send removes (the PEP's canonical form)."""
    found = Counter(f"U+{ord(c):04X}" for c in text if is_format_char(c))
    if not found:
        return "送る時に除く字: なし"
    listed = "、".join(f"{code} x{n}" for code, n in sorted(found.items()))
    return f"送る時に除く字: {listed}(送る本文はこの字を除いた文です)"


def _hidden_line(text: str) -> str:
    found = Counter(f"U+{ord(c):04X}" for c in text if _hidden(c))
    if not found:
        return "見えない字: なし"
    return "見えない字: " + "、".join(f"{code} x{n}" for code, n in sorted(found.items()))
