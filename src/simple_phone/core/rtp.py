"""The RTP and RTCP packets of a call (Settings.capture_rtp)."""

import struct
from dataclasses import dataclass, field

# rtp_copy() in packaging/pjsua2_extra.i writes it before each packet
_RECORD = struct.Struct("=qI??64s64s")


@dataclass(frozen=True)
class RtpPacket:
    """An RTP or RTCP packet of a call, copied at PJSIP's media transport."""

    at: float
    """When it passed, in epoch seconds."""
    direction: str
    """TX (sent) or RX (received)."""
    kind: str
    """RTP or RTCP."""
    source: str
    """Where it came from, host:port."""
    target: str
    """Where it went, host:port."""
    data: bytes = field(repr=False)
    """The packet from its RTP header on; with SRTP, decrypted."""


def read_packets(records: bytes) -> list[RtpPacket]:
    packets, start = [], 0
    while start < len(records):
        micros, size, sent, rtcp, source, target = _RECORD.unpack_from(records, start)
        start += _RECORD.size
        packets.append(
            RtpPacket(
                at=micros / 1_000_000,
                direction="TX" if sent else "RX",
                kind="RTCP" if rtcp else "RTP",
                source=source.partition(b"\0")[0].decode(),
                target=target.partition(b"\0")[0].decode(),
                data=records[start : start + size],
            )
        )
        start += size
    return packets
