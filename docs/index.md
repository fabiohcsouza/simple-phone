---
title: simple-phone
description: A SIP phone for testing calls, as a command and as a Python library.
template: home.html
home:
  buttons:
    - { label: Get started, href: getting-started/, icon: lucide/rocket }
    - { label: API, href: reference/, icon: lucide/code }
    - { label: GitHub, href: "https://github.com/fabiohcsouza/simple-phone", icon: fontawesome/brands/github }
  terminal:
    - "$ simple-phone call 1002@127.0.0.1:5310"
    - "EARLY 180 Ringing"
    - "CONFIRMED 200 OK"
    - "  result         ANSWERED"
    - "  answer time    0.015 s"
    - "  connected      4.013 s"
    - "  ended          hangup, local"
  highlights:
    - icon: lucide/phone-call
      title: Real calls
      text: Registers an extension or uses a trunk. UDP, TCP and TLS, with SRTP.
    - icon: lucide/audio-lines
      title: Audio both ways
      text: Sends silence, an echo, a WAV file or the microphone, and records what it receives.
    - icon: lucide/activity
      title: Measures each call
      text: Every SIP message, loss, jitter, RTT and an estimated MOS.
    - icon: lucide/user-check
      title: Tells who answered
      text: A person, an IVR, voicemail or a network announcement.
    - icon: lucide/arrow-left-right
      title: Call control
      text: Hold, transfer, conference, and DTMF by RFC 4733, SIP INFO or in-band tones.
    - icon: lucide/package
      title: Nothing to build
      text: PJSIP 2.18 is compiled inside the wheel, for Linux, Windows and macOS.
  install:
    - { label: pip, command: pip install simple-phone }
    - { label: uv, command: uv add simple-phone }
---

Linux x86_64, Windows x64 and macOS 11 or later, Python 3.11 to 3.15.

## Documentation

- [Getting started](getting-started.md): install, check, first call.
- [Guides](api.md#a-phone): the Python API by subject.
- [Command line](cli.md): the `simple-phone` command, its options and its report.
- [Reference](reference/index.md): classes and functions, from the source code.
- [Examples](../examples/api/README.md): scripts that run on one machine.
- [Changelog](../CHANGELOG.md): what changed in each version.

## License

GPL-2.0-or-later. PJSIP is GPL and is linked into this package, so the package carries the same license.
