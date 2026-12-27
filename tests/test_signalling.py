"""SIP over UDP that a PBX on the same machine never shows: lost, repeated and
late messages. The far end is a bare socket that sends exactly what we tell it."""

import asyncio
import itertools
import shutil
import socket
import subprocess
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from test_api import local, until

from simple_phone import AsyncPhone, Body, Call, CallFailed, Limits
from simple_phone.core import call as core_call
from simple_phone.core.sip import SipMessage

ECHOED = ("via", "from", "to", "call-id", "cseq")
# NUL, 0xFF, CRLF, an empty line and what looks like a boundary
ISUP = b"\x01\x00\x48\xff\r\n\r\n--\x00\r\n--x\n\xc3"


def isup(name):
    return Body(
        "application/ISUP;version=itu-t92+;base=itu-t92+",
        name + ISUP,
        "signal;handling=optional",
    )


# the most data one "application/ISUP" body without a disposition takes
MOST = core_call.MAX_BODIES_BYTES - core_call.PART_BYTES - len("application/ISUP")


def method(lines):
    return lines[0].split(" ")[0]


def header(lines, name):
    return next(x for x in lines if x.lower().startswith(f"{name}:"))


class Peer:
    """A SIP user agent written by hand: nothing happens that the test does
    not ask for, not even a retransmission."""

    def __init__(self):
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.settimeout(5)
        self.port = self.sock.getsockname()[1]
        self.uri = f"sip:peer@127.0.0.1:{self.port}"
        self.contact = f"Contact: <{self.uri}>"
        self.sdp = "\r\n".join(
            [
                "v=0",
                "o=- 1 1 IN IP4 127.0.0.1",
                "s=-",
                "c=IN IP4 127.0.0.1",
                "t=0 0",
                "m=audio 45998 RTP/AVP 8",
                "a=rtpmap:8 PCMA/8000",
                "",
            ]
        )

    async def raw(self, wanted):
        """The bytes of the next message that starts with `wanted`, and who
        sent it."""
        while True:
            data, address = await asyncio.to_thread(self.sock.recvfrom, 65535)
            if data.startswith(wanted.encode()):
                return data, address

    async def receive(self, wanted):
        """The same as lines of text."""
        data, address = await self.raw(wanted)
        return data.decode().split("\r\n"), address

    async def message(self, wanted):
        """The same parsed, and the request to answer()."""
        data, address = await self.raw(wanted)
        parsed = SipMessage("RX", "", "", data.decode("utf-8", "surrogateescape"))
        head = data.split(b"\r\n\r\n")[0].decode().split("\r\n")
        return parsed, (head, address)

    async def silence(self, unwanted, seconds):
        """Whether nothing that starts with `unwanted` arrives for a while."""
        try:
            async with asyncio.timeout(seconds):
                await self.receive(unwanted)
        except TimeoutError:
            return True
        return False

    def send(self, lines, address, body="", kind="application/sdp"):
        data = body if isinstance(body, bytes) else body.encode()
        kinds = [f"Content-Type: {kind}"] if data else []
        head = [*lines, *kinds, f"Content-Length: {len(data)}", "", ""]
        self.sock.sendto("\r\n".join(head).encode() + data, address)

    def answer(self, request, status, body="", tag="peer"):
        lines, address = request
        echo = [x for x in lines if x.split(":")[0].lower() in ECHOED]
        echo = [f"{x};tag={tag}" if x.lower().startswith("to:") else x for x in echo]
        self.send([f"SIP/2.0 {status}", *echo, self.contact], address, body)

    def invite(self, user, branch="z9hG4bK-one"):
        return [
            f"INVITE sip:{user}@127.0.0.1:5090 SIP/2.0",
            f"Via: SIP/2.0/UDP 127.0.0.1:{self.port};branch={branch}",
            f"From: <{self.uri}>;tag=caller",
            f"To: <sip:{user}@127.0.0.1>",
            "Call-ID: by-hand",
            "CSeq: 1 INVITE",
            "Max-Forwards: 70",
            self.contact,
        ]

    def ack(self, invite, answer):
        uri = header(answer, "contact").split("<")[1].split(">")[0]
        changed = {
            "via": f"Via: SIP/2.0/UDP 127.0.0.1:{self.port};branch=z9hG4bK-ack",
            "to": header(answer, "to"),
            "cseq": "CSeq: 1 ACK",
        }
        rest = [changed.get(x.split(":")[0].lower(), x) for x in invite[1:]]
        return [f"ACK {uri} SIP/2.0", *rest]


class SignallingTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.phone = AsyncPhone(local("1001", "a", 46000), limits=Limits(max_calls=8))
        await self.phone.__aenter__()
        self.addAsyncCleanup(self.phone.close)
        self.peer = Peer()
        self.addCleanup(self.peer.sock.close)

    async def hang_up(self, call):
        closing = asyncio.ensure_future(call.hangup())
        self.peer.answer(await self.peer.receive("BYE"), "200 OK")
        await closing

    async def test_a_lost_invite_is_sent_again(self):
        call = await self.phone.dial(self.peer.uri)
        first, _ = await self.peer.receive("INVITE")  # as if it never arrived
        again = await self.peer.receive("INVITE")
        self.assertEqual(header(again[0], "cseq"), header(first, "cseq"))
        self.assertEqual(header(again[0], "via"), header(first, "via"))
        self.peer.answer(again, "200 OK", self.peer.sdp)
        await call.answered(timeout=5)
        await self.peer.receive("ACK")
        await self.hang_up(call)

    async def test_a_repeated_200_gets_another_ack(self):
        call = await self.phone.dial(self.peer.uri)
        invite = await self.peer.receive("INVITE")
        self.peer.answer(invite, "200 OK", self.peer.sdp)
        await self.peer.receive("ACK")  # lost: the peer repeats its 200
        self.peer.answer(invite, "200 OK", self.peer.sdp)
        await self.peer.receive("ACK")
        await call.answered(timeout=5)
        confirmed = [
            e
            for e in call.timeline
            if isinstance(e, Call.StateChanged) and e.state == "CONFIRMED"
        ]
        self.assertEqual(len(confirmed), 1)
        await self.hang_up(call)

    async def test_late_provisional_responses_change_nothing(self):
        call = await self.phone.dial(self.peer.uri)
        invite = await self.peer.receive("INVITE")
        self.peer.answer(invite, "183 Session Progress", self.peer.sdp)
        self.peer.answer(invite, "180 Ringing")
        self.peer.answer(invite, "200 OK", self.peer.sdp)
        self.peer.answer(invite, "180 Ringing")  # overtaken by the 200
        await call.answered(timeout=5)
        await asyncio.sleep(0.3)
        states = [e.state for e in call.timeline if isinstance(e, Call.StateChanged)]
        self.assertEqual(states[-1], "CONFIRMED")
        await self.hang_up(call)

    async def test_a_repeated_rejection_is_one_failure(self):
        call = await self.phone.dial(self.peer.uri)
        invite = await self.peer.receive("INVITE")
        for _ in range(2):
            self.peer.answer(invite, "486 Busy Here")
            await self.peer.receive("ACK")
        with self.assertRaises(CallFailed) as failure:
            await call.answered(timeout=5)
        self.assertEqual(failure.exception.code, 486)

    async def test_a_repeated_invite_is_one_call_and_200_waits_for_its_ack(self):
        incoming = []
        self.phone.on(AsyncPhone.Incoming)(lambda e: incoming.append(e.call))
        invite, address = self.peer.invite("1001"), ("127.0.0.1", 5090)
        for _ in range(3):  # the same transaction: one call
            self.peer.send(invite, address, self.peer.sdp)
        await until(lambda: incoming)
        await asyncio.sleep(0.2)
        self.assertEqual(len(incoming), 1)
        call = incoming[0]
        await call.answer()
        first, _ = await self.peer.receive("SIP/2.0 200")
        again, _ = await self.peer.receive("SIP/2.0 200")  # no ACK yet
        self.assertEqual(header(again, "to"), header(first, "to"))
        self.peer.send(self.peer.ack(invite, again), address)
        await until(lambda: call.state == "CONFIRMED")
        await asyncio.sleep(0.2)  # what was on its way
        self.assertTrue(await self.peer.silence("SIP/2.0 200", 4.5))
        await self.hang_up(call)

    async def test_the_trace_keeps_every_byte(self):
        incoming = []
        self.phone.on(AsyncPhone.Incoming)(lambda e: incoming.append(e.call))
        isup = b"\x01\x00\x48\xff\r\n\r\n--\x00\r\n--x\n\xc3"
        body = b"\r\n".join(
            [
                b"--cut-here",
                b"Content-Type: application/ISUP;version=itu-t92+",
                b"Content-Disposition: signal;handling=optional",
                b"",
                isup,
                b"--cut-here",
                b"Content-Type: application/sdp",
                b"",
                self.peer.sdp.encode(),
                b"--cut-here--",
                b"",
            ]
        )
        invite, address = self.peer.invite("1001"), ("127.0.0.1", 5090)
        kind = 'multipart/mixed;\r\n boundary="cut-here"'  # a folded header
        self.peer.send(invite, address, body, kind)
        await until(lambda: incoming)
        call = incoming[0]
        await call.answer()
        ok, _ = await self.peer.receive("SIP/2.0 200")
        self.peer.send(self.peer.ack(invite, ok), address)
        await until(lambda: call.state == "CONFIRMED")
        await self.hang_up(call)

        received = call.trace[0]
        self.assertEqual(received.body, body)
        self.assertTrue(received.raw.startswith("INVITE sip:1001@127.0.0.1:5090"))
        self.assertEqual(received.raw.encode("utf-8", "surrogateescape"), received.data)
        self.assertTrue(received.has_sdp)
        first, second = received.bodies
        self.assertEqual(first.content_type, "application/ISUP;version=itu-t92+")
        self.assertEqual(first.disposition, "signal;handling=optional")
        self.assertEqual(first.data, isup)
        self.assertEqual(second.data, self.peer.sdp.encode())
        self.assertEqual(second.disposition, "")
        answer = next(m for m in call.trace if m.code == 200)
        self.assertEqual([b.content_type for b in answer.bodies], ["application/sdp"])
        self.assertEqual(answer.bodies[0].data, answer.body)
        self.assertEqual(call.trace[-1].bodies, [])

        with tempfile.TemporaryDirectory() as folder:
            capture = call.trace.save(Path(folder) / "call.pcapng")
            self.assertIn(body, capture.read_bytes())
            text = call.trace.save(Path(folder) / "call.txt").read_text()
        self.assertIn("\\x01\\x00H\\xff", text)
        self.assertIn("m=audio 45998", text)

    def assert_bodies(self, message, *sent):
        """The parts that are not the SDP are the ones sent, byte by byte, and
        there is one SDP."""
        self.assertEqual(
            message.headers["content-type"].split(";")[0], "multipart/mixed"
        )
        *parts, sdp = message.bodies
        self.assertEqual(parts, list(sent))
        self.assertEqual(sdp.content_type, "application/sdp")
        self.assertTrue(sdp.data.startswith(b"v=0"), sdp.data)

    def assert_alone(self, message, sent):
        self.assertEqual(message.body, sent.data)
        self.assertEqual(message.headers["content-type"], sent.content_type)
        self.assertEqual(
            message.headers.get("content-disposition", ""), sent.disposition
        )

    async def test_bodies_of_a_call_we_make(self):
        iam, sus, rel = isup(b"iam"), isup(b"sus"), isup(b"rel")
        call = await self.phone.dial(self.peer.uri, bodies=[iam])
        invite, request = await self.peer.message("INVITE")
        self.assert_bodies(invite, iam)
        self.peer.answer(request, "200 OK", self.peer.sdp)
        await call.answered(5)
        asking = asyncio.ensure_future(call.request("INFO", bodies=[sus]))
        info, request = await self.peer.message("INFO")
        self.assert_alone(info, sus)
        self.peer.answer(request, "200 OK")
        await asking
        closing = asyncio.ensure_future(call.hangup(bodies=[rel]))
        bye, request = await self.peer.message("BYE")
        self.assert_alone(bye, rel)
        self.peer.answer(request, "200 OK")
        await closing
        with tempfile.TemporaryDirectory() as folder:
            saved = call.trace.save(Path(folder, "call.pcapng"))
            written = Path(saved).read_bytes()
        for body in (iam, sus, rel):
            self.assertIn(body.data, written)

    async def test_bodies_of_a_request_outside_a_call(self):
        one, two = isup(b"one"), Body("text/plain", b"two")
        for sent in ([one], [one, two]):
            asking = asyncio.ensure_future(
                self.phone.request("OPTIONS", self.peer.uri, bodies=sent)
            )
            options, request = await self.peer.message("OPTIONS")
            if len(sent) == 1:
                self.assert_alone(options, one)
            else:
                self.assertEqual(options.bodies, sent)
                self.assertNotIn("content-disposition", options.headers)
            self.peer.answer(request, "200 OK")
            await asking

    async def ringing(self, *extra):
        """An incoming call of the peer, ringing, and its INVITE."""
        incoming = []
        self.phone.on(AsyncPhone.Incoming)(lambda e: incoming.append(e.call))
        invite = [*self.peer.invite("1001"), *extra]
        self.peer.send(invite, ("127.0.0.1", 5090), self.peer.sdp)
        await until(lambda: incoming)
        return incoming[0], invite

    async def finish(self, invite, ok):
        address = ("127.0.0.1", 5090)
        head = ok.data.split(b"\r\n\r\n")[0].decode().split("\r\n")
        self.peer.send(self.peer.ack(invite, head), address)

    async def test_each_answer_has_its_own_bodies(self):
        call, invite = await self.ringing()
        acm, cpg, anm = isup(b"acm"), isup(b"cpg"), isup(b"anm")
        for sent in (acm, cpg):
            await call.answer(183, bodies=[sent])
            progress, _ = await self.peer.message("SIP/2.0 183")
            self.assert_bodies(progress, sent)
        await call.answer(bodies=[anm])
        ok, _ = await self.peer.message("SIP/2.0 200")
        self.assert_bodies(ok, anm)
        again, _ = await self.peer.message("SIP/2.0 200")  # no ACK yet
        self.assertEqual(again.data, ok.data)
        await self.finish(invite, ok)
        await until(lambda: call.state == "CONFIRMED")
        await self.hang_up(call)

    async def test_an_answer_without_bodies_after_one_with_them(self):
        call, invite = await self.ringing()
        await call.answer(180, bodies=[isup(b"acm")])  # no SDP in a 180
        ringing, _ = await self.peer.message("SIP/2.0 180 Ringing\r\n")
        while not ringing.body:  # the 180 the phone sends by itself
            ringing, _ = await self.peer.message("SIP/2.0 180")
        self.assertEqual(ringing.bodies, [isup(b"acm")])
        await call.answer(183, bodies=[isup(b"cpg")])
        progress, _ = await self.peer.message("SIP/2.0 183")
        self.assert_bodies(progress, isup(b"cpg"))
        await call.answer()
        ok, _ = await self.peer.message("SIP/2.0 200")
        self.assertEqual(ok.headers["content-type"], "application/sdp")
        self.assertNotIn("content-disposition", ok.headers)
        await self.finish(invite, ok)
        await until(lambda: call.state == "CONFIRMED")
        await self.hang_up(call)

    async def test_no_ringing_until_the_application_sends_it(self):
        """auto_ringing off: the 180 is the application's, with its body, and
        the call then takes its answer."""
        await self.phone.configure(auto_ringing=False)
        incoming = []
        self.phone.on(AsyncPhone.Incoming)(lambda e: incoming.append(e.call))
        acm, anm = isup(b"acm"), isup(b"anm")
        self.peer.send(self.peer.invite("1001"), ("127.0.0.1", 5090), self.peer.sdp)
        await until(lambda: incoming)
        call = incoming[0]
        self.assertFalse([m for m in call.trace if m.code == 180])  # none of PJSIP's
        await call.answer(180, bodies=[acm])
        ringing, _ = await self.peer.message("SIP/2.0 180")
        self.assertEqual(ringing.bodies, [acm])
        self.assertEqual(call.state, "EARLY")
        await call.answer(bodies=[anm])
        ok, _ = await self.peer.message("SIP/2.0 200")
        self.assert_bodies(ok, anm)
        await self.finish(self.peer.invite("1001"), ok)
        await until(lambda: call.state == "CONFIRMED")
        await self.hang_up(call)

    async def test_a_rejection_carries_its_body_alone(self):
        call, _ = await self.ringing()
        await call.answer(183, bodies=[isup(b"acm")])
        await self.peer.message("SIP/2.0 183")
        await call.reject(486, bodies=[isup(b"rel")])
        busy, _ = await self.peer.message("SIP/2.0 486")
        self.assert_alone(busy, isup(b"rel"))

    async def test_bodies_in_reliable_answers(self):
        """With 100rel PJSIP sends a clone of each answer, keeps those that
        wait for a PRACK, and puts the SDP only in the first."""
        await self.phone.close()
        settings = replace(local("1001", "a", 46000), prack="mandatory")
        self.phone = AsyncPhone(settings)
        await self.phone.__aenter__()
        self.addAsyncCleanup(self.phone.close)
        call, invite = await self.ringing("Supported: 100rel")
        acm, cpg, anm = isup(b"acm"), isup(b"cpg"), isup(b"anm")
        ringing, _ = await self.peer.message("SIP/2.0 180")
        self.prack(invite, ringing, 2)
        await self.peer.message("SIP/2.0 200")  # of the PRACK
        await call.answer(183, bodies=[acm])
        first, _ = await self.peer.message("SIP/2.0 183")
        await call.answer(183, bodies=[cpg])  # both wait for the PRACK
        await call.answer(bodies=[anm])
        self.assert_bodies(first, acm)
        self.prack(invite, first, 3)
        second, _ = await self.peer.message("SIP/2.0 183")
        self.assertEqual(second.bodies, [cpg])
        self.prack(invite, second, 4)
        ok, _ = await self.peer.message("SIP/2.0 200")
        while ok.cseq_method != "INVITE":  # the 200 of a PRACK
            ok, _ = await self.peer.message("SIP/2.0 200")
        self.assertEqual(ok.bodies, [anm])
        await self.finish(invite, ok)
        await until(lambda: call.state == "CONFIRMED")
        await self.hang_up(call)

    def prack(self, invite, progress, cseq):
        changed = {
            "via": f"Via: SIP/2.0/UDP 127.0.0.1:{self.peer.port};branch=z9hG4bK-{cseq}",
            "to": f"To: {progress.headers['to']}",
            "cseq": f"CSeq: {cseq} PRACK",
        }
        rest = [changed.get(x.split(":")[0].lower(), x) for x in invite[1:]]
        uri = progress.headers["contact"].strip("<>")
        rack = f"RAck: {progress.headers['rseq']} 1 INVITE"
        self.peer.send([f"PRACK {uri} SIP/2.0", *rest, rack], ("127.0.0.1", 5090))

    async def test_bodies_that_could_add_headers_are_refused(self):
        bad = [
            (ValueError, Body("application/ISUP\r\nX: y", b"x")),
            (ValueError, Body("application/ISUP;a=1\nX: y", b"x")),
            (ValueError, Body("application/ISUP", b"x", "signal\r\nX: y")),
            (ValueError, Body("ISUP", b"x")),
            (ValueError, Body("", b"x")),
            (ValueError, Body("application/ISUP", b"")),
            (TypeError, Body("application/ISUP", "text")),
        ]
        for error, body in bad:
            with self.subTest(body=body):
                with self.assertRaises(error):
                    await self.phone.dial(self.peer.uri, bodies=[body])
                with self.assertRaises(error):
                    await self.phone.request("OPTIONS", self.peer.uri, bodies=[body])
        with self.assertRaises(ValueError):
            await self.phone.request("MESSAGE", self.peer.uri, "hi", bodies=[isup(b"")])
        self.assertTrue(await self.peer.silence("", 0.5))

    async def confirmed(self):
        """An answered incoming call, and a sender of INFO in its dialog."""
        call, invite = await self.ringing()
        await call.answer()
        ok, _ = await self.peer.message("SIP/2.0 200")
        await self.finish(invite, ok)
        await until(lambda: call.state == "CONFIRMED")
        cseqs = itertools.count(2)

        async def info(body=b"", kind=""):
            cseq = next(cseqs)
            changed = {
                "via": f"Via: SIP/2.0/UDP 127.0.0.1:{self.peer.port};branch=z9hG4bK-{cseq}",
                "to": f"To: {ok.headers['to']}",
                "cseq": f"CSeq: {cseq} INFO",
            }
            rest = [changed.get(x.split(":")[0].lower(), x) for x in invite[1:]]
            uri = ok.headers["contact"].strip("<>")
            lines = [f"INFO {uri} SIP/2.0", *rest]
            self.peer.send(lines, ("127.0.0.1", 5090), body, kind)
            status, _ = await self.peer.receive("SIP/2.0 ")
            self.assertEqual(status[0], "SIP/2.0 200 OK")
            self.assertEqual(header(status, "cseq"), f"CSeq: {cseq} INFO")

        return call, info

    def assert_answered_once(self, call, infos):
        """PJSUA or we answered each INFO, never both."""
        sent = [
            e.message
            for e in call.timeline
            if isinstance(e, Call.Sip) and e.message.direction == "TX"
        ]
        answers = [m.cseq_method for m in sent if m.cseq_method == "INFO"]
        self.assertEqual(len(answers), infos)

    async def test_info_is_answered_and_its_content_given(self):
        call, info = await self.confirmed()

        def got():
            return [e for e in call.timeline if isinstance(e, Call.Info)]

        data = isup(b"inf").data
        await info(data, "application/ISUP;version=itu-t92+")
        mixed = (
            b"--edge\r\nContent-Type: application/ISUP\r\n"
            b"Content-Disposition: signal;handling=optional\r\n\r\n"
            + data
            + b"\r\n--edge\r\nContent-Type: text/plain\r\n\r\nhi\r\n--edge--\r\n"
        )
        await info(mixed, "multipart/mixed;boundary=edge")
        await info()
        await until(lambda: len(got()) == 3)
        self.assertEqual(
            [e.bodies for e in got()],
            [
                [Body("application/ISUP;version=itu-t92+", data)],
                [
                    Body("application/ISUP", data, "signal;handling=optional"),
                    Body("text/plain", b"hi"),
                ],
                [],
            ],
        )
        # one transaction each, with its own request_id
        seen = [e for e in call.timeline if isinstance(e, Call.Transaction)]
        ids = [e.request_id for e in seen if e.method == "INFO" and e.code == 200]
        self.assertEqual(len(set(ids)), 3)
        self.assertEqual(
            ids, [e.request_id for e in seen if e.method == "INFO" and e.code < 200]
        )
        self.assert_answered_once(call, 3)
        await self.hang_up(call)

    async def test_a_dtmf_info_is_left_to_pjsua(self):
        call, info = await self.confirmed()
        await info(b"Signal=5\r\nDuration=160\r\n", "application/dtmf-relay")
        await until(lambda: call.dtmf_received)
        self.assertEqual(call.dtmf_received, "5")
        self.assertFalse([e for e in call.timeline if isinstance(e, Call.Info)])
        self.assert_answered_once(call, 1)
        await self.hang_up(call)

    async def offer_bodies(self, accept, *parts, alone=""):
        """An INVITE of the peer with the SDP and `parts` (type, disposition),
        to a phone with `accept` as accept_bodies."""
        await self.phone.close()
        settings = replace(local("1001", "a", 46000), accept_bodies=accept)
        self.phone = AsyncPhone(settings)
        await self.phone.__aenter__()
        self.addAsyncCleanup(self.phone.close)
        incoming, self.ended = [], []
        self.phone.on(AsyncPhone.Incoming)(lambda e: incoming.append(e.call))
        self.phone.on(Call.Ended)(self.ended.append)
        body = f"--edge\r\nContent-Type: application/sdp\r\n\r\n{self.peer.sdp}\r\n"
        for kind, disposition in parts:
            body += f"--edge\r\nContent-Type: {kind}\r\n{disposition}\r\nx\r\n"
        address = ("127.0.0.1", 5090)
        invite = self.peer.invite("1001")
        kind = "multipart/mixed;boundary=edge"
        body += "--edge--\r\n"
        if alone:  # that type as the only body: no SDP
            body, kind = "x", alone
        self.peer.send(invite, address, body, kind)
        return incoming, invite

    async def test_a_required_body_we_do_not_understand_is_refused(self):
        accept = ("application/ISUP", "Application/SDP")
        for disposition in (
            "",
            "Content-Disposition: signal\r\n",
            'Content-Disposition: signal; Handling = "Required"\r\n',
        ):
            with self.subTest(disposition=disposition):
                part = ("application/QSIG", disposition)
                incoming, invite = await self.offer_bodies(accept, part)
                status, _ = await self.peer.receive("SIP/2.0 ")
                while status[0].startswith("SIP/2.0 100"):
                    status, _ = await self.peer.receive("SIP/2.0 ")
                self.assertEqual(status[0], "SIP/2.0 415 Unsupported Media Type")
                accepts = [x for x in status if x.lower().startswith("accept:")]
                self.assertEqual(
                    accepts,
                    ["Accept: application/sdp, multipart/mixed, application/ISUP"],
                )
                self.peer.send(
                    self.peer.ack(invite, [*status, "Contact: <sip:x@127.0.0.1:5090>"]),
                    ("127.0.0.1", 5090),
                )
                # as a call over max_calls: it ends without ever coming in
                await until(lambda: self.ended)
                self.assertEqual(self.ended[0].report.code, 415)
                self.assertFalse(incoming)

    async def test_bodies_that_let_the_call_ring(self):
        optional = "Content-Disposition: signal;handling=optional\r\n"
        quoted = 'Content-Disposition: signal; HANDLING="Optional"\r\n'
        cases = [
            ((), "application/QSIG", optional),
            ((), "application/QSIG", quoted),
            (("application/ISUP",), "APPLICATION/isup;version=itu-t92+", ""),
            (("application/ISUP",), "multipart/alternative;boundary=in", ""),
            (None, "application/QSIG", ""),
        ]
        for accept, kind, disposition in cases:
            with self.subTest(accept=accept, kind=kind, disposition=disposition):
                incoming, _ = await self.offer_bodies(accept, (kind, disposition))
                await self.peer.receive("SIP/2.0 180")
                await until(lambda got=incoming: got)

    async def test_accept_bodies_are_types_without_parameters(self):
        for bad in ("a/b", ("ISUP",), ("a/b;c=1",), ("a/b\r\nX: y",), ("a/b, c/d",)):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                replace(local("1001", "a", 46000), accept_bodies=bad)
        replace(local("1001", "a", 46000), accept_bodies=["application/ISUP"])

    async def test_a_body_without_sdp_follows_accept_bodies(self):
        accept = ("application/ISUP",)
        incoming, _ = await self.offer_bodies(accept, alone="application/QSIG")
        status, _ = await self.peer.receive("SIP/2.0 4")
        self.assertEqual(status[0], "SIP/2.0 415 Unsupported Media Type")
        self.assertFalse(incoming)
        incoming, _ = await self.offer_bodies(accept, alone="application/ISUP")
        await self.peer.receive("SIP/2.0 180")
        await until(lambda: incoming)

    async def test_bodies_over_the_limit_are_refused(self):
        call, _ = await self.ringing()
        await self.peer.message("SIP/2.0 180")
        big = [Body("application/ISUP", b"x" * 501)] * 2
        for send in (
            lambda: call.answer(183, bodies=big),
            lambda: call.answer(bodies=big),
            lambda: call.answer(media="echo", bodies=big),
            lambda: call.reject(486, bodies=big),
            lambda: call.hangup(bodies=big),
            lambda: call.request("INFO", bodies=big),
            lambda: self.phone.dial(self.peer.uri, bodies=big),
            lambda: self.phone.request("OPTIONS", self.peer.uri, bodies=big),
        ):
            with self.assertRaises(ValueError):
                await send()
        most = Body("application/ISUP", b"x" * MOST)
        await call.answer(bodies=[most])
        # the first datagram since the 180: nothing of the refused ones went out
        data, _ = await self.peer.raw("")
        ok = SipMessage("RX", "", "", data.decode("utf-8", "surrogateescape"))
        self.assertEqual((ok.code, ok.cseq_method), (200, "INVITE"))
        self.assertEqual(ok.bodies[0].data, most.data)
        self.assertTrue(ok.has_sdp)

    async def test_an_invite_with_the_most_bytes_goes_out_whole(self):
        most = Body("application/ISUP", b"x" * MOST)
        await self.phone.dial(self.peer.uri, bodies=[most])
        invite, request = await self.peer.message("INVITE")
        self.assertEqual(invite.bodies[0].data, most.data)
        self.assertTrue(invite.has_sdp)
        self.peer.answer(request, "486 Busy Here")

    async def test_a_message_over_4000_bytes_goes_out_whole(self):
        """PJSIP's own limit is 4000: packaging/config_site.h raises it."""
        most = Body("application/ISUP", b"x" * MOST)
        long = {f"X-Long-{n}": "x" * 1000 for n in range(4)}
        await self.phone.dial(self.peer.uri, headers=long, bodies=[most])
        invite, request = await self.peer.message("INVITE")
        self.assertEqual(invite.headers["x-long-3"], "x" * 1000)
        self.assertEqual(invite.bodies[0].data, most.data)
        self.assertTrue(invite.has_sdp)
        self.peer.answer(request, "486 Busy Here")

    async def test_the_bodies_of_a_cancel(self):
        call = await self.phone.dial(self.peer.uri)
        invite = await self.peer.receive("INVITE")
        self.peer.answer(invite, "180 Ringing")
        await until(lambda: call.state == "EARLY")
        rel = isup(b"rel")
        closing = asyncio.ensure_future(call.hangup(bodies=[rel]))
        cancel, request = await self.peer.message("CANCEL")
        self.assertEqual(cancel.bodies, [rel])
        self.peer.answer(request, "200 OK")
        self.peer.answer(invite, "487 Request Terminated")
        await closing

    @unittest.skipIf(sys.platform == "win32", "Schannel takes no certificate file")
    @unittest.skipUnless(shutil.which("openssl"), "makes the certificate")
    async def test_the_most_bytes_beside_the_largest_sdp(self):
        """ICE, RTT and SRTP (so TLS) on: the INVITE and its 200 go out whole."""
        if not (await self.phone.capabilities()).tls:
            self.skipTest("this build has no TLS")
        await self.phone.close()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        key, cert = Path(folder.name, "key.pem"), Path(folder.name, "cert.pem")
        subprocess.run(
            ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2",
             "-subj", "/CN=127.0.0.1", "-keyout", key, "-out", cert],
            check=True, capture_output=True,
        )  # fmt: skip
        everything = {
            "transport": "tls",
            "tls_verify": False,
            "tls_cert_file": str(cert),
            "tls_key_file": str(key),
            "srtp": "mandatory",
            "ice": True,
            "text": True,
        }
        self.phone = AsyncPhone(replace(local("1001", "a", 46000), **everything))
        await self.phone.__aenter__()
        self.addAsyncCleanup(self.phone.close)
        server = await self.phone.account(
            replace(local("600", "s", 46400, port=5094), **everything)
        )
        caller = await self.phone.account(
            replace(local("1003", "c", 46600, port=5095), **everything), port=5094
        )
        most = Body("application/ISUP", b"x" * MOST)
        answered = []

        @server.on(AsyncPhone.Incoming)
        async def answer(event):
            answered.append(event.call)
            await event.call.answer(bodies=[most])

        call = await caller.dial("600", bodies=[most])
        await call.answered(timeout=10)
        for message in (answered[0].trace[0], call.response):
            self.assertEqual(int(message.headers["content-length"]), len(message.body))
            self.assertEqual(message.bodies[0].data, most.data)
            sdp = message.bodies[-1].data
            for wanted in (b"m=audio", b"m=text", b"a=crypto", b"a=ice-ufrag"):
                self.assertIn(wanted, sdp)
        await call.hangup()

    async def test_bodies_that_are_long_without_their_data_are_refused(self):
        call, _ = await self.ringing()
        await self.peer.message("SIP/2.0 180")
        for bodies in (
            [Body("application/ISUP", b"x" * 30)] * 30,
            [Body("application/ISUP;a=" + "x" * 3900, b"x")],
            [Body("application/ISUP", b"x", "signal;a=" + "x" * 3900)],
        ):
            with self.subTest(parts=len(bodies)), self.assertRaises(ValueError):
                await call.answer(bodies=bodies)
        await call.answer()
        ok, _ = await self.peer.message("SIP/2.0 200")
        self.assertEqual(ok.cseq_method, "INVITE")
