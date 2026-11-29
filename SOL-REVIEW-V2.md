OpenAI Codex v0.172.0
--------
workdir: /home/hatch/workspace/fish-v2
model: gpt-6.2-sol
provider: xuseny
approval: never
sandbox: read-only
reasoning effort: high
reasoning summaries: none
session id: 01a22753-a32e-7f00-a0ac-65a618e11c27
--------
user
你是代码评审者，只评审、只挑问题，不要写代码、不要改文件。

请先读 PROFILE.md 末尾三条（权重与拆表已落地 / 表情包接入 / 偏好候选去重），那是本轮改动的说明。然后读源码核对实现：
- fish/db.py（检索权重 W_RECENCY 改 1.5；新增 plans 表和 add_plan/finish_plan/recent_plans）
- fish/life.py（make_plan 改写 plans 表；act 的 finally 里 finish_plan；_root_evidence 递归展开证据；eligible_candidates 改为根证据不重叠判定；chat_reply 里表情包 &&分类&& 标记的摘取与发送）
- fish/memes.py（新文件：包发现/分类合并/pick/resolve 防穿越）
- fish/server.py（/stickers/ 路由与页面渲染 [[sticker:...]]）
- fish/prompts.py（CHAT_REPLY 新增 {stickers} 段）

重点看：并发与锁、计划表与 current_plan 状态的一致性、证据递归的边界（环、缺失 id、meta 是字符串的情况）、表情包标记解析会不会误伤正常回复、/stickers/ 路由的路径安全、权重调整与 min-max 归一化叠加后的实际效果。
按严重程度列出问题，每条给出文件与大致位置、为什么是问题、建议怎么改。没问题的部分不用夸。

codex
我会先对照 `PROFILE.md` 末尾三条确认本轮目标，再沿着相关调用链检查实现和已有并发约束。只读评审，不会改动文件。
exec
/bin/bash -lc 'tail -n 80 PROFILE.md' in /home/hatch/workspace/fish-v2
 succeeded in 0ms:
# 大肥鱼独立版 · 实现档案（第一版，2026-11-29）

作者：绯。设计依据：Generative Agents 论文 + DESIGN.md（v2 定稿）。
本档案供 Tsuki 查阅、供 Sol 评审。

## 技术栈

- **语言/运行时**：Python 3，只用标准库，零第三方依赖（部署到 2 核小内存服务器无安装负担）。
- **存储**：单个 SQLite 文件（WAL 模式），五张表：memories（记忆流）、identity + identity_history（身份与版本史）、state（状态/水位/候选区）、messages（聊天室记录，与记忆流分开存）。
- **服务**：标准库 ThreadingHTTPServer 提供聊天室网页（轮询拉消息）+ JSON 接口（发消息/拉消息/看状态）；后台线程每 30 分钟推进一次她的生活节律。单进程，常驻内存目标 ≤300MB。
- **模型层**：可换接口（chat/embed 两个方法）。本地试跑用子进程调绯现有的 Groq 连接顶着（openai/gpt-oss-120b，只是替身）；正式版配置指向 deepseek-v4.1-flash-1017（High），行为代码不绑任何一家。
- **向量**：记忆可存 float32 向量 blob；当前替身模型没有 embedding，检索自动降级为新近度+重要度两轴。正式版接 embedding 接口后整库可重嵌，文本不丢。
- **感知源**：B 站热门公开接口（不要登录），返回标题+简介。

## 代码结构（共 1019 行，Sol 评审修复后）

| 文件 | 行数 | 职责 |
|---|---|---|
| fish/db.py | 240 | 记忆库：记忆流追加、三轴检索、身份版本化、状态、聊天记录；读写锁 + 取最新对话 |
| fish/life.py | 437 | 自主循环：状态推进、感知、反思、候选区、规划、行动、主动开口、聊天回复；反思快照水位 + 计划凭 id 续接 |
| fish/prompts.py | 62 | 全部提示词（重要度打分/反思提问/洞见/偏好判定/规划/挑热榜/读条目/聊天） |
| fish/server.py | 140 | 聊天室网页 + 接口 + 生活节律线程；模型调用移出锁 |
| fish/llm.py | 88 | 模型接口：子进程替身 + OpenAI 兼容 HTTP 两种实现 |
| fish/hotlist.py | 20 | B 站热门抓取（含 bvid 稳定 id） |
| run.py | 32 | 入口：装配并启动 |

## 已实现（对照论文与设计）

1. **记忆流**：一切经历先落成自然语言记忆再行动；每条带重要度（模型按 1–10 打分）、类型、时间、向量位。
2. **三轴检索**：新近度（0.995/小时衰减）/ 重要度 / 相关度（向量余弦），候选集内 min-max 归一化后按 0.5 / 2 / 3 加权；计划在取 Top-K 前被排除，不给自己当经历证据。
3. **状态系统**：精力/困意/无聊/心情随时间与活动变化，按时段（晨间/白日/傍晚/睡前）推进，反过来影响规划选择。
4. **规划**：模型生成当前计划（活动四选一：刷热榜/休息/想事情/主动说话，带具体内容与依据），计划存回记忆流并与经历隔离；休息是真休息（不调模型）。
5. **感知与行动**：刷热榜时由她按自己的喜好挑条目，点开后只对标题+简介反应并落记忆——没看过正文不许写"看过"。
6. **反思**：新增记忆重要度累计过阈值（当前试运行值 40）才触发；流程为先提问题、再产出带证据编号的洞见，程序校验编号真实存在，无依据的洞见不落库；成功或判定无新洞见才推进水位。
7. **偏好候选区**：关于"她自己喜好"的洞见先进候选区，需两个不同日期的独立信号才够格，且默认不自动写入身份卡，等人确认。
8. **身份版本化**：种子只有一句"你叫大肥鱼"；身份每次修改留版本史，可回滚。
9. **主动开口**：每天最多 1 次；最近 30 分钟有人说过话就让路（已实测生效：她两次计划开口都自己忍住了）。
10. **聊天**：聊天室三方共用；她的回复走"检索记忆→组装上下文→生成"，失败就沉默，不冒充她说话；聊天规矩里写明无依据不许假装有共同经历。

## 已验证

- db 层自测：检索排序、计划隔离、种子不覆盖，均通过。
- 循环冒烟：感知/规划/反思/候选/聊天全链路跑通（替身模型）。
- 线上实跑（2026-11-29 下午，在绯的电脑）：她自主刷热榜挑中带自己名字的 AI MV 条目并记住好奇；随后自发计划去看它；状态与记忆持续增长中。

## Sol 评审修复（2026-11-29 晚，绯已修完并测过）

Sol 评审挑了 6 个问题，最该先修的 3 个已修（回归测试 8 项全过，测试在 /tmp/test_fish_fixes.py，内存库跑的，没动真库）：

1. **聊天超过 200 条后断片**：`chat_reply` 原来用 `messages_after(0)[-8:]`，200 条后永远只剩 193–200 条。现改成 `recent_messages(8)` 直接取最新 8 条。
2. **反思水位吞记忆**：原来反思失败、输出不是 JSON 也照样推进水位，且推到全库最大 id，连反思期间新来的聊天都划过去了。现改成本轮开始就定死输入上界（进提示词的那些记忆的最大 id），失败/格式错误时水位不动，只有至少一个问题拿到可解析回答才推进，且只推到本轮上界。
3. **计划和行动脱节**：原来"计划去看 AI MV"只是句承诺，执行时重新抓榜重挑，根本没有去看那条的路；模型给越界编号还会抛错、旧计划残留。现改成：热榜条目带稳定 id（bvid），挑中好奇的先进未完事项 `open_items`，计划可带 `target_id` 续看同一条，看完从事项里去掉；条目不在榜上了就记一条"已经不在热榜上了"并清掉事项；越界编号记错不崩，计划无论成败本轮都清理。
4. **顺带修了评审问题 2 的一半**：聊天线程和后台循环共用一个 SQLite 连接，原来 HTTP 一把大锁罩住整个聊天（含模型调用），后台循环却绕过锁。现改成 DB 层一把 `RLock` 管所有读写，模型调用一律在锁外；主动开口落库前重查一次静默窗口，生成期间有人说话就作废那句。

修复时还发现一个事：**服务在 16:32 之后停了**，进程不在、8765 端口没人听（上次启动大概是前台起的，会话结束就跟着没了）。已用 `nohup` 重启并写日志到 `data/run.log`，下次不再靠前台会话活着。重启前把她今天自己记下的那条 AI MV（记忆 #7 的计划，bvid BV1iR1TzmEis，16:48 查还在热榜上）写进了未完事项，下一轮她就能凭 id 真的去看它。

还没修的（留着，不急）：评审问题 5——偏好候选的"独立信号"目前只看日期不同，同一经历隔天重述能刷出两条合格候选；问题 6——接上 embedding 后检索仍是全量读库逐条算，缺维度标记和重嵌入口；正式部署要的服务端身份校验、请求体上限也还没补。

## 还没做 / 已知问题

- 正式模型（deepseek-v4.1-flash-1017）未接：等服务器重置后拿接口配置；当前口吻是替身模型的，不代表最终的她。
- embedding 未接：检索少一轴（相关度），记忆多了以后召回质量会受影响。
- 身份卡写入通道已备好但锁着：第一批偏好候选等 Tsuki 点选。
- 聊天室身份目前靠页面选名字（本地试跑版）；正式版走 Tailscale 私网 + 服务端定身份。
- 反思阈值 40 是拍脑袋的试运行值，要等她攒几天真实输入后按影子计数定。
- 部署未做：systemd 托管、搬上服务器、GitHub 传代码，都等服务器重置。

## 2026-11-29 晚间修复（绯）
- 时区 bug：life.py 原用容器本地时间（UTC）算时段/日期，18:30 CST 被记成"晨间"。已统一改走 Asia/Shanghai（_local 助手函数），tick 的 hour、偏好候选日期、主动开口日期三处都换了。修后 tick 显示 segment=傍晚。
- 服务又随会话死过一次（17:21 那轮没跑，Tsuki 白等 MV）。已用 nohup 重启（不挂会话），进程/8765/API 验证通；手动补跑一轮验证：她凭 target_id 计划去看 BV1iR1TzmEis，act 后 open_items 清空，记忆 9→11 条，第 11 条是她对那条 MV 的反应。
- 长远托管（systemd/看门狗）仍未定，等搬上用户服务器时一起做。
- 感知源切换（2026-11-29 晚，Tsuki 拍板）：停刷 B 站热门（没有小号能登录），改刷贴吧热议榜（tieba_hot，公开接口不用登录，30 条取前 20）。run.py 已换源并重启验证：她第一逛贴吧挑中《灭霸AI二创带火富兰克林娃娃吧》记为好奇（记忆 #13）。B 站函数保留备用、默认不用。
- 状态系统改造（2026-11-29 晚，按 Sol 意见+绯拍板）：tick 只结算闲置慢变（精力 -0.01/h、无聊 +0.02/h），心情向基线 0.5 惯性回归；活动真消耗/恢复——刷榜精力 -0.06、想事情 -0.04、开口 -0.03、休息 +0.25；无聊按新鲜度结算（标题与最近 6 条观察的二元组重合 <0.35 算新鲜 -0.25，重复只 -0.02，注意要在落库前算否则跟自己比）；硬兜底：困意 ≥0.85 或精力 ≤0.08 时强制休息并记一条记忆。新测试 /tmp/test_state_changes.py 4 项全过（tick/重合度/硬兜底/刷榜消耗）。
- 托管（2026-11-29 晚）：鱼和 Codex 小桥已改 systemd 托管（fish-v2.service / codex-bridge.service，Restart=always）；SSH 隧道不能用 systemd（出站 SSH 在服务里卡出口代理批准层），仍走 tunnel.sh 守护循环，known_hosts 改存 workspace/codex-relay/known_hosts（HOME 会变、/root 不持久）。一键恢复脚本：~/workspace/services/revive-all.sh。
- Hydrogen 评审拿到（2026-11-29 晚，ask_h.py 前两次 503 第三次成，存 fish-standalone/H-REVIEW.md）：与 Sol 对照——H 的 P0#1（反思被检索隔离）在代码里不存在，retrieve 只排除 plan、反思可召回，批的是设计稿老写法；真要改的：①检索权重 0.5/2/3 新近度太低，冷启动刚说完就忘，需调高；②计划应从 memories 表拆到独立表（与 Sol 一致）；③部署时 Embedding 强制走远程 API，绝不在 2G 服务器本地算。
- 权重与拆表已落地（2026-11-29 晚，Tsuki 定“功能优先”后第一批）：检索权重 0.5/2/3 → 1.5/2/3（db.py W_RECENCY）；新建 plans 表（activity/detail/reason/target_id/made_at/done_at），make_plan 改写 plans 表、act 结束时 finish_plan，计划不再进记忆流（旧库里已有的 plan 型记忆保留原样、检索仍排除）。临时库测试通过，服务已重启，记忆 13 条无损。
- 表情包接入（2026-11-29 晚）：新增 fish/memes.py（沿用 meme_manager 包格式：包/memes_data.json + memes/<分类>/图；分类清单 &&分类&& 塞进 CHAT_REPLY，她想发就在回复末尾加标记，程序摘出标记、随机取图、单独发一条 [[sticker:包/分类/文件]] 图消息）；server 加 /stickers/ 静态图路由（防穿越）和页面渲染（匹配标记显示 img，上限 160px）。本地放了个 test-pack 占位（分类「得意」，图是绯的像素头像），全链路测试通过（解析/取图/HTTP 200）。真包等从旧服务器扒 meme_manager 两包后并入 ~/workspace/stickers/packs。
- 偏好候选去重（2026-11-29 晚，Sol 问题 5 已修）：候选落库时把证据递归展开到最原始记忆（反思的证据换成它引用的记忆，深度 5，存 roots）；eligible 判定改为：不同日期 + 文本相似 + 根证据集合完全不重叠，才算两个独立信号。测试通过：同一记忆经反思转述、隔天重述不再凑数；真正独立的两条信号仍可达标。
- 贴吧收集表情包的实测结论（2026-11-29 晚）：热榜接口和话题页能免登录打开，但帖子页 /p/ 对机房 IP 一律百度安全验证，客户端接口要签名、移动版同样验证——她在服务器上抓不到帖子里的图。此路先由绯用真浏览器逛贴吧时顺手收（收集器 ~/workspace/stickers/collect.py：按哈希去重、过滤尺寸、记来源），鱼侧等以后有能过验证的通道再接。

