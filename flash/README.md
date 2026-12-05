# flash/ —— MCU 烧录

这个目录是插件"烧录能力"的统一入口（规划项 L5）。
目标：**换台电脑、换个串口，一条命令就能烧**；不写死路径、不写死端口。

## 现在有的

| 文件 | 芯片 | 方式 |
|---|---|---|
| `stc8g.py` | STC8G / STC8H（8051） | 冷启动 ISP，走 [stcgal](https://github.com/grigorig/stcgal) |

```bash
python flash/stc8g.py --list                      # 看串口
python flash/stc8g.py --hex path/to/xxx.hex       # 自动找 CH340 并烧
python flash/stc8g.py --hex xxx.hex --com COM7    # 指定口
python flash/stc8g.py --hex xxx.hex --demo        # 只打印命令，不真烧
```

**烧录时要手动给 MCU 断电再上电**（STC 的冷启动握手，工具会等在那儿）。

## 以后要加的

```
flash/stm32.py     STM32：串口 ISP（AN2606）/ st-flash / openocd
flash/common.py    公共部分：找端口、找工具、进度、结果结构
```

## 三条约定（新增芯片时请遵守）

```
1. 工具查找顺序：命令行参数 → PATH → 常见安装位置（pip --user Scripts）→ python -m
2. 失败必须说人话 + 下一步（断电重上电 / 换口 / 装工具）
3. 不准写死 COM 号、不准写死绝对路径；默认参数要能在别人机器上跑
```

## 已知坑（STC8G1K08A 实测）

```
· 不要给 stcgal 传 -t（频率微调）：这颗芯片步进落不到 11.0592MHz，
  会报 "frequency trimming unsuccessful"；现有 ~11.05MHz 够用（UART 误差 0.05%）
· 如果 CH340 和 MCU 共用一路 USB 供电，"断电上电"会把 CH340 也断掉，
  Windows 上首次握手可能失败 —— 重试一次就好（本脚本默认重试 3 次）
· DSH 自带的 python 里可能没装 stcgal；脚本会自动去常见 Scripts 目录找
```
