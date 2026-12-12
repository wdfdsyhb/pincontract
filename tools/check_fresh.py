"""校验 docs/AI-EVIDENCE.md 与「现在真跑一遍」的结果一致。

为什么需要它：render_site --check 只证明「页面 = docs 里那份」，证明不了
「docs 里那份 = 代码现在的真跑结果」。代码改了、证据没重生成，页面照样一致，
CI 照样绿——评审实测到的假绿。

比对时忽略两行随时间变化的内容（生成时间 / 耗时），其余逐字比。
用法：python tools/check_fresh.py
"""

from __future__ import annotations

import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from pincontract import evidence as ev  # noqa: E402

DOC = ROOT / "docs" / "AI-EVIDENCE.md"
_VOLATILE = re.compile(r"^- (?:生成时间|耗时)：.*$", re.M)


def normalize(text: str) -> str:
    return _VOLATILE.sub("- <volatile>", text.replace("\r\n", "\n"))


def main() -> int:
    if not DOC.is_file():
        print("缺 " + str(DOC) + "：先跑 python -m pincontract evidence -o docs/AI-EVIDENCE.md",
              file=sys.stderr)
        return 1
    with tempfile.TemporaryDirectory(prefix="pincontract-fresh-") as tmp:
        fresh = Path(tmp) / "AI-EVIDENCE.md"
        rc = ev.run_evidence(str(fresh), quiet=True)
        if rc == 1:
            print("证据重跑失败（环境问题）", file=sys.stderr)
            return 1
        got = normalize(fresh.read_text(encoding="utf-8"))
    want = normalize(DOC.read_text(encoding="utf-8"))
    if got == want:
        print("docs/AI-EVIDENCE.md 与真跑结果一致")
        return 0
    # 只打前几处差异，避免刷屏
    g, w = got.splitlines(), want.splitlines()
    shown = 0
    for i in range(max(len(g), len(w))):
        a = w[i] if i < len(w) else "<缺行>"
        b = g[i] if i < len(g) else "<缺行>"
        if a != b:
            print("第 {} 行\n  仓库: {}\n  真跑: {}".format(i + 1, a, b), file=sys.stderr)
            shown += 1
            if shown >= 5:
                break
    print("docs/AI-EVIDENCE.md 停在旧结果：跑 python -m pincontract evidence -o docs/AI-EVIDENCE.md",
          file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
