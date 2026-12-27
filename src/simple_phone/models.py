"""Settings, limits, errors and the result types of the public API."""

from __future__ import annotations

import errno
import json
from dataclasses import asdict, dataclass

from .core.config import MAX_CALLS
from .core.config import Config as Settings

__all__ = [
    "Amd",
    "AuthFailed",
    "CallEnded",
    "CallFailed",
    "Capabilities",
    "CapacityError",
    "DeviceError",
    "Limits",
    "MediaError",
    "Native",
    "PhoneError",
    "PoolTimeout",
    "PortInUse",
    "RegistrationFailed",
    "Report",
    "Settings",
    "Stats",
    "Timeouts",
    "TransportError",
    "WaitTimeout",
]


# -- configuration --


@dataclass(frozen=True)
class Limits:
    """Like httpx.Limits, for the calls a phone dials. `max_calls`: dialed
    calls at once (SIPp -l; the endpoint holds up to 128 calls in total);
    dial() waits for a slot. `calls_per_second`: new calls per second
    (SIPp -r); None = unlimited. Incoming calls beyond 128 get 486.

    Example:
        ```python
        from simple_phone import AsyncPhone, Limits

        async def handle(call):
            await call.answered()

        limits = Limits(max_calls=10, calls_per_second=2)
        async with AsyncPhone(
            server="pbx.example.com", user="1001", password="...", limits=limits
        ) as phone:
            results = await phone.dial_all(["1002", "1003"], handle)
        ```
    """

    max_calls: int = 4
    """Dialed calls at once, 1 to 128."""
    calls_per_second: float | None = None
    """New dialed calls per second. None: no limit."""

    def __post_init__(self):
        if not 1 <= self.max_calls <= MAX_CALLS:
            raise ValueError(f"max_calls must be between 1 and {MAX_CALLS}")
        if self.calls_per_second is not None and self.calls_per_second <= 0:
            raise ValueError("calls_per_second must be positive")


@dataclass(frozen=True)
class Timeouts:
    """Default waits, in seconds. `pool`: for a free call slot (Limits)."""

    register: float = 30
    """Seconds to wait for REGISTER and unREGISTER."""
    setup: float = 30
    """Seconds `call.answered()` waits for the answer."""
    pool: float = 30
    """Seconds `dial()` waits for a free call slot."""
    request: float = 10
    """Seconds to wait for the answer to a request, in or out of a call."""


# -- errors --


@dataclass(frozen=True)
class Native:
    """The PJSIP error behind a PhoneError."""

    status: int
    """PJSIP's pj_status_t, e.g. 171060 (PJSIP_EUNSUPTRANSPORT)."""
    title: str
    """The PJSIP call that failed."""
    reason: str
    """PJSIP's own text."""


class PhoneError(Exception):
    """Every error of the library. `kind` is a stable name for the family
    (compare it, or catch the subclass); `native` is the PJSIP error behind
    it, or None. Wrong settings raise ValueError instead."""

    kind = "error"
    """The family: error, transport, port, capacity, media, device, ended,
    registration, auth, call or timeout."""

    def __init__(self, message="", native: Native | None = None):
        super().__init__(message)
        self.native = native
        """The PJSIP error behind it, or None."""


class TransportError(PhoneError):
    """A SIP transport: unsupported in this build (TLS), TLS handshake,
    name resolution, network."""

    kind = "transport"


class PortInUse(TransportError):
    """Another program (or account) already has the SIP or RTP port."""

    kind = "port"


class CapacityError(PhoneError):
    """A limit of this process: too many calls, accounts or media ports."""

    kind = "capacity"


class MediaError(PhoneError):
    """Codecs, WAV files, the conference bridge, streams."""

    kind = "media"


class DeviceError(MediaError):
    """A sound card: no such device, it cannot open, it went away."""

    kind = "device"


class CallEnded(PhoneError):
    """The call is over: nothing more can be done on it."""

    kind = "ended"


class RegistrationFailed(PhoneError):
    """The REGISTER was refused: `code` and `reason` are the SIP status. Without
    a response the code is 503 and `reason` is PJSIP's cause.
    """

    kind = "registration"

    def __init__(self, code, reason):
        super().__init__(f"REGISTER rejected: {code} {reason}")
        self.code, self.reason = code, reason


class AuthFailed(RegistrationFailed):
    """REGISTER refused for its credentials (401, 403 or 407)."""

    kind = "auth"


def registration_failed(code, reason) -> RegistrationFailed:
    kind = AuthFailed if code in (401, 403, 407) else RegistrationFailed
    return kind(code, reason)


# PJSIP status codes come in blocks of 50000 (pj/errno.h and each library's).
_OS_ERRORS = 120000  # PJ_ERRNO_START_SYS: 120000 + the OS's errno
_FAMILIES = (
    ((70003, 70003), CapacityError),  # PJ_ETOOMANYCONN
    ((70010, 70011), CapacityError),  # PJ_ETOOMANY, PJ_EBUSY
    ((70018, 70018), TransportError),  # PJ_ERESOLVE
    ((171060, 171065), TransportError),  # PJSIP_EUNSUPTRANSPORT ... ETPNOTAVAIL
    ((171160, 171173), TransportError),  # PJSIP_TLS_*
    ((220000, 269999), MediaError),  # PJMEDIA
    ((370000, 419999), TransportError),  # PJNATH: STUN, TURN, ICE
    ((420000, 469999), DeviceError),  # PJMEDIA audio devices
)


