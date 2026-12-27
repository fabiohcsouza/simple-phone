"""Build the documentation site from the files people already read on GitHub: `bash scripts/docs.sh`.

The pages are gathered in `build/docs` (never committed) with their links adjusted, so the same Markdown works on
GitHub and on the site. `docs/api.md` is split into one guide per `## ` section, the examples become one page, and
the reference pages are written here, one entry per public name, for mkdocstrings to fill from the source.
The package is read, never imported: PJSIP does not have to be compiled.
"""

from __future__ import annotations

import ast
import os
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "src" / "simple_phone"
OUT = ROOT / "build" / "docs"
OVERRIDES = ROOT / "build" / "overrides"  # custom_dir of zensical.toml
GITHUB = "https://github.com/fabiohcsouza/simple-phone/"
POLL = 0.5  # seconds between two looks at the sources while serving

# path in the repository -> path in the site. docs/api.md is split apart; anything
# not listed here (records, translations, architecture, development) stays out.
PAGES = {
    "docs/index.md": "index.md",
    "docs/getting-started.md": "getting-started.md",
    "docs/cli.md": "command-line.md",
    "CHANGELOG.md": "changelog.md",
    "docs/about.md": "about.md",
}
API = "docs/api.md"
EXAMPLES = "examples/api"

LINK = re.compile(r"(!?)\[([^\]\n]*)\]\(([^)\s#]*)(#[^)\s]*)?\)")
FENCE = re.compile(r"^( *```.*?^ *```)", re.MULTILINE | re.DOTALL)
TRANSLATION = re.compile(r"^\*\[Português\]\([^)\n]*\)\*\n\n?", re.MULTILINE)

# file: (title, what it holds, names of `simple_phone`)
REFERENCE = {
    "phone": ("Phone", "One SIP account, async or sync.", ("AsyncPhone", "Phone")),
    "call": ("Call", "A call and the bodies its messages carry.", ("Call", "Body")),
    "events": (
        "Events",
        "What a phone and a call report.",
        ("Event", "PhoneEvent", "CallEvent"),
    ),
    "settings": (
        "Settings and models",
        "Configuration, and what the library hands back.",
        (
            "Settings",
            "Limits",
            "Timeouts",
            "Capabilities",
            "Native",
            "Metric",
            "Report",
            "Stats",
            "Amd",
            "RtpPacket",
            "Trace",
            "redact",
        ),
    ),
    "media": (
        "Media",
        "Audio helpers and speech engines of `simple_phone.media`.",
        (
            "media.AudioFrame",
            "media.Stream",
            "media.Microphone",
            "media.Playback",
            "media.Utterance",
            "media.STT",
            "media.TTS",
            "media.WhisperSTT",
            "media.PiperTTS",
            "media.tone",
            "media.noise",
            "media.silence",
            "media.rms",
            "media.save_wav",
        ),
    ),
    "errors": (
        "Errors",
        "Every error of the library is a `PhoneError`.",
        (
            "PhoneError",
            "TransportError",
            "PortInUse",
            "CapacityError",
            "PoolTimeout",
            "MediaError",
            "DeviceError",
            "RegistrationFailed",
            "AuthFailed",
            "CallFailed",
            "CallEnded",
            "WaitTimeout",
        ),
    ),
}


def slug(heading: str) -> str:
    """The anchor of a heading, as GitHub and the site make it."""
    text = re.sub(r"[^\w\s-]", "", heading).strip().lower()
    return re.sub(r"[-\s]+", "-", text)


def tree(path: Path) -> ast.Module:
    return ast.parse(path.read_text(encoding="utf-8"))


def split_api() -> tuple[dict[str, str], dict[str, str]]:
    """The guides made of docs/api.md (path in the site -> Markdown, headings one
    level up) and where each of its anchors now lives."""
    sections: list[tuple[str, list[str]]] = [("", [])]
    anchors, fenced = {}, False
    for line in (ROOT / API).read_text(encoding="utf-8").splitlines():
        if line.lstrip().startswith("```"):
            fenced = not fenced
        elif not fenced and line.startswith("##"):
            if line.startswith("## "):
                sections.append((line[3:], []))
            title = line.lstrip("#").strip()
            anchors[slug(title)] = f"guides/{slug(sections[-1][0])}.md"
            line = line[1:]
        sections[-1][1].append(line)
    (_, intro), *guides = sections
    # What comes before the first section, without the title, opens the first guide.
    first = guides[0][1]
    first[1:1] = ["", *(line for line in intro if not line.startswith("# "))]
    pages = {
        f"guides/{slug(title)}.md": "\n".join(lines) + "\n" for title, lines in guides
    }
    return pages, anchors


def adjusted(markdown: str, path: str, page: str, anchors: dict[str, str]) -> str:
    """The Markdown of the repository file `path`, shown at `page`, with the
    links the site needs. ValueError for an anchor docs/api.md does not have."""
    here = (ROOT / path).parent
    pages = PAGES | {f"{EXAMPLES}/README.md": "examples.md"}

    def link(match: re.Match[str]) -> str:
        image, text, target, anchor = match.groups()
        anchor = anchor or ""
        if "://" in target or (not target and path != API):
            return match[0]
        file = Path(os.path.normpath(here / target)) if target else ROOT / path
        if not file.is_relative_to(ROOT) or not file.exists():
            return match[0]  # a page only the site has, or text that looks like a link
        name = file.relative_to(ROOT).as_posix()
        if name == API:
            if anchor and anchor[1:] not in anchors:
                raise ValueError(f"{path}: {API} has no heading {anchor}")
            to = anchors[anchor[1:]] if anchor else next(iter(anchors.values()))
        elif name in pages:
            to = pages[name]
        else:
            kind = "tree" if file.is_dir() else "blob"
            return f"{image}[{text}]({GITHUB}{kind}/main/{name}{anchor})"
        to = os.path.relpath(to, os.path.dirname(page) or ".").replace(os.sep, "/")
        return f"{image}[{text}]({to}{anchor})"

    parts = FENCE.split(TRANSLATION.sub("", markdown))  # odd parts are code
    return "".join(
        part if i % 2 else LINK.sub(link, part) for i, part in enumerate(parts)
    )


