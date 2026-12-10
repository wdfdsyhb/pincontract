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
BP_GUARD = (
    "if printf '%s' \"$PC_INSTALL_REF\" | grep -Eq "
    + chr(39) + r"^v[0-9]+\.[0-9]+\.[0-9]+$|^[0-9a-f]{40}$" + chr(39)
    + "; then echo PASS; else echo BLOCK; fi"
)
BP_ARRAY = 'ARGS=("a b/snap.json" --firmware "f w"); printf "[%s]" "${ARGS[@]}"'
BP_LOG = 'ARGS=(snap.json --firmware fw --prefix BOARD_); echo "pincontract check ${ARGS[*]}"'
# install-ref 走 env 进 bash（与 action.yml 同一条路径）：env 值是字面量，
# $(...) 命令替换不会被 bash 执行——这正是修掉内联插值注入面的核心。
BP_ENV = {'PC_INSTALL_REF': 'v0.6.0'}
BP_ENV_INJECT = {'PC_INSTALL_REF': 'v0.6.0 $(echo evil)'}
BP_ENV_COMMIT = {'PC_INSTALL_REF': "a" * 40}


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
        self.assertIn('echo "pincontract check ${ARGS[*]}"', t)  # 日志打真实参数
        self.assertNotIn('"pincontract check *" "$@"', t)  # 恒为空的 $@ 不许回来
        self.assertNotIn("ARGS=\"$PC_SNAPSHOT --firmware $PC_FIRMWARE", t)  # 旧写法不许回来

    def test_install_ref_whitelist(self):
        """install-ref 原样进 shell，没有转义可用；必须用形状白名单拦注入。"""
        t = _read("action.yml")
        self.assertIn("grep -Eq", t)
        self.assertIn("exit 1", t)  # 不匹配必须失败，不是警告
        # 内联插值是 bash 解析前的文本替换，$(touch x) 会先执行；必须经 env 进来。
        self.assertIn("PC_INSTALL_REF: ${{ inputs.install-ref }}", t)
        self.assertIn('if [ -n "$PC_INSTALL_REF" ]', t)
        self.assertNotIn('REF="${{ inputs', t)  # 内联赋值不许回来
        self.assertNotIn('[ -n "${{ inputs', t)  # 内联 if 不许回来

    def test_optional_inputs_quoted(self):
        t = _read("action.yml")
        self.assertIn('ARGS+=(--rules "$PC_RULES")', t)
        self.assertIn('ARGS+=(--baseline "$PC_BASELINE")', t)


@unittest.skipIf(shutil.which("bash") is None, "环境里没有 bash")
@unittest.skipIf(not _bash_usable(), "这个 bash 跑不了 POSIX 脚本（WSL / WSL stub）；行为用例由 ubuntu job 真跑")
class BashBehaviourTest(unittest.TestCase):
    """真跑一遍数组展开与白名单，行为与 action.yml 声称的一致。"""

    def run_snippet(self, script, env=None):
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
            return subprocess.run(["bash", "run.sh"], cwd=d, capture_output=True, text=True, timeout=30, env=env)

    def test_space_in_path_stays_one_arg(self):
        r = self.run_snippet(BP_ARRAY)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), "[a b/snap.json][--firmware][f w]")

    def test_install_ref_rejects_injection(self):
        """注入串经 env 进来只是字面量，白名单拦得住；$(echo evil) 不执行。"""
        r = self.run_snippet(BP_GUARD, env={**os.environ, **BP_ENV_INJECT})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), "BLOCK")

    def test_install_ref_accepts_tag_and_commit(self):
        tag = self.run_snippet(BP_GUARD, env={**os.environ, **BP_ENV})
        self.assertEqual(tag.stdout.strip(), "PASS")
        commit = self.run_snippet(BP_GUARD, env={**os.environ, **BP_ENV_COMMIT})
        self.assertEqual(commit.stdout.strip(), "PASS")

    def test_log_line_shows_real_args(self):
        """日志要打真实参数，不能是恒为空的 $@。"""
        r = self.run_snippet(BP_LOG)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), "pincontract check snap.json --firmware fw --prefix BOARD_")


if __name__ == "__main__":
    unittest.main()
