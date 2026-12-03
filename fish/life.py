"""大肥鱼的自主循环：感知 → 记忆 → 反思 → 规划 → 行动。

依据 Generative Agents：反思由重要度累计触发；计划存回记忆流但与
经历隔离；偏好先进候选区，攒够独立信号才有资格进身份卡。
诚实纪律：没真看过的内容不写"看过"；模型失败只记系统状态，
不冒充她说话、不写不存在的记忆。
"""
import json
import re
import threading
import time
from datetime import datetime
from zoneinfo import ZoneInfo

from . import prompts
from .llm import LLMError
from .memes import MemeLib
from .world import World

# v6 房间名 -> v7 地点 ID（WORLD-CONTRACT §4）。阳台在新主图里没有，
# 落院子；鱼缸边与客厅功能最近，落客厅。只迁能唯一对上的。
LEGACY_ROOM_TO_ID = {"客厅": "living_room", "书房": "study",
                     "阳台": "yard", "鱼缸边": "living_room"}

TZ = ZoneInfo("Asia/Shanghai")


def _local(now):
    """她的时间是北京时间，不能用容器本地时间（UTC，差 8 小时）。"""
    return datetime.fromtimestamp(now, TZ)

REFLECT_THRESHOLD_TRIAL = 40  # 试运行值，影子观测后由数据定

# "不接"标记：事件触发评估时，住户可以只回这几个字表示不接话，
# 软件摘掉不落库（与 [[去：…]]、&&表情包&& 同一套标记纪律：
# 只认回复全文等于标记，避免误删正文）。
PASS_MARK = "[[不接]]"