def phone_error(exc) -> PhoneError:
    """The PhoneError for an error that came from the engine thread."""
    status = getattr(exc, "status", None)
    if status is None:
        return PhoneError(str(exc))
    native = Native(status, exc.title, exc.reason)
    kind = PhoneError
    if status == _OS_ERRORS + errno.EADDRINUSE:
        kind = PortInUse
    else:
        for (low, high), family in _FAMILIES:
            if low <= status <= high:
                kind = family
    return kind(str(exc), native)


class CallFailed(PhoneError):
    """The call ended before what you were waiting for."""

    kind = "call"

    def __init__(self, code, reason, waiting_for):
        super().__init__(f"{code} {reason} (waiting for {waiting_for})")
        self.code, self.reason, self.waiting_for = code, reason, waiting_for


class WaitTimeout(PhoneError, TimeoutError):
    """A wait ran out: `waiting_for` what, `timeout` in seconds, and the `state`
    of the call or registration, when there is one.
    """

    kind = "timeout"

    def __init__(self, waiting_for, timeout, state=None):
        where = f" (state {state})" if state else ""
        super().__init__(f"{waiting_for}: nothing within {timeout:g}s{where}")
        self.waiting_for, self.timeout, self.state = waiting_for, timeout, state


class PoolTimeout(WaitTimeout):
    """No free call slot (Limits.max_calls) within Timeouts.pool."""

    kind = "capacity"


# -- results: plain views over the core dicts (`raw` keeps everything) --


@dataclass(frozen=True)
class Capabilities:
    """What this install can do (phone.capabilities()): it differs by
    platform and by how PJSIP was built."""

    version: str
    """Version of simple-phone."""
    pjsip_version: str
    """Version of the bundled PJSIP."""
    platform: str
    """sys.platform: linux, win32, darwin."""
    transports: tuple[str, ...]
    """Values of Settings.transport: udp, tcp and maybe tls."""
    tls: bool
    """Whether PJSIP was built with TLS."""
    srtp: bool
    """Whether PJSIP was built with SRTP."""
    video: bool
    """Whether PJSIP was built with video."""
    codecs: tuple[str, ...]
    """Such as "PCMA/8000/1", in priority order."""
    max_calls: int
    """Calls one process can hold."""
    max_accounts: int
    """Accounts one process can hold."""


@dataclass
class Amd:
    """Who answered an outgoing call (answering machine detection)."""

    result: str
    """human, machine (IVR or voicemail greeting), voicemail (beep heard), sit
    (network announcement), silence, unsure, or ivr (from a transcript)."""
    reason: str
    """Why, in words."""
    hints: dict | None
    """From the SIP side: answer_seconds, ringing, early_media, fast_answer.
    None for a call that was not answered."""
    raw: dict
    """The detector's decision as it made it, with every value."""
    leading_silence_ms: int | None = None
    """Milliseconds of quiet between the answer and the first voice."""

    @classmethod
    def parse(cls, data) -> Amd:
        """An Amd from the detector's decision dict."""
        return cls(
            data["result"],
            data["reason"],
            data.get("hints"),
            dict(data),
            leading_silence_ms=data.get("leading_silence_ms"),
        )


@dataclass(frozen=True)
class Metric:
    """One RTP measure, and who made it."""

    value: float | None
    """None: no sample, which is not zero."""
    unit: str
    """"ms", "%", "packets" or "MOS"."""
    source: str
    """"local": measured here; "remote": from the far end's RTCP."""


