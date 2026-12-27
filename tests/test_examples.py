"""The examples that need no PBX, sound card or speech model run to the end."""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

EXAMPLES = Path(__file__).parents[1] / "examples" / "api"
# The others wait for a caller, open a window or load Whisper and Piper.
ALONE = ("01", "02", "03", "04", "05", "06", "07", "08", "09", "12")

# The default ports may be taken by a phone of the person who runs the tests.
RUN = """
import functools, runpy, sys
from simple_phone import Settings
init = Settings.__init__
@functools.wraps(init)
def other_ports(self, *args, **fields):
    init(self, *args, **{"local_port": 5098, "rtp_port": 44000, **fields})
Settings.__init__ = other_ports
runpy.run_path(sys.argv.pop(1), run_name="__main__")
"""


@unittest.skipUnless(EXAMPLES.is_dir(), "the wheel tests have no examples/")
class ExamplesTest(unittest.TestCase):
    def test_each_one_ends_without_an_error(self):
        # One at a time: they share the ports.
        for number in ALONE:
            script = next(EXAMPLES.glob(f"{number}_*.py"))
            with self.subTest(script.name), tempfile.TemporaryDirectory() as folder:
                done = subprocess.run(
                    [sys.executable, "-c", RUN, str(script)],
                    cwd=folder,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=90,
                )
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
                self.assertNotIn("Traceback", done.stderr)


if __name__ == "__main__":
    unittest.main()
