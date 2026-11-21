# 场景配置说明（config.json 全字段）

> 这份文件随包发布，`serial_kb_search "extra_polls"` 能搜到。

## 一、config.json 字段

| 字段 | 必填 | 说明 |
|---|---|---|
| `com` | 否 | 固定端口（如 COM7）。和 `match` 二选一 |
| `match` | 否 | 按描述子串匹配（如 CH340） |
| `match_location` | 否 | 按 USB 位置匹配（如 1-4），比 com 稳 |
| `baud` | 是 | 波特率 |
| `newline` | 否 | 行尾，默认 `\r\n` |
| `origin` | 否 | `user` / `sample`；sample 不会被升级覆盖 |
| `idempotent_commands` | 否 | 重复发也安全的查询命令（如 `["P"]`） |
| `extra_polls` | 否 | 主动补采：数组，见下 |

## 二、extra_polls（主动补采）

```json
"extra_polls": [
  {"command": "E", "every_ms": 300,
   "parse": {"type": "regex",
             "pattern": "^E(\\d) raw=(\\d+) total=(\\d+) spd=(-?\\d+)$",
             "fields": ["ch", "raw", "total", "spd"]}}
]
```

- `every_ms` 会被夹到 100~5000（默认 300）
- 解析规则**全部写在配置里**，插件代码里没有具体命令串
- 采到的行写进 capture（source=poll）；没配的设备行为不变

## 三、三个例子

1. **行协议**（最省事）：`$P,331,30,86\r\n` -> 用默认行切分即可
2. **定长帧**：写出帧长与帧头，用 `parse.type="fixed"`
3. **需四路计数**：主循环只有姿态，轮速要用 `extra_polls` 发 `E` 轮询

## 四、常见错误

- 只写 `com` 没写 `baud` -> 建场景会拒绝
- `idempotent_commands` 里放 `V`（遥控向量）-> 会被当查询重复发，危险
- `extra_polls` 间隔写 50ms -> 会被夹到 100ms，别指望更快
- 解析 `pattern` 用了 `$` 结尾但设备回包带 `\r` -> 匹配不上，去掉 `$`
