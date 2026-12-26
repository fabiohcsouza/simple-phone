import unittest

from simple_phone import Trace, redact
from simple_phone.core.sip import SipMessage, dialog_state

COMPACT_NOTIFY = (
    "NOTIFY sip:1001@10.0.0.2:5070 SIP/2.0\r\n"
    "v: SIP/2.0/UDP 10.0.0.1:5060;branch=z9hG4bK1\r\n"
    "f: <sip:1002@pbx>;tag=a\r\n"
    "t: <sip:1001@pbx>;tag=b\r\n"
    "i: abc@pbx\r\n"
    "CSeq: 2 NOTIFY\r\n"
    "o: dialog\r\n"
    "c: application/dialog-info+xml\r\n"
    "l: 0\r\n"
    "\r\n"
    '<dialog-info entity="sip:1002@pbx"><dialog id="1">'
    "<state>confirmed</state></dialog></dialog-info>"
)


class CompactHeadersTest(unittest.TestCase):
    def test_compact_names_read_as_full_names(self):
        msg = SipMessage(direction="RX", transport="UDP", peer="10.0.0.1:5060",
                         raw=COMPACT_NOTIFY)  # fmt: skip
        self.assertEqual(msg.call_id, "abc@pbx")
        self.assertEqual(msg.headers["event"], "dialog")
        self.assertEqual(msg.headers["content-type"], "application/dialog-info+xml")
        self.assertEqual(msg.cseq_method, "NOTIFY")
        self.assertEqual(dialog_state(msg)[:2], ("sip:1002@pbx", "confirmed"))


def received(raw):
    raw = raw.decode("utf-8", "surrogateescape")
    return SipMessage(direction="RX", transport="UDP", peer="10.0.0.1:5060", raw=raw)


class BytesTest(unittest.TestCase):
    def test_a_reason_that_is_not_utf_8_can_be_printed(self):
        trace = Trace([received(b"SIP/2.0 480 N\xe3o\r\nCSeq: 1 INVITE\r\n\r\n")])
        self.assertIn("480 N\\xe3o", trace.ladder())
        trace.text().encode()

    def test_redact_counts_the_bytes_of_the_body(self):
        body = b"a=ice-pwd:secret\r\n\xff\x00"
        head = b"INVITE sip:a@b SIP/2.0\r\nContent-Length: 99\r\n\r\n"
        clean = received(
            redact(received(head + body).raw).encode("utf-8", "surrogateescape")
        )
        self.assertEqual(clean.body, b"a=ice-pwd:<removed>\r\n\xff\x00")
        self.assertEqual(int(clean.headers["content-length"]), len(clean.body))

    def test_parts_without_headers_and_a_boundary_never_named(self):
        head = b"INFO sip:a@b SIP/2.0\r\nContent-Type: multipart/mixed"
        named = received(head + b";boundary=x\r\n\r\n--x\r\n\r\nhi\r\n--x--\r\n")
        self.assertEqual([(b.content_type, b.data) for b in named.bodies],
                         [("text/plain", b"hi")])  # fmt: skip
        unnamed = received(head + b"\r\n\r\n--x\r\n\r\nhi")
        self.assertEqual([b.data for b in unnamed.bodies], [b"--x\r\n\r\nhi"])

    def test_a_strange_boundary_breaks_nothing(self):
        for boundary in (
            b"boundary*=idna'e'%ff",
            b"boundary*=a\x00'e'x",
            b"boundary*" + b"9" * 5000 + b"=x",
            b"boundary=",
        ):
            head = b"INVITE sip:a@b SIP/2.0\r\nContent-Type: multipart/mixed;"
            message = received(head + boundary + b"\r\n\r\nhello")
            self.assertEqual([b.data for b in message.bodies], [b"hello"])
            Trace([message]).text()

    def test_the_boundary_is_read_as_bytes(self):
        head = b'INVITE sip:a@b SIP/2.0\r\nContent-Type: multipart/mixed;boundary="\xff (1)"'
        part = b"--\xff (1)\r\nContent-Type: application/sdp\r\n\r\nv=0"
        message = received(head + b"\r\n\r\n" + part + b"\r\n--\xff (1)--")
        self.assertEqual([b.data for b in message.bodies], [b"v=0"])

    def test_lines_that_end_in_a_lone_lf(self):
        head = b"INVITE sip:a@b SIP/2.0\nContent-Type: "
        plain = received(head + b"application/sdp\n\nv=0\na=x:1\n")
        self.assertEqual(plain.label, "INVITE (SDP)")
        self.assertEqual(plain.body, b"v=0\na=x:1\n")
        self.assertEqual(set(plain.headers), {"content-type"})
        parts = b"\n\n--b\nContent-Type: application/sdp\n\nv=0\n--b--\n"
        mixed = received(head + b"multipart/mixed;boundary=b" + parts)
        self.assertEqual([b.data for b in mixed.bodies], [b"v=0"])


if __name__ == "__main__":
    unittest.main()
