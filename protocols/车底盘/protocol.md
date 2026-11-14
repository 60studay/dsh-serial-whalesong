# 车底盘

> 这个场景是 用户 建的（origin=user），升级插件不会覆盖它。

## 为什么建它 / 这设备是什么

STM32 四电机底盘，A/X/W/P 指令

```commands
# id | 命令 | 说明 | 期望回应
move | W <n> | 前进 | OK
```

## 补充说明

测试：这条应该出现在「补充说明」段。

## 变更记录
- 2026-11-13 22:33  command_delete：没找到
- 2026-11-13 22:33  command_set：整表替换（3 条）
- 2026-11-13 22:33  command_upsert：改 move（说明：前进 n 毫米（带加减速））
- 2026-11-13 22:33  command_delete：stop（已移除）

注意：X 会立即刹车，别用在高负载下
- 2026-11-13 22:34  command_set：整表替换（2 条）
- 2026-11-13 22:35  command_upsert：改 move（说明：前进 n 毫米）
- 2026-11-13 22:35  command_upsert：加 stop（立即停车）
- 2026-11-13 23:02  command_set：整表替换（2 条）
- 2026-11-13 23:02  command_set：整表替换（1 条）