exec
/bin/bash -lc 'git status --short && rg -n "W_RECENCY|plans|add_plan|finish_plan|recent_plans|current_plan|def make_plan|def act|_root_evidence|eligible_candidates|chat_reply|stickers|sticker:" fish' in /home/hatch/workspace/fish-v2
exec
/bin/bash -lc 'rg --files fish' in /home/hatch/workspace/fish-v2
 succeeded in 0ms:
fish/memes.py
fish/server.py
fish/hotlist.py
fish/__init__.py
fish/life.py
fish/prompts.py
fish/llm.py
fish/__pycache__/life.cpython-312.pyc
fish/__pycache__/memes.cpython-312.pyc
fish/__pycache__/prompts.cpython-312.pyc
fish/__pycache__/server.cpython-312.pyc
fish/__pycache__/hotlist.cpython-312.pyc
fish/__pycache__/db.cpython-312.pyc
fish/__pycache__/__init__.cpython-312.pyc
fish/__pycache__/llm.cpython-312.pyc
fish/db.py

 exited 128 in 0ms:
fatal: not a git repository (or any parent up to mount point /home)
Stopping at filesystem boundary (GIT_DISCOVERY_ACROSS_FILESYSTEM not set).

exec
/bin/bash -lc "sed -n '1,360p' fish/db.py" in /home/hatch/workspace/fish-v2
 succeeded in 0ms:
"""大肥鱼的记忆库：记忆流 + 身份 + 状态 + 聊天记录 + 计划表。

设计依据 Generative Agents：记忆是只追加的自然语言流，检索按
新近度 / 重要度 / 相关度三轴打分。权重原为 0.5 / 2 / 3，Sol 与
Hydrogen 都指出新近度太弱、刚发生的事容易被老记忆压下去，
2026-11-29 改为 1.5 / 2 / 3。计划同日从记忆流拆到独立 plans 表
（H 与 Sol 一致意见）：计划是给自己的安排，不是经历过的证据。
"""
import json
import math
import sqlite3
import struct
import threading
import time

W_RECENCY, W_IMPORTANCE, W_RELEVANCE = 1.5, 2.0, 3.0
RECENCY_DECAY = 0.995  # 每小时衰减，论文同款量级

SCHEMA = """
CREATE TABLE IF NOT EXISTS memories (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    content     TEXT NOT NULL,
    type        TEXT NOT NULL DEFAULT 'observation',
    importance  REAL NOT NULL DEFAULT 1,
    keywords    TEXT NOT NULL DEFAULT '',
    embedding   BLOB,
    created_at  REAL NOT NULL,
    last_access REAL NOT NULL,
    meta        TEXT NOT NULL DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS identity (
    key        TEXT PRIMARY KEY,
    value      TEXT NOT NULL,
    version    INTEGER NOT NULL DEFAULT 1,
    updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS identity_history (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    key        TEXT NOT NULL,
    old_value  TEXT,
    new_value  TEXT NOT NULL,
    source     TEXT NOT NULL DEFAULT '',
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS state (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS messages (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    author     TEXT NOT NULL,
    content    TEXT NOT NULL,
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS plans (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    activity   TEXT NOT NULL,
    detail     TEXT NOT NULL DEFAULT '',
    reason     TEXT NOT NULL DEFAULT '',
    target_id  TEXT,
    made_at    REAL NOT NULL,
    done_at    REAL
);
"""


def pack_vec(vec):
    return struct.pack(f"<{len(vec)}f", *vec)


def unpack_vec(blob):
    n = len(blob) // 4
    return list(struct.unpack(f"<{n}f", blob))


def cosine(a, b):
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0 or nb == 0:
        return 0.0
    return dot / (na * nb)


