按仓库当前实现评审。迁移已改成逐表检查，刷榜也已改成先占配额。以下复现使用内存 SQLite。

## 必须改

1. **迁移缺少显式事务。** `rollback()` 撤不回首个 `INSERT` 前已提交的 DDL。普通旧库升级后可以重复启动，但模拟半迁移库时，首次失败留下 `identity_new`，移除原始故障后重启仍失败。用 `BEGIN IMMEDIATE` 包住检查、补列、重建和版本更新。校验 `identity/state` 的复合主键，并识别上版遗留的 `*_new`，尤其是旧表已被删、数据只剩在临时表里的情况。 [db.py](/home/hatch/workspace/fish-v2/fish/db.py:117)
2. **同一人物的动作需要串行。** `wake/rest` 和 `life_loop` 可以重复执行同一计划，也能互相覆盖计划和状态。已复现旧计划完成后把新计划的 `current_plan` 清空。让手动动作与循环共用同一人物的执行入口，完成时按计划 ID 条件清理。自动路径只执行已认领的计划，手动 `wake` 规划失败就结束，否则会重调模型或执行旧计划。 [server.py](/home/hatch/workspace/fish-v2/fish/server.py:223) [server.py](/home/hatch/workspace/fish-v2/fish/server.py:320) [db.py](/home/hatch/workspace/fish-v2/fish/db.py:311)
3. **反思统计仍然跨人物。** `retrieve/recent/get_memory` 已隔离，但重要度求和漏了 `character_id`。实测 B 只检索到自己的记忆，反思累计却把 A 的分数也加进去了。第二人物启用前还要修掉硬编码的「大肥鱼」署名和提示词，并保证共享静默窗口的复查与发言跨连接互斥。当前 `run.py` 只启动大肥鱼。 [life.py](/home/hatch/workspace/fish-v2/fish/life.py:241) [life.py](/home/hatch/workspace/fish-v2/fish/life.py:542) [run.py](/home/hatch/workspace/fish-v2/run.py:34)
4. **硬休息和刷榜配额仍有旁路。** 低精力且未过唤醒线时不会休息，手动 `browse` 又绕过硬休息和精力扣减。两个入口应共用执行规则，极端值在规划前直接休息。占额后抛异常会吞掉名额，已复现。按准入日期结算失败退额，并统一 `null` 表示不限的行为。若管理页允许配置 `speak`，执行端也得读取该配额，目前固定每天一次。 [server.py](/home/hatch/workspace/fish-v2/fish/server.py:232) [life.py](/home/hatch/workspace/fish-v2/fish/life.py:430) [life.py](/home/hatch/workspace/fish-v2/fish/life.py:549)
5. **管理页可能写坏配置，64 KB 上限也可失效。** 并发写回会丢更新，原地截断后失败可能留下坏 JSON。串行读改写，同目录临时文件原子替换，响应明确区分内存已生效和落盘结果。读 body 前校验 `Content-Length` 在 `0..65536`，并要求 JSON 顶层为对象。负长度目前会读到 EOF。 [server.py](/home/hatch/workspace/fish-v2/fish/server.py:180) [server.py](/home/hatch/workspace/fish-v2/fish/server.py:268)

## 建议改

- **把可执行活动告诉规划器。** 无聊持续超阈值时，刷榜配额用完仍可能每半小时生成 `browse`，随后改成会增加无聊的 `rest`。规划前传入可执行活动，执行时保留配额检查，规划失败另设重试冷却。 [life.py](/home/hatch/workspace/fish-v2/fish/life.py:404) [server.py](/home/hatch/workspace/fish-v2/fish/server.py:311)
- **按实际动作处理地点和展示。** 原计划被裁成休息后仍会走到原目的地，`/api/world` 期间仍显示原计划。明确裁剪后是否移动，并校验计划字段，尤其别让模型输出的 `id` 覆盖数据库生成的计划 ID。`score=False` 仍可能调用 embedding。 [db.py](/home/hatch/workspace/fish-v2/fish/db.py:290) [life.py](/home/hatch/workspace/fish-v2/fish/life.py:119) [life.py](/home/hatch/workspace/fish-v2/fish/life.py:446)

## 可以不改

- `messages` 保持共享。两人看到同一段公开历史、遵守同一静默窗口，符合共享聊天室语义。私有记忆检索继续按人物过滤。 [db.py](/home/hatch/workspace/fish-v2/fish/db.py:216) [db.py](/home/hatch/workspace/fish-v2/fish/db.py:453)
- 固定四个区域、每半小时结算、反思独立触发，以及本地试跑只绑定 `127.0.0.1`，都可以保留。 [life.py](/home/hatch/workspace/fish-v2/fish/life.py:25) [server.py](/home/hatch/workspace/fish-v2/fish/server.py:115) [server.py](/home/hatch/workspace/fish-v2/fish/server.py:320)