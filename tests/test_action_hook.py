"""GitHub Action 与 pre-commit 的回归测试。

action 是 composite YAML，CI 从来没真跑过它的壳；这里把两件能测的事测死：
1) 静态结构——参数必须走 bash 数组（空格路径不拆词），install-ref 必须过白名单；
2) 行为——在有 bash 的环境里真跑等价片段，空格路径保持一个参数。
"""

from __future__ import annotations

import os
import shutil
import tempfile
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# 与 action.yml 同源的 bash 片段（语义与 action.yml 对齐；改 action.yml 不改这里也会红）
BP_ARRAY = 'ARGS=("a b/snap.json" --firmware "f w"); printf "[%s]" "${ARGS[@]}"'
BASH_PAT = "grep -Eq " + chr(39) + r"^v[0-9]+\.[0-9]+\.[0-9]+$|^[0-9a-f]{40}$" + chr(39)
BP_INJECT = "REF=" + chr(39) + "v0.6.0 $(echo evil)" + chr(39) + "; if printf \"%s\" \"$REF\" | " + BASH_PAT + "; then echo PASS; else echo BLOCK; fi"
BP_TAG = "REF=" + chr(39) + "v0.6.0" + chr(39) + "; if printf \"%s\" \"$REF\" | " + BASH_PAT + "; then echo PASS; else echo BLOCK; fi"
BP_COMMIT = "REF=" + chr(39) + "a" * 40 + chr(39) + "; if printf \"%s\" \"$REF\" | " + BASH_PAT + "; then echo PASS; else echo BLOCK; fi"


def _read(name):
    return (ROOT / name).read_text(encoding="utf-8").replace("\r\n", "\n")


def _bash_usable():
    """PATH 里的 bash 是否真的能跑 POSIX 脚本，行为用例只在能跑时执行。

    三种 bash 三种命运：
    - 非 Windows（CI 的 ubuntu）→ 真 Linux bash，跑。
    - Windows 且 `uname -s` 报 MINGW/MSYS（Git Bash）→ 跑。
    - Windows 其它情形一律 skip：本机 PATH 前面常是 WSL（占住临时目录、
      TemporaryDirectory 清理会炸），GitHub 的 windows runner 排前面的则是
      没装发行版的 WSL stub（报 UTF-16 错误文本）。CI 的 windows job 反正
      会跳过，行为用例由 ubuntu job 真跑。
    """
    if os.name != "nt":
        return True
    try:
        r = subprocess.run(["bash", "-c", "uname -s"], capture_output=True, timeout=30)
        out = (r.stdout or b"").decode("utf-8", errors="replace").strip()
    except (OSError, subprocess.TimeoutExpired):
        return False
    return out.startswith(("MINGW", "MSYS", "CYGWIN"))


class ActionYamlTest(unittest.TestCase):
    def test_args_is_a_bash_array(self):
        """参数拼字符串会把带空格的路径拆成两个参数；必须是数组 + 引号展开。"""
        t = _read("action.yml")
        self.assertIn('ARGS=("$PC_SNAPSHOT" --firmware "$PC_FIRMWARE" --prefix "$PC_PREFIX")', t)
        self.assertIn('pincontract check "${ARGS[@]}"', t)
        self.assertNotIn("ARGS=\"$PC_SNAPSHOT --firmware $PC_FIRMWARE", t)  # 旧写法不许回来

    def test_install_ref_whitelist(self):
        """install-ref 原样进 shell，没有转义可用；必须用形状白名单拦注入。"""
        t = _read("action.yml")
        self.assertIn("grep -Eq", t)
        self.assertIn("exit 1", t)  # 不匹配必须失败，不是警告

    def test_optional_inputs_quoted(self):
        t = _read("action.yml")
        self.assertIn('ARGS+=(--rules "$PC_RULES")', t)
        self.assertIn('ARGS+=(--baseline "$PC_BASELINE")', t)


@unittest.skipIf(shutil.which("bash") is None, "环境里没有 bash")
@unittest.skipIf(not _bash_usable(), "这个 bash 跑不了 POSIX 脚本（WSL / WSL stub）；行为用例由 ubuntu job 真跑")
class BashBehaviourTest(unittest.TestCase):
    """真跑一遍数组展开与白名单，行为与 action.yml 声称的一致。"""

    def run_snippet(self, script):
        """写成临时脚本文件再跑，不走 bash -c 传参。

        Windows 的 MSYS bash 会按自己的规则重拆命令行参数，`-c` 后面的
        引号与括号会变形；GitHub 对 `shell: bash` 也是写临时文件跑的，
        这里跟它同一条路径。文件必须 LF，CRLF 会让 bash 报错。
        """
        with tempfile.TemporaryDirectory() as d:
            sh = Path(d) / "run.sh"
            sh.write_bytes(script.replace("\n", "\n").encode("utf-8"))
            # 相对路径 + cwd：本机的 bash 可能是 WSL（不认 C:/ 形式的宿主路径），
            # 它继承 Windows cwd 后按自己的挂载点解析相对路径；Git Bash 与
            # CI 的真 Linux bash 同样适用。
            return subprocess.run(["bash", "run.sh"], cwd=d, capture_output=True, text=True, timeout=30)

    def test_space_in_path_stays_one_arg(self):
        r = self.run_snippet(BP_ARRAY)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), "[a b/snap.json][--firmware][f w]")

    def test_install_ref_rejects_injection(self):
        r = self.run_snippet(BP_INJECT)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), "BLOCK")

    def test_install_ref_accepts_tag_and_commit(self):
        self.assertEqual(self.run_snippet(BP_TAG).stdout.strip(), "PASS")
        self.assertEqual(self.run_snippet(BP_COMMIT).stdout.strip(), "PASS")


if __name__ == "__main__":
    unittest.main()
