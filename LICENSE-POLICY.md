# 版本与许可策略（LICENSE-POLICY）

> 规则一句话：**默认全部版本是 PolyForm Noncommercial 1.0.0；某个版本什么时候放开，由作者点名，不自动。**

## 为什么不自动

```
作者更新节奏不稳定（有时一天几版，有时一个月不动），
"落后 N 个版本自动转宽松"会随时机漂移，还容易忘了执行。
=> 改成"点名制"：作者说一句"把 vX 放开"，就执行一次，并在下表记一行。
```

## 当前状态

| 版本 / tag | 许可 | 备注 |
|---|---|---|
| v2.1.0 ~ 当前 | PolyForm Noncommercial 1.0.0 | 商业使用需另行授权 |

（尚无放开的版本）

## 放开某个版本时怎么做（一次 5 分钟）

```
1 检出该 tag：git checkout v2.3.0
2 把 LICENSE 换成本文件附录里的 Apache-2.0 全文
3 在该 tag 上打一个补丁 tag（建议 v2.3.0-open），不要改原 tag 指向
   —— 原 tag 的 PolyForm 授权已经授出，改它只会让历史混乱
4 在本表加一行：| v2.3.0（tag v2.3.0-open）| Apache-2.0 | 2026-xx-xx 放开 |
5 提交说明写清楚："license: v2.3.0 转为 Apache-2.0（作者点名）"
```

## 规则边界

```
· 只增不减：已经放开的版本不能收回（法律上也收不回）
· 新版本默认仍是 PolyForm NC，除非作者下次再点名
· 第三方组件照旧（pyserial BSD-3-Clause、字体 SIL OFL 1.1，见 THIRD_PARTY_NOTICES.md）
· npm 上发布的包里 package.json 的 license 永远是"当前版本"的许可
  （所以"放开旧版"主要对从 git tag 取代码的人有意义）
```

## 附录：Apache-2.0 放行声明（放进被放开版本的 LICENSE 里）

```
Copyright (c) 2026 刘实 (github.com/60studay)

Licensed under the Apache License, Version 2.0 (the "License");
you may not use this file except in compliance with the License.
You may obtain a copy of the License at

    http://www.apache.org/licenses/LICENSE-2.0

Unless required by applicable law or agreed to in writing, software
distributed under the License is distributed on an "AS IS" BASIS,
WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
See the License for the specific language governing permissions and
limitations under the License.
```

> 注：正式放行时把 Apache-2.0 全文（约 200 行）一并放进该版本的 LICENSE 文件，
> 上面只是声明头。全文可从 https://www.apache.org/licenses/LICENSE-2.0.txt 取。