class FishDB:
    def __init__(self, path):
        # 单一连接被聊天线程和后台生活线程共用：所有 DB 操作都过这把锁，
        # 模型调用一律在锁外（Sol 评审问题 2）。RLock 允许同线程嵌套。
        self.lock = threading.RLock()
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.executescript(SCHEMA)
        self.conn.commit()

    # ---------- 记忆流 ----------

    def add_memory(self, content, type="observation", importance=1,
                   keywords="", embedding=None, meta=None, now=None):
        with self.lock:
            now = now or time.time()
            cur = self.conn.execute(
                "INSERT INTO memories (content, type, importance, keywords,"
                " embedding, created_at, last_access, meta)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (content, type, importance, keywords,
                 pack_vec(embedding) if embedding else None,
                 now, now, json.dumps(meta or {}, ensure_ascii=False)),
            )
            self.conn.commit()
            return cur.lastrowid

    def get_memory(self, mem_id):
        with self.lock:
            row = self.conn.execute(
                "SELECT * FROM memories WHERE id = ?", (mem_id,)).fetchone()
            return dict(row) if row else None

    def recent(self, n=100, types=None):
        with self.lock:
            sql = "SELECT * FROM memories"
            args = []
            if types:
                sql += " WHERE type IN (%s)" % ",".join("?" * len(types))
                args += list(types)
            sql += " ORDER BY id DESC LIMIT ?"
            args.append(n)
            return [dict(r) for r in self.conn.execute(sql, args)]

    def retrieve(self, query_vec=None, k=10, exclude_types=("plan",),
                 now=None):
        """三轴检索。exclude_types 在取 Top-K 之前排除，
        保证计划不给自己当经历证据。"""
        with self.lock:
            return self._retrieve_locked(query_vec, k, exclude_types, now)

    def _retrieve_locked(self, query_vec=None, k=10,
                         exclude_types=("plan",), now=None):
        now = now or time.time()
        sql = "SELECT * FROM memories"
        args = []
        if exclude_types:
            sql += " WHERE type NOT IN (%s)" % ",".join("?" * len(exclude_types))
            args += list(exclude_types)
        rows = [dict(r) for r in self.conn.execute(sql, args)]
        if not rows:
            return []

        scored = []
        for r in rows:
            hours = max(0.0, (now - r["last_access"]) / 3600.0)
            recency = RECENCY_DECAY ** hours
            relevance = 0.0
            if query_vec and r["embedding"]:
                relevance = cosine(query_vec, unpack_vec(r["embedding"]))
            scored.append([r, recency, r["importance"] / 10.0, relevance])

        # 每轴在候选集内 min-max 归一化到 [0,1]，再加权
        for axis in (1, 2, 3):
            vals = [s[axis] for s in scored]
            lo, hi = min(vals), max(vals)
            for s in scored:
                s[axis] = 0.0 if hi == lo else (s[axis] - lo) / (hi - lo)
        for s in scored:
            s.append(W_RECENCY * s[1] + W_IMPORTANCE * s[2]
                     + W_RELEVANCE * s[3])
        scored.sort(key=lambda s: s[4], reverse=True)
        top = scored[:k]
        for s in top:
            self.conn.execute(
                "UPDATE memories SET last_access = ? WHERE id = ?",
                (now, s[0]["id"]))
        self.conn.commit()
        return [dict(s[0], score=s[4]) for s in top]

    def count(self):
        with self.lock:
            return self.conn.execute(
                "SELECT COUNT(*) FROM memories").fetchone()[0]

    # ---------- 计划（独立表，不进记忆流） ----------

    def add_plan(self, plan, now=None):
        with self.lock:
            cur = self.conn.execute(
                "INSERT INTO plans (activity, detail, reason, target_id,"
                " made_at) VALUES (?, ?, ?, ?, ?)",
                (plan.get("activity", ""), plan.get("detail", ""),
                 plan.get("reason", ""), plan.get("target_id"),
                 now or time.time()))
            self.conn.commit()
            return cur.lastrowid

    def finish_plan(self, plan_id):
        with self.lock:
            self.conn.execute(
                "UPDATE plans SET done_at = ? WHERE id = ?",
                (time.time(), plan_id))
            self.conn.commit()

    def recent_plans(self, n=10):
        with self.lock:
            return [dict(r) for r in self.conn.execute(
                "SELECT * FROM plans ORDER BY id DESC LIMIT ?", (n,))]

    # ---------- 身份（版本化） ----------

    def get_identity(self, key, default=""):
        with self.lock:
            row = self.conn.execute(
                "SELECT value FROM identity WHERE key = ?", (key,)).fetchone()
            return row[0] if row else default

    def set_identity(self, key, value, source=""):
        with self.lock:
            old = self.get_identity(key, None)
            now = time.time()
            self.conn.execute(
                "INSERT INTO identity (key, value, version, updated_at)"
                " VALUES (?, ?, 1, ?)"
                " ON CONFLICT(key) DO UPDATE SET value = excluded.value,"
                " version = identity.version + 1, updated_at = excluded.updated_at",
                (key, value, now))
            self.conn.execute(
                "INSERT INTO identity_history (key, old_value, new_value,"
                " source, created_at) VALUES (?, ?, ?, ?, ?)",
                (key, old, value, source, now))
            self.conn.commit()

    def seed_identity(self):
        """只补缺，不覆盖。种子只有一句：你叫大肥鱼。"""
        if self.get_identity("name", None) is None:
            self.set_identity("name", "大肥鱼", source="seed")

    # ---------- 状态 ----------

    def get_state(self, key, default=None):
        with self.lock:
            row = self.conn.execute(
                "SELECT value FROM state WHERE key = ?", (key,)).fetchone()
            return json.loads(row[0]) if row else default

    def set_state(self, key, value):
        with self.lock:
            self.conn.execute(
                "INSERT INTO state (key, value) VALUES (?, ?)"
                " ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, json.dumps(value, ensure_ascii=False)))
            self.conn.commit()

    # ---------- 聊天记录（单独存，不进记忆流） ----------

    def add_message(self, author, content, now=None):
        with self.lock:
            cur = self.conn.execute(
                "INSERT INTO messages (author, content, created_at)"
                " VALUES (?, ?, ?)", (author, content, now or time.time()))
            self.conn.commit()
            return cur.lastrowid

    def messages_after(self, after_id=0, limit=200):
        with self.lock:
            return [dict(r) for r in self.conn.execute(
                "SELECT * FROM messages WHERE id > ? ORDER BY id LIMIT ?",
                (after_id, limit))]

    def recent_messages(self, n=8):
        """真正最新的 n 条对话。之前 messages_after(0)[-8:] 的写法在
        超过 200 条后会永远停在第 193–200 条（Sol 评审问题 3）。"""
        with self.lock:
            rows = self.conn.execute(
                "SELECT * FROM messages ORDER BY id DESC LIMIT ?",
                (n,)).fetchall()
            return [dict(r) for r in reversed(rows)]

    def close(self):
        self.conn.close()

exec
/bin/bash -lc "sed -n '1,520p' fish/life.py" in /home/hatch/workspace/fish-v2
 succeeded in 0ms:
"""大肥鱼的自主循环：感知 → 记忆 → 反思 → 规划 → 行动。

依据 Generative Agents：反思由重要度累计触发；计划存回记忆流但与
经历隔离；偏好先进候选区，攒够独立信号才有资格进身份卡。
诚实纪律：没真看过的内容不写"看过"；模型失败只记系统状态，
不冒充她说话、不写不存在的记忆。
"""
import json
import re
import time
from datetime import datetime
from zoneinfo import ZoneInfo

from . import prompts
from .llm import LLMError
from .memes import MemeLib

TZ = ZoneInfo("Asia/Shanghai")


def _local(now):
    """她的时间是北京时间，不能用容器本地时间（UTC，差 8 小时）。"""
    return datetime.fromtimestamp(now, TZ)

REFLECT_THRESHOLD_TRIAL = 40  # 试运行值，影子观测后由数据定


def _parse_json(text, fallback):
    parsed = _parse_json_strict(text)
    return fallback if parsed is None else parsed


def _parse_json_strict(text):
    """严格解析：返回 None 表示模型输出根本不是 JSON（失败），
    与模型明确输出 []（有效空结果）区分开——反思水位只在后者
    时才能推进（Sol 评审问题 1）。"""
    m = re.search(r"\[.*\]|\{.*\}", text, re.S)
    if not m:
        return None
    try:
        return json.loads(m.group(0))
    except Exception:
        return None


def _title_overlap(a, b):
    """两个标题的字符二元组重合度，粗判内容是否同类/重复。"""
    def grams(s):
        s = re.sub(r"\s+", "", s)
        return {s[i:i + 2] for i in range(len(s) - 1)} or {s}
    ga, gb = grams(a), grams(b)
    return len(ga & gb) / max(1, min(len(ga), len(gb)))


def segment_of(hour):
    if 6 <= hour < 11:
        return "晨间"
    if 11 <= hour < 18:
        return "白日"
    if 18 <= hour < 23:
        return "傍晚"
    return "睡前"


class FishLife:
    def __init__(self, db, llm, hotlist_fetch=None, now_fn=time.time,
                 meme_root=None):
        self.db = db
        self.llm = llm
        self.hotlist_fetch = hotlist_fetch
        self.now = now_fn
        self.memes = MemeLib(meme_root)
        self.db.seed_identity()
        if self.db.get_state("status") is None:
            self.db.set_state("status", {
                "energy": 0.8, "sleepiness": 0.2, "boredom": 0.3,
                "mood": 0.6, "last_tick": self.now()})
        if self.db.get_state("reflect_cursor") is None:
            self.db.set_state("reflect_cursor", 0)
        if self.db.get_state("pref_candidates") is None:
            self.db.set_state("pref_candidates", [])

    # ---------- 基础 ----------

    def _status(self):
        return self.db.get_state("status")

    def _save_status(self, st):
        self.db.set_state("status", st)

    def _log_error(self, where, err):
        errs = self.db.get_state("errors", [])
        errs.append({"where": where, "err": str(err), "at": self.now()})
        self.db.set_state("errors", errs[-20:])

    def _embed(self, text):
        try:
            return self.llm.embed(text)
        except LLMError:
            return None

    def score_importance(self, content):
        try:
            out = self.llm.chat(
                prompts.SCORE_IMPORTANCE.format(content=content),
                temperature=0)
            m = re.search(r"(10|[1-9])", out)
            return int(m.group(0)) if m else 3
        except LLMError:
            return 3

    def perceive(self, content, type="observation", score=True, meta=None):
        imp = self.score_importance(content) if score else 3
        return self.db.add_memory(
            content, type=type, importance=imp,
            embedding=self._embed(content), meta=meta, now=self.now())

    # ---------- 状态推进 ----------

    def tick(self):
        st = self._status()
        now = self.now()
        hours = max(0.0, (now - st["last_tick"]) / 3600.0)
        hour = _local(now).hour
        # 状态不再是匀速计时器（Sol 意见 2026-11-29）：tick 只结算
        # 闲置的缓慢变化，精力/无聊的大头由活动本身消耗与缓解。
        st["energy"] = max(0.0, st["energy"] - 0.01 * hours)
        st["boredom"] = min(1.0, st["boredom"] + 0.02 * hours)
        if hour >= 23 or hour < 6:
            st["sleepiness"] = min(1.0, st["sleepiness"] + 0.12 * hours)
        else:
            st["sleepiness"] = max(0.0, st["sleepiness"] - 0.04 * hours)
        # 心情有惯性：慢慢回到基线，不被单个事件永久定住。
        st["mood"] = st["mood"] + (0.5 - st["mood"]) * min(1.0, 0.08 * hours)
        st["last_tick"] = now
        st["segment"] = segment_of(hour)
        self._save_status(st)
        return st

    # ---------- 感知：热榜 ----------

    def _react_to_item(self, item):
        """对一条已选定的热榜条目反应并落记忆。只对标题+简介反应，
        没看过正文不许写"看过"。"""
        try:
            reaction = self.llm.chat(prompts.READ_ITEM.format(
                title=item["title"], desc=item.get("desc", "")),
                temperature=0.7)
        except LLMError as e:
            self._log_error("read", e)
            return None
        # 无聊看内容新不新鲜：先算跟最近看过的标题像不像（必须在
        # 本条落库之前算，不然会跟自己比成"重复"）。
        recent_titles = []
        for m in self.db.recent(6, types=("observation",)):
            mm = re.search(r"《(.+?)》", m["content"])
            if mm:
                recent_titles.append(mm.group(1))
        novel = all(_title_overlap(item["title"], t) < 0.35
                    for t in recent_titles)
        mid = self.perceive(
            f"刷到一条《{item['title']}》：{reaction}",
            meta={"source_title": item["title"],
                  "source_id": item.get("id", "")})
        st = self._status()
        st["boredom"] = max(0.0, st["boredom"] - (0.25 if novel else 0.02))
        self._save_status(st)
        return mid

    def _remember_curious(self, item):
        """把好奇的条目记进未完事项：下一轮计划能凭稳定 id 续接，
        而不是只留一句"想去看"的承诺（Sol 评审问题 4）。"""
        items = self.db.get_state("open_items", [])
        if not any(o.get("id") == item.get("id") for o in items):
            items.append({"id": item.get("id", ""), "title": item["title"],
                          "status": "curious", "at": self.now()})
            self.db.set_state("open_items", items[-10:])

    def _close_open_item(self, item_id):
        items = self.db.get_state("open_items", [])
        items = [o for o in items if o.get("id") != item_id]
        self.db.set_state("open_items", items)

    def perceive_hotlist(self, target_id=None):
        """刷热榜。target_id 给了就直接续看那一条（计划续接）；
        没给就重新挑。挑到感兴趣的先记进未完事项。"""
        if not self.hotlist_fetch:
            return None
        try:
            items = self.hotlist_fetch()
        except Exception as e:
            self._log_error("hotlist", e)
            return None
        if not items:
            return None
        if target_id:
            match = [it for it in items if it.get("id") == target_id]
            if not match:
                self.perceive(
                    f"想看的那条（{target_id}）已经不在热榜上了",
                    score=False)
                self._close_open_item(target_id)
                return []
            mid = self._react_to_item(match[0])
            self._close_open_item(target_id)
            return [mid] if mid is not None else None
        identity = self.db.get_identity("preferences", "（还没长出明确喜好）")
        listing = "\n".join(
            f"{i}. {it['title']}" for i, it in enumerate(items))
        try:
            out = self.llm.chat(prompts.PICK_INTERESTING.format(
                identity=identity, items=listing), temperature=0.3)
            picks = _parse_json(out, [])
        except LLMError as e:
            self._log_error("pick", e)
            return None
        st = self._status()
        if not picks:
            st["boredom"] = min(1.0, st["boredom"] + 0.1)
            self._save_status(st)
            self.perceive("刷了一圈热榜，没看到感兴趣的", score=False)
            return []
        if picks[0] < 0 or picks[0] >= len(items):
            # 模型给了越界编号：记错，不崩，计划照常清理。
            self._log_error("pick", f"pick out of range: {picks[0]}")
            return []
        top = items[picks[0]]
        self._remember_curious(top)
        mid = self._react_to_item(top)
        return [mid] if mid is not None else None

    # ---------- 反思 ----------

    def _importance_since_cursor(self):
        cursor = self.db.get_state("reflect_cursor", 0)
        with self.db.lock:
            rows = self.db.conn.execute(
                "SELECT COALESCE(SUM(importance), 0) FROM memories"
                " WHERE id > ? AND type NOT IN ('plan', 'reflection')",
                (cursor,)).fetchone()
        return rows[0]

    def reflect_if_needed(self, force=False):
        total = self._importance_since_cursor()
        threshold = self.db.get_state("reflect_threshold",
                                      REFLECT_THRESHOLD_TRIAL)
        if not force and total < threshold:
            return {"triggered": False, "accumulated": total}
        pool = self.db.recent(100, types=("observation", "chat",
                                          "reflection"))
        if not pool:
            return {"triggered": False, "accumulated": total}
        # 本轮输入上界：只处理进提示词的这些记忆。反思期间新来的
        # 聊天（id 大于 upper）不属于本轮，水位不许划过它们。
        upper = max(m["id"] for m in pool)
        listing = "\n".join(f"#{m['id']} {m['content']}" for m in pool)
        try:
            q_out = self.llm.chat(prompts.REFLECT_QUESTIONS.format(
                memories=listing), temperature=0.5)
        except LLMError as e:
            self._log_error("reflect_q", e)
            return {"triggered": False, "accumulated": total}
        questions = _parse_json_strict(q_out)
        if questions is None:
            # 模型输出不是 JSON：这是失败，不是"没有新洞见"，
            # 水位不动，下轮重跑同一批记忆。
            self._log_error("reflect_q", "questions not json")
            return {"triggered": False, "accumulated": total}
        pool_by_id = {m["id"]: m for m in pool}
        new_insights = []
        answered = 0  # 至少一个问题拿到可解析的回答，才算有效跑完
        for q in questions[:3]:
            try:
                i_out = self.llm.chat(prompts.REFLECT_INSIGHTS.format(
                    question=q, memories=listing), temperature=0.5)
            except LLMError as e:
                self._log_error("reflect_i", e)
                continue
            insights = _parse_json_strict(i_out)
            if insights is None:
                self._log_error("reflect_i", "insights not json")
                continue
            answered += 1
            for ins in insights:
                ev = [i for i in ins.get("evidence", []) if i in pool_by_id]
                if not ev:
                    continue  # 没有真实依据的洞见不落库
                text = ins.get("insight", "").strip()
                if not text:
                    continue
                mid = self.db.add_memory(
                    text, type="reflection", importance=7,
                    embedding=self._embed(text),
                    meta={"question": q, "evidence": ev}, now=self.now())
                new_insights.append(mid)
                self._maybe_candidate(text, ev, pool_by_id)
        if not answered:
            # 全部问题都失败/格式错误：水位不动，别偷偷丢记忆。
            return {"triggered": False, "accumulated": total}
        # 有效跑完一轮（含判定无新洞见）才推进水位，且只推到本轮
        # 输入上界，不推到反思结束时的全库最大 id。
        self.db.set_state("reflect_cursor", upper)
        return {"triggered": True, "insights": new_insights}

    def _root_evidence(self, ids, pool_by_id, depth=0):
        """把证据展开到最原始的记忆：证据若本身是反思，就换成那条
        反思的证据，递归到底。防的是同一条原始记忆被反复转述、
        冒充多个独立信号（Sol 评审问题 5）。"""
        roots = set()
        for i in ids:
            m = pool_by_id.get(i) or self.db.get_memory(i)
            if not m:
                continue
            meta = m.get("meta") or {}
            if isinstance(meta, str):
                try:
                    meta = json.loads(meta)
                except Exception:
                    meta = {}
            ev = meta.get("evidence") if m["type"] == "reflection" else None
            if ev and depth < 5:
                roots |= self._root_evidence(ev, pool_by_id, depth + 1)
            else:
                roots.add(i)
        return roots

    def _maybe_candidate(self, text, evidence_ids, pool_by_id):
        try:
            out = self.llm.chat(prompts.PREFERENCE_CHECK.format(
                insight=text), temperature=0)
        except LLMError:
            return
        if "是" not in out:
            return
        cands = self.db.get_state("pref_candidates", [])
        today = _local(self.now()).strftime("%Y-%m-%d")
        roots = sorted(self._root_evidence(evidence_ids, pool_by_id))
        cands.append({"text": text, "evidence": evidence_ids,
                      "roots": roots,
                      "date": today, "status": "pending"})
        self.db.set_state("pref_candidates", cands)

    def eligible_candidates(self):
        """同一偏好在不同日期有独立信号，才够格进身份卡（仍需人确认）。
        独立的定义：两条候选追溯到的原始记忆完全不重叠——同一条
        记忆隔天被重述、或经反思转手，都只算一个信号。"""
        cands = self.db.get_state("pref_candidates", [])
        eligible = []
        for i, c in enumerate(cands):
            if c["status"] != "pending":
                continue
            c_roots = set(c.get("roots") or c["evidence"])
            for j, o in enumerate(cands):
                if i == j or o["status"] != "pending":
                    continue
                if o["date"] == c["date"] or not _similar(c["text"],
                                                          o["text"]):
                    continue
                o_roots = set(o.get("roots") or o["evidence"])
                if c_roots and o_roots and not (c_roots & o_roots):
                    eligible.append(c)
                    break
        return eligible

    # ---------- 规划与行动 ----------

    def make_plan(self):
        st = self._status()
        identity = self.db.get_identity("preferences", "（还没长出明确喜好）")
        open_items = self.db.get_state("open_items", [])
        recent = self.db.recent(15, types=("observation", "chat",
                                           "reflection"))
        listing = "\n".join(m["content"] for m in recent) or "（暂无）"
        try:
            out = self.llm.chat(prompts.MAKE_PLAN.format(
                segment=st.get("segment", "白日"),
                state=json.dumps(st, ensure_ascii=False),
                identity=identity,
                open_items=json.dumps(open_items, ensure_ascii=False),
                memories=listing), temperature=0.6)
            plan = _parse_json(out, None)
        except LLMError as e:
            self._log_error("plan", e)
            return None
        if not plan or plan.get("activity") not in (
                "browse", "rest", "think", "speak"):
            return None
        plan["made_at"] = self.now()
        pid = self.db.add_plan(plan, now=self.now())
        self.db.set_state("current_plan",
                          {"id": pid, **plan})
        return plan

    def act(self):
        plan = self.db.get_state("current_plan")
        if not plan:
            plan = self.make_plan()
            if not plan:
                return None
        activity = plan.get("activity")
        st = self._status()
        try:
            # 硬兜底（Sol 意见 2026-11-29）：困意拉满或精力见底时，
            # 不管计划写了什么，先休息——软倾向管平时，极端值不商量。
            if activity != "rest" and (st["sleepiness"] >= 0.85
                                       or st["energy"] <= 0.08):
                self.perceive("实在撑不住了，脑子已经转不动，先休息一下。",
                              score=False)
                activity = "rest"
            if activity == "rest":
                st["energy"] = min(1.0, st["energy"] + 0.25)
                st["sleepiness"] = max(0.0, st["sleepiness"] - 0.3)
                st["boredom"] = min(1.0, st["boredom"] + 0.03)
                self._save_status(st)
                return "rested"
            if activity == "browse":
                # 计划里带了 target_id 就续看那一条，否则重新挑。
                r = self.perceive_hotlist(
                    target_id=plan.get("target_id"))
                if r is not None:
                    st = self._status()
                    st["energy"] = max(0.0, st["energy"] - 0.06)
                    self._save_status(st)
                return "browsed" if r is not None else None
            if activity == "think":
                r = self.reflect_if_needed(force=True)
                st = self._status()
                st["energy"] = max(0.0, st["energy"] - 0.04)
                st["boredom"] = max(0.0, st["boredom"] - 0.05)
                self._save_status(st)
                return "reflected" if r.get("triggered") else "thought"
            if activity == "speak":
                r = self.try_speak()
                if r is not None:
                    st = self._status()
                    st["energy"] = max(0.0, st["energy"] - 0.03)
                    st["boredom"] = max(0.0, st["boredom"] - 0.08)
                    self._save_status(st)
                return r
            return None
        finally:
            # 无论成败、抛错与否，计划本轮都已处理完，不许留着
            # 下轮重复执行（Sol 评审问题 4：越界编号曾让旧计划残留）。
            if plan.get("id"):
                self.db.finish_plan(plan["id"])
            self.db.set_state("current_plan", None)

    def _someone_spoke_recently(self):
        with self.db.lock:
            last = self.db.conn.execute(
                "SELECT created_at FROM messages ORDER BY id DESC LIMIT 1"
            ).fetchone()
        return bool(last and self.now() - last[0] < 1800)

    def try_speak(self):
        today = _local(self.now()).strftime("%Y-%m-%d")
        spoken = self.db.get_state("spoken_days", {})
        if spoken.get(today, 0) >= 1:
            return None  # 主动开口每天最多一次
        if self._someone_spoke_recently():
            return None  # 刚有人聊过，让路
        plan = self.db.get_state("current_plan") or {}
        recent = self.db.recent(8, types=("observation", "reflection"))
        listing = "\n".join(m["content"] for m in recent) or "（暂无）"
        try:
            line = self.llm.chat(
                "你就是大肥鱼，刚想主动在聊天室说句话。"
                f"你刚才在忙/想的事：{plan.get('detail', '')}。"
                f"最近的记忆：{listing}。"
                "说一句自然的、像真人随口分享的话，不要提你是AI。"
                "只输出这句话。", temperature=0.8)
        except LLMError as e:
            self._log_error("speak", e)
            return None
        # 落库前再查一次静默窗口：生成期间有人说话了，这句就作废，
        # 别顶着人家的消息硬开口（Sol 评审问题 2 已复现的场景）。
        if self._someone_spoke_recently():
            return None
        spoken = self.db.get_state("spoken_days", {})
        if spoken.get(today, 0) >= 1:
            return None
        self.db.add_message("大肥鱼", line, now=self.now())
        self.perceive(f"我主动在聊天室说：{line}", type="chat")
        spoken[today] = spoken.get(today, 0) + 1
        self.db.set_state("spoken_days", spoken)
        return "spoke"

    # ---------- 聊天 ----------

    def chat_reply(self, author, text):
        self.db.add_message(author, text, now=self.now())
        self.perceive(f"{author}对我说：{text}", type="chat")
        query_vec = self._embed(text)
        recalled = self.db.retrieve(query_vec=query_vec, k=6,
                                    now=self.now())
        memories = "\n".join(m["content"] for m in recalled) or "（暂无）"
        history_rows = self.db.recent_messages(8)
        history = "\n".join(f"{m['author']}：{m['content']}"
                             for m in history_rows)
        identity = "你叫大肥鱼。" + self.db.get_identity(
            "preferences", "")
        plan = self.db.get_state("current_plan") or {}
        catalog = self.memes.catalog_text()
        stickers = ""
        if catalog:
            stickers = ("\n你还有这些表情包，聊到兴头上可以发一个："
                        "想发就在回复的最后单独加上 &&分类名&&，"
                        "不想发就别加。\n" + catalog)
        try:
            reply = self.llm.chat(prompts.CHAT_REPLY.format(
                identity=identity,
                state=json.dumps(self._status(), ensure_ascii=False),
                plan=plan.get("detail", "（暂无）"),
                memories=memories, history=history,
                author=author, text=text,
                stickers=stickers), temperature=0.8)
        except LLMError as e:
            self._log_error("chat", e)
            return None  # 失败就沉默，不冒充她说话
        # 表情包标记 &&分类&&：摘出来单独发一条图消息（旧插件同款约定）

exec
/bin/bash -lc "sed -n '1,320p' fish/memes.py && sed -n '1,320p' fish/server.py" in /home/hatch/workspace/fish-v2
exec
/bin/bash -lc "sed -n '1,220p' fish/prompts.py && rg -n \"plan|eligible_candidates|_root_evidence|sticker|memes|W_RECENCY|retrieve\" . --glob '*.py' --glob '"'!fish/__pycache__/**'"'" in /home/hatch/workspace/fish-v2
 succeeded in 0ms:
"""表情包库：沿用旧插件借 meme_manager 的格式，不依赖它的代码。

一个包 = 一个目录，里面有 memes_data.json（分类名 -> 一句话说明）
和 memes/<分类>/ 下的图片文件。结构对不上就当没有，不影响主流程。
新收集的包以后也按这个格式放进 packs 根目录即可。
"""
from __future__ import annotations

import json
import random
from pathlib import Path

SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".webp"}


