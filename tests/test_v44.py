"""اختبارات v0.36.1: قراءة بارتيشن واحد `mtk r <partition> <outfile>` (mocked).

اللي بيتحرس:
1. الأمر قراءة بس — أي كتابة/مسح/فلاش بتترفض.
2. اسم القسم والملف بيتحققوا قبل أي تشغيل.
3. اسم الملف واضح: القسم + السيريال + التاريخ، وجوه مجلد dumps.
4. القسم الكبير (٢ جيجا وأكتر) ما يبدأش غير بعد تحذير بالحجم والمكان.
5. القسم المش موجود أو القراءة الفاشلة → رسالة عربي واضحة.
6. مفيش تشغيل على جهاز حقيقي: كل حاجة mocked.
"""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

TMP = tempfile.mkdtemp(prefix="workshop-test-v44-")
os.environ["WORKSHOP_DATA_DIR"] = TMP
os.environ.setdefault("WORKSHOP_LOG_FILE", os.path.join(TMP, "log.jsonl"))

import mtkclient_tool  # noqa: E402
import app  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
INDEX = (ROOT / "index.html").read_text(encoding="utf-8")

READY = {"ready": True, "python": {"argv": ["py", "-3"], "source": "بايثون (py -3)",
                                  "version": "3.12"}, "entry": "C:/t/mtk.py",
         "message": "جاهز"}

GPT_SAMPLE = """GPT Table
0 0x00000000 0x00008000 boot_a
1 0x00008000 0x00020000 recovery
2 0x00028000 0x1B00000000 userdata
"""


class CommandTests(unittest.TestCase):
    def test_read_partition_command(self):
        argv = mtkclient_tool.read_command("r", partition="boot_a", out_file="/tmp/x/boot_a.img")
        self.assertEqual(argv, ("r", "boot_a", "/tmp/x/boot_a.img"))

    def test_write_commands_refused(self):
        for bad in ("w", "wf", "wl", "e", "format", "erase", "write", "flash", ""):
            with self.assertRaises(ValueError, msg=bad):
                mtkclient_tool.read_command(bad, partition="boot_a", out_file="/tmp/a.img")

    def test_bad_partition_names_refused(self):
        for bad in ("boot a", "../etc/passwd", "-rf", "a/b", "", "x" * 80, "boot;reboot"):
            with self.assertRaises(ValueError, msg=bad):
                mtkclient_tool.read_command("r", partition=bad, out_file="/tmp/a.img")

    def test_missing_out_file_refused(self):
        with self.assertRaises(ValueError):
            mtkclient_tool.read_command("r", partition="boot_a", out_file="")

    def test_forbidden_word_inside_argv(self):
        # حتى لو الاسم عدّى النمط، الحرس بيرفض الكلمات الممنوعة
        with self.assertRaises(ValueError):
            mtkclient_tool._guard(("r", "erase", "/tmp/erase.img"))

    def test_allowed_list_is_read_only(self):
        self.assertEqual(set(mtkclient_tool.ALLOWED_READ), {"printgpt", "rl", "r"})


class PathTests(unittest.TestCase):
    def test_out_path_name(self):
        from datetime import datetime
        path = mtkclient_tool.part_out_path("boot_a", "SM-A155F", datetime(2026, 12, 31, 2, 30, 5))
        self.assertIn("boot_a", path.name)
        self.assertIn("SM-A155F", path.name)
        self.assertIn("20261231-023005", path.name)
        self.assertTrue(path.name.endswith(".img"))
        self.assertEqual(path.parent.name, "parts")
        self.assertIn("dumps", str(path))

    def test_out_path_without_serial(self):
        from datetime import datetime
        path = mtkclient_tool.part_out_path("super", "", datetime(2026, 12, 31, 2, 30, 5))
        self.assertIn("unknown", path.name)


class GptParseTests(unittest.TestCase):
    def setUp(self):
        mtkclient_tool.remember_partitions(GPT_SAMPLE)

    def test_rows_parsed(self):
        rows = mtkclient_tool.known_partitions()
        names = [r["name"] for r in rows]
        self.assertEqual(names, ["boot_a", "recovery", "userdata"])
        self.assertEqual(rows[0]["size_bytes"], 0x8000)

    def test_userdata_is_large(self):
        rows = {r["name"]: r for r in mtkclient_tool.known_partitions()}
        self.assertGreaterEqual(rows["userdata"]["size_bytes"], mtkclient_tool.LARGE_BYTES)

    def test_human_size(self):
        self.assertIn("جيجا", mtkclient_tool.human_size(108 * 1024 ** 3))
        self.assertIn("ميجا", mtkclient_tool.human_size(32 * 1024 ** 2))


class PlanTests(unittest.TestCase):
    def setUp(self):
        mtkclient_tool.remember_partitions(GPT_SAMPLE)

    def test_small_partition_no_confirm(self):
        plan = mtkclient_tool.plan_partition("boot_a", serial="SM-A155F")
        self.assertTrue(plan["ok"])
        self.assertFalse(plan["needs_confirm"])
        self.assertIn("boot_a", plan["out_path"])
        self.assertIn("parts", plan["out_path"])

    def test_large_partition_needs_confirm_with_size_and_place(self):
        plan = mtkclient_tool.plan_partition("userdata", serial="SM-A155F")
        self.assertTrue(plan["ok"])
        self.assertTrue(plan["needs_confirm"])
        self.assertTrue(plan["large"])
        self.assertIn("جيجا", plan["warn"])
        self.assertIn(plan["out_path"], plan["warn"])

    def test_unknown_partition_refused(self):
        plan = mtkclient_tool.plan_partition("nosuchpart", serial="X")
        self.assertFalse(plan["ok"])
        self.assertIn("مش موجود", plan["error"])

    def test_bad_name_refused(self):
        plan = mtkclient_tool.plan_partition("../etc", serial="X")
        self.assertFalse(plan["ok"])

    def test_no_table_means_confirm(self):
        mtkclient_tool.PARTITIONS[:] = []
        plan = mtkclient_tool.plan_partition("boot_a", serial="X")
        self.assertTrue(plan["ok"])
        self.assertTrue(plan["needs_confirm"])
        self.assertIn("مش معروف", plan["warn"])


