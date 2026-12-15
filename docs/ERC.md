# 电气规则检查（ERC-lite）

`erc` 从快照网表直接判四类原理图错误，不依赖规则表家族规则，换芯片也能查同一套拓扑。

## 四条规则

| 代码 | 级别 | 判定 | 依据 |
|---|---|---|---|
| `ERC_LED_NO_RESISTOR` | warn | LED 两端网络里都找不到串联电阻（R 开头、两脚） | 拓扑 |
| `ERC_I2C_NO_PULLUP` | warn | SDA/SCL/I2C/TWI 网络上没有到正电源轨的电阻 | 网络名 + 拓扑 |
| `ERC_KEY_NO_PULL` | warn | KEY/BUTTON/BTN/SW 网络既没有上拉也没有下拉 | 网络名 + 拓扑 |
| `ERC_RAIL_VOLTAGE_MISMATCH` | error | 器件电源脚标称电压与所接电源轨相差 > 0.26V | 器件名 + 网络名 |

## 真跑（case1 夹具）

```text
$ python -m pincontract erc fixtures/case1-esp32s3-clean.json
结果：error 0 / warn 2 / 合计 2
warn ERC_I2C_NO_PULLUP I2C_SCL
warn ERC_I2C_NO_PULLUP I2C_SDA
```

退出码：0 无 error；2 有 error（与 check 口径一致）。

避免假阳性：限流电阻只看 `_is_series_resistor`（位号 R 开头且恰好两脚）；电压只认网络名里明确的 3V3/5V/3.3V，认不出就跳过不报。
