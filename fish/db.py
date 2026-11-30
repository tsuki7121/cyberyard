"""大肥鱼的记忆库：记忆流 + 身份 + 状态 + 聊天记录 + 计划表。

设计依据 Generative Agents：记忆是只追加的自然语言流，检索按
新近度 / 重要度 / 相关度三轴打分。权重原为 0.5 / 2 / 3，Sol 与
Hydrogen 都指出新近度太弱、刚发生的事容易被老记忆压下去，
2026-11-29 先改 1.5，Sol 复审指出归一化后 1.5 仍压不过满格重要
度的老记忆，绯拍板定为 2 / 2 / 3：刚发生的事与最重要的老记忆
同权，靠相关度分胜负，等真实数据跑几天再回看。计划同日从记忆流拆到独立 plans 表
（H 与 Sol 一致意见）：计划是给自己的安排，不是经历过的证据。
"""
import json
import math
import sqlite3
import struct
import threading
import time

W_RECENCY, W_IMPORTANCE, W_RELEVANCE = 2.0, 2.0, 3.0
RECENCY_DECAY = 0.995  # 每小时衰减，论文同款量级

SCHEMA = """
CREATE TABLE IF NOT EXISTS characters (
    id         TEXT PRIMARY KEY,
    name       TEXT NOT NULL,
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS memories (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    character_id TEXT NOT NULL DEFAULT 'fish',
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
    character_id TEXT NOT NULL DEFAULT 'fish',
    key        TEXT NOT NULL,
    value      TEXT NOT NULL,
    version    INTEGER NOT NULL DEFAULT 1,
    updated_at REAL NOT NULL,
    PRIMARY KEY (character_id, key)
);
CREATE TABLE IF NOT EXISTS identity_history (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    character_id TEXT NOT NULL DEFAULT 'fish',
    key        TEXT NOT NULL,
    old_value  TEXT,
    new_value  TEXT NOT NULL,
    source     TEXT NOT NULL DEFAULT '',
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS state (
    character_id TEXT NOT NULL DEFAULT 'fish',
    key   TEXT NOT NULL,
    value TEXT NOT NULL,
    PRIMARY KEY (character_id, key)
);
CREATE TABLE IF NOT EXISTS messages (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    author     TEXT NOT NULL,
    content    TEXT NOT NULL,
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS plans (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    character_id TEXT NOT NULL DEFAULT 'fish',
    activity   TEXT NOT NULL,
    detail     TEXT NOT NULL DEFAULT '',
    reason     TEXT NOT NULL DEFAULT '',
    target_id  TEXT,
    made_at    REAL NOT NULL,
    done_at    REAL
);
CREATE TABLE IF NOT EXISTS usage (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    character_id TEXT NOT NULL DEFAULT 'fish',
    character_name TEXT NOT NULL DEFAULT '',
    kind        TEXT NOT NULL DEFAULT 'chat',
    prompt_chars INTEGER NOT NULL DEFAULT 0,
    reply_chars  INTEGER NOT NULL DEFAULT 0,
    created_at  REAL NOT NULL
);
"""


def pack_vec(vec):
    return struct.pack(f"<{len(vec)}f", *vec)


def unpack_vec(blob):
    n = len(blob) // 4
    return list(struct.unpack(f"<{n}f", blob))


def cosine(a, b):
    if len(a) != len(b):
        return 0.0  # 维度不一致（换过向量模型）直接不相关，不许 zip 截断
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0 or nb == 0:
        return 0.0
    return dot / (na * nb)


