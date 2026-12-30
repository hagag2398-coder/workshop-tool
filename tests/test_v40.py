"""اختبارات v0.35.3: تشخيص البايثون الصحيح + مكتبات الـCLI بس.

العيبين اللي اتكشفوا في تجربة MTK عند الفني:
1. الأداة قالت «python -m pip install usb» — وpython مش على PATH عنده (بايثون باسم py)،
   وكمان اسم pip الصح pyusb مش usb.
2. الترشيح كان `pip install -r requirements.txt` بتاع MTKClient اللي بينزّل PySide6 (٢٠٠+ ميجا).
"""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

TMP = tempfile.mkdtemp(prefix="workshop-test-v40-")
os.environ["WORKSHOP_DATA_DIR"] = TMP
os.environ.setdefault("WORKSHOP_LOG_FILE", os.path.join(TMP, "log.jsonl"))

import python_env  # noqa: E402
import mtkclient_tool  # noqa: E402
import edl_tool  # noqa: E402
import pymd3_tool  # noqa: E402
import app  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]

NO_PYTHON = {"found": False, "argv": [], "source": "", "version": "", "missing": ["usb"],
             "tried": [], "hint": "", "no_python": True,
             "interpreter": "", "message": python_env.NO_PYTHON_MESSAGE}
MISSING_ON_PY3 = {"found": False, "argv": ["py", "-3"], "source": "بايثون النظام (py -3)",
                  "version": "3.12.1", "missing": ["usb", "serial"], "tried": [],
                  "no_python": False, "interpreter": "py -3",
                  "hint": "py -3 -m pip install pyusb pyserial"}
READY = {"found": True, "argv": ["py", "-3"], "source": "بايثون النظام (py -3)",
         "version": "3.12.1", "missing": [], "tried": [], "hint": "",
         "no_python": False, "interpreter": "py -3"}


class PipNameTests(unittest.TestCase):
    def test_import_name_to_pip_name(self):
        pairs = {"usb": "pyusb", "serial": "pyserial", "Crypto": "pycryptodome",
                 "Cryptodome": "pycryptodomex", "keystone": "keystone-engine",
                 "pymobiledevice3": "pymobiledevice3"}
        for module, package in pairs.items():
            self.assertEqual(python_env.pip_name(module), package, module)

    def test_pip_packages_dedupes(self):
        self.assertEqual(python_env.pip_packages(["usb", "usb", "serial"]),
                         ["pyusb", "pyserial"])

    def test_hint_uses_the_working_interpreter(self):
        hint = python_env.install_hint(["usb"], argv=["py", "-3"])
        self.assertEqual(hint, "py -3 -m pip install pyusb")

    def test_hint_defaults_to_python(self):
        self.assertEqual(python_env.install_hint(["usb"]), "python -m pip install pyusb")

    def test_no_python_message(self):
        self.assertIn("python.org", python_env.NO_PYTHON_MESSAGE)
        self.assertIn("Add python.exe to PATH", python_env.NO_PYTHON_MESSAGE)


class PickOrderTests(unittest.TestCase):
    """الترتيب: python ثم py ثم py -3 — والأمر بالاسم اللي اشتغل."""

    def test_falls_through_to_py(self):
        def probe(argv):
            if argv == ["python"]:
                return {"ok": False, "version": "", "error": "مش موجود"}
            return {"ok": True, "version": "3.12.1", "error": ""}

        def check(argv, modules):
            return {"ok": False, "missing": ["usb"], "error": ""}

        with mock.patch.object(python_env, "probe", side_effect=probe), \
             mock.patch.object(python_env, "check_modules", side_effect=check):
            picked = python_env.pick(("usb",))
        self.assertFalse(picked["found"])
        self.assertEqual(picked["argv"], ["py", "-3"])
        self.assertTrue(picked["hint"].startswith("py -3 -m pip install pyusb"))

    def test_no_python_at_all(self):
        with mock.patch.object(python_env, "probe",
                               return_value={"ok": False, "version": "", "error": "مش موجود"}):
            picked = python_env.pick(("usb",))
        self.assertTrue(picked["no_python"])
        self.assertEqual(picked["hint"], "")
        self.assertIn("python.org", picked["message"])