class JobTests(unittest.TestCase):
    def setUp(self):
        mtkclient_tool.remember_partitions(GPT_SAMPLE)
        mtkclient_tool.JOBS.clear()

    def _run(self, writer, attempts=3):
        with mock.patch.object(mtkclient_tool, "status", return_value=READY), \
             mock.patch.object(mtkclient_tool, "_run_once", side_effect=writer):
            plan = mtkclient_tool.plan_partition("boot_a", serial="SM-A155F")
            job_id = mtkclient_tool.start("r", serial="SM-A155F", partition="boot_a",
                                          out_file=plan["out_path"], attempts=attempts)
            import time
            for _ in range(100):
                job = mtkclient_tool.job_state(job_id)
                if job.get("status") == "done":
                    return job, plan
                time.sleep(0.05)
            return mtkclient_tool.job_state(job_id), plan

    def test_success_saves_file(self):
        def writer(job, argv, timeout):
            Path(job["out_path"]).parent.mkdir(parents=True, exist_ok=True)
            Path(job["out_path"]).write_bytes(b"x" * 128)
            tail = list(argv)[-3:]
            self.assertEqual(tail[0], "r")
            self.assertEqual(tail[1], "boot_a")
            self.assertTrue(tail[2].endswith(".img"))
            self.assertNotIn("w", tail)
            self.assertNotIn("erase", tail)
            return True, 0, ""
        job, plan = self._run(writer)
        self.assertTrue(job["ok"], job.get("error"))
        self.assertEqual(job["saved_bytes"], 128)
        self.assertEqual(job["out_path"], plan["out_path"])

    def test_missing_file_is_failure(self):
        def writer(job, argv, timeout):
            return True, 0, ""
        job, _ = self._run(writer, attempts=1)
        self.assertFalse(job["ok"])
        self.assertIn("مش موجود", job["error"])

    def test_start_refuses_bad_partition(self):
        with self.assertRaises(ValueError):
            mtkclient_tool.start("r", partition="boot a", out_file="/tmp/x.img")


class ApiTests(unittest.TestCase):
    def setUp(self):
        mtkclient_tool.remember_partitions(GPT_SAMPLE)

    def test_plan_endpoint(self):
        out = app.mtk_partition_plan({"partition": "userdata"})
        self.assertTrue(out["ok"])
        self.assertTrue(out["needs_confirm"])
        self.assertIn("warn", out)

    def test_large_needs_confirm_before_start(self):
        out = app.mtk_read_partition({"partition": "userdata"})
        self.assertTrue(out["needs_confirm"])
        self.assertFalse(out["started"])

    def test_confirmed_start_returns_job(self):
        with mock.patch.object(mtkclient_tool, "start", return_value="mtk-test-1") as started:
            out = app.mtk_read_partition({"partition": "userdata", "confirm_large": True})
        self.assertTrue(out["ok"])
        self.assertEqual(out["job_id"], "mtk-test-1")
        self.assertTrue(started.called)

    def test_small_partition_starts_without_confirm(self):
        with mock.patch.object(mtkclient_tool, "start", return_value="mtk-test-2") as started:
            out = app.mtk_read_partition({"partition": "boot_a"})
        self.assertTrue(out["started"])
        self.assertTrue(started.called)

    def test_bad_partition_returns_error(self):
        out = app.mtk_read_partition({"partition": "boot a"})
        self.assertFalse(out["ok"])
        self.assertTrue(out.get("error"))

    def test_partitions_endpoint(self):
        out = app.mtk_partitions()
        self.assertEqual(out["count"], 3)
        self.assertTrue(out["partitions"][0]["size_human"])


class UiTests(unittest.TestCase):
    def test_row_button_and_retry(self):
        self.assertIn("function readPartition(", INDEX)
        self.assertIn("function runPart(", INDEX)
        self.assertIn("function loadPartitions(", INDEX)
        self.assertIn(">اقرا</button>", INDEX)
        self.assertIn(">أعد</button>", INDEX)

    def test_confirm_line_mentions_size_and_path(self):
        self.assertIn("ابدأ القراءة", INDEX)
        self.assertIn("plan.warn", INDEX)

    def test_uses_new_endpoints(self):
        for url in ("/api/mtk/partitions", "/api/mtk/partition", "/api/mtk/read-partition"):
            self.assertIn(url, INDEX, url)

    def test_no_write_words_in_parts_screen(self):
        block = INDEX.split('<section id="sec-parts"')[1].split("</section>")[0]
        for word in ("flash", "erase", "wipe", "format"):
            self.assertNotIn(word + "(", block, word)


class VersionTests(unittest.TestCase):
    def test_version(self):
        self.assertEqual(app.VERSION, "0.38.0")


if __name__ == "__main__":
    unittest.main()
