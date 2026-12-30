"""اختبارات v0.7: إخفاء السيريال، مخرجات stderr، وعدم مسح ملفات القراءة."""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("WORKSHOP_DATA_DIR", tempfile.mkdtemp(prefix="workshop-test-v07-"))

import modules_runner as mr  # noqa: E402


class SummaryTests(unittest.TestCase):
    def test_serials_hidden(self):
        for out in ("R58M123456X    device usb:1-1", "R58M123456X\tfastboot",
                    "(bootloader) serialno: R58M123456X", "[ro.boot.serialno]: [R58M123456X]"):
            self.assertNotIn("R58M123456X", mr.step_summary(out, ""), out)

    def test_stderr_used_when_stdout_empty(self):
        self.assertIn("merlin", mr.step_summary("", "(bootloader) product: merlin\n"))


class DumpTests(unittest.TestCase):
    def test_each_dump_gets_its_own_folder(self):
        module = {"id": "m", "detect": ["mtk"], "read_commands": ["mtk r boot boot.img"]}
        done = mock.Mock(returncode=0, stdout="", stderr="")
        with mock.patch.object(mr, "DUMPS_DIR", Path(tempfile.mkdtemp())), \
                mock.patch("shutil.which", return_value="/x/mtk"), \
                mock.patch("subprocess.run", return_value=done) as run:
            first = mr.run(module, "mtk r boot boot.img", mr.CONFIRM_WORD, True)
            second = mr.run(module, "mtk r boot boot.img", mr.CONFIRM_WORD, True)
        self.assertNotEqual(first["saved_to"], second["saved_to"])
        self.assertEqual(str(run.call_args.kwargs["cwd"]), second["saved_to"])


if __name__ == "__main__":
    unittest.main()
