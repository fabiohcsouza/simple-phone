# Getting started

## Install

simple-phone runs on Linux x86_64, Windows x64 and macOS 11 or later (Apple Silicon and Intel), with Python 3.11 to 3.15.

=== "uv"

    ```bash
    uv add simple-phone
    ```

=== "pip"

    ```bash
    pip install simple-phone
    ```

!!! note "ALSA on Linux"

    The only system library it needs is ALSA, which desktop Linux has. If it is missing, as in a slim container, install it: `sudo apt install libasound2t64` (`libasound2` before Ubuntu 24.04).

The `stt` and `tts` extras add Whisper and Piper, for `call.listen()` and `call.say()`: `pip install 'simple-phone[stt,tts]'`. They depend on onnxruntime, so they work up to Python 3.14 (3.13 on an Intel Mac).

## Try it without installing

With [uv](https://docs.astral.sh/uv/), `uvx` downloads the command and runs it:

```bash
uvx simple-phone doctor                                                   # this machine: codecs, audio devices
uvx simple-phone doctor --server pbx.example.com --user 1001              # also REGISTER and OPTIONS
uvx simple-phone call 1002 --server pbx.example.com --user 1001 --duration 10
```

The last two read the password from `$SIP_PASSWORD`, or ask for it.

## Check the install

```bash
simple-phone doctor
```

It prints the versions, the codecs of this build and the audio devices of the machine. With `uv add`, run it as `uv run simple-phone doctor`.

## A first call without a PBX

Two accounts in one process can call each other. Save this as `first_call.py`:

```python
import asyncio

from simple_phone import AsyncPhone


async def main():
    async with AsyncPhone(server="127.0.0.1", user="1001", register=False) as phone:
        far = await phone.account(user="1002")  # the other end of the call

        @far.on(AsyncPhone.Incoming)
        async def answer(event):
            await event.call.answer(media="echo")

        async with phone.call(far.uri) as call:  # answered here, hung up on exit
            await call.dtmf("1234#")
            await asyncio.sleep(2)

        report = call.report
        print(report.code, report.reason, report.answered, report.mos)
        print(call.trace.flow())


asyncio.run(main())
```

Run it with `python first_call.py`. It prints lines like these:

```text
200 OK True 4.39
['INVITE', '100', '180', '200', 'ACK', 'BYE']
```

`call.report` holds the result of the call, and `call.trace` every SIP message.

## A call in two terminals

The command does the same, with no code and no account. One terminal waits for a call and echoes what it hears:

```bash
simple-phone answer --no-register --server 127.0.0.1 --user 1002 --local-port 5080 --rtp-port 41000 --media echo
```

The other one calls it:

```bash
simple-phone call 1002@127.0.0.1:5080 --duration 4
```

The caller ends with the report:

```text
CALLING 0
Calling sip:1002@127.0.0.1:5080
EARLY 180 Ringing
CONNECTING 200 OK
CONFIRMED 200 OK
AMD silence (nobody spoke)
DISCONNECTED 200 OK

  result         ANSWERED
  SIP            200 OK
  remote         sip:1002@127.0.0.1:5080
  call-id        0f2680cb-462b-433f-ab60-853a2cc24f0f
  answer time    0.015 s
  connected      4.022 s
  ended          hangup, local
  AMD            silence (nobody spoke)
stream 0.1  PCMA/8000  remote 127.0.0.1:41000
┏━━━━━┳━━━━┳━━━━━━━━━━┳━━━━━━━━━┳━━━━━━┳━━━━━━━━━━━┳━━━━━━━━┳━━━━━━┓
┃ dir ┃ PT ┃ SSRC     ┃ packets ┃ lost ┃ jitter ms ┃ RTT ms ┃ MOS  ┃
┡━━━━━╇━━━━╇━━━━━━━━━━╇━━━━━━━━━╇━━━━━━╇━━━━━━━━━━━╇━━━━━━━━╇━━━━━━┩
│ TX  │ 8  │ 743ad8f3 │ 200     │ 0    │ 0         │ -      │ 4.39 │
│ RX  │ 8  │ 5d28981c │ 200     │ 0    │ 0.336     │ -      │ 4.39 │
└─────┴────┴──────────┴─────────┴──────┴───────────┴────────┴──────┘
MOS is estimated from loss, jitter and RTT. TX loss and jitter need RTCP from
the peer; '-' means no sample.
```

What goes between the two:

```text
call                          answer
  │ ───── INVITE ─────────────▶ │
  │ ◀──── 100 Trying ────────── │
  │ ◀──── 180 Ringing ───────── │
  │ ◀──── 200 OK ────────────── │
  │ ───── ACK ────────────────▶ │
  │ ═════ RTP audio ══════════▶ │
  │ ◀════ RTP audio (echo) ════ │
  │ ───── BYE ────────────────▶ │
  │ ◀──── 200 OK ────────────── │
```

## An account on a PBX

Give the registrar, the user and the password. Entering `async with` registers, and raises `RegistrationFailed` if the server refuses. Leaving the block hangs up and unregisters.

```python
import asyncio
import os

from simple_phone import AsyncPhone


async def main():
    password = os.environ["SIP_PASSWORD"]
    async with AsyncPhone(
        server="pbx.example.com", user="1001", password=password
    ) as phone:
        async with phone.call("1002") as call:
            await call.dtmf("1234#")
            await asyncio.sleep(2)
        print(call.report.code, call.report.mos)


asyncio.run(main())
```

The command does the same without any code. It reads the password from `$SIP_PASSWORD`, or asks for it:

```bash
simple-phone doctor --server pbx.example.com --user 1001   # REGISTER and OPTIONS
simple-phone call 1002 --server pbx.example.com --user 1001
```

## Answer incoming calls

Register a handler, then `serve()` until Ctrl+C:

```python
import asyncio
import os

from simple_phone import AsyncPhone


async def main():
    password = os.environ["SIP_PASSWORD"]
    async with AsyncPhone(
        server="pbx.example.com", user="1002", password=password
    ) as phone:

        @phone.on(AsyncPhone.Incoming)
        async def incoming(event):
            await event.call.answer(media="echo")

        await phone.serve()


asyncio.run(main())
```

`media="echo"` sends back what the caller says.

## Where to go next

- [Phone settings, TLS and accounts](api.md#a-phone)
- [Calls](api.md#calls) and [events](api.md#events)
- [Command line](cli.md)
- [Examples](../examples/api/README.md), which run on one machine
- [Reference](reference/index.md)