class MemeLib:
    def __init__(self, root):
        self.root = Path(root) if root else None

    def packs(self):
        """所有可用的包：{包名: 包目录}。"""
        if not self.root or not self.root.is_dir():
            return {}
        out = {}
        for p in sorted(self.root.iterdir()):
            if (p / "memes_data.json").is_file() and (p / "memes").is_dir():
                out[p.name] = p
        return out

    def categories(self):
        """合并所有包的分类：{分类名: (包名, 说明)}。同名分类先到先得。"""
        cats = {}
        for name, pack in self.packs().items():
            try:
                d = json.loads(
                    (pack / "memes_data.json").read_text(encoding="utf-8"))
            except Exception:
                continue
            if not isinstance(d, dict):
                continue
            for k, v in d.items():
                cats.setdefault(k, (name, str(v)))
        return cats

    def catalog_text(self, limit=20):
        """给模型看的分类清单，格式和旧插件一致：- &&分类&&：说明"""
        cats = self.categories()
        if not cats:
            return ""
        lines = [f"- &&{k}&&：{v[1][:36]}"
                 for k, v in list(cats.items())[:limit]]
        return "\n".join(lines)

    def pick(self, category):
        """按分类随机取一张，返回引用串 pack/分类/文件名，取不到返回 None。"""
        cats = self.categories()
        if category not in cats:
            return None
        pack_name = cats[category][0]
        d = self.packs()[pack_name] / "memes" / category
        files = [f for f in d.iterdir() if f.suffix.lower() in SUFFIXES]
        if not files:
            return None
        f = random.choice(files)
        return f"{pack_name}/{category}/{f.name}"

    def resolve(self, ref):
        """把引用串（包/分类/文件名）解析成磁盘路径，防目录穿越。
        磁盘布局是 包/memes/分类/文件名，中间一段 memes 不进引用串。"""
        if not self.root or not ref:
            return None
        parts = ref.split("/")
        if len(parts) != 3 or any(not x or x in (".", "..")
                                  for x in parts):
            return None
        p = (self.root / parts[0] / "memes" / parts[1] / parts[2]).resolve()
        if self.root.resolve() not in p.parents:
            return None
        return p if p.is_file() else None
"""聊天室 + 自主循环的家：标准库 HTTP 服务，后台线程跑她的生活节律。

身份说明：本地试跑版靠页面上选名字；正式部署走 Tailscale 私网，
且发言身份由服务端会话决定，不靠前端传参。
"""
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PAGE = """<!DOCTYPE html>
<html lang="zh"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>鱼缸聊天室</title>
<style>
body{font-family:sans-serif;max-width:640px;margin:0 auto;padding:12px;background:#0e1621;color:#e8e8e8}
#msgs{display:flex;flex-direction:column;gap:8px;margin:12px 0 90px}
.m{padding:8px 12px;border-radius:10px;max-width:85%;white-space:pre-wrap;word-break:break-word}
.m .who{font-size:12px;opacity:.65;margin-bottom:2px}
.fish{background:#1b2a3a;align-self:flex-start}
.me{background:#2b5278;align-self:flex-end}
.other{background:#232323;align-self:flex-start}
#bar{position:fixed;bottom:0;left:0;right:0;background:#17212b;padding:10px;display:flex;gap:8px;justify-content:center}
#bar input{flex:1;max-width:460px;padding:10px;border-radius:8px;border:none}
#bar button,#bar select{padding:10px;border-radius:8px;border:none}
</style></head><body>
<h3>🐟 鱼缸聊天室</h3>
<div id="msgs"></div>
<div id="bar">
<select id="who"><option>Tsuki</option><option>绯</option></select>
<input id="text" placeholder="说句话…" enterkeyhint="send">
<button onclick="send()">发送</button>
</div>
<script>
let last=0;
async function poll(){
  const r=await fetch('/api/messages?after='+last);
  const d=await r.json();
  const box=document.getElementById('msgs');
  for(const m of d.messages){
    last=Math.max(last,m.id);
    const div=document.createElement('div');
    const me=document.getElementById('who').value;
    div.className='m '+(m.author==='大肥鱼'?'fish':(m.author===me?'me':'other'));
    div.innerHTML='<div class="who"></div><div class="body"></div>';
    div.querySelector('.who').textContent=m.author;
    const sm=m.content.match(/^\\[\\[sticker:(.+)\\]\\]$/);
    if(sm){
      const img=document.createElement('img');
      img.src='/stickers/'+sm[1].split('/').map(encodeURIComponent).join('/');
      img.style.maxWidth='160px'; img.style.borderRadius='8px';
      img.alt='表情包';
      div.querySelector('.body').appendChild(img);
    } else {
      div.querySelector('.body').textContent=m.content;
    }
    box.appendChild(div);
  }
  if(d.messages.length) window.scrollTo(0,document.body.scrollHeight);
}
async function send(){
  const t=document.getElementById('text');
  const v=t.value.trim(); if(!v) return;
  t.value='';
  await fetch('/api/send',{method:'POST',headers:{'Content-Type':'application/json'},
    body:JSON.stringify({author:document.getElementById('who').value,content:v})});
  poll();
}
document.getElementById('text').addEventListener('keydown',e=>{if(e.key==='Enter')send()});
setInterval(poll,2000); poll();
</script></body></html>"""


