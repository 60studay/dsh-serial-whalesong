# 验证命令表

> 这个场景是 用户 建的（origin=user），升级插件不会覆盖它。

## 为什么建它 / 这设备是什么

验证用

```commands
# id | 命令 | 说明 | 期望回应
move | W <n> | 前进 n 毫米 | OK
```

## 变更记录
- 2026-11-13 22:59  command_delete：没找到

今晚发现 X 会急停
- 2026-11-13 22:59  command_set：整表替换（2 条）
- 2026-11-13 22:59  command_upsert：改 move（说明：前进 n 毫米）
- 2026-11-13 22:59  command_delete：stop（已移除）
