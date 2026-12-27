"""SIP messages as they were sent and received: the ladder of each call.

captureSip(), in packaging/pjsua2_extra.i, hands over the bytes of each one.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field

_BOUNDARY = re.compile(r';\s*boundary\s*=\s*(?:"([^"]+)"|([^\s;"]+))', re.IGNORECASE)
_COMPACT = {  # RFC 3261 and the RFCs that added a compact form
    "a": "accept-contact",
    "b": "referred-by",
    "c": "content-type",
    "d": "request-disposition",
    "e": "content-encoding",
    "f": "from",
    "i": "call-id",
    "j": "reject-contact",
    "k": "supported",
    "l": "content-length",
    "m": "contact",
    "n": "identity-info",
    "o": "event",
    "r": "refer-to",
    "s": "subject",
    "t": "to",
    "u": "allow-events",
    "v": "via",
    "x": "session-expires",
    "y": "identity",
}


def _headers(lines: list[str]) -> dict[str, str]:
    """Lower-case header name -> first value."""
    headers: dict[str, str] = {}
    for line in lines:
        name, sep, value = line.partition(":")
        if sep:
            name = name.strip().lower()
            headers.setdefault(_COMPACT.get(name, name), value.strip())
    return headers


def _lines(head: str) -> list[str]:
    """The lines of a header block, the folded ones joined."""
    return re.sub(r"\n[ \t]+", " ", head.replace("\r\n", "\n")).split("\n")


@dataclass(frozen=True)
class Body:
    """A body of a SIP message: SDP, ISUP, text..."""

    content_type: str
    """Type/subtype, with its parameters."""
    data: bytes
    """The content."""
    disposition: str = ""
    """The Content-Disposition. Empty: none."""


def _split(data: bytes) -> tuple[list[str], bytes]:
    """The header lines and what follows the empty line. PJSIP also takes
    lines that end in a lone LF."""
    head, *body = re.split(rb"\r?\n\r?\n", data, maxsplit=1)
    return _lines(head.decode("utf-8", "surrogateescape")), body[0] if body else b""


def _parts(content_type: str, body: bytes) -> list[Body]:
    """The bodies inside a multipart (RFC 2046)."""
    named = _BOUNDARY.search(content_type)
    if named is None:
        return [Body(content_type, body)]
    boundary = (named[1] or named[2]).encode("utf-8", "surrogateescape")
    found = []
    for chunk in re.split(rb"\r?\n--" + re.escape(boundary), b"\n" + body)[1:]:
        if chunk.startswith(b"--"):  # the last mark
            break
        lines, data = _split(b"\n" + chunk.partition(b"\n")[2])
        headers = _headers(lines)
        found.append(
            Body(
                headers.get("content-type", "text/plain"),
                data,
                headers.get("content-disposition", ""),
            )
        )
    return found


@dataclass
class SipMessage:
    """A SIP message as it was sent or received."""

    direction: str
    """"TX" sent by us, "RX" received."""
    transport: str
    """The transport it went over, as PJSIP names it."""
    peer: str
    """host:port of the other side."""
    raw: str
    """The whole message; bytes that are not UTF-8 are escaped (surrogateescape)."""
    at: float = field(default_factory=time.time)
    """When it was sent or received, in epoch seconds."""
    first_line: str = ""
    """The request line or status line."""
    method: str | None = None
    """Method of a request; None for a response."""
    code: int | None = None
    """Status code of a response; None for a request."""
    reason: str = ""
    """Reason phrase of a response."""
    headers: dict[str, str] = field(default_factory=dict)
    """Header name in lower case, long form, to its first value."""
    cseq_method: str | None = None
    """Method of the CSeq header."""
    cseq_number: int | None = None
    """Number of the CSeq header."""

    def __post_init__(self) -> None:
        lines, _ = _split(self.data)
        self.first_line = lines[0].strip()
        self.headers.update(_headers(lines[1:]))
        cseq = self.headers.get("cseq", "").split()
        if len(cseq) == 2 and cseq[0].isdigit():
            self.cseq_number, self.cseq_method = int(cseq[0]), cseq[1].upper()
        parts = self.first_line.split(" ", 2)
        if parts[0].startswith("SIP/") and len(parts) > 1 and parts[1].isdigit():
            self.code = int(parts[1])
            self.reason = parts[2] if len(parts) > 2 else ""
        else:
            self.method = parts[0]

    @property
    def is_request(self) -> bool:
        """True for a request, False for a response."""
        return self.method is not None

    @property
    def call_id(self) -> str:
        """The Call-ID header, or ""."""
        return self.headers.get("call-id", "")

    @property
    def data(self) -> bytes:
        """The whole message, byte by byte."""
        return self.raw.encode("utf-8", "surrogateescape")

    @property
    def body(self) -> bytes:
        """What follows the headers; bodies has it in parts."""
        return _split(self.data)[1]

    @property
    def bodies(self) -> list[Body]:
        """The parts of a multipart; else the only body, or nothing."""
        body = self.body
        if not body:
            return []
        content_type = self.headers.get("content-type", "")
        if content_type.lower().startswith("multipart/"):
            return _parts(content_type, body)
        return [Body(content_type, body, self.headers.get("content-disposition", ""))]

    @property
    def has_sdp(self) -> bool:
        """Whether a body of the message is SDP."""
        return any("application/sdp" in b.content_type.lower() for b in self.bodies)

    @property
    def label(self) -> str:
        """INVITE (SDP) | 180 Ringing · INVITE"""
        if self.method is not None:
            text = self.method
        else:
            text = f"{self.code} {self.reason} · {self.cseq_method}"
        return text + (" (SDP)" if self.has_sdp else "")


# BLF: the busiest dialog wins; a NOTIFY without any means idle.
_DIALOG_STATES = ("confirmed", "early", "proceeding", "trying")


def dialog_state(msg: SipMessage) -> tuple[str, str, str] | None:
    """(entity, state, body) of a received dialog-event NOTIFY, else None."""
    event = msg.headers.get("event", "").lower()
    if (
        msg.direction != "RX"
        or msg.method != "NOTIFY"
        or not event.startswith("dialog")
    ):
        return None
    body = msg.raw.replace("\r\n", "\n").partition("\n\n")[2]
    entity = re.search(r'entity="([^"]+)"', body)
    states = set(re.findall(r"<state[^>]*>\s*(\w+)\s*</state>", body))
    state = next((s for s in _DIALOG_STATES if s in states), "terminated")
    return (entity[1] if entity else msg.headers.get("from", ""), state, body)