@dataclass
class Stats:
    """RTP counters and quality of a call's audio stream, up to now."""

    codec: str
    """Name of the negotiated codec."""
    remote_rtp: str
    """The far end's RTP address from its SDP, host:port."""
    mos: float | None
    """Estimated MOS (E-model: loss, jitter and RTT, not the audio). None
    without received packets or with a codec other than PCMA and PCMU."""
    rx_packets: int
    """RTP packets received."""
    tx_packets: int
    """RTP packets sent."""
    rx_lost: int
    """RTP packets lost on the way here."""
    rx_loss_percent: float
    """Received loss, 0 to 100."""
    jitter_ms: float | None
    """Mean jitter of what is received, in ms."""
    rtt_ms: float | None
    """Mean round trip from RTCP, in ms. None before a sample."""
    jitter_buffer_ms: int | None
    """Average delay in the jitter buffer, in ms."""
    raw: dict
    """Everything PJSIP counted for the stream."""

    @property
    def metrics(self) -> dict[str, Metric]:
        """Every measure with its unit and who made it. Loss and jitter of
        what we sent are the far end's word (RTCP): None without it."""
        rx, tx = self.raw["rx"], self.raw["tx"]
        heard = rx["packets"] > 0  # something arrived to be measured
        told = tx["rtcp_updates"] > 0  # the far end reported at least once
        tx_jitter = (tx.get("jitter_ms") or {}).get("mean")
        tx_lost = tx["lost_packets"] if told else None
        tx_loss = _share(tx_lost, tx["packets"] - tx_lost) if told else None
        rx_loss = _share(rx["lost_packets"], rx["packets"])
        buffer = self.jitter_buffer_ms if heard else None
        return {
            "mos": Metric(self.mos, "MOS", "local"),  # estimated, E-model
            "rtt_ms": Metric(self.rtt_ms, "ms", "local"),
            "rx_packets": Metric(rx["packets"], "packets", "local"),
            "rx_lost": Metric(
                rx["lost_packets"] if heard else None, "packets", "local"
            ),
            "rx_loss_percent": Metric(rx_loss, "%", "local"),
            "rx_jitter_ms": Metric(self.jitter_ms, "ms", "local"),
            "jitter_buffer_ms": Metric(buffer, "ms", "local"),
            "tx_packets": Metric(tx["packets"], "packets", "local"),
            "tx_lost": Metric(tx_lost, "packets", "remote"),
            "tx_loss_percent": Metric(tx_loss, "%", "remote"),
            "tx_jitter_ms": Metric(tx_jitter if told else None, "ms", "remote"),
        }

    @classmethod
    def parse(cls, streams) -> Stats | None:
        """Stats of the latest of the core's stream snapshots. None without any."""
        if not streams:
            return None
        s = max(streams, key=lambda s: (s["generation"], s["media_index"]))
        rx = s["rx"]
        received, lost = rx["packets"], rx["lost_packets"]
        return cls(
            codec=s["codec"],
            remote_rtp=s["remote_rtp"],
            mos=s.get("mos_estimated"),
            rx_packets=received,
            tx_packets=s["tx"]["packets"],
            rx_lost=lost,
            rx_loss_percent=100 * lost / (received + lost) if received + lost else 0.0,
            jitter_ms=(rx.get("jitter_ms") or {}).get("mean"),
            rtt_ms=(s.get("rtt_ms") or {}).get("mean"),
            jitter_buffer_ms=(s.get("jitter_buffer") or {}).get("avg_delay_ms"),
            raw=s,
        )


def _share(lost, received):
    total = lost + received
    return round(100 * lost / total, 2) if total else None


@dataclass
class Report:
    """What happened in a call, ready when it is over.

    Example:
        ```python
        call = await phone.dial("1002")
        await call.answered()
        report = await call.hangup()
        print(report.answered, report.code, report.connected_seconds, report.mos)
        print(report.to_json())
        ```
    """

    answered: bool
    """Whether the call was answered."""
    code: int | None
    """Last SIP status code."""
    reason: str | None
    """Text of the last SIP status."""
    connected_seconds: float
    """Seconds from the answer to the end; 0 if never answered."""
    answer_time_seconds: float | None
    """Seconds from the start of the call to the answer. None if never."""
    amd: Amd | None
    """Who answered. None without a decision, and for incoming calls."""
    stats: Stats | None
    """Counters of the audio stream. None if there was none."""
    raw: dict
    """Everything the core collected: events, DTMF, every stream..."""
    pdd_seconds: float | None = None
    """Post-dial delay in seconds: INVITE to the first ringing, or to the
    answer without ringing. None for incoming calls and when neither came."""
    ended_by: str | None = None
    """local, remote or network."""
    end_reason: str | None = None
    """hangup, cancelled (before the answer), rejected, timeout or transport."""
    end_cause: str | None = None
    """The far end's Reason header, as received."""

    def to_dict(self) -> dict:
        """The report as plain values: the fields, `metrics` and `raw`."""
        fields = {k: v for k, v in vars(self).items() if k not in ("stats", "raw")}
        metrics = self.stats.metrics if self.stats else {}
        return {
            **fields,
            "amd": self.amd.raw if self.amd else None,
            "codec": self.stats.codec if self.stats else None,
            "metrics": {name: asdict(metric) for name, metric in metrics.items()},
            "raw": self.raw,
        }

    def to_json(self, indent=2) -> str:
        """to_dict() as JSON; a value JSON does not know is written as text."""
        return json.dumps(self.to_dict(), indent=indent, default=str)

    @property
    def mos(self) -> float | None:
        """Estimated MOS of the call: `stats.mos`."""
        return self.stats.mos if self.stats else None

    @classmethod
    def parse(cls, report) -> Report:
        """A Report from the core's report dict."""
        return cls(
            answered=report.get("answered", False),
            code=report.get("last_sip_code"),
            reason=report.get("last_sip_reason"),
            connected_seconds=report.get("connected_seconds", 0),
            answer_time_seconds=report.get("answer_time_seconds"),
            amd=Amd.parse(report["amd"]) if report.get("amd") else None,
            stats=Stats.parse(report.get("streams")),
            raw=report,
            pdd_seconds=report.get("pdd_seconds"),
            ended_by=report.get("ended_by"),
            end_reason=report.get("end_reason"),
            end_cause=report.get("end_cause"),
        )