class FishDB:
    def __init__(self, path, character_id="fish", character_name="大肥鱼"):
        # 单一连接被聊天线程和后台生活线程共用：所有 DB 操作都过这把锁，
        # 模型调用一律在锁外（Sol 评审问题 2）。RLock 允许同线程嵌套。
        # v3 人物系统：一库多人物，本实例只看自己 character_id 的数据；
        # 名字只是展示，改名不丢历史（Sol v3 评审）。
        self.lock = threading.RLock()
        self.cid = character_id
        self.character_name = character_name
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        # 多住户 = 多个 FishDB 实例共用一个库文件：各实例的锁互不可见，
        # 写冲突靠 busy_timeout 等待而不是直接报 locked。
        self.conn.execute("PRAGMA busy_timeout=5000")
        self._rescue_leftover_tables()
        self.conn.executescript(SCHEMA)
        self._migrate_characters()
        self.conn.execute(
            "INSERT OR IGNORE INTO characters (id, name, created_at)"
            " VALUES (?, ?, ?)",
            (self.cid, self.character_name, time.time()))
        self.conn.commit()

    def _rescue_leftover_tables(self):
        """必须赶在 SCHEMA 建表之前：上版迁移崩在半路时，可能原表
        已删、数据只剩 *_new 临时表。SCHEMA 会先把空原表建出来，
        把这种情况盖住，所以先在这里把临时表扶正。两边都在的
        情况留给迁移处理（原表为准）。"""
        names = {r[0] for r in self.conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'")}
        for base in ("identity", "state"):
            tmp = base + "_new"
            if tmp in names and base not in names:
                self.conn.execute(
                    f"ALTER TABLE {tmp} RENAME TO {base}")
        self.conn.commit()

    def _migrate_characters(self):
        """老库（单人物）原地升级：补 character_id 列，identity/state
        两张表主键要带人物，只能重建。已有数据一律归 'fish'。
        每张表单独查、缺了才动：中途崩过也能接着跑（Sol 评审：
        只查 memories 一张表时，半成品库重跑会 duplicate column）。"""
        def has_col(table):
            return "character_id" in {
                r[1] for r in self.conn.execute(
                    f"PRAGMA table_info({table})")}

        def table_exists(name):
            return self.conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table'"
                " AND name = ?", (name,)).fetchone() is not None

        # 显式事务包住全程：DDL 在旧连接上可能被先行提交，rollback
        # 撤不回去（Sol 总评审）。先救上版崩溃留下的 *_new 临时表：
        # 原表没了、数据只剩临时表里，就把它扶正；两边都在则原表
        # 是准的，临时表是半成品，删掉。
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            for base in ("identity", "state"):
                tmp = base + "_new"
                if table_exists(tmp):
                    if table_exists(base):
                        self.conn.execute(f"DROP TABLE {tmp}")
                    else:
                        self.conn.execute(
                            f"ALTER TABLE {tmp} RENAME TO {base}")
            for table in ("memories", "plans", "usage",
                          "identity_history"):
                if not has_col(table):
                    self.conn.execute(
                        f"ALTER TABLE {table} ADD COLUMN character_id"
                        " TEXT NOT NULL DEFAULT 'fish'")
            if not has_col("identity"):
                self.conn.execute("""
                    CREATE TABLE identity_new (
                        character_id TEXT NOT NULL DEFAULT 'fish',
                        key        TEXT NOT NULL,
                        value      TEXT NOT NULL,
                        version    INTEGER NOT NULL DEFAULT 1,
                        updated_at REAL NOT NULL,
                        PRIMARY KEY (character_id, key)
                    )""")
                self.conn.execute(
                    "INSERT INTO identity_new (character_id, key, value,"
                    " version, updated_at) SELECT 'fish', key, value,"
                    " version, updated_at FROM identity")
                self.conn.execute("DROP TABLE identity")
                self.conn.execute(
                    "ALTER TABLE identity_new RENAME TO identity")
            if not has_col("state"):
                self.conn.execute("""
                    CREATE TABLE state_new (
                        character_id TEXT NOT NULL DEFAULT 'fish',
                        key   TEXT NOT NULL,
                        value TEXT NOT NULL,
                        PRIMARY KEY (character_id, key)
                    )""")
                self.conn.execute(
                    "INSERT INTO state_new (character_id, key, value)"
                    " SELECT 'fish', key, value FROM state")
                self.conn.execute("DROP TABLE state")
                self.conn.execute(
                    "ALTER TABLE state_new RENAME TO state")
            self.conn.commit()
        except Exception:
            self.conn.rollback()
            raise

    # ---------- 记忆流 ----------

    def add_memory(self, content, type="observation", importance=1,
                   keywords="", embedding=None, meta=None, now=None):
        with self.lock:
            now = now or time.time()
            cur = self.conn.execute(
                "INSERT INTO memories (character_id, content, type,"
                " importance, keywords, embedding, created_at, last_access,"
                " meta) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (self.cid, content, type, importance, keywords,
                 pack_vec(embedding) if embedding else None,
                 now, now, json.dumps(meta or {}, ensure_ascii=False)),
            )
            self.conn.commit()
            return cur.lastrowid

    def get_memory(self, mem_id):
        with self.lock:
            row = self.conn.execute(
                "SELECT * FROM memories WHERE id = ? AND character_id = ?",
                (mem_id, self.cid)).fetchone()
            return dict(row) if row else None

    def recent(self, n=100, types=None):
        with self.lock:
            sql = "SELECT * FROM memories WHERE character_id = ?"
            args = [self.cid]
            if types:
                sql += " AND type IN (%s)" % ",".join("?" * len(types))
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
        sql = "SELECT * FROM memories WHERE character_id = ?"
        args = [self.cid]
        if exclude_types:
            sql += " AND type NOT IN (%s)" % ",".join(
                "?" * len(exclude_types))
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
                "SELECT COUNT(*) FROM memories WHERE character_id = ?",
                (self.cid,)).fetchone()[0]

    # ---------- 计划（独立表，不进记忆流） ----------

    def add_plan(self, plan, now=None):
        with self.lock:
            cur = self.conn.execute(
                "INSERT INTO plans (character_id, activity, detail, reason,"
                " target_id, made_at) VALUES (?, ?, ?, ?, ?, ?)",
                (self.cid, plan.get("activity", ""), plan.get("detail", ""),
                 plan.get("reason", ""), plan.get("target_id"),
                 now or time.time()))
            self.conn.commit()
            return cur.lastrowid

    def finish_plan(self, plan_id):
        with self.lock:
            self.conn.execute(
                "UPDATE plans SET done_at = ? WHERE id = ?"
                " AND character_id = ?",
                (time.time(), plan_id, self.cid))
            self.conn.commit()

    def create_plan(self, plan, now=None):
        """建计划行 + 写 current_plan，一次提交。分两步写的话进程
        在中间退出会留下没人认领的计划行（Sol 评审 V2 问题 1）。"""
        now = now or time.time()
        with self.lock:
            cur = self.conn.execute(
                "INSERT INTO plans (character_id, activity, detail, reason,"
                " target_id, made_at) VALUES (?, ?, ?, ?, ?, ?)",
                (self.cid, plan.get("activity", ""), plan.get("detail", ""),
                 plan.get("reason", ""), plan.get("target_id"), now))
            pid = cur.lastrowid
            self.conn.execute(
                "INSERT INTO state (character_id, key, value)"
                " VALUES (?, 'current_plan', ?)"
                " ON CONFLICT(character_id, key) DO UPDATE SET"
                " value = excluded.value",
                (self.cid,
                 json.dumps({**plan, "id": pid}, ensure_ascii=False),))
            self.conn.commit()
            return pid

    def complete_plan(self, plan_id):
        """标完成 + 清 current_plan，一次提交，理由同上。
        只清「还指向本计划」的那份 current_plan：并发路径下新计划
        可能已经顶上来了，无条件清会把新计划抹掉（Sol 总评审）。"""
        with self.lock:
            self.conn.execute(
                "UPDATE plans SET done_at = ? WHERE id = ?"
                " AND character_id = ?",
                (time.time(), plan_id, self.cid))
            current = self.get_state("current_plan") or {}
            if current.get("id") == plan_id:
                self.conn.execute(
                    "INSERT INTO state (character_id, key, value)"
                    " VALUES (?, 'current_plan', ?)"
                    " ON CONFLICT(character_id, key) DO UPDATE SET"
                    " value = excluded.value",
                    (self.cid, json.dumps(None),))
            self.conn.commit()

    def recent_plans(self, n=10):
        with self.lock:
            return [dict(r) for r in self.conn.execute(
                "SELECT * FROM plans WHERE character_id = ?"
                " ORDER BY id DESC LIMIT ?", (self.cid, n))]

    # ---------- 身份（版本化） ----------

    def get_identity(self, key, default=""):
        with self.lock:
            row = self.conn.execute(
                "SELECT value FROM identity WHERE character_id = ?"
                " AND key = ?", (self.cid, key)).fetchone()
            return row[0] if row else default

    def set_identity(self, key, value, source=""):
        with self.lock:
            old = self.get_identity(key, None)
            now = time.time()
            self.conn.execute(
                "INSERT INTO identity (character_id, key, value, version,"
                " updated_at) VALUES (?, ?, ?, 1, ?)"
                " ON CONFLICT(character_id, key) DO UPDATE SET"
                " value = excluded.value,"
                " version = identity.version + 1,"
                " updated_at = excluded.updated_at",
                (self.cid, key, value, now))
            self.conn.execute(
                "INSERT INTO identity_history (character_id, key, old_value,"
                " new_value, source, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (self.cid, key, old, value, source, now))
            self.conn.commit()

    def seed_identity(self):
        """只补缺，不覆盖。种子只有一句：你叫<名字>。"""
        if self.get_identity("name", None) is None:
            self.set_identity("name", self.character_name, source="seed")

    # ---------- 状态 ----------

    def get_state(self, key, default=None):
        with self.lock:
            row = self.conn.execute(
                "SELECT value FROM state WHERE character_id = ? AND key = ?",
                (self.cid, key)).fetchone()
            return json.loads(row[0]) if row else default

    def set_state(self, key, value):
        with self.lock:
            self.conn.execute(
                "INSERT INTO state (character_id, key, value)"
                " VALUES (?, ?, ?)"
                " ON CONFLICT(character_id, key) DO UPDATE SET"
                " value = excluded.value",
                (self.cid, key, json.dumps(value, ensure_ascii=False)))
            self.conn.commit()

    def arrive_location(self, location_id, location_name, content,
                        now=None, expected_trip=None):
        """到达提交（WORLD-CONTRACT §2）：站定地点、清行程、到达记忆
        在一个事务里提交，避免移动/对话/记忆三方认的位置不一致。
        expected_trip 给定时先核对库里当前行程还是这一趟，不是就
        整体放弃返回 None——防并发入口重复到达、旧 tick 清掉新行程
        （Sol 代码评审 P0）。连接是默认隔离级别：同一 lock 内多条
        DML 只在最后 commit 一次，中途失败整体 rollback。"""
        with self.lock:
            now = now or time.time()
            if expected_trip is not None:
                row = self.conn.execute(
                    "SELECT value FROM state WHERE character_id = ?"
                    " AND key = 'movement'", (self.cid,)).fetchone()
                cur_mv = json.loads(row[0]) if row else None
                if not cur_mv or cur_mv.get("trip_id") != expected_trip:
                    return None
            try:
                for key, value in (("location_id", location_id),
                                   ("location", location_name),
                                   ("movement", None)):
                    self.conn.execute(
                        "INSERT INTO state (character_id, key, value)"
                        " VALUES (?, ?, ?)"
                        " ON CONFLICT(character_id, key) DO UPDATE SET"
                        " value = excluded.value",
                        (self.cid, key,
                         json.dumps(value, ensure_ascii=False)))
                cur = self.conn.execute(
                    "INSERT INTO memories (character_id, content, type,"
                    " importance, keywords, embedding, created_at,"
                    " last_access, meta) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (self.cid, content, "observation", 3, "", None,
                     now, now, json.dumps({}, ensure_ascii=False)))
                self.conn.commit()
                return cur.lastrowid
            except Exception:
                self.conn.rollback()
                raise

    # ---------- 调用记账与行动配额（v3：只记账、只计数，判断归模型） ----------

    def log_usage(self, kind, prompt_chars, reply_chars, now=None):
        with self.lock:
            try:
                self.conn.execute(
                    "INSERT INTO usage (character_id, character_name, kind,"
                    " prompt_chars, reply_chars, created_at)"
                    " VALUES (?, ?, ?, ?, ?, ?)",
                    (self.cid, self.character_name, kind, prompt_chars,
                     reply_chars, now or time.time()))
                self.conn.commit()
            except Exception as e:
                # 记账失败必须回滚：共享连接上留着半截事务，会被后来
                # 无关的写入顺手提交（Sol 评审）。
                self.conn.rollback()
                print(f"[usage] 记账失败已回滚：{e}")

    def usage_since(self, since_ts):
        """since 之后的调用汇总：次数与字符数（给管理页看用量）。"""
        with self.lock:
            row = self.conn.execute(
                "SELECT COUNT(*), COALESCE(SUM(prompt_chars), 0),"
                " COALESCE(SUM(reply_chars), 0) FROM usage"
                " WHERE character_id = ? AND created_at >= ?",
                (self.cid, since_ts)).fetchone()
        return {"calls": row[0], "prompt_chars": row[1],
                "reply_chars": row[2]}

    def action_count(self, activity, date_str):
        counts = self.get_state("action_counts", {})
        return counts.get(date_str, {}).get(activity, 0)

    def bump_action(self, activity, date_str):
        counts = self.get_state("action_counts", {})
        day = counts.setdefault(date_str, {})
        day[activity] = day.get(activity, 0) + 1
        # 只留今天，别让计数在 state 里无限长。
        for d in list(counts):
            if d < date_str:
                del counts[d]
        self.set_state("action_counts", counts)
        return day[activity]

    def try_consume_action(self, activity, date_str, limit):
        """配额原子准入：查余额和占名额在同一把锁里完成，两个入口
        （生活循环、管理页手动）并发也不会双跑（Sol 评审）。
        日期由调用方在准入时定死，结算复用同一天，不跨零点串账。"""
        with self.lock:
            counts = self.get_state("action_counts", {})
            used = counts.get(date_str, {}).get(activity, 0)
            if used >= int(limit):
                return False
            day = counts.setdefault(date_str, {})
            day[activity] = used + 1
            for d in list(counts):
                if d < date_str:
                    del counts[d]
            self.set_state("action_counts", counts)
            return True

    def release_action(self, activity, date_str):
        """准入后事情没办成（如热榜没拉到），把名额退回去。"""
        with self.lock:
            counts = self.get_state("action_counts", {})
            day = counts.get(date_str, {})
            if day.get(activity, 0) > 0:
                day[activity] -= 1
                self.set_state("action_counts", counts)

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
