"""Typed events, grouped like Textual messages: Call.Dtmf, Phone.Incoming...

Every event has `at` (epoch seconds), `phone` and `call` (None for account
events). The core creates them; the API fills in `phone` and `call`.
Handlers are found by type: `@phone.on(Call.Dtmf)`.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

from .core.rtp import RtpPacket
from .core.sip import Body, SipMessage
from .models import Amd, Report, Stats


@dataclass(kw_only=True)
class Event:
    """Base of every event. `call` is None for events outside a call."""

    at: float = field(default_factory=time.time)
    """When it happened, in epoch seconds."""
    phone: Any = field(default=None, repr=False)
    """The AsyncPhone (account) it belongs to."""
    call: Any = field(default=None, repr=False)
    """The Call it belongs to, or None."""
    # Routing, set by the core: account, call reference, SIP Call-ID.
    account_id: str | None = field(default=None, repr=False)
    """Account id of `phone`."""
    ref: str | None = field(default=None, repr=False)
    """Name of the call inside this library, or None."""
    call_id: str | None = field(default=None, repr=False)
    """SIP Call-ID, when it is known."""


class CallEvent(Event):
    """Belongs to one call."""


class PhoneEvent(Event):
    """Belongs to an account, outside any call."""


class CallEvents:
    """Events of one call. Reached as Call.<Name>."""

    @dataclass(kw_only=True)
    class StateChanged(CallEvent):
        """Each change of the call's state, with the last SIP status."""

        state: str
        """CALLING, EARLY, CONNECTING, CONFIRMED, DISCONNECTED or INCOMING."""
        code: int
        """Last SIP status code."""
        reason: str
        """Text of that status."""
        remote_uri: str = ""
        """URI of the other side."""

    @dataclass(kw_only=True)
    class Answered(CallEvent):
        """The call was answered: its first CONFIRMED state."""

    @dataclass(kw_only=True)
    class Ended(CallEvent):
        """The call is over; `report` says what happened."""

        report: Report
        """What happened in the call."""

    @dataclass(kw_only=True)
    class Sip(CallEvent):
        """A SIP message of this call was sent or received. The last ones of a call
        we hang up can come after Ended.
        """

        message: SipMessage
        """The message, with its direction."""

    @dataclass(kw_only=True)
    class Rtp(CallEvent):
        """With Settings.capture_rtp: every stats_interval and once at the end, the
        `packets` since the last one.
        """

        packets: list[RtpPacket] = field(repr=False)
        """The RTP and RTCP packets."""

    @dataclass(kw_only=True)
    class Dtmf(CallEvent):
        """A DTMF digit is received: when it starts, or the SIP INFO that has it."""

        digit: str
        """The digit received."""
        method: str = "rfc4733"
        """"rfc4733" or "info". Tones inside the audio are not detected."""

    @dataclass(kw_only=True)
    class DtmfEnded(CallEvent):
        """The digit of a Dtmf ended."""

        digit: str
        """The digit that ended."""
        method: str
        """"rfc4733" or "info"."""
        duration_ms: int | None
        """None: the far end did not say, or the end was lost."""

    @dataclass(kw_only=True)
    class DtmfSent(CallEvent):
        """A digit we send started to go out; one event per digit."""

        digit: str
        """The digit sent."""
        method: str
        """"rfc4733", "info" or "inband"."""
        duration_ms: int
        """How long the digit lasts, in ms."""

    @dataclass(kw_only=True)
    class MediaChanged(CallEvent):
        """The media of the call changed, e.g. a hold."""

        status: str = ""
        """NONE, ACTIVE, LOCAL_HOLD (we hold), REMOTE_HOLD (they do) or ERROR."""
        held: bool = False
        """Whether we hold the far end."""

    @dataclass(kw_only=True)
    class Stats(CallEvent):
        """Every stats_interval while the call has audio: its counters so far."""

        stats: Stats
        """Counters and quality of the audio stream."""

    @dataclass(kw_only=True)
    class Amd(CallEvent):
        """Answering machine detection decided who answered. A later one corrects it,
        e.g. machine to voicemail on the beep.
        """

        amd: Amd
        """The decision."""

        @property
        def result(self):
            """Short for `amd.result`."""
            return self.amd.result

    @dataclass(kw_only=True)
    class Transaction(CallEvent):
        """A SIP transaction inside the call changed state (INVITE, INFO, UPDATE...),
        ours or the far end's. A `code` of 200 or more is final.
        """

        method: str
        """SIP method."""
        code: int
        """Status code of the transaction so far."""
        reason: str
        """Text of that status."""
        request_id: int = 0
        """Number of the transaction in this call."""

    @dataclass(kw_only=True)
    class TransferStatus(CallEvent):
        """Progress of a transfer we asked for."""

        code: int
        """SIP status the far end reports for the new call."""
        reason: str
        """Text of that status."""
        final: bool
        """No more events of this transfer."""
        success: bool
        """`code` is 2xx."""

    @dataclass(kw_only=True)
    class TransferRequest(CallEvent):
        """The far end asked to transfer this call (REFER)."""

        target: str
        """Where to."""
        accepted: bool
        """Settings.accept_transfers."""

    @dataclass(kw_only=True)
    class Redirected(CallEvent):
        """Our INVITE got a 3xx answer."""

        target: str
        """The new target."""
        followed: bool
        """Settings.follow_redirects."""

    @dataclass(kw_only=True)
    class Reinvite(CallEvent):
        """A re-INVITE was received."""

        has_offer: bool
        """It carried an SDP offer."""

    @dataclass(kw_only=True)
    class Info(CallEvent):
        """An INFO was received in the call and answered 200. DTMF, media control and
        trickle ICE do not come here.
        """

        bodies: list[Body]
        """The parts of a multipart; empty without a body."""

    @dataclass(kw_only=True)
    class Text(CallEvent):
        """Real-time text (RFC 4103) was received."""

        text: str
        """Characters as typed; "\\b" erases one."""

    @dataclass(kw_only=True)
    class Message(CallEvent):
        """A MESSAGE was received inside the call."""

        from_uri: str
        """URI of the sender."""
        content_type: str
        """Content-Type of the body."""
        body: str
        """The text of the message."""


