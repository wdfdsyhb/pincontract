"""LLM 冲突解释通道（可选）。兼容性实测用：同一份 check 报告喂给不同模型厂商。

零依赖：只用标准库 urllib 调 OpenAI 兼容的 /chat/completions 接口。
各家兼容端点都在预设表里，key 一律从环境变量读，不落盘、不打日志。

判定思路（配合 docs/COMPAT.md）：把 check 的 JSON 报告作为唯一输入，要求模型
逐条解释冲突并复述期望值；docs/compat/verify_compat.py 用报告里的真实值去
核对模型输出，grep 得过才算实测通过。
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

# 厂商预设。豆包/通义的模型名随官方版本更新，跑之前可用 --model 覆盖。
VENDORS: dict[str, dict[str, str]] = {
    "deepseek": {
        "base_url": "https://api.deepseek.com/v1",
        "model": "deepseek-chat",
        "api_key_env": "DEEPSEEK_API_KEY",
    },
    "qwen": {
        "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "model": "qwen-plus",
        "api_key_env": "DASHSCOPE_API_KEY",
    },
    "doubao": {
        "base_url": "https://ark.cn-beijing.volces.com/api/v3",
        "model": "doubao-seed-2-1-pro-260915",
        "api_key_env": "ARK_API_KEY",
    },
    "glm": {
        "base_url": "https://open.bigmodel.cn/api/paas/v4",
        "model": "glm-4.5-flash",
        "api_key_env": "ZHIPU_API_KEY",
    },
}

SYSTEM_PROMPT = (
    "你是嵌入式硬件与固件联调工程师。只依据用户给出的冲突数据解释，"
    "禁止编造数据里没有的引脚号或网络名。对每条冲突输出四行："
    "1) 冲突类型（引用 code 字段）；"
    "2) 原理图期望值——必须逐字引用 schematicPin 和 net 两个字段的值，一个都不能省；"
    "3) 固件现状（引用 macro 与 firmwarePin 字段）；"
    "4) 建议动作（改宏还是改原理图，引用 fix 字段）。"
    "用简体中文，直接给结论，不要客套。"
)

REQUEST_TIMEOUT = 120
MAX_TOKENS = 1500
TEMPERATURE = 0.2


def _compact_conflicts(conflicts: list[dict[str, Any]]) -> str:
    """压掉 file/line 里的长路径，控制 prompt 尺寸，同时保留判定所需字段。"""
    rows = []
    for c in conflicts:
        rows.append({
            k: c.get(k)
            for k in ("code", "severity", "macro", "firmwarePin",
                      "schematicPin", "net", "message", "fix")
            if c.get(k) is not None
        })
    return json.dumps(rows, ensure_ascii=False, indent=1)


def build_user_prompt(report: dict[str, Any]) -> str:
    conflicts = report.get("conflicts", [])
    head = (
        f"以下是 pincontract check 产出的 {len(conflicts)} 条固件-原理图冲突"
        f"（schemaVersion {report.get('schemaVersion', '?')}，"
        f"扫描宏 {report.get('macrosScanned', '?')} 个）。逐条解释："
    )
    return head + "\n" + _compact_conflicts(conflicts)


def chat_completions(base_url: str, api_key: str, model: str,
                     system: str, user: str,
                     timeout: int = REQUEST_TIMEOUT) -> dict[str, str]:
    """同步调一次 OpenAI 兼容接口。

    返回 {"content": 首条回复文本, "responseModel": 服务端报的模型名}；
    HTTP 错直接抛 RuntimeError。原来注解写成 -> str，实际一直返回字典。
    """
    url = base_url.rstrip("/") + "/chat/completions"
    if urllib.parse.urlsplit(url).scheme.lower() not in ("http", "https"):
        raise RuntimeError(f"不支持的接口协议：{url}（只认 http/https）")
    body = json.dumps({
        "model": model,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        "temperature": TEMPERATURE,
        "max_tokens": MAX_TOKENS,
        "stream": False,
    }).encode("utf-8")
    req = urllib.request.Request(
        url, data=body, method="POST",
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:300]
        raise RuntimeError(f"{url} 返回 HTTP {exc.code}：{detail}") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise RuntimeError(f"{url} 连接失败：{exc}") from exc
    try:
        return {
            "content": payload["choices"][0]["message"]["content"],
            "responseModel": payload.get("model", "?"),
        }
    except (KeyError, IndexError, TypeError) as exc:
        raise RuntimeError(f"响应结构不是 OpenAI 兼容格式：{str(payload)[:200]}") from exc


def run_explain(report: dict[str, Any], vendor: str, *,
                base_url: str | None = None, model: str | None = None,
                api_key_env: str | None = None,
                api_key: str | None = None) -> dict[str, Any]:
    """执行一次解释，返回带元数据的记录（直接可写进 compat 结果文件）。"""
    preset = VENDORS.get(vendor)
    if vendor != "custom" and preset is None:
        raise ValueError(f"未知厂商 {vendor}，可选：{', '.join(VENDORS)} 或 custom")
    base = base_url or (preset or {}).get("base_url")
    mdl = model or (preset or {}).get("model")
    env_name = api_key_env or (preset or {}).get("api_key_env")
    if not base or not mdl:
        raise ValueError("custom 厂商必须给 --base-url 和 --model")
    key = api_key or os.environ.get(env_name or "", "")
    if not key:
        raise ValueError(f"缺少 API key：请设置环境变量 {env_name}（不落盘）")

    conflicts = report.get("conflicts", [])
    if not conflicts:
        return {
            "vendor": vendor, "model": mdl, "conflicts": 0,
            "answer": "没有冲突，无需解释。", "passed": True,
        }
    result = chat_completions(base, key, mdl, SYSTEM_PROMPT, build_user_prompt(report))
    return {
        "vendor": vendor, "model": mdl, "conflicts": len(conflicts),
        "answer": result["content"],
        "responseModel": result.get("responseModel", "?"),
    }


def offline_answer(report: dict[str, Any]) -> str:
    """离线兜底：纯模板拼接，不联网、不需要 key、不编造字段之外的值。

    与在线 prompt 要求的四行结构一一对应（类型 / 图侧期望 / 固件现状 / 建议动作），
    字段缺失时显示占位符 -，绝不猜测。评委裸跑也能读懂报告。
    """
    conflicts = report.get("conflicts", [])
    if not conflicts:
        return "没有冲突需要解释。"
    blocks = []
    for c in conflicts:
        pin = c.get("schematicPin") or "-"
        net = c.get("net") or "-"
        macro = c.get("macro") or "-"
        fw = c.get("firmwarePin") or "-"
        loc = f"{c.get('file')}:{c.get('line')}" if c.get("file") else "固件"
        fix = c.get("fix") or "人工核对"
        blocks.append(
            f"1. 冲突类型：{c.get('code')}（{c.get('severity')}）\n"
            f"2. 原理图期望值：{pin}，网络 {net}\n"
            f"3. 固件现状：{loc} 的 {macro} 写成 {fw}\n"
            f"4. 建议动作：{fix}"
        )
    return "\n\n".join(blocks)


def run_offline(report: dict[str, Any]) -> dict[str, Any]:
    """offline 通道的记录，结构与 run_explain 一致，可直接写进结果文件。"""
    conflicts = report.get("conflicts", [])
    return {
        "vendor": "offline",
        "model": "模板拼接（未联网）",
        "responseModel": "-",
        "conflicts": len(conflicts),
        "passed": len(conflicts) == 0,
        "answer": offline_answer(report),
    }
