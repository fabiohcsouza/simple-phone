"""The documentation site: what docs/build.py gathers is complete and linked."""

import ast
import dataclasses
import importlib.util
import inspect
import posixpath
import re
import tomllib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if not (ROOT / "docs" / "build.py").exists():  # the wheel tests copy only tests/
    raise unittest.SkipTest("no docs/ here")

import simple_phone  # noqa: E402

spec = importlib.util.spec_from_file_location("docs_build", ROOT / "docs" / "build.py")
build = importlib.util.module_from_spec(spec)
spec.loader.exec_module(build)
PAGES = build.gather()


def prose(markdown):
    return "".join(build.FENCE.split(markdown)[::2])


def members(cls):
    """Attributes of a class and the ones its methods set on self."""
    sources = "".join(inspect.getsource(c) for c in cls.__mro__ if c is not object)
    return set(dir(cls)) | set(re.findall(r"\bself\.(\w+)\s*[:=]", sources))


def menu(entry):
    if isinstance(entry, str):
        return [entry]
    values = entry.values() if isinstance(entry, dict) else entry
    return [page for value in values for page in menu(value)]


class DocsTest(unittest.TestCase):
    def test_every_public_name_has_one_entry_in_the_reference(self):
        entries = re.findall(
            r"^::: simple_phone\.(\w+)$", "\n".join(PAGES.values()), re.MULTILINE
        )
        public = set(simple_phone.__all__) - {"__version__", "pjsua2"}
        self.assertEqual(sorted(entries), sorted(public))

    def test_the_menu_has_every_page(self):
        config = tomllib.loads((ROOT / "zensical.toml").read_text(encoding="utf-8"))
        self.assertEqual(sorted(menu(config["project"]["nav"])), sorted(PAGES))

    def test_every_internal_link_and_anchor_resolves(self):
        anchors = {
            name: {
                build.slug(title)
                for title in re.findall(r"^#+ (.+)$", prose(text), re.MULTILINE)
            }
            for name, text in PAGES.items()
        }
        broken = []
        for name, text in PAGES.items():
            for match in build.LINK.finditer(prose(text)):
                _, _, path, anchor = match.groups()
                if "://" in path:
                    continue
                target = name
                if path:
                    target = posixpath.normpath(
                        posixpath.join(posixpath.dirname(name), path)
                    )
                if target not in PAGES or (
                    anchor and anchor[1:] not in anchors[target]
                ):
                    broken.append((name, match[0]))
        self.assertEqual(broken, [])

    def test_an_unknown_anchor_of_the_api_fails(self):
        _, anchors = build.split_api()
        with self.assertRaisesRegex(ValueError, "#nowhere"):
            build.adjusted(
                "[x](api.md#nowhere)", "docs/cli.md", "command-line.md", anchors
            )

    def test_links_follow_the_headings_to_their_pages(self):
        _, anchors = build.split_api()
        out = build.adjusted(
            "[a](api.md#tls) [b](development.md) `[c](api.md)`\n```\n[d](api.md)\n```\n",
            "docs/cli.md",
            "command-line.md",
            anchors,
        )
        self.assertIn("[a](guides/a-phone.md#tls)", out)
        self.assertIn(f"[b]({build.GITHUB}blob/main/docs/development.md)", out)
        self.assertIn("```\n[d](api.md)\n```", out)  # code stays as it is

    def test_guide_headings_are_promoted_but_not_the_comments_in_code(self):
        self.assertTrue(PAGES["guides/a-phone.md"].startswith("# A phone\n"))
        self.assertIn("\n## TLS\n", PAGES["guides/a-phone.md"])
        self.assertIn("\n# out of the block", PAGES["guides/media.md"])

    def test_records_and_translations_stay_out(self):
        for name, text in PAGES.items():
            self.assertNotRegex(
                name, r"(^|/)(log\.md|rfc/)|pt-BR|architecture|development"
            )
            self.assertNotIn("[Português]", text, name)

    def test_the_code_of_the_written_pages_uses_names_that_exist(self):
        settings = {f.name for f in dataclasses.fields(simple_phone.Settings)}
        settings |= set(inspect.signature(simple_phone.AsyncPhone).parameters)
        phone = members(simple_phone.AsyncPhone)
        owners = {"phone": phone, "far": phone, "call": members(simple_phone.Call)}
        blocks = [
            block
            for page in ("index.md", "getting-started.md")
            for block in re.findall(r"```python\n(.*?)```", PAGES[page], re.DOTALL)
        ]
        self.assertTrue(blocks)
        for block in blocks:
            compile(block, "docs", "exec")
            for node in ast.walk(ast.parse(block)):
                if isinstance(node, ast.ImportFrom):
                    for alias in node.names:
                        self.assertTrue(hasattr(simple_phone, alias.name), alias.name)
                elif isinstance(node, ast.Attribute):
                    base = node.value
                    base = getattr(base, "attr", getattr(base, "id", None))
                    if base in owners:
                        self.assertIn(node.attr, owners[base], ast.unparse(node))
                    elif base in ("AsyncPhone", "Call"):
                        self.assertTrue(hasattr(getattr(simple_phone, base), node.attr))
                elif isinstance(node, ast.Call):
                    if getattr(node.func, "id", None) == "AsyncPhone":
                        for keyword in node.keywords:
                            self.assertIn(keyword.arg, settings)


if __name__ == "__main__":
    unittest.main()
