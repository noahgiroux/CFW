from pathlib import Path
import os
import subprocess
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "compat/run-with-x11.sh"


class ConsoleDisplayTests(unittest.TestCase):
    def test_reachable_display_is_reused_and_unreachable_display_uses_private_x11(self):
        with tempfile.TemporaryDirectory() as directory:
            tools = Path(directory)
            commands = {
                "xset": 'exit "$XSET_RESULT"',
                "Xvfb": "exit 0",
                "xauth": "exit 0",
                "xvfb-run": (
                    '[ "$1" = -a ] && [ "$2" = -s ] '
                    '&& [ "$3" = "-screen 0 1024x768x24 -nolisten tcp" ] || exit 98\n'
                    'shift 3\nDISPLAY=:99 exec "$@"'
                ),
            }
            for name, body in commands.items():
                binary = tools / name
                binary.write_text("#!/bin/bash\n" + body + "\n", encoding="utf-8")
                binary.chmod(0o755)
            for result, display in (("0", ":1"), ("1", ":99")):
                with self.subTest(xset_status=result):
                    completed = subprocess.run(
                        ["bash", SCRIPT, "bash", "-c", 'printf "%s" "$DISPLAY"; exit 37'],
                        env={**os.environ, "PATH": f"{tools}:{os.environ['PATH']}",
                             "DISPLAY": ":1", "XSET_RESULT": result},
                        capture_output=True, text=True, timeout=10,
                    )
                    self.assertEqual(completed.returncode, 37, completed.stderr)
                    self.assertEqual(completed.stdout, display)