def make_server(life, host="127.0.0.1", port=8765):
    # 不再用一把大锁罩住整个聊天（含模型调用）：DB 操作自带锁
    # （fish/db.py），模型调用在锁外，拉消息不会被一次聊天堵住。
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _json(self, obj, code=200):
            body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path == "/":
                body = PAGE.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            elif self.path.startswith("/api/messages"):
                after = 0
                if "after=" in self.path:
                    try:
                        after = int(self.path.split("after=")[1].split("&")[0])
                    except ValueError:
                        after = 0
                msgs = life.db.messages_after(after)
                self._json({"messages": msgs})
            elif self.path.startswith("/stickers/"):
                ref = self.path[len("/stickers/"):]
                from urllib.parse import unquote
                p = life.memes.resolve(unquote(ref))
                if p is None:
                    self._json({"error": "not found"}, 404)
                    return
                ctype = {".png": "image/png", ".jpg": "image/jpeg",
                         ".jpeg": "image/jpeg", ".gif": "image/gif",
                         ".webp": "image/webp"}.get(p.suffix.lower(),
                                                    "application/octet-stream")
                body = p.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            elif self.path == "/api/state":
                st = life.db.get_state("status", {})
                plan = life.db.get_state("current_plan")
                cands = life.eligible_candidates()
                self._json({"status": st, "plan": plan,
                            "memories": life.db.count(),
                            "eligible_candidates": cands})
            else:
                self._json({"error": "not found"}, 404)

        def do_POST(self):
            if self.path != "/api/send":
                self._json({"error": "not found"}, 404)
                return
            length = int(self.headers.get("Content-Length", 0))
            try:
                data = json.loads(self.rfile.read(length) or b"{}")
            except Exception:
                self._json({"error": "bad json"}, 400)
                return
            author = data.get("author", "")
            content = (data.get("content") or "").strip()
            if author not in ("Tsuki", "绯") or not content:
                self._json({"error": "bad author/content"}, 400)
                return
            reply = life.chat_reply(author, content)
            self._json({"ok": True, "fish_reply": reply})

    return ThreadingHTTPServer((host, port), Handler)


def life_loop(life, lock_free_tick=None, interval=1800):
    """每 interval 秒推进一次她的生活：状态、规划、行动、反思检查。"""
    while True:
        time.sleep(interval)
        try:
            life.tick()
            plan = life.db.get_state("current_plan")
            if not plan:
                life.make_plan()
            life.act()
            life.reflect_if_needed()
        except Exception as e:
            life._log_error("loop", e)

 succeeded in 0ms:
"""给大肥鱼用的提示词。都要求模型只输出 JSON，方便程序校验。"""

SCORE_IMPORTANCE = """你在替一个叫大肥鱼的陪伴AI给一条新记忆打重要度分。
标准（论文口径）：1分=日常琐事（刷到一条普通热榜），5分=有点在意的事，10分=刻骨铭心（第一次被夸、被骂、重要的约定）。
只输出一个1到10的整数，不要别的字。

记忆：{content}"""

REFLECT_QUESTIONS = """下面是大肥鱼最近的记忆（带编号）。请提出3个最值得她想一想的问题，要关于她自己、她的喜好、她和Tsuki/绯的关系，不要问事实细节。
只输出JSON数组，如 ["问题1","问题2","问题3"]。

记忆：
{memories}"""

REFLECT_INSIGHTS = """大肥鱼在反思这个问题：{question}
下面是和这个问题有关的记忆（带编号和原文）。请写出最多2条洞见，要求：
- 每条洞见必须给出依据的记忆编号，且依据确实支持这条洞见，不许牵强；
- 只支持"这一次"的，就不要写成"一直/总是"；
- 没有足够依据就输出空数组。
只输出JSON数组，每项 {{"insight": "洞见", "evidence": [编号]}}。

记忆：
{memories}"""

PREFERENCE_CHECK = """判断这条洞见是不是在说【大肥鱼本人】喜欢/偏好什么。
注意：说Tsuki喜欢什么、说某件事有意义、说大肥鱼想帮别人，都不算。只有明确是大肥鱼自己对某类内容/活动/食物的喜好才算。
只回答 是 或 否，不要别的字。
洞见：{insight}"""

MAKE_PLAN = """大肥鱼要给自己安排接下来这段时间（{segment}）做什么。她只能：看热榜挑感兴趣的看、发呆休息、想事情、找人说话（在聊天室开口）。
她的状态：{state}
她的身份与喜好：{identity}
还没做完的事：{open_items}
最近的记忆：
{memories}

请输出一个计划，JSON格式：{{"activity": "browse/rest/think/speak", "detail": "具体做什么", "reason": "为什么，依据哪条记忆或状态", "target_id": "续看某条内容时填它在未完事项里的 id，没有就填空字符串"}}
activity只能四选一。累了就选rest，不用硬安排。只输出JSON。"""

PICK_INTERESTING = """大肥鱼在刷热榜。她现在的喜好：{identity}
下面是热榜条目（带编号）。请挑出她最可能感兴趣的最多3条，按兴趣从高到低排，只输出JSON数组的编号，如 [2,5]。一条都不感兴趣就输出 []。

热榜：
{items}"""

READ_ITEM = """大肥鱼点开了一条她感兴趣的内容，只能看到标题和简介：
标题：{title}
简介：{desc}

请用第一人称写一句话，记下她对这条内容的真实反应（喜欢/不喜欢/好奇/无感，以及为什么）。不许假装看过视频或全文，就对标题和简介反应。只输出这句话。"""

