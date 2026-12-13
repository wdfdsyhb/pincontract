"""round29：打包与仓库外可运行（m32403 路线图 一.5 / 四.7）。

这一轮回答的是「评委 pip install 之后能不能跑」：
- capture 从仓库根的独立脚本变成 `pincontract capture` 子命令（wheel 里带得走）
- `pincontract init` 一键铺配置 + 规则表副本 + 下一步命令
- 配置文件（.pincontract.json）能被读，且命令行永远压过它
- selfcheck / evidence 在仓库外给的是「位置不对」而不是「工具坏了」
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from pincontract import capture as capture_mod  # noqa: E402
from pincontract import config as config_mod  # noqa: E402
from pincontract.cli import main  # noqa: E402


class CaptureSubcommandTest(unittest.TestCase):
    """capture 必须能从包里跑，而不是只有仓库根那个脚本。"""

    def test_capture_is_importable_from_package(self):
        self.assertTrue(callable(capture_mod.main))

    def test_cli_dispatches_capture_help(self):
        """`pincontract capture --help` 走的是 capture 自己的参数表。"""
        proc = subprocess.run(
            [sys.executable, "-m", "pincontract", "capture", "--help"],
            cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8", errors="replace",
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        out = proc.stdout + proc.stderr
        self.assertIn("--project", out)
        self.assertIn("--with-pcb", out)
        # prog 名要是子命令，不能还是脚本名——两处帮助不一致最容易被看出来
        self.assertIn("pincontract capture", out)

    def test_cli_dispatches_capture_bad_flag(self):
        """坏参数由 capture 自己拒绝（退出码 2），不是被 cli 吞掉。"""
        proc = subprocess.run(
            [sys.executable, "-m", "pincontract", "capture", "--no-such-flag"],
            cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8", errors="replace",
        )
        self.assertEqual(proc.returncode, 2)


class ConfigTest(unittest.TestCase):
    def test_load_missing_returns_empty(self):
        data, src = config_mod.load(start=Path(tempfile.gettempdir()) / "no-such-dir-xyz")
        self.assertEqual(data, {})
        self.assertIsNone(src)

    def test_json_and_toml_names(self):
        self.assertIn(".pincontract.json", config_mod.CONFIG_NAMES)
        self.assertIn(".pincontract.toml", config_mod.CONFIG_NAMES)

    def test_explicit_flags_sees_both_forms(self):
        got = config_mod.explicit_flags(["--prefix=BOARD_", "check", "--strict", "-x"])
        self.assertEqual(got, {"--prefix", "--strict"})

    def test_merge_respects_command_line(self):
        with tempfile.TemporaryDirectory() as td:
            cfg = Path(td) / ".pincontract.json"
            cfg.write_text(json.dumps({"prefix": "CFG_", "firmware": "fw"}), encoding="utf-8")

            class A:
                prefix = "BOARD_"
                firmware = None

            # 命令行给了 --prefix：argparse 已把 CLI_ 放进 args，merge 必须原样留着
            a = A()
            a.prefix = "CLI_"
            used = config_mod.merge(a, ["--prefix", "CLI_"], config_path=cfg)
            self.assertEqual(used, cfg)
            self.assertEqual(a.prefix, "CLI_", "命令行给了就不能被配置覆盖")
            # 相对路径按配置文件所在目录解析，不是 cwd
            self.assertEqual(Path(a.firmware), (Path(td) / "fw").resolve())

    def test_merge_list_field_replaces_not_appends(self):
        with tempfile.TemporaryDirectory() as td:
            cfg = Path(td) / ".pincontract.json"
            cfg.write_text(json.dumps({"exclude": ["vendor", "sdk"]}), encoding="utf-8")

            class A:
                exclude: list[str] | None = None

            # 命令行给了 --exclude：argparse 已经把值放进 args，merge 不该再叠加配置里的两条
            a = A()
            a.exclude = ["only"]
            config_mod.merge(a, ["check", "--exclude", "only"], config_path=cfg)
            self.assertEqual(a.exclude, ["only"], "命令行给了就是整体替换，不叠加")

            # 命令行没给：整份用配置里的
            c = A()
            config_mod.merge(c, ["check"], config_path=cfg)
            self.assertEqual(c.exclude, ["vendor", "sdk"])

    def test_bad_json_is_loud(self):
        with tempfile.TemporaryDirectory() as td:
            cfg = Path(td) / ".pincontract.json"
            cfg.write_text("{bad", encoding="utf-8")
            with self.assertRaises(SystemExit):
                config_mod.load(cfg)

    def test_nested_under_pincontract_key(self):
        with tempfile.TemporaryDirectory() as td:
            cfg = Path(td) / ".pincontract.json"
            cfg.write_text(json.dumps({"other": 1, "pincontract": {"prefix": "X_"}}),
                           encoding="utf-8")
            data, _ = config_mod.load(cfg)
            self.assertEqual(data, {"prefix": "X_"})


class InitCommandTest(unittest.TestCase):
    def test_init_writes_config_and_rules(self):
        with tempfile.TemporaryDirectory() as td:
            cwd = os.getcwd()
            os.chdir(td)
            try:
                rc = main(["init", "--prefix", "APP_"])
            finally:
                os.chdir(cwd)
            self.assertEqual(rc, 0)
            cfg = Path(td) / ".pincontract.json"
            rules = Path(td) / "pin-rules.json"
            self.assertTrue(cfg.is_file())
            self.assertTrue(rules.is_file())
            data = json.loads(cfg.read_text(encoding="utf-8"))
            self.assertEqual(data["prefix"], "APP_")
            self.assertEqual(data["rules"], "pin-rules.json")
            self.assertIn("schemaVersion", data)
            # 规则表必须是内置那份的逐字副本，不是空壳
            builtin = ROOT / "pincontract" / "data" / "pin-rules.json"
            self.assertEqual(rules.read_text(encoding="utf-8"),
                             builtin.read_text(encoding="utf-8"))

    def test_init_does_not_clobber_without_force(self):
        with tempfile.TemporaryDirectory() as td:
            cfg = Path(td) / ".pincontract.json"
            cfg.write_text('{"prefix": "KEEP_"}', encoding="utf-8")
            cwd = os.getcwd()
            os.chdir(td)
            try:
                main(["init"])
            finally:
                os.chdir(cwd)
            self.assertEqual(json.loads(cfg.read_text(encoding="utf-8")), {"prefix": "KEEP_"})

    def test_init_then_check_uses_config(self):
        """init 出来的配置要真能用：不带 --firmware 也能跑 check。"""
        with tempfile.TemporaryDirectory() as td:
            import shutil
            fw = Path(td) / "fw"
            shutil.copytree(ROOT / "fixtures" / "firmware" / "esp32s3-good", fw)
            snap = Path(td) / "snap.json"
            shutil.copy(ROOT / "fixtures" / "case1-esp32s3-clean.json", snap)
            cwd = os.getcwd()
            os.chdir(td)
            try:
                main(["init", "--firmware", "fw"])
                rc = main(["check", str(snap)])
            finally:
                os.chdir(cwd)
            self.assertEqual(rc, 0, "配置里的 firmware 应当生效，0 差异退出 0")


class OutsideRepoTest(unittest.TestCase):
    """仓库外跑 selfcheck / evidence：要说清是位置不对。"""

    def test_selfcheck_hint_when_fixtures_missing(self):
        from pincontract import selfcheck as sc
        old = sc.FIX
        sc.FIX = Path(tempfile.gettempdir()) / "no-such-fixtures-xyz"
        try:
            rc = sc.run_selfcheck(quiet=True)
        finally:
            sc.FIX = old
        self.assertEqual(rc, 1)

    def test_hint_mentions_repo_root(self):
        import io
        from contextlib import redirect_stderr
        from pincontract import selfcheck as sc
        buf = io.StringIO()
        old = sc.FIX
        sc.FIX = Path(tempfile.gettempdir()) / "no-such-fixtures-xyz"
        try:
            with redirect_stderr(buf):
                sc._missing_fixtures("selfcheck")
        finally:
            sc.FIX = old
        self.assertIn("仓库根", buf.getvalue())