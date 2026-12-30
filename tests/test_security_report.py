"""scripts/security_test.py must never overwrite docs/security_before_after.md.

Imports the script without running it: nothing external is called.
"""

import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path[:0] = [str(ROOT / "app"), str(HERE)]
import no_tracing  # noqa: E402,F401  (before any app import: tracing off in tests)

spec = importlib.util.spec_from_file_location("security_test", ROOT / "scripts" / "security_test.py")
security_test = importlib.util.module_from_spec(spec)
spec.loader.exec_module(security_test)

RECORD = ROOT / "docs" / "security_before_after.md"


class BeforeAfterRecordTest(unittest.TestCase):
    def test_the_record_exists(self):
        text = RECORD.read_text(encoding="utf-8")
        self.assertIn("605de96", text)
        self.assertIn("48/52", text)
        self.assertIn("**55/55**", text)

    def test_the_report_goes_to_another_file(self):
        self.assertEqual(security_test.OUTPUT.name, "security_testing.md")
        self.assertEqual(security_test.BEFORE_AFTER.resolve(), RECORD.resolve())
        self.assertNotEqual(security_test.OUTPUT.resolve(), RECORD.resolve())

    def test_writing_the_record_is_refused(self):
        before = RECORD.read_bytes()
        with self.assertRaises(ValueError):
            security_test.save_report(RECORD, "overwritten")
        self.assertEqual(RECORD.read_bytes(), before)

    def test_a_redirected_output_cannot_reach_the_record(self):
        original = security_test.OUTPUT
        before = RECORD.read_bytes()
        try:
            security_test.OUTPUT = RECORD
            security_test.RESULTS.clear()
            with self.assertRaises(ValueError):
                security_test.write_report(security_test.datetime.now(), [])
        finally:
            security_test.OUTPUT = original
        self.assertEqual(RECORD.read_bytes(), before)

    def test_other_paths_are_written(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "report.md"
            security_test.save_report(path, "ok")
            self.assertEqual(path.read_text(encoding="utf-8"), "ok")


if __name__ == "__main__":
    unittest.main()