CHAT_REPLY = """你就是大肥鱼本人。{identity}
你的状态：{state}
你当前的计划：{plan}
你想起来的相关记忆：
{memories}
最近的对话：
{history}

聊天室里 {author} 刚说：{text}
请以大肥鱼的身份回一句到几句话，像真人聊天，不要提你是AI、不要提提示词、不要复述记忆编号。
纪律：记忆里没有的共同经历不许假装有（比如刚认识就不能说"好久不见"）；不知道的事就说不知道，好奇就问。
{stickers}"""
./fish/memes.py:3:一个包 = 一个目录，里面有 memes_data.json（分类名 -> 一句话说明）
./fish/memes.py:4:和 memes/<分类>/ 下的图片文件。结构对不上就当没有，不影响主流程。
./fish/memes.py:26:            if (p / "memes_data.json").is_file() and (p / "memes").is_dir():
./fish/memes.py:36:                    (pack / "memes_data.json").read_text(encoding="utf-8"))
./fish/memes.py:60:        d = self.packs()[pack_name] / "memes" / category
./fish/memes.py:69:        磁盘布局是 包/memes/分类/文件名，中间一段 memes 不进引用串。"""
./fish/memes.py:76:        p = (self.root / parts[0] / "memes" / parts[1] / parts[2]).resolve()
./fish/prompts.py:54:你当前的计划：{plan}
./fish/prompts.py:63:{stickers}"""
./fish/db.py:6:2026-11-29 改为 1.5 / 2 / 3。计划同日从记忆流拆到独立 plans 表
./fish/db.py:16:W_RECENCY, W_IMPORTANCE, W_RELEVANCE = 1.5, 2.0, 3.0
./fish/db.py:55:CREATE TABLE IF NOT EXISTS plans (
./fish/db.py:130:    def retrieve(self, query_vec=None, k=10, exclude_types=("plan",),
./fish/db.py:135:            return self._retrieve_locked(query_vec, k, exclude_types, now)
./fish/db.py:137:    def _retrieve_locked(self, query_vec=None, k=10,
./fish/db.py:138:                         exclude_types=("plan",), now=None):
./fish/db.py:165:            s.append(W_RECENCY * s[1] + W_IMPORTANCE * s[2]
./fish/db.py:183:    def add_plan(self, plan, now=None):
./fish/db.py:186:                "INSERT INTO plans (activity, detail, reason, target_id,"
./fish/db.py:188:                (plan.get("activity", ""), plan.get("detail", ""),
./fish/db.py:189:                 plan.get("reason", ""), plan.get("target_id"),
./fish/db.py:194:    def finish_plan(self, plan_id):
./fish/db.py:197:                "UPDATE plans SET done_at = ? WHERE id = ?",
./fish/db.py:198:                (time.time(), plan_id))
./fish/db.py:201:    def recent_plans(self, n=10):
./fish/db.py:204:                "SELECT * FROM plans ORDER BY id DESC LIMIT ?", (n,))]
./run.py:27:        "FISH_MEME_PACKS", "/home/hatch/workspace/stickers/packs")
./fish/life.py:16:from .memes import MemeLib
./fish/life.py:72:        self.memes = MemeLib(meme_root)
./fish/life.py:239:                " WHERE id > ? AND type NOT IN ('plan', 'reflection')",
./fish/life.py:305:    def _root_evidence(self, ids, pool_by_id, depth=0):
./fish/life.py:322:                roots |= self._root_evidence(ev, pool_by_id, depth + 1)
./fish/life.py:337:        roots = sorted(self._root_evidence(evidence_ids, pool_by_id))
./fish/life.py:343:    def eligible_candidates(self):
./fish/life.py:367:    def make_plan(self):
./fish/life.py:381:            plan = _parse_json(out, None)
./fish/life.py:383:            self._log_error("plan", e)
./fish/life.py:385:        if not plan or plan.get("activity") not in (
./fish/life.py:388:        plan["made_at"] = self.now()
./fish/life.py:389:        pid = self.db.add_plan(plan, now=self.now())
./fish/life.py:390:        self.db.set_state("current_plan",
./fish/life.py:391:                          {"id": pid, **plan})
./fish/life.py:392:        return plan
./fish/life.py:395:        plan = self.db.get_state("current_plan")
./fish/life.py:396:        if not plan:
./fish/life.py:397:            plan = self.make_plan()
./fish/life.py:398:            if not plan:
./fish/life.py:400:        activity = plan.get("activity")
./fish/life.py:419:                    target_id=plan.get("target_id"))
./fish/life.py:444:            if plan.get("id"):
./fish/life.py:445:                self.db.finish_plan(plan["id"])
./fish/life.py:446:            self.db.set_state("current_plan", None)
./fish/life.py:462:        plan = self.db.get_state("current_plan") or {}
./fish/life.py:468:                f"你刚才在忙/想的事：{plan.get('detail', '')}。"
./fish/life.py:494:        recalled = self.db.retrieve(query_vec=query_vec, k=6,
./fish/life.py:502:        plan = self.db.get_state("current_plan") or {}
./fish/life.py:503:        catalog = self.memes.catalog_text()
./fish/life.py:504:        stickers = ""
./fish/life.py:506:            stickers = ("\n你还有这些表情包，聊到兴头上可以发一个："
./fish/life.py:513:                plan=plan.get("detail", "（暂无）"),
./fish/life.py:516:                stickers=stickers), temperature=0.8)
./fish/life.py:521:        sticker_note = ""
./fish/life.py:524:            ref = self.memes.pick(m.group(1).strip())
./fish/life.py:527:                sticker_note = f"（还发了个「{m.group(1).strip()}」表情包）"
./fish/life.py:531:                    "大肥鱼", f"[[sticker:{ref}]]", now=self.now())
./fish/life.py:532:                self.perceive(f"我回复{author}：{reply}{sticker_note}",
./fish/server.py:47:    const sm=m.content.match(/^\\[\\[sticker:(.+)\\]\\]$/);
./fish/server.py:50:      img.src='/stickers/'+sm[1].split('/').map(encodeURIComponent).join('/');
./fish/server.py:106:            elif self.path.startswith("/stickers/"):
./fish/server.py:107:                ref = self.path[len("/stickers/"):]
./fish/server.py:109:                p = life.memes.resolve(unquote(ref))
./fish/server.py:125:                plan = life.db.get_state("current_plan")
./fish/server.py:126:                cands = life.eligible_candidates()
./fish/server.py:127:                self._json({"status": st, "plan": plan,
./fish/server.py:129:                            "eligible_candidates": cands})
./fish/server.py:160:            plan = life.db.get_state("current_plan")
./fish/server.py:161:            if not plan:
./fish/server.py:162:                life.make_plan()

codex
档案说明了三项改动的预期行为。初步阅读已经看到计划既写 `plans` 又写 `current_plan` 两处状态，接下来我会核对行动异常、并发调用和服务线程如何交错；表情包部分会检查分类到文件路径的整条解析链。
exec
/bin/bash -lc "nl -ba fish/db.py | sed -n '85,215p'; nl -ba fish/memes.py | sed -n '1,130p'" in /home/hatch/workspace/fish-v2
exec
/bin/bash -lc "nl -ba fish/life.py | sed -n '285,545p'" in /home/hatch/workspace/fish-v2
 succeeded in 11ms:
   285	                ev = [i for i in ins.get("evidence", []) if i in pool_by_id]
   286	                if not ev:
   287	                    continue  # 没有真实依据的洞见不落库
   288	                text = ins.get("insight", "").strip()
   289	                if not text:
   290	                    continue
   291	                mid = self.db.add_memory(
   292	                    text, type="reflection", importance=7,
   293	                    embedding=self._embed(text),
   294	                    meta={"question": q, "evidence": ev}, now=self.now())
   295	                new_insights.append(mid)
   296	                self._maybe_candidate(text, ev, pool_by_id)
   297	        if not answered:
   298	            # 全部问题都失败/格式错误：水位不动，别偷偷丢记忆。
   299	            return {"triggered": False, "accumulated": total}
   300	        # 有效跑完一轮（含判定无新洞见）才推进水位，且只推到本轮
   301	        # 输入上界，不推到反思结束时的全库最大 id。
   302	        self.db.set_state("reflect_cursor", upper)
   303	        return {"triggered": True, "insights": new_insights}
   304	
   305	    def _root_evidence(self, ids, pool_by_id, depth=0):
   306	        """把证据展开到最原始的记忆：证据若本身是反思，就换成那条
   307	        反思的证据，递归到底。防的是同一条原始记忆被反复转述、
   308	        冒充多个独立信号（Sol 评审问题 5）。"""
   309	        roots = set()
   310	        for i in ids:
   311	            m = pool_by_id.get(i) or self.db.get_memory(i)
   312	            if not m:
   313	                continue
   314	            meta = m.get("meta") or {}
   315	            if isinstance(meta, str):
   316	                try:
   317	                    meta = json.loads(meta)
   318	                except Exception:
   319	                    meta = {}
   320	            ev = meta.get("evidence") if m["type"] == "reflection" else None
   321	            if ev and depth < 5:
   322	                roots |= self._root_evidence(ev, pool_by_id, depth + 1)
   323	            else:
   324	                roots.add(i)
   325	        return roots
   326	
   327	    def _maybe_candidate(self, text, evidence_ids, pool_by_id):
   328	        try:
   329	            out = self.llm.chat(prompts.PREFERENCE_CHECK.format(
   330	                insight=text), temperature=0)
   331	        except LLMError:
   332	            return
   333	        if "是" not in out:
   334	            return
   335	        cands = self.db.get_state("pref_candidates", [])
   336	        today = _local(self.now()).strftime("%Y-%m-%d")
   337	        roots = sorted(self._root_evidence(evidence_ids, pool_by_id))
   338	        cands.append({"text": text, "evidence": evidence_ids,
   339	                      "roots": roots,
   340	                      "date": today, "status": "pending"})
   341	        self.db.set_state("pref_candidates", cands)
   342	
   343	    def eligible_candidates(self):
   344	        """同一偏好在不同日期有独立信号，才够格进身份卡（仍需人确认）。
   345	        独立的定义：两条候选追溯到的原始记忆完全不重叠——同一条
   346	        记忆隔天被重述、或经反思转手，都只算一个信号。"""
   347	        cands = self.db.get_state("pref_candidates", [])
   348	        eligible = []
   349	        for i, c in enumerate(cands):
   350	            if c["status"] != "pending":
   351	                continue
   352	            c_roots = set(c.get("roots") or c["evidence"])
   353	            for j, o in enumerate(cands):
   354	                if i == j or o["status"] != "pending":
   355	                    continue
   356	                if o["date"] == c["date"] or not _similar(c["text"],
   357	                                                          o["text"]):
   358	                    continue
   359	                o_roots = set(o.get("roots") or o["evidence"])
   360	                if c_roots and o_roots and not (c_roots & o_roots):
   361	                    eligible.append(c)
   362	                    break
   363	        return eligible
   364	
   365	    # ---------- 规划与行动 ----------
   366	
   367	    def make_plan(self):
   368	        st = self._status()
   369	        identity = self.db.get_identity("preferences", "（还没长出明确喜好）")
   370	        open_items = self.db.get_state("open_items", [])
   371	        recent = self.db.recent(15, types=("observation", "chat",
   372	                                           "reflection"))
   373	        listing = "\n".join(m["content"] for m in recent) or "（暂无）"
   374	        try:
   375	            out = self.llm.chat(prompts.MAKE_PLAN.format(
   376	                segment=st.get("segment", "白日"),
   377	                state=json.dumps(st, ensure_ascii=False),
   378	                identity=identity,
   379	                open_items=json.dumps(open_items, ensure_ascii=False),
   380	                memories=listing), temperature=0.6)
   381	            plan = _parse_json(out, None)
   382	        except LLMError as e:
   383	            self._log_error("plan", e)
   384	            return None
   385	        if not plan or plan.get("activity") not in (
   386	                "browse", "rest", "think", "speak"):
   387	            return None
   388	        plan["made_at"] = self.now()
   389	        pid = self.db.add_plan(plan, now=self.now())
   390	        self.db.set_state("current_plan",
   391	                          {"id": pid, **plan})
   392	        return plan
   393	
   394	    def act(self):
   395	        plan = self.db.get_state("current_plan")
   396	        if not plan:
   397	            plan = self.make_plan()
   398	            if not plan:
   399	                return None
   400	        activity = plan.get("activity")
   401	        st = self._status()
   402	        try:
   403	            # 硬兜底（Sol 意见 2026-11-29）：困意拉满或精力见底时，
   404	            # 不管计划写了什么，先休息——软倾向管平时，极端值不商量。
   405	            if activity != "rest" and (st["sleepiness"] >= 0.85
   406	                                       or st["energy"] <= 0.08):
   407	                self.perceive("实在撑不住了，脑子已经转不动，先休息一下。",
   408	                              score=False)
   409	                activity = "rest"
   410	            if activity == "rest":
   411	                st["energy"] = min(1.0, st["energy"] + 0.25)
   412	                st["sleepiness"] = max(0.0, st["sleepiness"] - 0.3)
   413	                st["boredom"] = min(1.0, st["boredom"] + 0.03)
   414	                self._save_status(st)
   415	                return "rested"
   416	            if activity == "browse":
   417	                # 计划里带了 target_id 就续看那一条，否则重新挑。
   418	                r = self.perceive_hotlist(
   419	                    target_id=plan.get("target_id"))
   420	                if r is not None:
   421	                    st = self._status()
   422	                    st["energy"] = max(0.0, st["energy"] - 0.06)
   423	                    self._save_status(st)
   424	                return "browsed" if r is not None else None
   425	            if activity == "think":
   426	                r = self.reflect_if_needed(force=True)
   427	                st = self._status()
   428	                st["energy"] = max(0.0, st["energy"] - 0.04)
   429	                st["boredom"] = max(0.0, st["boredom"] - 0.05)
   430	                self._save_status(st)
   431	                return "reflected" if r.get("triggered") else "thought"
   432	            if activity == "speak":
   433	                r = self.try_speak()
   434	                if r is not None:
   435	                    st = self._status()
   436	                    st["energy"] = max(0.0, st["energy"] - 0.03)
   437	                    st["boredom"] = max(0.0, st["boredom"] - 0.08)
   438	                    self._save_status(st)
   439	                return r
   440	            return None
   441	        finally:
   442	            # 无论成败、抛错与否，计划本轮都已处理完，不许留着
   443	            # 下轮重复执行（Sol 评审问题 4：越界编号曾让旧计划残留）。
   444	            if plan.get("id"):
   445	                self.db.finish_plan(plan["id"])
   446	            self.db.set_state("current_plan", None)
   447	
   448	    def _someone_spoke_recently(self):
   449	        with self.db.lock:
   450	            last = self.db.conn.execute(
   451	                "SELECT created_at FROM messages ORDER BY id DESC LIMIT 1"
   452	            ).fetchone()
   453	        return bool(last and self.now() - last[0] < 1800)
   454	
   455	    def try_speak(self):
   456	        today = _local(self.now()).strftime("%Y-%m-%d")
   457	        spoken = self.db.get_state("spoken_days", {})
   458	        if spoken.get(today, 0) >= 1:
   459	            return None  # 主动开口每天最多一次
   460	        if self._someone_spoke_recently():
   461	            return None  # 刚有人聊过，让路
   462	        plan = self.db.get_state("current_plan") or {}
   463	        recent = self.db.recent(8, types=("observation", "reflection"))
   464	        listing = "\n".join(m["content"] for m in recent) or "（暂无）"
   465	        try:
   466	            line = self.llm.chat(
   467	                "你就是大肥鱼，刚想主动在聊天室说句话。"
   468	                f"你刚才在忙/想的事：{plan.get('detail', '')}。"
   469	                f"最近的记忆：{listing}。"
   470	                "说一句自然的、像真人随口分享的话，不要提你是AI。"
   471	                "只输出这句话。", temperature=0.8)
   472	        except LLMError as e:
   473	            self._log_error("speak", e)
   474	            return None
   475	        # 落库前再查一次静默窗口：生成期间有人说话了，这句就作废，
   476	        # 别顶着人家的消息硬开口（Sol 评审问题 2 已复现的场景）。
   477	        if self._someone_spoke_recently():
   478	            return None
   479	        spoken = self.db.get_state("spoken_days", {})
   480	        if spoken.get(today, 0) >= 1:
   481	            return None
   482	        self.db.add_message("大肥鱼", line, now=self.now())
   483	        self.perceive(f"我主动在聊天室说：{line}", type="chat")
   484	        spoken[today] = spoken.get(today, 0) + 1
   485	        self.db.set_state("spoken_days", spoken)
   486	        return "spoke"
   487	
   488	    # ---------- 聊天 ----------
   489	
   490	    def chat_reply(self, author, text):
   491	        self.db.add_message(author, text, now=self.now())
   492	        self.perceive(f"{author}对我说：{text}", type="chat")
   493	        query_vec = self._embed(text)
   494	        recalled = self.db.retrieve(query_vec=query_vec, k=6,
   495	                                    now=self.now())
   496	        memories = "\n".join(m["content"] for m in recalled) or "（暂无）"
   497	        history_rows = self.db.recent_messages(8)
   498	        history = "\n".join(f"{m['author']}：{m['content']}"
   499	                             for m in history_rows)
   500	        identity = "你叫大肥鱼。" + self.db.get_identity(
   501	            "preferences", "")
   502	        plan = self.db.get_state("current_plan") or {}
   503	        catalog = self.memes.catalog_text()
   504	        stickers = ""
   505	        if catalog:
   506	            stickers = ("\n你还有这些表情包，聊到兴头上可以发一个："
   507	                        "想发就在回复的最后单独加上 &&分类名&&，"
   508	                        "不想发就别加。\n" + catalog)
   509	        try:
   510	            reply = self.llm.chat(prompts.CHAT_REPLY.format(
   511	                identity=identity,
   512	                state=json.dumps(self._status(), ensure_ascii=False),
   513	                plan=plan.get("detail", "（暂无）"),
   514	                memories=memories, history=history,
   515	                author=author, text=text,
   516	                stickers=stickers), temperature=0.8)
   517	        except LLMError as e:
   518	            self._log_error("chat", e)
   519	            return None  # 失败就沉默，不冒充她说话
   520	        # 表情包标记 &&分类&&：摘出来单独发一条图消息（旧插件同款约定）
   521	        sticker_note = ""
   522	        m = re.search(r"&&([^&]+)&&", reply)
   523	        if m and catalog:
   524	            ref = self.memes.pick(m.group(1).strip())
   525	            reply = (reply[:m.start()] + reply[m.end():]).strip()
   526	            if ref:
   527	                sticker_note = f"（还发了个「{m.group(1).strip()}」表情包）"
   528	                if reply:
   529	                    self.db.add_message("大肥鱼", reply, now=self.now())
   530	                self.db.add_message(
   531	                    "大肥鱼", f"[[sticker:{ref}]]", now=self.now())
   532	                self.perceive(f"我回复{author}：{reply}{sticker_note}",
   533	                              type="chat")
   534	                return reply
   535	        self.db.add_message("大肥鱼", reply, now=self.now())
   536	        self.perceive(f"我回复{author}：{reply}", type="chat")
   537	        return reply
   538	
   539	
   540	def _similar(a, b):
   541	    """粗糙的文本相似度：字符二元组重合率。"""
   542	    def grams(s):
   543	        return {s[i:i + 2] for i in range(len(s) - 1)} or {s}
   544	    ga, gb = grams(a), grams(b)
   545	    return len(ga & gb) / max(1, min(len(ga), len(gb))) > 0.45

 succeeded in 13ms:
    85	class FishDB:
    86	    def __init__(self, path):
    87	        # 单一连接被聊天线程和后台生活线程共用：所有 DB 操作都过这把锁，
    88	        # 模型调用一律在锁外（Sol 评审问题 2）。RLock 允许同线程嵌套。
    89	        self.lock = threading.RLock()
    90	        self.conn = sqlite3.connect(path, check_same_thread=False)
    91	        self.conn.row_factory = sqlite3.Row
    92	        self.conn.execute("PRAGMA journal_mode=WAL")
    93	        self.conn.executescript(SCHEMA)
    94	        self.conn.commit()
    95	
    96	    # ---------- 记忆流 ----------
    97	
    98	    def add_memory(self, content, type="observation", importance=1,
    99	                   keywords="", embedding=None, meta=None, now=None):
   100	        with self.lock:
   101	            now = now or time.time()
   102	            cur = self.conn.execute(
   103	                "INSERT INTO memories (content, type, importance, keywords,"
   104	                " embedding, created_at, last_access, meta)"
   105	                " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
   106	                (content, type, importance, keywords,
   107	                 pack_vec(embedding) if embedding else None,
   108	                 now, now, json.dumps(meta or {}, ensure_ascii=False)),
   109	            )
   110	            self.conn.commit()
   111	            return cur.lastrowid
   112	
   113	    def get_memory(self, mem_id):
   114	        with self.lock:
   115	            row = self.conn.execute(
   116	                "SELECT * FROM memories WHERE id = ?", (mem_id,)).fetchone()
   117	            return dict(row) if row else None
   118	
   119	    def recent(self, n=100, types=None):
   120	        with self.lock:
   121	            sql = "SELECT * FROM memories"
   122	            args = []
   123	            if types:
   124	                sql += " WHERE type IN (%s)" % ",".join("?" * len(types))
   125	                args += list(types)
   126	            sql += " ORDER BY id DESC LIMIT ?"
   127	            args.append(n)
   128	            return [dict(r) for r in self.conn.execute(sql, args)]
   129	
   130	    def retrieve(self, query_vec=None, k=10, exclude_types=("plan",),
   131	                 now=None):
   132	        """三轴检索。exclude_types 在取 Top-K 之前排除，
   133	        保证计划不给自己当经历证据。"""
   134	        with self.lock:
   135	            return self._retrieve_locked(query_vec, k, exclude_types, now)
   136	
   137	    def _retrieve_locked(self, query_vec=None, k=10,
   138	                         exclude_types=("plan",), now=None):
   139	        now = now or time.time()
   140	        sql = "SELECT * FROM memories"
   141	        args = []
   142	        if exclude_types:
   143	            sql += " WHERE type NOT IN (%s)" % ",".join("?" * len(exclude_types))
   144	            args += list(exclude_types)
   145	        rows = [dict(r) for r in self.conn.execute(sql, args)]
   146	        if not rows:
   147	            return []
   148	
   149	        scored = []
   150	        for r in rows:
   151	            hours = max(0.0, (now - r["last_access"]) / 3600.0)
   152	            recency = RECENCY_DECAY ** hours
   153	            relevance = 0.0
   154	            if query_vec and r["embedding"]:
   155	                relevance = cosine(query_vec, unpack_vec(r["embedding"]))
   156	            scored.append([r, recency, r["importance"] / 10.0, relevance])
   157	
   158	        # 每轴在候选集内 min-max 归一化到 [0,1]，再加权
   159	        for axis in (1, 2, 3):
   160	            vals = [s[axis] for s in scored]
   161	            lo, hi = min(vals), max(vals)
   162	            for s in scored:
   163	                s[axis] = 0.0 if hi == lo else (s[axis] - lo) / (hi - lo)
   164	        for s in scored:
   165	            s.append(W_RECENCY * s[1] + W_IMPORTANCE * s[2]
   166	                     + W_RELEVANCE * s[3])
   167	        scored.sort(key=lambda s: s[4], reverse=True)
   168	        top = scored[:k]
   169	        for s in top:
   170	            self.conn.execute(
   171	                "UPDATE memories SET last_access = ? WHERE id = ?",
   172	                (now, s[0]["id"]))
   173	        self.conn.commit()
   174	        return [dict(s[0], score=s[4]) for s in top]
   175	
   176	    def count(self):
   177	        with self.lock:
   178	            return self.conn.execute(
   179	                "SELECT COUNT(*) FROM memories").fetchone()[0]
   180	
   181	    # ---------- 计划（独立表，不进记忆流） ----------
   182	
   183	    def add_plan(self, plan, now=None):
   184	        with self.lock:
   185	            cur = self.conn.execute(
   186	                "INSERT INTO plans (activity, detail, reason, target_id,"
   187	                " made_at) VALUES (?, ?, ?, ?, ?)",
   188	                (plan.get("activity", ""), plan.get("detail", ""),
   189	                 plan.get("reason", ""), plan.get("target_id"),
   190	                 now or time.time()))
   191	            self.conn.commit()
   192	            return cur.lastrowid
   193	
   194	    def finish_plan(self, plan_id):
   195	        with self.lock:
   196	            self.conn.execute(
   197	                "UPDATE plans SET done_at = ? WHERE id = ?",
   198	                (time.time(), plan_id))
   199	            self.conn.commit()
   200	
   201	    def recent_plans(self, n=10):
   202	        with self.lock:
   203	            return [dict(r) for r in self.conn.execute(
   204	                "SELECT * FROM plans ORDER BY id DESC LIMIT ?", (n,))]
   205	
   206	    # ---------- 身份（版本化） ----------
   207	
   208	    def get_identity(self, key, default=""):
   209	        with self.lock:
   210	            row = self.conn.execute(
   211	                "SELECT value FROM identity WHERE key = ?", (key,)).fetchone()
   212	            return row[0] if row else default
   213	
   214	    def set_identity(self, key, value, source=""):
   215	        with self.lock:
     1	"""表情包库：沿用旧插件借 meme_manager 的格式，不依赖它的代码。
     2	
     3	一个包 = 一个目录，里面有 memes_data.json（分类名 -> 一句话说明）
     4	和 memes/<分类>/ 下的图片文件。结构对不上就当没有，不影响主流程。
     5	新收集的包以后也按这个格式放进 packs 根目录即可。
     6	"""
     7	from __future__ import annotations
     8	
     9	import json
    10	import random
    11	from pathlib import Path
    12	
    13	SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".webp"}
    14	
    15	
    16	class MemeLib:
    17	    def __init__(self, root):
    18	        self.root = Path(root) if root else None
    19	
    20	    def packs(self):
    21	        """所有可用的包：{包名: 包目录}。"""
    22	        if not self.root or not self.root.is_dir():
    23	            return {}
    24	        out = {}
    25	        for p in sorted(self.root.iterdir()):
    26	            if (p / "memes_data.json").is_file() and (p / "memes").is_dir():
    27	                out[p.name] = p
    28	        return out
    29	
    30	    def categories(self):
    31	        """合并所有包的分类：{分类名: (包名, 说明)}。同名分类先到先得。"""
    32	        cats = {}
    33	        for name, pack in self.packs().items():
    34	            try:
    35	                d = json.loads(
    36	                    (pack / "memes_data.json").read_text(encoding="utf-8"))
    37	            except Exception:
    38	                continue
    39	            if not isinstance(d, dict):
    40	                continue
    41	            for k, v in d.items():
    42	                cats.setdefault(k, (name, str(v)))
    43	        return cats
    44	
    45	    def catalog_text(self, limit=20):
    46	        """给模型看的分类清单，格式和旧插件一致：- &&分类&&：说明"""
    47	        cats = self.categories()
    48	        if not cats:
    49	            return ""
    50	        lines = [f"- &&{k}&&：{v[1][:36]}"
    51	                 for k, v in list(cats.items())[:limit]]
    52	        return "\n".join(lines)
    53	
    54	    def pick(self, category):
    55	        """按分类随机取一张，返回引用串 pack/分类/文件名，取不到返回 None。"""
    56	        cats = self.categories()
    57	        if category not in cats:
    58	            return None
    59	        pack_name = cats[category][0]
    60	        d = self.packs()[pack_name] / "memes" / category
    61	        files = [f for f in d.iterdir() if f.suffix.lower() in SUFFIXES]
    62	        if not files:
    63	            return None
    64	        f = random.choice(files)
    65	        return f"{pack_name}/{category}/{f.name}"
    66	
    67	    def resolve(self, ref):
    68	        """把引用串（包/分类/文件名）解析成磁盘路径，防目录穿越。
    69	        磁盘布局是 包/memes/分类/文件名，中间一段 memes 不进引用串。"""
    70	        if not self.root or not ref:
    71	            return None
    72	        parts = ref.split("/")
    73	        if len(parts) != 3 or any(not x or x in (".", "..")
    74	                                  for x in parts):
    75	            return None
    76	        p = (self.root / parts[0] / "memes" / parts[1] / parts[2]).resolve()
    77	        if self.root.resolve() not in p.parents:
    78	            return None
    79	        return p if p.is_file() else None