def examples_page() -> str:
    """One page from examples/api: the docstring of each file, then its code."""
    pages = [
        "# Examples\n\nEach one runs without a PBX: the far end is a second account "
        "in the same process. Some need another example running, or an extra.\n"
    ]
    for path in sorted((ROOT / EXAMPLES).glob("*.py")):
        source = path.read_text(encoding="utf-8")
        module = ast.parse(source)
        text = ast.get_docstring(module) or path.stem  # every example has one
        title = text.splitlines()[0].split(":")[0].rstrip(".,")
        code = "".join(source.splitlines(True)[module.body[0].end_lineno :]).strip()
        url = f"{GITHUB}blob/main/{EXAMPLES}/{path.name}"
        pages.append(
            f"## {title}\n\n[{path.name}]({url})\n\n{text}\n\n```python\n{code}\n```\n"
        )
    return "\n".join(pages)


def nested_events() -> list[str]:
    """The event classes reached as Call.<Name> and AsyncPhone.<Name>."""
    owners = {"CallEvents": "Call", "PhoneEvents": "AsyncPhone"}
    return [
        f"{owners[node.name]}.{inner.name}"
        for node in tree(PACKAGE / "events.py").body
        if isinstance(node, ast.ClassDef) and node.name in owners
        for inner in node.body
        if isinstance(inner, ast.ClassDef)
    ]


def reference_pages() -> dict[str, str]:
    pages, rows = {}, []
    for file, (title, about, names) in REFERENCE.items():
        entries = [f"::: simple_phone.{name}" for name in names]
        if file == "errors":
            entries = [f"{e}\n    options:\n      show_bases: true" for e in entries]
        if file == "events":
            entries += [
                f"::: simple_phone.{name}\n    options:\n"
                f"      heading: {name}\n      toc_label: {name}"
                for name in nested_events()
            ]
        body = "\n\n".join(entries)
        pages[f"reference/{file}.md"] = f"# {title}\n\n{about}\n\n{body}\n"
        rows.append(f"| [{title}]({file}.md) | {about} |")
    pages["reference/index.md"] = "\n".join(
        (
            "# Reference",
            "",
            "The public names, taken from the source code.",
            "",
            "| Page | What it holds |",
            "|---|---|",
            *rows,
            "",
        )
    )
    return pages


def gather() -> dict[str, str]:
    """Every page of the site: its path and its Markdown."""
    guides, anchors = split_api()
    pages = reference_pages() | {"examples.md": examples_page()}
    for path, page in PAGES.items():
        markdown = (ROOT / path).read_text(encoding="utf-8")
        pages[page] = adjusted(markdown, path, page, anchors)
    for page, markdown in guides.items():
        pages[page] = adjusted(markdown, API, page, anchors)
    return pages


def stamped(pages: dict[str, str], stamp: int) -> dict[str, str]:
    """The server keeps a page until its Markdown changes: a mark of the code in
    the reference pages makes it read the docstrings again."""
    return {
        name: f"{text}\n<!-- {stamp} -->\n" if name.startswith("reference/") else text
        for name, text in pages.items()
    }


def last_change() -> int:
    """When the code or the options of the site last changed."""
    files = (ROOT / "zensical.toml", *PACKAGE.rglob("*.py"))
    return max(path.stat().st_mtime_ns for path in files)


def write(pages: dict[str, str], out: Path) -> None:
    """Make `out` hold exactly `pages`, touching only what changed."""
    for old in [path for path in out.rglob("*") if path.is_file()]:
        if old.relative_to(out).as_posix() not in pages:
            old.unlink()
    for name, text in pages.items():
        path, data = out / name, text.encode()
        if not path.exists() or path.read_bytes() != data:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)


def serve_until_the_code_changes(command: list[str]) -> bool:
    """Serve the site, following the pages. True to start again: the server
    reads each module only once."""
    stamp = last_change()
    write(stamped(gather(), stamp), OUT)
    with subprocess.Popen(command, cwd=ROOT) as server:
        try:
            while server.poll() is None:
                time.sleep(POLL)
                if last_change() != stamp:
                    return True
                write(stamped(gather(), stamp), OUT)
        except KeyboardInterrupt:
            pass
        finally:
            server.terminate()
    return False


def main(command: str = "serve", *options: str) -> int:
    zensical = [sys.executable, "-m", "zensical", command, *options]
    OVERRIDES.mkdir(parents=True, exist_ok=True)
    if command == "serve":
        while serve_until_the_code_changes(zensical):
            pass
        return 0
    write(gather(), OUT)
    # the release and the stars for the header; without network it only warns
    subprocess.run([sys.executable, "-m", "zensical_folio.facts"], cwd=ROOT, check=True)
    return subprocess.run(
        [*zensical, "--clean", "--strict"], cwd=ROOT, check=False
    ).returncode


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
