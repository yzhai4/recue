import json
import subprocess
import sys
import unittest
from pathlib import Path

from recue.export import render

ROOT = Path(__file__).resolve().parents[1]


class InterfaceTests(unittest.TestCase):
    def cli(self, *args, stdin="", code=0):
        command = [sys.executable, "-X", "utf8", "-m", "recue", *args]
        result = subprocess.run(command, input=stdin, cwd=ROOT, capture_output=True,
                                encoding="utf-8", timeout=15)
        self.assertEqual(result.returncode, code, result.stderr)
        return result.stdout

    def test_stream_replay_and_trace_are_identical(self):
        rows = self.cli("stream", "A", "--recover")
        actual = self.cli("run", "--slots", "2", "--block", "7", stdin=rows)
        expected = self.cli("trace", "A", "--recover", "--slots", "2", "--block", "7")
        self.assertEqual(actual, expected)

    def test_scorer_exit_codes(self):
        self.assertEqual(self.cli("score", stdin=self.cli("receipts")).strip(), "PASS")
        slow = self.cli("receipts", "--block", "7")
        self.assertIn("M17 漏报", self.cli("score", stdin=slow, code=1))
        self.cli("score", stdin="not JSON", code=2)
        self.cli("run", stdin="", code=2)
        self.cli("trace", "D", "--slots", "3", code=2)

    def test_bundled_data_rebuild(self):
        source = (ROOT / "docs" / "traces.js").read_bytes()
        self.assertEqual(source, render().encode("utf-8"))
        exported = json.loads(source.decode("utf-8").split("const REPLAYS = ")[1].rstrip(";\n"))
        self.assertEqual(len(exported["runs"]), 32)
        self.assertEqual(len(exported["evidence"]["rows"]), 16)
        self.assertEqual(len(exported["events"]), 8)
        self.assertEqual(sum(bool(r["issues"]) for r in exported["runs"].values()), 8)