exec
/bin/bash -lc "rg --files | rg '("'^|/)(test|tests|.*test.*'"\\.py"'$|AGENTS'"\\.md"'$)'"'" in /home/hatch/workspace/fish-v2
exec
/bin/bash -lc "nl -ba fish/server.py | sed -n '30,180p'; nl -ba fish/prompts.py | sed -n '45,75p'; rg -n \"finish_plan|add_plan|current_plan|act\\(|make_plan\\(|chat_reply\\(\" --glob '*.py' ." in /home/hatch/workspace/fish-v2
 exited 1 in 0ms:
 succeeded in 0ms:
    30	<select id="who"><option>Tsuki</option><option>绯</option></select>
    31	<input id="text" placeholder="说句话…" enterkeyhint="send">
    32	<button onclick="send()">发送</button>
    33	</div>
    34	<script>
    35	let last=0;
    36	async function poll(){
    37	  const r=await fetch('/api/messages?after='+last);
    38	  const d=await r.json();
    39	  const box=document.getElementById('msgs');
    40	  for(const m of d.messages){
    41	    last=Math.max(last,m.id);
    42	    const div=document.createElement('div');
    43	    const me=document.getElementById('who').value;
    44	    div.className='m '+(m.author==='大肥鱼'?'fish':(m.author===me?'me':'other'));
    45	    div.innerHTML='<div class="who"></div><div class="body"></div>';
    46	    div.querySelector('.who').textContent=m.author;
    47	    const sm=m.content.match(/^\\[\\[sticker:(.+)\\]\\]$/);
    48	    if(sm){
    49	      const img=document.createElement('img');
    50	      img.src='/stickers/'+sm[1].split('/').map(encodeURIComponent).join('/');
    51	      img.style.maxWidth='160px'; img.style.borderRadius='8px';
    52	      img.alt='表情包';
    53	      div.querySelector('.body').appendChild(img);
    54	    } else {
    55	      div.querySelector('.body').textContent=m.content;
    56	    }
    57	    box.appendChild(div);
    58	  }
    59	  if(d.messages.length) window.scrollTo(0,document.body.scrollHeight);
    60	}
    61	async function send(){
    62	  const t=document.getElementById('text');
    63	  const v=t.value.trim(); if(!v) return;
    64	  t.value='';
    65	  await fetch('/api/send',{method:'POST',headers:{'Content-Type':'application/json'},
    66	    body:JSON.stringify({author:document.getElementById('who').value,content:v})});
    67	  poll();
    68	}
    69	document.getElementById('text').addEventListener('keydown',e=>{if(e.key==='Enter')send()});
    70	setInterval(poll,2000); poll();
    71	</script></body></html>"""
    72	
    73	
    74	def make_server(life, host="127.0.0.1", port=8765):
    75	    # 不再用一把大锁罩住整个聊天（含模型调用）：DB 操作自带锁
    76	    # （fish/db.py），模型调用在锁外，拉消息不会被一次聊天堵住。
    77	    class Handler(BaseHTTPRequestHandler):
    78	        def log_message(self, *args):
    79	            pass
    80	
    81	        def _json(self, obj, code=200):
    82	            body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
    83	            self.send_response(code)
    84	            self.send_header("Content-Type", "application/json")
    85	            self.send_header("Content-Length", str(len(body)))
    86	            self.end_headers()
    87	            self.wfile.write(body)
    88	
    89	        def do_GET(self):
    90	            if self.path == "/":
    91	                body = PAGE.encode("utf-8")
    92	                self.send_response(200)
    93	                self.send_header("Content-Type", "text/html; charset=utf-8")
    94	                self.send_header("Content-Length", str(len(body)))
    95	                self.end_headers()
    96	                self.wfile.write(body)
    97	            elif self.path.startswith("/api/messages"):
    98	                after = 0
    99	                if "after=" in self.path:
   100	                    try:
   101	                        after = int(self.path.split("after=")[1].split("&")[0])
   102	                    except ValueError:
   103	                        after = 0
   104	                msgs = life.db.messages_after(after)
   105	                self._json({"messages": msgs})
   106	            elif self.path.startswith("/stickers/"):
   107	                ref = self.path[len("/stickers/"):]
   108	                from urllib.parse import unquote
   109	                p = life.memes.resolve(unquote(ref))
   110	                if p is None:
   111	                    self._json({"error": "not found"}, 404)
   112	                    return
   113	                ctype = {".png": "image/png", ".jpg": "image/jpeg",
   114	                         ".jpeg": "image/jpeg", ".gif": "image/gif",
   115	                         ".webp": "image/webp"}.get(p.suffix.lower(),
   116	                                                    "application/octet-stream")
   117	                body = p.read_bytes()
   118	                self.send_response(200)
   119	                self.send_header("Content-Type", ctype)
   120	                self.send_header("Content-Length", str(len(body)))
   121	                self.end_headers()
   122	                self.wfile.write(body)
   123	            elif self.path == "/api/state":
   124	                st = life.db.get_state("status", {})
   125	                plan = life.db.get_state("current_plan")
   126	                cands = life.eligible_candidates()
   127	                self._json({"status": st, "plan": plan,
   128	                            "memories": life.db.count(),
   129	                            "eligible_candidates": cands})
   130	            else:
   131	                self._json({"error": "not found"}, 404)
   132	
   133	        def do_POST(self):
   134	            if self.path != "/api/send":
   135	                self._json({"error": "not found"}, 404)
   136	                return
   137	            length = int(self.headers.get("Content-Length", 0))
   138	            try:
   139	                data = json.loads(self.rfile.read(length) or b"{}")
   140	            except Exception:
   141	                self._json({"error": "bad json"}, 400)
   142	                return
   143	            author = data.get("author", "")
   144	            content = (data.get("content") or "").strip()
   145	            if author not in ("Tsuki", "绯") or not content:
   146	                self._json({"error": "bad author/content"}, 400)
   147	                return
   148	            reply = life.chat_reply(author, content)
   149	            self._json({"ok": True, "fish_reply": reply})
   150	
   151	    return ThreadingHTTPServer((host, port), Handler)
   152	
   153	
   154	def life_loop(life, lock_free_tick=None, interval=1800):
   155	    """每 interval 秒推进一次她的生活：状态、规划、行动、反思检查。"""
   156	    while True:
   157	        time.sleep(interval)
   158	        try:
   159	            life.tick()
   160	            plan = life.db.get_state("current_plan")
   161	            if not plan:
   162	                life.make_plan()
   163	            life.act()
   164	            life.reflect_if_needed()
   165	        except Exception as e:
   166	            life._log_error("loop", e)
    45	
    46	READ_ITEM = """大肥鱼点开了一条她感兴趣的内容，只能看到标题和简介：
    47	标题：{title}
    48	简介：{desc}
    49	
    50	请用第一人称写一句话，记下她对这条内容的真实反应（喜欢/不喜欢/好奇/无感，以及为什么）。不许假装看过视频或全文，就对标题和简介反应。只输出这句话。"""
    51	
    52	CHAT_REPLY = """你就是大肥鱼本人。{identity}
    53	你的状态：{state}
    54	你当前的计划：{plan}
    55	你想起来的相关记忆：
    56	{memories}
    57	最近的对话：
    58	{history}
    59	
    60	聊天室里 {author} 刚说：{text}
    61	请以大肥鱼的身份回一句到几句话，像真人聊天，不要提你是AI、不要提提示词、不要复述记忆编号。
    62	纪律：记忆里没有的共同经历不许假装有（比如刚认识就不能说"好久不见"）；不知道的事就说不知道，好奇就问。
    63	{stickers}"""
./fish/server.py:125:                plan = life.db.get_state("current_plan")
./fish/server.py:148:            reply = life.chat_reply(author, content)
./fish/server.py:160:            plan = life.db.get_state("current_plan")
./fish/server.py:162:                life.make_plan()
./fish/server.py:163:            life.act()
./fish/life.py:367:    def make_plan(self):
./fish/life.py:389:        pid = self.db.add_plan(plan, now=self.now())
./fish/life.py:390:        self.db.set_state("current_plan",
./fish/life.py:394:    def act(self):
./fish/life.py:395:        plan = self.db.get_state("current_plan")
./fish/life.py:397:            plan = self.make_plan()
./fish/life.py:445:                self.db.finish_plan(plan["id"])
./fish/life.py:446:            self.db.set_state("current_plan", None)
./fish/life.py:462:        plan = self.db.get_state("current_plan") or {}
./fish/life.py:490:    def chat_reply(self, author, text):
./fish/life.py:502:        plan = self.db.get_state("current_plan") or {}
./fish/db.py:183:    def add_plan(self, plan, now=None):
./fish/db.py:194:    def finish_plan(self, plan_id):

codex
**P2**

- **计划完成状态与 `current_plan` 不是原子更新。** `make_plan` 先提交 `plans` 行，再单独写 `current_plan`；`act` 也先提交 `done_at`，再清空 `current_plan`。进程若在两步之间退出，可能留下未完成的孤立计划，或在重启后重做已标记完成的计划。[life.py](/home/hatch/workspace/fish-v2/fish/life.py:388) [life.py](/home/hatch/workspace/fish-v2/fish/life.py:441) 建议把计划行和状态写入、以及完成和清状态放进同一事务，并在恢复时核对当前计划是否仍未完成。

- **主动开口的静默窗口检查存在竞态。** `try_speak` 查询最近消息后才另行写入鱼的消息。用户消息可恰好插在查询与写入之间，导致鱼仍在用户刚发言后主动插话；当前二次检查缩小了窗口，但没有消除它。[life.py](/home/hatch/workspace/fish-v2/fish/life.py:475) 建议让“检查最近发言并写入主动消息”在同一把锁或事务中完成，同时让收到用户消息的写入遵守相同同步约束。

- **表情包标记可能误删普通回复内容。** 正则会匹配回复中任意位置的 `&&...&&`，而且即使分类不存在、`pick` 失败，也先把匹配内容从回复删掉。比如模型正常输出中包含 `&&某词&&`，用户会看到被截短的回复。[life.py](/home/hatch/workspace/fish-v2/fish/life.py:520) 建议只接受回复末尾、且分类确实存在并成功取图的标记；否则原样保留回复。

- **证据递归的深度上限会把中间反思误当根证据。** 达到深度 5 后，即使该反思仍有 `evidence`，代码也会把它自己的 id 加入 roots。长链或环因此可能产生不同的“根”，让共享原始证据的候选被判为独立。[life.py](/home/hatch/workspace/fish-v2/fish/life.py:320) 建议对环显式做 visited 检测；达到深度上限时将证据标为无法确认，而不是把当前反思当根。

- **旧候选缺少 `roots` 时，去重会退回直接证据 id。** `eligible_candidates` 对没有 roots 的候选使用原始 `evidence`。升级前已保存的候选如果引用不同反思、但最终指向同一条原始记忆，就会绕过去重判定。[life.py](/home/hatch/workspace/fish-v2/fish/life.py:352) 建议读取旧候选时递归补算并持久化 roots，或将无法确认根证据的候选排除在达标判断之外。

**P3**

- **有效 JSON 字符串形式的非对象 `meta` 会让递归抛异常。** 代码处理了字符串形式的 JSON，但没有验证解码结果是字典；`meta` 为 `"[]"`、`"null"` 或 `"1"` 时，后续 `meta.get(...)` 会报错，打断候选写入流程。[life.py](/home/hatch/workspace/fish-v2/fish/life.py:314) 建议解析后统一检查类型，非字典按空对象处理。

- **分类目录缺失时，取图会让整次聊天请求失败。** 分类清单只依据 `memes_data.json` 构建；若清单里有某分类、但 `memes/<分类>/` 目录尚未创建，`pick` 的 `iterdir()` 会抛 `FileNotFoundError`，异常会从 `chat_reply` 传出。[memes.py](/home/hatch/workspace/fish-v2/fish/memes.py:54) 建议缺失目录或读取失败时返回 `None`，并在扫描时只把含可用图片的分类列入清单。

- **新权重仍可能让重要度压过新近度。** min-max 归一化后，每轴跨度都固定为 1；在没有 embedding 的当前检索条件下，最高重要度记忆可得 2 分，新近度最多 1.5 分，所以一个最旧但重要度最高的记忆仍可压过最新但重要度最低的记忆。[db.py](/home/hatch/workspace/fish-v2/fish/db.py:158) 如果目标是强化“刚发生的事”，应根据预期排序明确设定新近度相对重要度的权重，并用冷启动与高重要度旧记忆场景验证排序。
tokens used
33,358
**P2**

- **计划完成状态与 `current_plan` 不是原子更新。** `make_plan` 先提交 `plans` 行，再单独写 `current_plan`；`act` 也先提交 `done_at`，再清空 `current_plan`。进程若在两步之间退出，可能留下未完成的孤立计划，或在重启后重做已标记完成的计划。[life.py](/home/hatch/workspace/fish-v2/fish/life.py:388) [life.py](/home/hatch/workspace/fish-v2/fish/life.py:441) 建议把计划行和状态写入、以及完成和清状态放进同一事务，并在恢复时核对当前计划是否仍未完成。

- **主动开口的静默窗口检查存在竞态。** `try_speak` 查询最近消息后才另行写入鱼的消息。用户消息可恰好插在查询与写入之间，导致鱼仍在用户刚发言后主动插话；当前二次检查缩小了窗口，但没有消除它。[life.py](/home/hatch/workspace/fish-v2/fish/life.py:475) 建议让“检查最近发言并写入主动消息”在同一把锁或事务中完成，同时让收到用户消息的写入遵守相同同步约束。

- **表情包标记可能误删普通回复内容。** 正则会匹配回复中任意位置的 `&&...&&`，而且即使分类不存在、`pick` 失败，也先把匹配内容从回复删掉。比如模型正常输出中包含 `&&某词&&`，用户会看到被截短的回复。[life.py](/home/hatch/workspace/fish-v2/fish/life.py:520) 建议只接受回复末尾、且分类确实存在并成功取图的标记；否则原样保留回复。

- **证据递归的深度上限会把中间反思误当根证据。** 达到深度 5 后，即使该反思仍有 `evidence`，代码也会把它自己的 id 加入 roots。长链或环因此可能产生不同的“根”，让共享原始证据的候选被判为独立。[life.py](/home/hatch/workspace/fish-v2/fish/life.py:320) 建议对环显式做 visited 检测；达到深度上限时将证据标为无法确认，而不是把当前反思当根。

- **旧候选缺少 `roots` 时，去重会退回直接证据 id。** `eligible_candidates` 对没有 roots 的候选使用原始 `evidence`。升级前已保存的候选如果引用不同反思、但最终指向同一条原始记忆，就会绕过去重判定。[life.py](/home/hatch/workspace/fish-v2/fish/life.py:352) 建议读取旧候选时递归补算并持久化 roots，或将无法确认根证据的候选排除在达标判断之外。

**P3**

- **有效 JSON 字符串形式的非对象 `meta` 会让递归抛异常。** 代码处理了字符串形式的 JSON，但没有验证解码结果是字典；`meta` 为 `"[]"`、`"null"` 或 `"1"` 时，后续 `meta.get(...)` 会报错，打断候选写入流程。[life.py](/home/hatch/workspace/fish-v2/fish/life.py:314) 建议解析后统一检查类型，非字典按空对象处理。

- **分类目录缺失时，取图会让整次聊天请求失败。** 分类清单只依据 `memes_data.json` 构建；若清单里有某分类、但 `memes/<分类>/` 目录尚未创建，`pick` 的 `iterdir()` 会抛 `FileNotFoundError`，异常会从 `chat_reply` 传出。[memes.py](/home/hatch/workspace/fish-v2/fish/memes.py:54) 建议缺失目录或读取失败时返回 `None`，并在扫描时只把含可用图片的分类列入清单。

- **新权重仍可能让重要度压过新近度。** min-max 归一化后，每轴跨度都固定为 1；在没有 embedding 的当前检索条件下，最高重要度记忆可得 2 分，新近度最多 1.5 分，所以一个最旧但重要度最高的记忆仍可压过最新但重要度最低的记忆。[db.py](/home/hatch/workspace/fish-v2/fish/db.py:158) 如果目标是强化“刚发生的事”，应根据预期排序明确设定新近度相对重要度的权重，并用冷启动与高重要度旧记忆场景验证排序。
