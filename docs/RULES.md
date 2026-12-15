# 引脚规则表参考

规则表（默认内置 `pincontract/data/pin-rules.json`，仓库开发时用 `fixtures/pin-rules.json`，两份逐字同步）由 `python -m pincontract rules` 做结构体检。

## 结构

```json
{
  "schemaVersion": 1,
  "familyRules": [
    {
      "id": "stm32f1-pa-pg",
      "match": {"pinName": "^P([A-G])(\\d{1,2})$"},
      "gpio": "P{p1}{p2}",
      "family": ["stm32"],
      "source": "STM32F103xxx 数据手册引脚定义",
      "version": "2026-12",
      "appliesTo": ["stm32"],
      "exceptions": [],
      "evidence": "脚名 PA0..PG15"
    }
  ],
  "reservedPins": [],
  "directionHints": [],
  "polarityHints": []
}
```

## 字段含义

| 字段 | 必填 | 含义 |
|---|---|---|
| `source` | 建议 | 这条规则从哪来（数据手册章节 / 厂商命名约定 / 实测） |
| `version` | 建议 | 规则整理版本（如 `2026-12`） |
| `appliesTo` | 建议 | 适用哪些芯片家族；不写等于通配（所有家族都能用） |
| `exceptions` | 可选 | 例外脚（脚名列表），命中例外时不套这条规则 |
| `family` | 可选 | 与 `appliesTo` 同义；两者写了任意一个就按家族过滤 |

缺 `source` / `version` / `appliesTo` 时 `rules` 报 warn（不阻断），缺到没法用才报 error。

## 家族过滤

`contract.py` 的 `_family_matches` 从主控的型号 + 封装字符串里判断属于哪个家族（espressif / stm32 / nrf / rp2040 / msp430 / pic / 8051）。只套 `appliesTo`（或 `family`）命中的规则；不写家族的规则仍然通配（老规则表兼容）。

没有家族规则覆盖的主控会在契约阶段报 `FAMILY_UNCOVERED`（warn），提示去补规则，而不是拿别的家族的正则硬套。

## 有效电平的三种来源

| `polarityBasis` | 含义 | 哪里来的 |
|---|---|---|
| `fact` | 拓扑事实 | LED 阳极经电阻（或直连）到主控脚、阴极接 GND → 高有效；反之低有效 |
| `rule` | 规则推断 | `polarityHints` 匹配到（如 NRST → 低有效、LED_* → 高有效） |
| `assumption` | 人工假设 | 都没有，按网络名猜；overlay 注释里会明说 |

同一网络能找到相反极性的 LED 时，不判 fact，报 `POLARITY_CONFLICT`（warn）。

## 体检命令

```text
python -m pincontract rules                      # 结构 + 元数据体检
python -m pincontract rules --snapshot s.json    # 加覆盖率
python -m pincontract rules --snapshot s.json --init -o draft.json   # 生成规则草案
```