class ModuleListTests(unittest.TestCase):
    def test_mtk_needs_no_gui_packages(self):
        for banned in ("pyside6", "PySide6", "shiboken6", "flake8", "unicorn", "mfusepy"):
            self.assertNotIn(banned, mtkclient_tool.MTK_MODULES)
        for needed in ("usb", "serial", "Crypto", "Cryptodome", "colorama", "capstone",
                       "keystone"):
            self.assertIn(needed, mtkclient_tool.MTK_MODULES)

    def test_edl_skips_network_extras(self):
        for banned in ("qrcode", "requests", "passlib", "paramiko", "Exscript", "wheel"):
            self.assertNotIn(banned, edl_tool.EDL_MODULES)
        for needed in ("usb", "serial", "docopt", "Crypto", "colorama", "capstone", "lxml"):
            self.assertIn(needed, edl_tool.EDL_MODULES)

    def test_install_steps_warn_against_full_requirements(self):
        mtk_steps = " ".join(mtkclient_tool.INSTALL_STEPS)
        self.assertIn("pyusb", mtk_steps)
        self.assertNotIn("pip install -r requirements.txt", mtk_steps)
        self.assertIn("pyside6", mtk_steps.lower())
        edl_steps = " ".join(edl_tool.INSTALL_STEPS)
        self.assertIn("pyusb", edl_steps)
        self.assertNotIn("pip install -r requirements.txt", edl_steps)


class ModulesListTests(unittest.TestCase):
    """قايمة «الأدوات» نفسها ما ترشّحش requirements الكامل."""

    def test_modules_data_recommends_cli_packages_only(self):
        from modules_data import MODULES
        text = str(MODULES)
        self.assertNotIn("pip install -r requirements.txt", text)
        self.assertNotIn("pip install mtkclient", text)
        mtk = [m for m in MODULES if m.get("id") == "mtkclient"][0]
        install = " ".join(mtk["install"])
        self.assertIn("pyusb", install)
        self.assertIn("keystone-engine", install)
        self.assertTrue(any("pyside6" in note.lower() for note in mtk["notes"]))
        edl = [m for m in MODULES if m.get("id") == "edl"][0]
        self.assertIn("pyusb", " ".join(edl["install"]))


class StatusMessageTests(unittest.TestCase):
    def _mtk(self, picked):
        tool = Path(TMP) / "mtk"; tool.mkdir(exist_ok=True)
        (tool / "mtk.py").write_text("x", encoding="utf-8")
        with mock.patch.object(mtkclient_tool, "TOOLS_DIR", tool), \
             mock.patch.object(mtkclient_tool.python_env, "pick", return_value=picked), \
             mock.patch.object(mtkclient_tool.python_env, "usbdk_available",
                               return_value={"found": True, "note": ""}):
            return mtkclient_tool.status()

    def test_mtk_missing_libs_names_pip_packages(self):
        info = self._mtk(MISSING_ON_PY3)
        self.assertIn("pyusb", info["message"])
        self.assertIn("pyserial", info["message"])
        self.assertIn("py -3 -m pip install", info["message"])
        self.assertNotIn("PySide6", info["message"])

    def test_mtk_no_python_message(self):
        info = self._mtk(NO_PYTHON)
        self.assertIn("python.org", info["message"])
        self.assertIn("PATH", info["message"])

    def test_mtk_ready(self):
        info = self._mtk(READY)
        self.assertTrue(info["ready"])
        self.assertIn("py -3", info["message"])

    def test_edl_missing_libs_names_pip_packages(self):
        tool = Path(TMP) / "edl"; tool.mkdir(exist_ok=True)
        (tool / "edl.py").write_text("x", encoding="utf-8")
        loaders = Path(TMP) / "loaders"; loaders.mkdir(exist_ok=True)
        (loaders / "prog_firehose_ddr.elf").write_bytes(b"x")
        with mock.patch.object(edl_tool, "TOOLS_DIR", tool), \
             mock.patch.object(edl_tool, "LOADERS_DIR", loaders), \
             mock.patch.object(edl_tool.python_env, "pick", return_value=MISSING_ON_PY3), \
             mock.patch.object(edl_tool.python_env, "usbdk_available",
                               return_value={"found": True, "note": ""}):
            info = edl_tool.status()
        self.assertIn("pyusb", info["message"])
        self.assertIn("py -3 -m pip install", info["message"])

    def test_pymd3_no_python_message(self):
        with mock.patch.object(pymd3_tool, "pick_python", return_value=NO_PYTHON):
            info = pymd3_tool.status()
        self.assertIn("python.org", info["message"])
        with mock.patch.object(pymd3_tool, "pick_python", return_value=NO_PYTHON):
            result = pymd3_tool.run("list")
        self.assertIn("python.org", result["error"])

    def test_pymd3_hint_uses_working_interpreter(self):
        missing = dict(MISSING_ON_PY3, missing=["pymobiledevice3"],
                       hint="py -3 -m pip install pymobiledevice3")
        with mock.patch.object(pymd3_tool, "pick_python", return_value=missing):
            info = pymd3_tool.status()
        self.assertIn("py -3 -m pip install pymobiledevice3", info["message"])


class VersionTests(unittest.TestCase):
    def test_version(self):
        self.assertEqual(app.VERSION, "0.35.4")


if __name__ == "__main__":
    unittest.main()
