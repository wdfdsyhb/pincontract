# 电气规则检查（ERC-lite）

`erc` 从快照网表直接判四类原理图错误，不依赖规则表家族规则，换芯片也能查同一套拓扑。

## 四条规则

| 代码 | 级别 | 判定 | 依据 |
|---|---|---|---|
| `ERC_LED_NO_RESISTOR` | warn | LED 两端网络里都找不到串联电阻（R 开头、两脚） | 拓扑 |
| `ERC_I2C_NO_PULLUP` | warn | SDA/SCL/I2C/TWI 网络上没有到正电源轨的电阻 | 网络名 + 拓扑 |
| `ERC_KEY_NO_PULL` | warn | KEY/BUTTON/BTN 网络或 SW+数字/下划线网络既没有上拉也没有下拉 | 网络名 + 拓扑 |
| `ERC_RAIL_VOLTAGE_MISMATCH` | error | 器件电源脚标称电压与所接电源轨相差 > 0.26V | 器件名 + 网络名 |

## 真跑（case1 夹具）

```text
$ python -m pincontract erc fixtures/case1-esp32s3-clean.json
结果：error 0 / warn 2 / 合计 2
warn ERC_I2C_NO_PULLUP I2C_SCL
warn ERC_I2C_NO_PULLUP I2C_SDA
```

退出码：0 无 error；2 有 error（与 check 口径一致）。

避免假阳性：

- 限流电阻只看 `_is_series_resistor`（位号 R 开头且恰好两脚）。
- SW 网络按命名区分：`SW` 后面必须带数字或下划线（`SW1`、`SW_KEY`）；网络名恰为 `SW`，或任一成员是电感/磁珠/二极管/TVS（位号 L/FB/D/DZ/TVS）时按开关节点跳过，不报按键悬空。
- 电压判定认两处：器件的名字与电源脚名（`_pin_voltage`，如 `SHT40 3.3V` 的 `VDD`）和网络名（`3V3` / `3.3V` / `5V` / `+5V`），两边都认得出才比；差超过 0.26V 才报，认不出就跳过。
- 名字或封装带 module / board / relay / breakout / shield / carrier 或「模块 / 继电器 / 开发板 / 核心板 / 底板 / 扩展板 / 子板」的整块模块与成品板，电压对不上时降为 warn，只作提醒——整块模块的额定电压只能从名字猜，名字里带 5V 不代表电源脚必须接 5V。
- `ERC_I2C_NO_PULLUP` 只看**板上**的电阻：网络成员里有电阻另一端接正电源轨才算有上拉。模块内部自带上拉（比如传感器小板）不会体现在网表里，这类误报需人工确认。
