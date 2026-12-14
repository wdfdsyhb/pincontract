# -*- coding: utf-8 -*-
"""产物编译门禁：生成的头文件必须真的能编译。

为什么非要有这一层：测试里断言"文件里有 -DBOARD_X=\"PA5\""，字符串是对的，
编译器却把它读成裸标识符 PA5，一编就炸；断言"有 #include <gpio.h>"也证明不了
宏真的可见。这类错误穿得过所有文本断言，只有把产物丢进真编译器才会露头。

三层，能跑几层跑几层，跑不了的明说跑不了（不假装通过）：

1. header  —— 生成的 board_pins.h 交给 C 编译器编译，每个宏的值用
   _Static_assert 对回契约。这层永远必须跑：找不到编译器就算失败，
   因为"没验过"和"验过没事"对使用者是两件事。
2. zephyr  —— overlay 用 C 预处理器展开，配一棵最小的 Zephyr 头桩树，
   验证 GPIO_ACTIVE_HIGH / GPIO_ACTIVE_LOW 这些符号在 overlay 里真的可见。
   Zephyr 全套 SDK 太重（几 GB），但这一层要证明的是"头文件引对了"。
3. pio     —— 真起一个 PlatformIO 工程跑 pio run。要联网装平台包，
   默认不开，--pio 才跑。

用法：
    python tools/verify_compile.py            # header + zephyr
    python tools/verify_compile.py --pio      # 加 PlatformIO 真编译
    python tools/verify_compile.py --json out/compile.json
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

CASES = [
    ("case1-esp32s3-clean", "esp32s3"),
    ("case5-stm32f103", "stm32"),
    ("case7-nrf52840", "nrf52"),
]

# 编译器候选，按优先级。Windows 上没有系统 gcc，本机装了 ESP 交叉工具链，
# 拿它当 C 编译器足够——要验的是头文件能不能过编译，不是能不能链进固件。
CC_CANDIDATES = [
    "cc", "gcc", "clang",
    "xtensa-esp32s3-elf-gcc",
    "riscv32-esp-elf-gcc",
    r"C:\Users\ASUS\.platformio\packages\toolchain-xtensa-esp32s3\bin\xtensa-esp32s3-elf-gcc.exe",
]


def find_cc() -> str | None:
    for cand in CC_CANDIDATES:
        if os.path.sep in cand or (os.altsep and os.altsep in cand):
            if Path(cand).exists():
                return cand
            continue
        hit = shutil.which(cand)
        if hit:
            return hit
    return None


def _run(cmd: list[str], cwd: Path | None = None, timeout: int = 300) -> tuple[int, str]:
    proc = subprocess.run(
        cmd, cwd=str(cwd) if cwd else None, capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=timeout,
    )
    return proc.returncode, (proc.stdout or "") + (proc.stderr or "")


def _generate(snapshot: Path, outdir: Path) -> dict:
    """跑真 CLI 生成三样产物。走子进程而不是 import，为的是连命令行一起验。"""
    from pincontract.cli import main as cli_main  # noqa: F401  （只用来确认包可导入）

    header = outdir / "board_pins.h"
    contract = outdir / "contract.json"
    overlay = outdir / "board.overlay"
    pio = outdir / "platformio.ini"
    code, log = _run([
        sys.executable, "-X", "utf8", "-m", "pincontract", "gen", str(snapshot),
        "-o", str(header), "--json", str(contract), "--zephyr", str(overlay),
        "--pio", str(pio),
    ], cwd=ROOT)
    if code != 0:
        raise SystemExit("生成失败（{}）：\n{}".format(snapshot.name, log[-2000:]))
    return {"header": header, "contract": contract, "overlay": overlay, "pio": pio}


def _assertions(contract: dict) -> tuple[list[str], list[str], list[str]]:
    """从契约生成断言：每个有编号的脚，宏值必须等于契约里的 firmwarePin。

    数字脚用 == 比；PA5 这种字符串脚用 sizeof 比——sizeof("PA5") == 4，
    如果生成物写成了裸标识符 PA5，编译会直接报 undeclared，而不是悄悄
    变成一个变量名。审计第 4 条说的就是这个失败模式。

    只断言"宏存在且等于这个值"，不断言"这个值是对的"——对不对是契约的事，
    这里要证的是生成物与契约一致、且能被编译器接受。
    """
    from pincontract.emit.c_header import allocate_macro_names

    names = allocate_macro_names(contract)
    lines: list[str] = []
    numeric: list[str] = []
    stringy: list[str] = []
    for ctrl in contract.get("controllers") or []:
        for pin in ctrl.get("pins") or []:
            macro = names.get((ctrl["designator"], pin["number"]))
            if not macro or not pin.get("firmwarePin"):
                continue
            value = str(pin["firmwarePin"])
            if re.fullmatch(r"\d+", value):
                lines.append('_Static_assert({} == {}, "{} 的值与契约不一致");'.format(
                    macro, int(value, 10), macro))
                numeric.append(macro)
            else:
                lines.append('_Static_assert(sizeof({}) == {}, "{} 不是字符串 {!r}");'.format(
                    macro, len(value) + 1, macro, value))
                stringy.append(macro)
    return lines, numeric, stringy


def check_header(cc: str, case: str, gen: dict, workdir: Path) -> dict:
    from pincontract import contract as contract_mod

    doc = json.loads(gen["contract"].read_text(encoding="utf-8"))
    body = contract_mod.Contract.from_dict(doc)
    asserts, macros, stringy = _assertions(body.to_dict())

    tu = workdir / ("tu_" + case + ".c")
    tu.write_text(
        '#include "board_pins.h"\n'
        + "\n".join(asserts)
        + "\nint main(void) { return 0; }\n",
        encoding="utf-8",
    )
    cmd = [cc, "-std=c11", "-Wall", "-Wextra", "-Werror", "-I", str(workdir),
           "-c", str(tu), "-o", str(workdir / ("tu_" + case + ".o"))]
    code, log = _run(cmd)
    return {
        "case": case, "layer": "header", "compiler": Path(cc).name,
        "asserts": len(macros), "stringMacros": len(stringy), "ok": code == 0, "log": log[-1500:] if code else "",
    }


ZEPHYR_STUB_BODY = (
    "/* 只放 overlay 会用到的 dt-binding 符号，够证明 include 引对了 */\n"
    "#ifndef ZEPHYR_DT_BINDINGS_GPIO_GPIO_H_\n"
    "#define ZEPHYR_DT_BINDINGS_GPIO_GPIO_H_\n"
    "#define GPIO_ACTIVE_HIGH 0\n"
    "#define GPIO_ACTIVE_LOW 1\n"
    "#define GPIO_PULL_UP 2\n"
    "#define GPIO_PULL_DOWN 3\n"
    "#define GPIO_OPEN_DRAIN 4\n"
    "#define GPIO_OPEN_SOURCE 5\n"
    "#endif\n"
)


def _zephyr_probe(overlay_text: str) -> tuple[list[str], list[str], str]:
    """从 overlay 文本抽出「它 include 了什么」和「它用了哪些 dt-binding 符号」。

    单独抽出来是为了能脱离编译器单测：门禁自己的逻辑错了，比门禁不严更糟。
    """
    includes = re.findall(r"^\s*#\s*include\s*[<\"]([^>\"]+)[>\"]", overlay_text, re.MULTILINE)
    tokens: list[str] = []
    for cell in re.findall(r"gpios\s*=\s*<([^>]*)>", overlay_text):
        for tok in re.findall(r"\b[A-Z][A-Z0-9_]{2,}\b", cell):
            if tok not in tokens:
                tokens.append(tok)
    body = ["/* 由 verify_compile 生成：overlay 自己的 include + 它用到的符号 */"]
    body += ["#include <{}>".format(inc) for inc in includes]
    body.append("")
    for i, tok in enumerate(tokens):
        body.append("int _chk_{} = ({});".format(i, tok))
    body.append("int main(void) { return 0; }")
    return includes, tokens, "\n".join(body) + "\n"


def check_zephyr(cc: str, case: str, gen: dict, workdir: Path) -> dict:
    """把 overlay 里真正用到的 dt-binding 符号，摆进它自己的 include 上下文里编译。

    为什么不用 cc -E 直接展开整个 overlay：预处理不做名字解析，未声明的
    GPIO_ACTIVE_HIGH 会原样留在输出里，退出码照样 0——那是假绿，审计第 5 条
    的回归根本拦不住（实测过）。

    所以这里做两件事，都是 -fsyntax-only 真解析：

    1. 按 overlay 自己写的 #include 建一棵桩头树。overlay 不 include 的路径
       就不存在；只要它 include 了 zephyr 的东西，桩里就给全 dt-binding 符号。
    2. 把 overlay 里 gpios = <...> 用到的每个大写标识符抽出来，生成
       int _chk_N = TOKEN; 再编译。include 少写一行，TOKEN 立刻未声明。

    这不等价于 west build（那要几 GB 的 Zephyr SDK），但它精确锁住了失败模式：
    生成物依赖的符号，在生成物自己的上下文里必须可见。
    """
    stub_root = workdir / "zstub"
    overlay_text = gen["overlay"].read_text(encoding="utf-8")
    includes, tokens, source = _zephyr_probe(overlay_text)

    for inc in includes:
        target = stub_root / inc
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(ZEPHYR_STUB_BODY, encoding="utf-8")

    src = workdir / ("overlay_" + case + ".c")
    src.write_text(source, encoding="utf-8")

    cmd = [cc, "-std=c11", "-fsyntax-only", "-I", str(stub_root), str(src)]
    code, log = _run(cmd)
    return {
        "case": case, "layer": "zephyr", "compiler": Path(cc).name,
        "symbols": tokens, "ok": code == 0, "log": log[-1500:] if code else "",
    }


def check_pio(case: str, gen: dict, workdir: Path) -> dict:
    """真起 PlatformIO 编译生成的 platformio.ini 片段。

    这一层专门锁审计第 4 条：字符串宏写 -DX="PA5" 时，ini 解析器会吃掉引号，
    编译器收到裸 PA5 直接报 undeclared。文本断言看不出这个差别，只有真跑
    pio run 才会炸。所以这里把生成的 build_flags 原样粘进一个真工程。

    main.c 里把每个字符串宏赋给 const char[]，数字宏赋给 int——值类型不对
    一样编不过。
    """
    pio = shutil.which("pio") or shutil.which("platformio")
    if not pio:
        return {"case": case, "layer": "pio", "ok": False,
                "log": "没装 PlatformIO（pio 不在 PATH），这一层没跑"}

    text = gen["pio"].read_text(encoding="utf-8")
    flags = [ln.strip() for ln in text.splitlines() if ln.strip().startswith("-D")]
    if not flags:
        return {"case": case, "layer": "pio", "ok": False,
                "log": "生成的 platformio.ini 里没有 -D 行，没东西可验"}

    proj = workdir / "pio"
    src = proj / "src"
    src.mkdir(parents=True, exist_ok=True)

    body = ["/* 由 verify_compile 生成：把每个宏按它的真实类型用一遍 */"]
    for flag in flags:
        macro, _, value = flag[2:].partition("=")
        if value.startswith('\\"') and value.endswith('\\"'):
            body.append("const char {}_s[] = {};".format(macro, macro))
        elif re.fullmatch(r"\d+", value):
            body.append("int {}_n = {};".format(macro, macro))
        else:
            body.append("const char {}_s[] = {};".format(macro, macro))
    body.append("int main(void) { return 0; }")
    (src / "main.c").write_text("\n".join(body) + "\n", encoding="utf-8")

    (proj / "platformio.ini").write_text(
        "[env:app]\nplatform = espressif32\nboard = esp32-s3-devkitc-1\n"
        "framework = espidf\nbuild_flags =\n"
        + "\n".join("    " + f for f in flags) + "\n",
        encoding="utf-8")

    code, log = _run([pio, "run", "-d", str(proj)], timeout=900)
    return {"case": case, "layer": "pio", "flags": len(flags),
            "ok": code == 0, "log": log[-2000:] if code else ""}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="verify-compile", description=__doc__)
    ap.add_argument("--case", action="append", help="只跑某个 fixture（可多次）")
    ap.add_argument("--json", help="把结果写成 JSON")
    ap.add_argument("--pio", action="store_true", help="加跑 PlatformIO 真编译（慢，要联网）")
    args = ap.parse_args(argv)

    cc = find_cc()
    if not cc:
        print("找不到 C 编译器（cc/gcc/clang/交叉工具链都没有）。", file=sys.stderr)
        print("这一层是硬门禁：没有编译器就证明不了产物能编译，不算通过。", file=sys.stderr)
        return 1
    print("编译器：{}".format(cc))

    picked = [c for c in CASES if not args.case or c[0] in args.case]
    results: list[dict] = []
    tmp = Path(tempfile.mkdtemp(prefix="pcvc-"))
    try:
        for name, _family in picked:
            snap = ROOT / "fixtures" / (name + ".json")
            if not snap.exists():
                print("跳过 {}：没有这个 fixture".format(name), file=sys.stderr)
                continue
            work = tmp / name
            work.mkdir(parents=True, exist_ok=True)
            gen = _generate(snap, work)
            for fn in (check_header, check_zephyr):
                r = fn(cc, name, gen, work)
                results.append(r)
                _report(r)
            if args.pio:
                r = check_pio(name, gen, work)
                results.append(r)
                _report(r)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    ok = [r for r in results if r["ok"]]
    bad = [r for r in results if not r["ok"]]
    print("\n{} 项：通过 {} / 失败 {}".format(len(results), len(ok), len(bad)))
    if args.json:
        Path(args.json).parent.mkdir(parents=True, exist_ok=True)
        Path(args.json).write_text(
            json.dumps({"compiler": cc, "results": results}, ensure_ascii=False, indent=2),
            encoding="utf-8")
        print("已写出 " + args.json)
    return 0 if not bad else 2


def _report(r: dict) -> None:
    mark = "OK  " if r["ok"] else "FAIL"
    extra = "" if r["ok"] else "：" + r["log"].strip().splitlines()[-1][:160] if r["log"].strip() else ""
    print("[{}] {} / {}{}".format(mark, r["case"], r["layer"], extra))


if __name__ == "__main__":
    raise SystemExit(main())