# 世界模型（v3 轻量版）：先用文本区域，3D 小屋以后按这份区域表映射，
# 引擎只给结构化世界状态（/api/world），表现层爱怎么画怎么画。
ROOMS = ("客厅", "书房", "阳台", "鱼缸边")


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
                 meme_root=None, quotas=None, world=None):
        self.db = db
        self.name = db.character_name
        self.llm = llm
        # 世界模块（v7 地图）：None = 还没启用地图移动，走 v6 老逻辑。
        self.world = world
        if self.world is not None \
                and self.db.get_state("location_id") is None:
            legacy = self.db.get_state("location", "客厅")
            lid = LEGACY_ROOM_TO_ID.get(legacy, "living_room")
            self.db.set_state("location_id", lid)
            self.db.set_state(
                "location", self.world.locations[lid]["name"])
        self.hotlist_fetch = hotlist_fetch
        self.now = now_fn
        self.memes = MemeLib(meme_root)
        # 行动配额（每天每种活动最多几次，引擎层裁剪，模型说了不算；
        # Tsuki 的设计）。None 或缺项 = 不限。
        self.quotas = quotas or {}
        # 同一人物的动作串行：生活循环与管理页手动动作共用这把锁，
        # 不许两边同时执行/覆盖同一个计划（Sol 总评审）。
        self.act_lock = threading.RLock()
        # 事件触发评估的串行锁：同一位住户同一时刻只评估一条消息，
        # 正在评估时新递来的机会直接跳过（她正忙着看上一条）。
        self.chat_lock = threading.Lock()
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

    def _chat(self, prompt, kind="chat", temperature=0.7):
        """带用途记账的模型调用（Sol 找问题评审：usage 只分 chat/embed
        看不清 token 花在规划还是聊天）。裸 provider 不认 kind 参数，
        退回普通调用。"""
        try:
            return self.llm.chat(prompt, temperature=temperature, kind=kind)
        except TypeError:
            return self.llm.chat(prompt, temperature=temperature)

    def score_importance(self, content):
        try:
            out = self._chat(
                prompts.SCORE_IMPORTANCE.format(name=self.name,
                                                content=content),
                kind="score", temperature=0)
            m = re.search(r"(10|[1-9])", out)
            return int(m.group(0)) if m else 3
        except LLMError:
            return 3

    def perceive(self, content, type="observation", score=True, meta=None):
        imp = self.score_importance(content) if score else 3
        return self.db.add_memory(
            content, type=type, importance=imp,
            # 不打分的随手记（如挪窝）不值得花一次向量调用（Sol 建议）。
            embedding=self._embed(content) if score else None,
            meta=meta, now=self.now())

    # ---------- 状态推进 ----------

    def tick(self):
        st = self._status()
        now = self.now()
        hours = max(0.0, (now - st["last_tick"]) / 3600.0)
        hour = _local(now).hour
        # 状态不再是匀速计时器（Sol 意见 2026-11-29）：tick 只结算
        # 闲置的缓慢变化，精力/无聊的大头由活动本身消耗与缓解。
        st["energy"] = max(0.0, st["energy"] - 0.01 * hours)
        st["boredom"] = min(1.0, st["boredom"] + 0.06 * hours)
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
            reaction = self._chat(prompts.READ_ITEM.format(
                name=self.name,
                title=item["title"], desc=item.get("desc", "")),
                kind="perceive", temperature=0.7)
        except LLMError as e:
            self._log_error("read", e)
            return None
        # 无聊看内容新不新鲜：先算跟最近看过的标题像不像（必须在
        # 本条落库之前算，不然会跟自己比成"重复"）。
        novel = all(_title_overlap(item["title"], t) < 0.35
                    for t in self._recent_seen_titles())
        mid = self.perceive(
            f"刷到一条《{item['title']}》：{reaction}",
            meta={"source_title": item["title"],
                  "source_id": item.get("id", "")})
        st = self._status()
        st["boredom"] = max(0.0, st["boredom"] - (0.25 if novel else 0.02))
        self._save_status(st)
        return mid

    def _recent_seen_titles(self):
        """最近 6 条观察里出现过的热榜标题（《》里的部分）。"""
        titles = []
        for m in self.db.recent(6, types=("observation",)):
            mm = re.search(r"《(.+?)》", m["content"])
            if mm:
                titles.append(mm.group(1))
        return titles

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
        seen = self._recent_seen_titles()
        items = [it for it in items
                 if all(_title_overlap(it["title"], t) < 0.35
                        for t in seen)]
        if not items:
            self.perceive("刷了一圈热榜，都是看过的了", score=False)
            return []
        identity = self.db.get_identity("preferences", "（还没长出明确喜好）")
        listing = "\n".join(
            f"{i}. {it['title']}" for i, it in enumerate(items))
        try:
            out = self._chat(prompts.PICK_INTERESTING.format(
                name=self.name,
                identity=identity, items=listing), kind="perceive", temperature=0.3)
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
                " WHERE id > ? AND character_id = ?"
                " AND type NOT IN ('plan', 'reflection')",
                (cursor, self.db.cid)).fetchone()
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
            q_out = self._chat(prompts.REFLECT_QUESTIONS.format(
                name=self.name, memories=listing), kind="reflect", temperature=0.5)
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
                i_out = self._chat(prompts.REFLECT_INSIGHTS.format(
                    name=self.name,
                    question=q, memories=listing), kind="reflect", temperature=0.5)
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

    def _root_evidence(self, ids, pool_by_id, depth=0, visited=None):
        """把证据展开到最原始的记忆：证据若本身是反思，就换成那条
        反思的证据，递归到底。防的是同一条原始记忆被反复转述、
        冒充多个独立信号（Sol 评审问题 5）。
        返回 (roots, complete)：遇到环、或深过上限还没展到底，
        complete=False，这条候选的证据算"没确认"，不许拿去凑独立
        信号（Sol 评审 V2 问题 4）。"""
        if visited is None:
            visited = set()
        roots = set()
        complete = True
        for i in ids:
            if i in visited:
                complete = False  # 证据成环，确认不了
                continue
            m = pool_by_id.get(i) or self.db.get_memory(i)
            if not m:
                continue
            meta = m.get("meta") or {}
            if isinstance(meta, str):
                try:
                    meta = json.loads(meta)
                except Exception:
                    meta = {}
            if not isinstance(meta, dict):
                meta = {}
            ev = meta.get("evidence") if m["type"] == "reflection" else None
            if ev:
                if depth >= 10:
                    complete = False  # 链太长，没展到底，不冒充根
                    continue
                sub, ok = self._root_evidence(
                    ev, pool_by_id, depth + 1, visited | {i})
                roots |= sub
                complete = complete and ok
            else:
                roots.add(i)
        return roots, complete

    def _maybe_candidate(self, text, evidence_ids, pool_by_id):
        try:
            out = self._chat(prompts.PREFERENCE_CHECK.format(
                name=self.name, insight=text), kind="preference", temperature=0)
        except LLMError:
            return
        if "是" not in out:
            return
        cands = self.db.get_state("pref_candidates", [])
        today = _local(self.now()).strftime("%Y-%m-%d")
        roots, complete = self._root_evidence(evidence_ids, pool_by_id)
        cands.append({"text": text, "evidence": evidence_ids,
                      "roots": sorted(roots), "roots_complete": complete,
                      "date": today, "status": "pending"})
        self.db.set_state("pref_candidates", cands)

    def eligible_candidates(self):
        """同一偏好在不同日期有独立信号，才够格进身份卡（仍需人确认）。
        独立的定义：两条候选追溯到的原始记忆完全不重叠——同一条
        记忆隔天被重述、或经反思转手，都只算一个信号。证据没展
        到底（成环/链太长）的候选不参与判定；升级前没存 roots 的
        旧候选现算现存（Sol 评审 V2 问题 4、5）。"""
        cands = self.db.get_state("pref_candidates", [])
        changed = False
        for c in cands:
            if "roots" not in c:
                roots, complete = self._root_evidence(c["evidence"], {})
                c["roots"] = sorted(roots)
                c["roots_complete"] = complete
                changed = True
        if changed:
            self.db.set_state("pref_candidates", cands)
        eligible = []
        for i, c in enumerate(cands):
            if c["status"] != "pending" or not c.get("roots_complete"):
                continue
            c_roots = set(c["roots"])
            for j, o in enumerate(cands):
                if i == j or o["status"] != "pending":
                    continue
                if not o.get("roots_complete"):
                    continue
                if o["date"] == c["date"] or not _similar(c["text"],
                                                          o["text"]):
                    continue
                o_roots = set(o["roots"])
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
        # 把今天已用完的活动提前告诉规划器，免得她反复计划刷榜、
        # 又被配额裁成休息、白白无聊（Sol 建议）。
        labels = {"browse": "看热榜", "speak": "主动开口"}
        today = _local(self.now()).strftime("%Y-%m-%d")
        used_up = [labels.get(a, a) for a, lim in self.quotas.items()
                   if self.db.action_count(a, today) >= int(lim)]
        limits = ("、".join(used_up) + "（今天次数已用完，别再安排）"
                  if used_up else "（无）")
        try:
            out = self._chat(prompts.MAKE_PLAN.format(
                name=self.name,
                segment=st.get("segment", "白日"),
                limits=limits,
                place=self.location(),
                places=(self.world.places_brief(self.location_id())
                        if self.world is not None else
                        "这个家有几个地方：客厅、书房、阳台、鱼缸边，"
                        "她可以换地方待着。"),
                state=json.dumps(st, ensure_ascii=False),
                identity=identity,
                open_items=json.dumps(open_items, ensure_ascii=False),
                memories=listing), kind="plan", temperature=0.6)
            plan = _parse_json(out, None)
        except LLMError as e:
            self._log_error("plan", e)
            return None
        if not plan or plan.get("activity") not in (
                "browse", "rest", "think", "speak"):
            return None
        plan["made_at"] = self.now()
        pid = self.db.create_plan(plan, now=self.now())
        return {**plan, "id": pid}

    def act(self):
        with self.act_lock:
            return self._act_inner()

    def _act_inner(self):
        # 还在路上就先赶路：不新做计划、不执行计划，到达后再说。
        if self.world is not None and self.db.get_state("movement"):
            self.tick_movement()
            if self.db.get_state("movement"):
                return "moving"
        plan = self.db.get_state("current_plan")
        if not plan:
            plan = self.make_plan()
            if not plan:
                return None
        # 挂起计划的恢复口径（Sol 代码评审 P1）：因移动挂起的计划
        # 只有真到达目标地点才接着执行；行程被中断/改道、没到成，
        # 计划就此作罢，事实记下来交回她下轮重新打算。
        if self.world is not None and plan.get("move_target"):
            if self.location_id() == plan["move_target"]:
                plan = {k: v for k, v in plan.items()
                        if k != "move_target"}
            else:
                self._note("之前计划要去的地方没去成，计划先算了。")
                if plan.get("id"):
                    self.db.complete_plan(plan["id"])
                else:
                    self.db.set_state("current_plan", None)
                return None
        activity = plan.get("activity")
        st = self._status()
        plan_waits = False  # 因移动而挂起的计划不许被 finally 完成掉
        try:
            # 硬兜底（Sol 意见 2026-11-29）：困意拉满或精力见底时，
            # 不管计划写了什么，先休息——软倾向管平时，极端值不商量。
            if activity != "rest" and (st["sleepiness"] >= 0.85
                                       or st["energy"] <= 0.08):
                self.perceive("实在撑不住了，脑子已经转不动，先休息一下。",
                              score=False)
                activity = "rest"
            # 换地方（v7 先于配额准入，Sol 代码评审 P1：挂起的计划
            # 到达后重进 act 时若先扣配额，会重复扣甚至白扣）。
            place = plan.get("place")
            # 被硬兜底/配额裁成休息的，就别再大老远挪窝了（Sol 建议）。
            forced_rest = (activity == "rest"
                           and plan.get("activity") != "rest")
            if self.world is not None:
                dest = None
                if not forced_rest and place:
                    dest, err = self.world.resolve(place)
                    if dest is None:
                        # 地名解析不出：不猜、不在原地假装执行，
                        # 记事实、计划作罢，交回她下轮纠正。
                        self._note(f"想去{place}，但没走成：{err}")
                        return None
                    if dest != self.location_id():
                        ok, info = self.start_move_to(place)
                        if not ok:
                            self._note(f"想去{place}，但没走成：{info}")
                            return None
                        plan["move_target"] = dest
                        self.db.set_state("current_plan", plan)
                        plan_waits = True
                        return "moving"
                # 做计划期间（LLM 调用耗时）聊天那边可能刚让她
                # 起了另一趟行程：先赶那趟路，本计划挂起等落地。
                if self.db.get_state("movement"):
                    if dest:
                        plan["move_target"] = dest
                        self.db.set_state("current_plan", plan)
                    plan_waits = True
                    return "moving"
            elif (not forced_rest and place in ROOMS
                    and place != self.location()):
                self.db.set_state("location", place)
                self.perceive(f"来到{place}。", score=False)
            # 配额准入：日期在这一刻定死，查余额+占名额一步完成；
            # 没占到就改休息。占到了但没看到有效热榜，执行后退名额。
            browse_date = None
            if activity == "browse" and "browse" in self.quotas:
                browse_date = _local(self.now()).strftime("%Y-%m-%d")
                if not self.db.try_consume_action(
                        "browse", browse_date, self.quotas["browse"]):
                    activity = "rest"
                    browse_date = None
            if activity == "rest":
                st["energy"] = min(1.0, st["energy"] + 0.25)
                st["sleepiness"] = max(0.0, st["sleepiness"] - 0.3)
                st["boredom"] = min(1.0, st["boredom"] + 0.03)
                self._save_status(st)
                return "rested"
            if activity == "browse":
                # 计划里带了 target_id 就续看那一条，否则重新挑。
                try:
                    r = self.perceive_hotlist(
                        target_id=plan.get("target_id"))
                except Exception:
                    # 占了名额却异常退出，名额要退回去（Sol 总评审）。
                    if browse_date:
                        self.db.release_action("browse", browse_date)
                    raise
                if r is None and browse_date:
                    self.db.release_action("browse", browse_date)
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
            # 例外：因移动挂起的计划要留到到达后执行。
            if plan_waits:
                pass
            elif plan.get("id"):
                self.db.complete_plan(plan["id"])
            else:
                self.db.set_state("current_plan", None)

    # ---------- 世界状态（v3） ----------

    def location(self):
        if self.world is not None:
            return self.world.locations[self.location_id()]["name"]
        return self.db.get_state("location", "客厅")

    # ---------- 地图移动（v7，world 启用时） ----------

    def location_id(self):
        lid = self.db.get_state("location_id")
        if lid in (self.world.locations if self.world else {}):
            return lid
        return "living_room"

    @property
    def _move_lock(self):
        # 移动的读—推进—写必须整段串行：act、chat、life_loop、页面
        # 轮询都会推进同一趟行程，分开加锁会重复到达、互相覆盖
        # （Sol 代码评审 P0）。懒初始化，兼容没走 __init__ 的旧实例。
        lk = self.__dict__.get("_move_lock_inst")
        if lk is None:
            lk = self.__dict__["_move_lock_inst"] = threading.RLock()
        return lk

    def _note(self, content):
        """随手记一条事实；记失败不许连累正事（如行程已落库）。"""
        try:
            self.perceive(content, score=False)
        except Exception as e:
            self._log_error("note", e)

    def tick_movement(self):
        """推进当前行程。返回到达的地点 id / "moving" / "interrupted"，
        没有行程返回 None。各入口都调它，前端、对话、记忆三方看到
        的位置一致（单一权威来源）；全程持移动锁。"""
        if self.world is None:
            return None
        with self._move_lock:
            return self._tick_movement_locked()

    def _tick_movement_locked(self):
        mv = self.db.get_state("movement")
        if not mv:
            return None
        now = self.now()
        mv2, _passed = self.world.advance(mv, now)
        if mv2 is None:
            # 走完了：先把到达落账（站定地点以这一刻为准），有改道
            # 单再从到达点续行——不然 location_id 还停在出发地，
            # 位置字段自相矛盾（自测 3 号抓到的）。
            dst = mv["to"]
            name = self.world.locations[dst]["name"]
            got = self.db.arrive_location(
                dst, name, f"来到{name}。", now=now,
                expected_trip=mv["trip_id"])
            if got is None:
                return "moving"  # 别的入口已处理这趟行程
            redirect = mv.get("redirect")
            if redirect and redirect != dst:
                new = self.world.start_trip(dst, redirect, now=now)
                if new is not None:
                    # 续行第一段从理论到达时刻起算，时间不凭空多算。
                    new["seg_started_at"] = (
                        mv["started_at"] + mv["total_seconds"])
                    new["started_at"] = new["seg_started_at"]
                    self.db.set_state("movement", new)
                    return "moving"
                self._note(f"想接着去{self.world.locations[redirect]['name']}"
                           "，但从这儿走不通。")
            return dst
        # 段界改道：走到当前节点时若挂着改道单，在这里换线，
        # 位置不跳（人正好在节点上）。
        redirect = mv2.get("redirect")
        if redirect:
            node = mv2["edge_path"][mv2["seg_index"]]
            if redirect == node:
                name = self.world.locations[node]["name"]
                got = self.db.arrive_location(
                    node, name, f"来到{name}。", now=now,
                    expected_trip=mv["trip_id"])
                return node if got is not None else "moving"
            if redirect != mv2["to"]:
                new = self.world.start_trip(
                    node, redirect, now=mv2["seg_started_at"])
                if new is not None:
                    self.db.set_state("movement", new)
                    return "moving"
                mv2.pop("redirect", None)
                self._note(
                    f"想改道去{self.world.locations[redirect]['name']}"
                    "，但从这儿走不通，先照原路走。")
        if mv2 != mv:
            self.db.set_state("movement", mv2)
        return "moving"

    def start_move_to(self, dest_text):
        """她决定换个地方：解析目的地、起行程。软件不替她改主意，
        解析不了就把原因原样返回，由她决定下一步。
        返回 (True, 地点名) 或 (False, 原因)。全程持移动锁，
        内部 tick 复用同一次推进结果，不重复 advance（Sol P1）。"""
        if self.world is None:
            return False, "还没有地图"
        with self._move_lock:
            self._tick_movement_locked()
            dest, err = self.world.resolve(dest_text)
            if dest is None:
                return False, err
            mv = self.db.get_state("movement")
            name = self.world.locations[dest]["name"]
            if mv:
                if dest == mv["to"]:
                    return True, name
                # 途中改道不立刻换线（会把位置跳回段起点）：挂一张
                # 改道单，走到下个节点时由 tick 换线。
                mv["redirect"] = dest
                self.db.set_state("movement", mv)
                return True, name
            src = self.location_id()
            if dest == src:
                return True, name
            new = self.world.start_trip(src, dest, now=self.now())
            if new is None:
                return False, "走不通"
            self.db.set_state("movement", new)
            self._note(f"起身往{name}去了。")
            return True, name

    def world_state(self):
        """给表现层（聊天页/以后的 3D 小屋）的结构化世界状态：
        谁在哪、在干什么、状态如何。不含私有记忆与反思原文。"""
        st = self._status()
        plan = self.db.get_state("current_plan") or {}
        out = {
            "character": self.db.character_name,
            "location": self.location(),
            "rooms": list(ROOMS),
            "segment": st.get("segment"),
            "status": {k: st.get(k) for k in
                       ("energy", "sleepiness", "boredom", "mood")},
            "activity": plan.get("activity"),
            "doing": plan.get("detail"),
        }
        if self.world is not None:
            # 页面轮询顺带推进的行程，让到达不用等生活循环那一轮。
            # 先推进、再一次性取快照（Sol 代码评审 P2：先取 location
            # 再 tick 会让同一响应混进到达前后的状态）。
            self.tick_movement()
            now = self.now()
            lid = self.location_id()
            mv = self.db.get_state("movement")
            out["location"] = self.world.locations[lid]["name"]
            out["location_id"] = lid
            out["movement"] = mv
            out["position_px"] = list(self.world.position_px(
                mv, lid, now=now))
        return out

    # ---------- 配额与用量（v3） ----------

    def _quota_ok(self, activity):
        limit = self.quotas.get(activity)
        if limit is None:
            return True
        today = _local(self.now()).strftime("%Y-%m-%d")
        return self.db.action_count(activity, today) < int(limit)

    def quota_status(self):
        today = _local(self.now()).strftime("%Y-%m-%d")
        return {a: {"used": self.db.action_count(a, today), "limit": lim}
                for a, lim in self.quotas.items()}

    def usage_today(self):
        lt = _local(self.now())
        midnight = lt.replace(hour=0, minute=0, second=0, microsecond=0)
        return self.db.usage_since(midnight.timestamp())

    def _someone_spoke_recently(self):
        with self.db.lock:
            last = self.db.conn.execute(
                "SELECT created_at FROM messages ORDER BY id DESC LIMIT 1"
            ).fetchone()
        return bool(last and self.now() - last[0] < 1800)

    def try_speak(self):
        today = _local(self.now()).strftime("%Y-%m-%d")
        # 主动开口也走配额（管理页可配 speak，缺省每天 1 次）：
        # 先占名额，哪一步没走通都把名额退回去。
        limit = int(self.quotas.get("speak", 1))
        if not self.db.try_consume_action("speak", today, limit):
            return None
        if self._someone_spoke_recently():
            self.db.release_action("speak", today)
            return None  # 刚有人聊过，让路
        plan = self.db.get_state("current_plan") or {}
        recent = self.db.recent(8, types=("observation", "reflection"))
        listing = "\n".join(m["content"] for m in recent) or "（暂无）"
        try:
            line = self._chat(
                f"你就是{self.name}，刚想主动在聊天室说句话。"
                f"你刚才在忙/想的事：{plan.get('detail', '')}。"
                f"最近的记忆：{listing}。"
                "说一句自然的、像真人随口分享的话，不要提你是AI。"
                "只输出这句话。", kind="speak", temperature=0.8)
        except LLMError as e:
            self._log_error("speak", e)
            self.db.release_action("speak", today)
            return None
        # 落库前再查一次静默窗口：生成期间有人说话了，这句就作废，
        # 别顶着人家的消息硬开口（Sol 评审问题 2 已复现的场景）。
        # 复查和落库抱在同一把锁里，中间插不进新消息（Sol 评审 V2
        # 问题 2：之前两次检查之间仍有竞态窗口）。
        with self.db.lock:
            if self._someone_spoke_recently():
                self.db.release_action("speak", today)
                return None
            self.db.add_message(self.name, line, now=self.now())
        self.perceive(f"我主动在聊天室说：{line}", type="chat")
        return "spoke"

    # ---------- 聊天 ----------

    def chat_reply(self, author, text, incoming_stored=False,
                   allow_pass=False):
        if not incoming_stored:
            self.db.add_message(author, text, now=self.now())
        self.perceive(f"{author}对我说：{text}", type="chat")
        query_vec = self._embed(text)
        recalled = self.db.retrieve(query_vec=query_vec, k=6,
                                    now=self.now())
        memories = "\n".join(m["content"] for m in recalled) or "（暂无）"
        history_rows = self.db.recent_messages(8)
        history = "\n".join(f"{m['author']}：{m['content']}"
                             for m in history_rows)
        identity = f"你叫{self.name}。" + self.db.get_identity(
            "preferences", "")
        plan = self.db.get_state("current_plan") or {}
        catalog = self.memes.catalog_text()
        stickers = ""
        if catalog:
            stickers = ("\n你还有这些表情包，聊到兴头上可以发一个："
                        "想发就在回复的最后单独加上 &&分类名&&，"
                        "不想发就别加。选的分类要和你这句话的内容对得上"
                        "（比如在户外吹风就别发要睡觉的、聊吃食就别发哭的）。\n"
                        + catalog)
        if self.world is not None:
            self.tick_movement()
            position = self.world.describe_position(
                self.location_id(), self.db.get_state("movement"),
                now=self.now())
            position = (
                f"你现在的位置：{position}\n"
                "聊着聊着你要是想换个地方待着，就在回复的最后"
                "单独加上 [[去：地名]]，你的身体会自己走过去。"
                "注意：光在话里说要去、没加这个标记是走不了的，"
                "身体只认标记；不想动就别加。")
        else:
            position = f"你现在在{self.location()}。"
        prompt = prompts.CHAT_REPLY.format(
            name=self.name,
            identity=identity,
            state=json.dumps(self._status(), ensure_ascii=False),
            position=position,
            plan=plan.get("detail", "（暂无）"),
            memories=memories, history=history,
            author=author, text=text,
            stickers=stickers)
        if allow_pass:
            # 事件触发的"看一眼"：允许她明确表示不接（返回 PASS_MARK，
            # 不落库）。同步/@ 路径不给这个选项，行为不变。
            prompt += prompts.CHAT_PASS_SUFFIX
        try:
            reply = self._chat(prompt, kind="chat", temperature=0.8)
        except LLMError as e:
            self._log_error("chat", e)
            return None  # 失败就沉默，不冒充她说话
        if allow_pass and reply.strip() == PASS_MARK:
            return PASS_MARK  # 她选择不接：不落库、不记"我回复了"
        if allow_pass and PASS_MARK in reply:
            # 组合输出（如 "[[不接]] &&开心&&" 或标记混在正文里）：
            # 全文判定仍是唯一的"不接"判据，但这个保留标记绝不能
            # 漏给人看——摘掉后为空就按不接处理（Sol 评审 P2）。
            reply = reply.replace(PASS_MARK, "").strip()
            if not reply:
                return PASS_MARK
        # 移动标记 [[去：地名]]：她自己决定要换地方。可能在回复
        # 末尾，也可能在表情包标记之前（正文 [[去：厨房]] &&开心&&），
        # 两种排列都要摘干净，标记绝不能露给人看；走不通把原因记
        # 下来，她下次开口时就知道（软件不替她改主意，只递事实）。
        if self.world is not None:
            gm = re.search(r"\[\[去[:：]([^\]]+)\]\]\s*$", reply)
            suffix = ""
            if not gm:
                # 移动标记在表情包标记之前：摘移动标记、留表情包尾巴
                gm = re.search(
                    r"\[\[去[:：]([^\]]+)\]\](\s*&&[^&]+&&\s*)$", reply)
                if gm:
                    suffix = gm.group(2)
            if gm:
                dest_text = gm.group(1).strip()
                reply = (reply[:gm.start()] + suffix).strip()
                ok, info = self.start_move_to(dest_text)
                if not ok:
                    self._note(f"想去{dest_text}，但没走成：{info}")
        # 表情包标记 &&分类&&：只认回复末尾的。分类在清单里，就是她
        # 想发表情包——取不到图（包还没传完）也必须把标记摘掉，绝不
        # 能露给人看；分类不在清单里才当正文原样保留（Sol 评审 V2
        # 问题 3 的本意是防误删正文，不是留着标记等人看）。
        m = re.search(r"&&([^&]+)&&\s*$", reply) if catalog else None
        cat = m.group(1).strip() if m else None
        known = cat in self.memes.categories() if cat else False
        ref = self.memes.pick(cat) if known else None
        if m and known:
            reply = reply[:m.start()].strip()
            note = f"（还发了个「{cat}」表情包）" if ref else ""
            if reply:
                self.db.add_message(self.name, reply, now=self.now())
            if ref:
                self.db.add_message(
                    self.name, f"[[sticker:{ref}]]", now=self.now())
            self.perceive(f"我回复{author}：{reply}{note}", type="chat")
            return reply
        self.db.add_message(self.name, reply, now=self.now())
        self.perceive(f"我回复{author}：{reply}", type="chat")
        return reply

    def chat_catchup(self):
        """住户版"看聊天"：跟着自己的生活节律瞄一眼聊天室，有新话、
        值得接就回一句（Tsuki 2026-11-29 定的方向：看聊天框跟节律走，
        不是被 @ 就秒回）。主住户大肥鱼走 /api/send 同步回复，不走这里。
        防刷屏三道闸：只回 1 小时内的话；chat 日配额；住户之间的话，
        自上一条人类消息以来我已接过一次就不再接，等人先开口。
        与事件触发评估（chat_consider）共用一把 chat_lock 串行：
        同一条消息不会被两条路径各评估一遍（Sol 评审 P1）。"""
        with self.chat_lock:
            return self._chat_catchup_inner()

    def _chat_catchup_inner(self):
        last_seen = int(self.db.get_state("last_seen_msg") or 0)
        rows = self.db.messages_after(last_seen, limit=200)
        if not rows:
            return None
        # 无论回不回都推进水位，不重复处理老消息
        self.db.set_state("last_seen_msg", rows[-1]["id"])
        cands = [r for r in rows if r["author"] != self.name
                 and not str(r["content"]).startswith("[[sticker:")]
        if not cands:
            return None
        latest = cands[-1]
        if self.now() - latest["created_at"] > 3600:
            return None
        human_ids = [r["id"] for r in rows
                     if r["author"] in ("Tsuki", "绯")]
        last_human = human_ids[-1] if human_ids else 0
        anchor = int(self.db.get_state("chat_anchor") or 0)
        if latest["author"] not in ("Tsuki", "绯") \
                and anchor and anchor >= last_human:
            return None  # 这轮已经接过住户的话了，等人先说
        today = _local(self.now()).strftime("%Y-%m-%d")
        limit = int(self.quotas.get("chat", 10))
        if not self.db.try_consume_action("chat", today, limit):
            return None
        try:
            reply = self.chat_reply(latest["author"], latest["content"],
                                    incoming_stored=True)
        except Exception as e:
            # chat_reply 内部已吞掉模型错误返回 None；还能抛出来的
            # 只剩库操作异常——名额退回去，别白扣（Sol 多住户评审）。
            self.db.release_action("chat", today)
            self._log_error("catchup", e)
            return None
        if reply is None:
            self.db.release_action("chat", today)
            return None
        self.db.set_state("chat_anchor", last_human or latest["id"])
        return "replied"

    def chat_consider(self, author, text, msg_id):
        """事件触发的"看一眼"（Tsuki 2026-12-03 定的口径）：聊天室是
        公共的，人类刚说的话我本来就能看见；软件按我的状态把"第一眼
        机会"递给我（挑谁由 server._pick_considerer 按无聊值等客观量
        定），接不接话由我本人定——模型可以回 [[不接]]，软件不强制。
        回复目标就是这条人类消息本身，不会被主住户的回复顶掉。
        两道独立的量：consider 日上限数"评估次数"（默认 30，占了
        不退，防连发烧额度）；chat 日配额与 catchup 共用、数"开口
        次数"，真开口才占，"不接"/失败退回。水位推到这条消息、
        锚点单调推到这条：catchup 不重复处理同一条，接/不接/失败
        都不会转头去接主住户的回复形成同轮二次评估。返回
        'replied'/'passed'/None。"""
        if not self.chat_lock.acquire(blocking=False):
            return None  # 正在评估上一条，这条机会让过去
        try:
            # 递机会时看的是旧状态，真轮到评估先复查一遍：已经困到
            # 硬兜底/精力见底/刚躺下休息，就别吵她（Sol 评审）。
            st = self._status() or {}
            if st.get("sleepiness", 0) >= 0.85 \
                    or st.get("energy", 1) <= 0.08:
                return None
            plan = self.db.get_state("current_plan") or {}
            if plan.get("activity") == "rest":
                return None
            # 水位已被 catchup（或更早的一次评估）推过这条：这条话
            # 已经处理过，再评估就是同一句话花两次钱、甚至回两次
            # （Sol 评审）。跳过不扣名额、不调模型。
            if msg_id <= int(self.db.get_state("last_seen_msg") or 0):
                return None
            today = _local(self.now()).strftime("%Y-%m-%d")
            # 评估次数单独设日上限、占了不退（Sol 评审 P1）：不然
            # 人类连发、回回"不接"退掉 chat 名额，评估调用就成了
            # 无上限烧额度。chat 配额只管开口次数，两道量分开。
            eval_limit = int(self.quotas.get("consider", 30))
            if not self.db.try_consume_action("consider", today,
                                              eval_limit):
                return None
            limit = int(self.quotas.get("chat", 10))
            if not self.db.try_consume_action("chat", today, limit):
                return None
            try:
                # 水位推进也在退额 try 里：这几步读写抛异常时名额
                # 要能退回去，不能白扣（Sol 评审）。
                seen = int(self.db.get_state("last_seen_msg") or 0)
                if msg_id > seen:
                    self.db.set_state("last_seen_msg", msg_id)
                reply = self.chat_reply(author, text,
                                        incoming_stored=True,
                                        allow_pass=True)
            except Exception as e:
                # 同 catchup：库操作异常退名额，别白扣（模型错误
                # chat_reply 内部已吞掉返回 None）。锚点也照常
                # 推进：水位已经过了这条，锚点停在原地会让两边
                # 进度不一致（Sol 复核）。
                self.db.release_action("chat", today)
                self._log_error("consider", e)
                self._bump_anchor(msg_id)
                return None
            # 接/不接/失败都算这轮已由我处理：锚点只许前进（并发
            # 评估乱序完成时不许倒退），防 catchup 转头去接主住户
            # 的回复、同轮再评估一次（Sol 评审 P1）。锚点推进走
            # _bump_anchor 自带兜底，抛异常不许连累下面的退名额
            # （Sol 复核）。
            self._bump_anchor(msg_id)
            if reply is None or reply == PASS_MARK:
                # 没接话就不占"开口"名额：评估次数已由上面的
                # consider 日上限单独封顶，不靠 chat 配额重复计费。
                self.db.release_action("chat", today)
                return "passed" if reply == PASS_MARK else None
            return "replied"
        finally:
            self.chat_lock.release()

    def _bump_anchor(self, msg_id):
        """chat_anchor 单调推进：只许向前（并发评估乱序完成不许
        倒退）；自带异常兜底，锚点写失败只记日志，不许把调用方
        后面的退名额/收尾拖下水（Sol 复核）。"""
        try:
            if msg_id > int(self.db.get_state("chat_anchor") or 0):
                self.db.set_state("chat_anchor", msg_id)
        except Exception as e:
            self._log_error("consider-anchor", e)


def _similar(a, b):
    """粗糙的文本相似度：字符二元组重合率。"""
    def grams(s):
        return {s[i:i + 2] for i in range(len(s) - 1)} or {s}
    ga, gb = grams(a), grams(b)
    return len(ga & gb) / max(1, min(len(ga), len(gb))) > 0.45
