"""Settings of an account and of the endpoint (simple_phone.Settings)."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass

AUTO_CODECS = ("PCMA", "PCMU")  # what codec="auto" means
MEDIA_MODES = ("silent", "echo", "wav", "mic")
RECORD_MIXES = ("received", "both", "stereo")
MAX_CALLS = 128  # PJSUA_MAX_CALLS in packaging/config_site.h
MAX_ACCOUNTS = 64  # PJSUA_MAX_ACC
MEDIA_PORTS_PER_CALL = 8  # call, stream, tap, sink, player, recorder, tones, play
DTMF_DIGITS = set("0123456789*#ABCD")
PRACK = ("off", "mandatory", "optional")  # in PJSUA_100REL_* order
SESSION_TIMER = ("off", "optional", "required", "always")  # PJSUA_SIP_TIMER_*
MIME_TYPE = re.compile(r"[\w!#$%&'*+.^`|~-]+/[\w!#$%&'*+.^`|~-]+", re.ASCII)
# Not sips: that one asks for TLS on the whole way, and goes as it is
HOST_PORT = re.compile(r"\bsip:(?:[^@>]*@)?(\[[^\]]+\]|[^:;?>]+)(?::(\d+))?", re.I)
CHOICES = {
    "transport": ("udp", "tcp", "tls"),
    "media": MEDIA_MODES,
    "record_mix": RECORD_MIXES,
    "srtp": ("disabled", "optional", "mandatory"),
    "prack": PRACK,
    "session_timer": SESSION_TIMER,
    "hold_type": ("rfc3264", "rfc2543"),
}
# What a call reads when it starts: phone.configure() changes these for the
# next call. The rest is fixed when the account or the endpoint opens.
NEXT_CALL = {
    "media", "wav", "wav_loop", "speaker", "record", "record_mix", "capture_device",
    "playback_device", "codec", "follow_redirects", "accept_transfers", "text", "amd",
    "amd_initial_silence_ms", "amd_greeting_ms", "amd_after_greeting_silence_ms",
    "amd_total_ms", "amd_voice_rms", "amd_max_words", "capture_rtp", "accept_bodies",
    "auto_ringing",
}  # fmt: skip
# One sound card per process: configure() changes these for every account, at
# once when the card is in use.
DEVICES = {"capture_device", "playback_device"}
RANGES = {
    "max_calls": (1, MAX_CALLS),
    "port": (1, 65535),
    "local_port": (0, 65535),
    "rtp_port": (1024, 65534),
    "rtp_range": (2, 64510),
    "amd_initial_silence_ms": (100, 60000),
    "amd_greeting_ms": (100, 60000),
    "amd_after_greeting_silence_ms": (100, 60000),
    "amd_total_ms": (500, 60000),
    "amd_voice_rms": (1, 32767),
    "amd_max_words": (1, 100),
    "register_expires": (1, 86400),
    "register_retry": (0, 86400),
    "keepalive": (0, 3600),
    "session_expires": (0, 86400),
    "ptime": (0, 120),
    "jb_init_ms": (-1, 10000),
    "jb_max_ms": (-1, 10000),
    "rx_drop_pct": (0, 100),
    "tx_drop_pct": (0, 100),
    "sip_t1_ms": (1, 60000),
    "sip_t2_ms": (1, 60000),
    "sip_t4_ms": (1, 60000),
    "sip_timeout_ms": (1, 600000),
}


@dataclass
class Config:
    """Settings of an account and of the endpoint, public as `simple_phone.Settings`.

    The keyword arguments of AsyncPhone and Phone are these fields. Changing
    `phone.settings` by hand changes nothing: a few fields change with
    `phone.configure()`, the rest when the account or the phone is opened again.
    "Process-wide" fields are shared by every account. Values out of range raise
    ValueError.

    Example:
        ```python
        from simple_phone import AsyncPhone, Settings

        settings = Settings(server="pbx.example.com", user="1001", codec="G722,PCMA")
        phone = AsyncPhone(settings, password="...")
        ```
    """

    # account
    server: str = ""
    """Host of the registrar. `server` and `user` go together: with neither, the
    phone only opens PJSIP, and accounts come from `phone.account()`.
    """
    user: str = ""
    """The extension, the user part of the account's URI. See `server`."""
    port: int = 5060
    """Port of `server`, 1 to 65535."""
    auth_user: str | None = None
    """Digest login. None: `user`."""
    domain: str | None = None
    """Domain of the account's URI. None: `server`."""
    proxy: str | None = None
    """SIP URI of an outbound proxy, the route of every request. None: requests
    go to `server:port`, and a URI with another host or port goes straight there.
    """
    register: bool = True
    """Send REGISTER. False for a trunk, or calls between local accounts."""
    auto_register: bool = True
    """With `register`: register as the account opens, and wait for it. False:
    only when `phone.register()` is called.
    """
    account_id: str = "default"
    """Name of the account in this process, without spaces. `phone.account()`
    takes `user`, or the profile's file name.
    """
    display_name: str = ""
    """Name in From and Contact: `"Name" <sip:...>`. Empty: none."""
    register_expires: int = 300
    """Expires asked in REGISTER, in seconds, 1 to 86400."""
    register_retry: int = 300
    """Seconds before a failed REGISTER is tried again, to 86400. 0: never."""
    register_headers: tuple[str, ...] = ()
    """Headers added to REGISTER only, each as "Name: value"."""
    # media
    media: str = "silent"
    """What a call sends: "silent", "echo" (what it receives), "wav" (the file
    in `wav`) or "mic".
    """
    wav: str = "reference.wav"
    """The WAV file sent with `media="wav"`."""
    wav_loop: bool = False
    """Repeat `wav` until the call ends. False: play it once."""
    speaker: bool = False
    """Play the received audio on the sound card."""
    record: str | None = None
    """Path of a WAV to record the call to. None: no recording."""
    record_mix: str = "received"
    """What `record` keeps: "received", "both" (the two sides mixed) or
    "stereo" (received on the left, sent on the right).
    """
    codec: str = "auto"
    """Codecs offered and accepted: "auto" (PCMA, PCMU), or names separated by
    commas, in order of preference, such as "G722,PCMU".
    """
    capture_device: int | None = None
    """Microphone, an `id` from `phone.devices()`. None: the system's default.
    Process-wide.
    """
    playback_device: int | None = None
    """Speaker, an `id` from `phone.devices()`. None: the system's default.
    Process-wide.
    """
    ec_tail: int = 200
    """Tail of the echo canceller, in ms. 0: no canceller. Process-wide."""
    amd: bool = True
    """Classify who answers outgoing calls: person, machine, announcement."""
    # AMD limits (Asterisk's defaults); voice counts from the first voice
    amd_initial_silence_ms: int = 2500
    """AMD: with nobody speaking for this long after the answer, the result is
    "silence". 100 to 60000 ms.
    """
    amd_greeting_ms: int = 2000
    """AMD: speech longer than this is "machine". 100 to 60000 ms. Asterisk
    uses 1500.
    """
    amd_after_greeting_silence_ms: int = 800
    """AMD: this much quiet after a short hello is "human". 100 to 60000 ms."""
    amd_total_ms: int = 5000
    """AMD: with no decision after this long, the result is "unsure" ("machine"
    if answered at once without ringing). 500 to 60000 ms.
    """
    amd_voice_rms: int = 400
    """AMD: a frame whose RMS level is below this is silence. 1 to 32767, on the
    scale of 16-bit samples.
    """
    amd_max_words: int = 6
    """AMD: this many words in the greeting is "machine". 1 to 100. Asterisk
    uses 3.
    """
    follow_redirects: bool = False
    """Follow the new target of a 3xx answer, as httpx does."""
    accept_transfers: bool = True
    """A REFER received is accepted (202). False: declined (603)."""
    prack: str = "off"
    """Reliable provisional answers, 100rel (RFC 3262): "off", "optional" or
    "mandatory".
    """
    session_timer: str = "off"
    """Session timers (RFC 4028): "off", "optional", "required" or "always"."""
    session_expires: int = 0
    """Session-Expires with `session_timer` on, in seconds: 90 to 86400.
    0: PJSUA's 1800.
    """
    hold_type: str = "rfc3264"
    """How hold is signalled: "rfc3264" (a=sendonly) or "rfc2543" (c=0.0.0.0)."""
    text: bool = False
    """Offer a T.140 real-time text stream (RFC 4103), for `call.send_text()`."""
    mwi: bool = False
    """Subscribe to message-summary: voicemail status as `Phone.Mwi` events."""
    publish: bool = False
    """Send what `set_presence()` says to the server with PUBLISH (RFC 3903)."""
    # network and timing
    local_port: int = 5070
    """Local SIP port, 0 to 65535. 0: any free port."""
    rtp_port: int = 40000
    """First local RTP port, even, 1024 to 65534."""
    rtp_range: int = 100
    """How many ports follow `rtp_port`, 2 to 64510. A call takes two (RTP and
    RTCP).
    """
    log_level: int = 3
    """PJSIP log lines up to this level become `Phone.Log` events (higher is
    more detail). Process-wide.
    """
    stats_interval: float = 1
    """Seconds between `Call.Stats` events, above 0. Process-wide."""
    transport: str = "udp"
    """SIP transport: "udp", "tcp" or "tls"."""
    bind_address: str = ""
    """Local address the SIP transport binds to. Empty: any."""
    public_address: str = ""
    """Address to announce in SIP and RTP instead of the local one, for a phone
    behind NAT. Empty: the local one.
    """
    stun_servers: tuple[str, ...] = ()
    """STUN servers, as "host" or "host:port". Process-wide."""
    ice: bool = False
    """Use ICE to find a path for the media."""
    turn_server: str = ""
    """TURN relay as "host:port"; needs `ice`. Empty: none."""
    turn_user: str = ""
    """User name on the TURN server."""
    turn_password: str = ""
    """Password on the TURN server."""
    tls_ca_file: str = ""
    """PEM file of the authorities that may sign the server's certificate.
    Empty: the system's. Not on Windows, which uses its certificate store.
    """
    tls_verify: bool = True
    """Check the server's certificate."""
    tls_cert_file: str = ""
    """PEM certificate we present (mutual TLS, incoming calls). Not on Windows."""
    tls_key_file: str = ""
    """PEM private key of `tls_cert_file`. Not on Windows."""
    srtp: str = "disabled"
    """Media encryption: "disabled", "optional" or "mandatory"."""
    keepalive: int = 15
    """Seconds between UDP keep-alives to the registrar, to 3600. 0: off."""
    contact_rewrite: bool = True
    """Put in Contact the address the registrar saw."""
    via_rewrite: bool = True
    """Put in Via the address the registrar saw."""
    sdp_nat_rewrite: bool = False
    """Put in the SDP address (c=) the one the registrar saw."""
    qos: bool = False
    """Mark packets with DSCP: SIP as signalling (CS3), RTP as voice (EF).
    Process-wide.
    """
    rtcp_mux: bool = False
    """RTP and RTCP on one port (RFC 5761)."""
    rtcp_xr: bool = False
    """Send RTCP-XR VoIP metrics (RFC 3611); they are in the report's
    `raw["streams"]`.
    """
    capture_rtp: bool = False
    """Keep a copy of each RTP and RTCP packet of a call, in `call.rtp`."""
    max_calls: int = 1
    """Calls the PJSIP endpoint takes at once, 1 to 128. AsyncPhone and Phone
    always set 128: use `Limits` for the calls you dial.
    """
    compact_headers: bool = False
    """Send header names in compact form (i:, f:, v:..., RFC 3261).
    Process-wide.
    """
    user_agent: str = ""
    """User-Agent header of every request. Empty: none. Process-wide."""
    # media tuning, process-wide
    ptime: int = 0
    """Milliseconds of audio per RTP packet, to 120. 0: the codec's own (20).
    Process-wide.
    """
    vad: bool = False
    """Silence suppression: no RTP while quiet. Process-wide."""
    jb_init_ms: int = -1
    """Initial delay of the jitter buffer, to 10000 ms. -1: PJSUA's.
    Process-wide.
    """
    jb_max_ms: int = -1
    """Maximum delay of the jitter buffer, to 10000 ms. -1: PJSUA's.
    Process-wide.
    """
    rx_drop_pct: int = 0
    """Percentage of received RTP to drop, 0 to 100, to simulate loss.
    Process-wide.
    """
    tx_drop_pct: int = 0
    """Percentage of sent RTP to drop, 0 to 100. Process-wide."""
    # SIP transaction timers (RFC 3261), process-wide
    sip_t1_ms: int = 500
    """SIP timer T1 of RFC 3261 (round-trip estimate), 1 to 60000 ms.
    Process-wide.
    """
    sip_t2_ms: int = 4000
    """SIP timer T2 of RFC 3261 (longest retransmission interval), 1 to
    60000 ms. Process-wide.
    """
    sip_t4_ms: int = 5000
    """SIP timer T4 of RFC 3261 (longest a message stays in the network), 1 to
    60000 ms. Process-wide.
    """
    sip_timeout_ms: int = 32000
    """A request without a final answer fails (408) after this long, 1 to
    600000 ms. Process-wide.
    """
    accept_bodies: tuple[str, ...] | None = None
    """Body types the application understands besides the SDP, such as
    ("application/ISUP",): an incoming INVITE that requires another one gets
    415. (): only the SDP. None: nothing is refused.
    """
    auto_ringing: bool = True
    """Answer an incoming INVITE with 180 Ringing at once. False: the
    application sends it, with `call.answer(180, bodies=[...])`.
    """

    def __post_init__(self):
        self.domain = self.domain or self.server
        if bool(self.server) != bool(self.user):
            raise ValueError("server and user are required")
        for name, allowed in CHOICES.items():
            if getattr(self, name) not in allowed:
                raise ValueError(f"{name} must be one of {', '.join(allowed)}")
        for name, (low, high) in RANGES.items():
            if not low <= getattr(self, name) <= high:
                raise ValueError(f"{name} must be between {low} and {high}")
        if self.rtp_port % 2:
            raise ValueError("rtp_port must be even")
        if self.rtp_port + self.rtp_range > 65535:
            raise ValueError("rtp_port + rtp_range must fit below 65536")
        if 0 < self.session_expires < 90:
            raise ValueError("session_expires must be 0 or at least 90 (RFC 4028)")
        if any(c in self.display_name + self.user_agent for c in "\r\n"):
            raise ValueError("display_name and user_agent must be one line")
        accept = self.accept_bodies
        if accept is not None and (
            not isinstance(accept, (tuple, list))  # a TOML profile gives a list
            or not all(isinstance(x, str) and MIME_TYPE.fullmatch(x) for x in accept)
        ):
            raise ValueError("accept_bodies must be a list of type/subtype")
        if self.turn_server and not self.ice:
            raise ValueError("TURN requires ICE")
        if not math.isfinite(self.stats_interval) or self.stats_interval <= 0:
            raise ValueError("stats_interval must be positive and finite")

    def uri(self, target) -> str:
        """'1002' becomes sip:1002@domain, '1002@host' sip:1002@host; a
        sip: URI is kept as is."""
        if target.startswith(("sip:", "sips:")):
            return target
        if "@" in target:
            return f"sip:{target}"
        return f"sip:{target}@{self.domain}"

    @property
    def route(self) -> str:
        """Where the requests of the account go: `proxy`, or its server. `hide`
        is PJSIP's: it follows the route and writes no Route header."""
        if self.proxy:
            return self.proxy
        kind = "" if self.transport == "udp" else f";transport={self.transport}"
        return f"<sip:{self.server}:{self.port}{kind};lr;hide>"

    def by_route(self, uri) -> bool:
        """Whether a request to `uri` takes the route. Without a proxy, a URI
        with another host or port goes straight there."""
        if self.proxy:
            return True
        found = HOST_PORT.search(uri)
        if found is None:
            return False
        host, port = found[1].lower(), int(found[2] or self.port)
        hosts = (self.server.lower(), (self.domain or self.server).lower())
        return host in hosts and port == self.port