class PhoneEvents:
    """Events of a phone (an account). Reached as Phone.<Name> or
    AsyncPhone.<Name>: the same types."""

    @dataclass(kw_only=True)
    class Incoming(PhoneEvent):
        """A call is ringing: `call` is it. With no handler for this event, it comes
        from `phone.incoming()`.
        """

        remote_uri: str
        """URI of the caller."""

    @dataclass(kw_only=True)
    class Transferred(PhoneEvent):
        """A transfer started `call`: the outgoing call a REFER asked for, or
        the incoming one (already answered) that replaces `origin`."""

        incoming: bool
        """True: `call` replaces `origin` and is already answered."""
        origin: Any = field(default=None, repr=False)
        """The call it came from."""
        origin_ref: str = field(default="", repr=False)
        """`ref` of that call."""

    @dataclass(kw_only=True)
    class Registration(PhoneEvent):
        """The result of each REGISTER, unREGISTER included."""

        code: int
        """SIP status code."""
        reason: str
        """Text of the status, or why no response came."""
        active: bool
        """Whether the account is registered now."""
        expires: int = 0
        """Seconds the registrar granted; 0 when not active."""

    @dataclass(kw_only=True)
    class Sip(PhoneEvent):
        """A SIP message outside any call was sent or received: REGISTER, OPTIONS,
        MESSAGE...
        """

        message: SipMessage
        """The message, with its direction."""

    @dataclass(kw_only=True)
    class Response(PhoneEvent):
        """The final answer to a `phone.request()`, `options()` or `message()`."""

        method: str
        """Method of the request."""
        code: int
        """SIP status code."""
        reason: str
        """Text of that status."""
        request_id: int = 0
        """Pairs it with its request."""

    @dataclass(kw_only=True)
    class Message(PhoneEvent):
        """A MESSAGE was received outside a call."""

        from_uri: str
        """URI of the sender."""
        content_type: str
        """Content-Type of the body."""
        body: str
        """The text of the message."""

    @dataclass(kw_only=True)
    class Mwi(PhoneEvent):
        """Voicemail status arrived (Settings.mwi)."""

        waiting: bool
        """Messages-Waiting: yes."""
        body: str
        """The message-summary, e.g. "Voice-Message: 2/8 (0/0)"."""

    @dataclass(kw_only=True)
    class Presence(PhoneEvent):
        """The presence of someone watched with `phone.subscribe()` changed."""

        uri: str
        """Who is watched."""
        online: bool | None
        """None: unknown."""
        status: str
        """Text such as "Online" or "Busy"."""
        note: str
        """Their note."""
        activity: str | None = None
        """"away", "busy" or None."""

    @dataclass(kw_only=True)
    class PublishFailed(PhoneEvent):
        """The server refuses the PUBLISH of Settings.publish. Comes once, until a
        PUBLISH works.
        """

        code: int
        """SIP status code, e.g. 405 or 489; 408: no answer."""
        reason: str
        """Text of that status."""

    @dataclass(kw_only=True)
    class DialogState(PhoneEvent):
        """Calls of someone watched with `phone.subscribe(uri, dialog=True)` changed
        (BLF).
        """

        uri: str
        """Who is watched."""
        state: str
        """terminated (idle), trying, proceeding, early or confirmed."""
        body: str
        """The dialog-info XML."""

    @dataclass(kw_only=True)
    class Typing(PhoneEvent):
        """Someone started or stopped typing a MESSAGE to us (RFC 3994)."""

        from_uri: str
        """URI of the sender."""
        typing: bool
        """True while they type."""

    @dataclass(kw_only=True)
    class Rejected(PhoneEvent):
        """PJSUA refused an incoming INVITE before there was a Call."""

        code: int
        """SIP status code we answered."""
        reason: str
        """Text of that status."""
        remote_uri: str
        """URI of the caller."""

    @dataclass(kw_only=True)
    class Nat(PhoneEvent):
        """The result of `phone.nat_type()`."""

        type: str
        """The NAT type, e.g. "Symmetric" or "Full Cone"."""
        ok: bool
        """Whether the detection worked."""
        reason: str
        """Text of the result."""

    @dataclass(kw_only=True)
    class DeviceLost(PhoneEvent):
        """The sound card failed; calls go on without it."""

        direction: str
        """capture, playback or both."""
        reason: str
        """PJSIP's error text."""

    @dataclass(kw_only=True)
    class Log(PhoneEvent):
        """A line of PJSIP's log, up to Settings.log_level."""

        level: int
        """PJSIP log level; lower is more severe."""
        text: str
        """The line."""

    @dataclass(kw_only=True)
    class Warning(PhoneEvent):
        """Something failed that no call of yours was waiting for."""

        text: str
        """What happened."""
