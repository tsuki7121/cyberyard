# 世界契约样例（v7，配合 PAGE-REDESIGN-PLAN §6/§6.5）

先于主图标定落地：接口形状、地点映射、回退步骤先定死，标定只往里填数。

## 1. locations 配置（单一数据源，后端下发）

`GET /api/locations` 返回整份配置，前端不另存。结构：

```json
{
  "version": 1,
  "maps": [
    {"id": "M1", "name": "小院主图", "image": "/assets/rooms/yard-map-v7.webp",
     "width": 1920, "height": 1080}
  ],
  "locations": [
    {"id": "living_room", "name": "客厅", "aliases": ["客厅里", "沙发那"],
     "kind": "room", "desc": "看电视、待着聊天的地方",
     "anchors": {"M1": {"grid": "C5", "cell": "37", "foot": [612, 402]}}},
    {"id": "yard_tree", "name": "大树下", "aliases": ["树下", "院里大树"],
     "kind": "outdoor", "desc": "院里的大树，挂着灯串",
     "anchors": {"M1": {"grid": "B6", "cell": "55", "foot": [300, 700]}}}
  ],
  "edges": [
    {"a": "living_room", "b": "hall", "seconds": 6,
     "path": {"M1": [[612, 402], [640, 430], [700, 470]]}}
  ]
}
```

约定：
- `foot` 是脚底锚点像素坐标（原图 1920×1080 坐标系），精度细于格子；`grid/cell` 是给人看和给模型引用的地址，由 foot 反算、只作展示，不作身份。
- `edges` 是唯一路网数据源：连通、步行秒数、前端走线（path 折点）都引用同一条边。给模型的通路文字从 edges 生成。
- 地点增删改只改这份配置 + 数据库迁移，不改代码。

## 2. /api/world v7 形状

```json
{
  "residents": [
    {"character": "大肥鱼",
     "location_id": "living_room",
     "movement": null,
     "activity": "browse", "doing": "在看贴吧热议",
     "status": {"energy": 0.6, "sleepiness": 0.1, "boredom": 0.4, "mood": 0.5}}
  ]
}
```

移动中 `movement` 非空（单一权威来源，前端绘制与模型上下文都读它）：

```json
{"trip_id": "t-20261201-003", "from": "living_room", "to": "shop",
 "edge_path": ["living_room", "hall", "yard_gate", "shop"],
 "seg_index": 1, "seg_started_at": 1764590400.0, "seg_seconds": 8,
 "started_at": 1764590392.0}
```

- 前端按 `seg_index + seg_started_at + seg_seconds` 插值出当前像素位置，不回写。
- 到达提交：后端在一个 SQLite 事务里同时写 `location_id=to`、清 `movement`、落一条到达记忆（score=False 随手记）。`trip_id` 幂等：重复提交同一 trip 只生效一次；旧 trip 的回调发现 trip_id 已不是当前行程，直接丢弃。
- 服务重启：movement 持久化在 state 里，行程按绝对时间推进，重启后按 `seg_started_at` 续算，该到哪到哪（停机几小时也一样：时间过去了，她就走到了）。不设"超时中断"——生活循环 1800 秒一轮、页面没人打开时没人 tick，超时中断会把正常行程全误杀（2026-12-01 自测教训，覆盖原 3 倍规则）。

## 3. 给模型的空间上下文（组装规则）

- 站定时一句话：`你现在在{地名}。{局部描述：地标方位+主要出口}`，如"你在院里，大树在西侧，去小店走东门，约40秒。"
- 途中一句话：`你正在去{目的地}，刚经过{上一节点}，还有约{N}秒。`
- 只有做计划（MAKE_PLAN）这类空间决策轮次，附主要地点清单+通路链（每条边只写一次）；日常聊天不附。
- 模型给出的目的地解析顺序：地名/别名 → location_id；格子地址 → 唯一映射的地点；解析失败或多义 → 把候选与原因回给模型，由她定。

## 4. 旧地点映射表（v6 → v7）

现行 state.location 是房间名字符串，ROOMS=（客厅， 书房， 阳台， 鱼缸边）。

| 旧值 | 新 location_id | 处理 |
|---|---|---|
| 客厅 | living_room | 唯一匹配，直接迁 |
| 书房 | study | 唯一匹配，直接迁 |
| 阳台 | （无） | 主图无阳台：不猜。迁移时该住户落 yard（院子）并记一条系统事实记忆"院子翻修，阳台没了，先在院里待着"（score=False） |
| 鱼缸边 | （无） | 同上，落 living_room（旧鱼缸房与客厅在 v6 图里相邻且功能最近）并记事实记忆 |

- 历史记忆正文一律保留原文，不回填、不改写；只有能唯一匹配的结构化字段才补 location_id。
- 迁移前逐一核对三位住户当时的 location 值再执行，不盲跑。

## 5. 回退到 v6 的可执行步骤

1. 停 cyberyard 服务。
2. 数据库：用迁移前的一致性备份（迁移脚本第一步自动做 `fish.db.bak-pre-v7-<日期>`）覆盖回 data/fish.db。
3. 代码：git 切回 v6 的提交（部署时打 tag `v6-live`），config.json 用 deploy-server 里的 v6 备份。
4. 进行中的行程：随数据库回退一并消失，住户回到迁移前的地点，无需额外处理（这也是迁移前先备份的原因）。
5. 启服务，验 /api/state、/api/world 旧形状可用、能正常聊天，再开放入口。
