"""世界模块：地点图、路网寻路、移动状态机、给模型的空间上下文。

设计依据 PAGE-REDESIGN-PLAN §4/§6 与 WORLD-CONTRACT.md：
- location_id 是身份；格子只是地址；像素坐标只用于绘制。
- 移动状态单一权威：站定地点与途中状态分开存，调用方持久化 movement dict。
- 本模块不碰数据库、不调模型：纯计算，方便单测。
"""
import json
import math
import os
import time
import uuid

_HERE = os.path.dirname(os.path.abspath(__file__))


def load_config(path=None):
    path = path or os.path.join(_HERE, "locations.json")
    with open(path, encoding="utf-8") as f:
        return json.load(f)


class World:
    def __init__(self, cfg):
        self.cfg = cfg
        self.locations = {loc["id"]: loc for loc in cfg["locations"]}
        # 名字/别名 -> 地点 id 集合：重名不覆盖，解析时当歧义交回模型
        # （Sol 代码评审 P2：后写覆盖先写会把人指错地方）。
        self.name_index = {}
        for loc in cfg["locations"]:
            for nm in [loc["name"], *loc.get("aliases", [])]:
                self.name_index.setdefault(nm, set()).add(loc["id"])
        self.adj = {lid: [] for lid in self.locations}
        self.edge_by_pair = {}
        for e in cfg["edges"]:
            self.adj[e["a"]].append((e["b"], e))
            self.adj[e["b"]].append((e["a"], e))
            self.edge_by_pair[(e["a"], e["b"])] = e
            self.edge_by_pair[(e["b"], e["a"])] = e

    # ---------- 目的地解析 ----------
    def resolve(self, text):
        """把模型给的目的地解析成 location_id。
        返回 (id, None) 或 (None, 原因字符串)。歧义/未知不猜。"""
        if not text:
            return None, "没说清要去哪"
        t = text.strip()
        if t in self.locations:
            return t, None
        if t in self.name_index:
            ids = sorted(self.name_index[t])
            if len(ids) == 1:
                return ids[0], None
            names = "、".join(self.locations[i]["name"] for i in ids)
            return None, f"「{t}」有几个地方都叫这个：{names}，得说清是哪个"
        hits = sorted({lid for name, ids in self.name_index.items()
                       for lid in ids if name in t or t in name})
        if len(hits) == 1:
            return hits[0], None
        if len(hits) > 1:
            names = "、".join(self.locations[h]["name"] for h in hits)
            return None, f"有几个地方都对得上：{names}，得说清是哪个"
        grid_hit = self._resolve_grid(t)
        if grid_hit:
            return grid_hit
        return None, f"院里没有叫「{t}」的地方"

    def _resolve_grid(self, t):
        """格子地址 -> 唯一映射的地点。首版从严：落点必须在某地点锚点
        的同一小格内才算命中，否则当作空格不猜。"""
        import re
        m = re.search(r"([A-J])(10|[1-9])-([0-9])([0-9])", t.upper())
        if not m:
            return None
        big = m.group(1) + m.group(2)
        cell = m.group(3) + m.group(4)
        hits = sorted({loc["id"] for loc in self.locations.values()
                       for anch in loc.get("anchors", {}).values()
                       if anch.get("grid") == big
                       and anch.get("cell") == cell})
        if len(hits) == 1:
            return hits[0], None
        if len(hits) > 1:
            names = "、".join(self.locations[h]["name"] for h in hits)
            return None, f"{big}-{cell} 那格有几个地方：{names}，得说清是哪个"
        return None, f"{big}-{cell} 那格是空地，没有能待的地方"

    # ---------- 寻路 ----------
    def route(self, src, dst):
        """Dijkstra：总秒数最少，同秒数边数少。返回 (地点id列表, 总秒数)
        或 None。（Sol 代码评审 P2：原 BFS 只按边数，不兑现秒数优先。）"""
        if src == dst:
            return [src], 0
        import heapq
        best = {src: (0, 0)}  # id -> (秒数, 边数)
        prev = {}
        pq = [(0, 0, src)]
        while pq:
            secs, hops, cur = heapq.heappop(pq)
            if (secs, hops) != best.get(cur):
                continue
            if cur == dst:
                break
            for nxt, e in self.adj.get(cur, []):
                cand = (secs + e["seconds"], hops + 1)
                if nxt not in best or cand < best[nxt]:
                    best[nxt] = cand
                    prev[nxt] = cur
                    heapq.heappush(pq, (cand[0], cand[1], nxt))
        if dst not in best:
            return None
        path = []
        cur = dst
        while cur is not None:
            path.append(cur)
            cur = prev.get(cur)
        path.reverse()
        return path, best[dst][0]

    def edge_seconds(self, a, b):
        return self.edge_by_pair[(a, b)]["seconds"]

    def edge_path_px(self, a, b, map_id="M1"):
        e = self.edge_by_pair[(a, b)]
        pts = e.get("path", {}).get(map_id)
        if pts:
            if a != e["a"]:
                pts = list(reversed(pts))
            return [tuple(p) for p in pts]
        fa = self.locations[a]["anchors"][map_id]["foot"]
        fb = self.locations[b]["anchors"][map_id]["foot"]
        return [tuple(fa), tuple(fb)]

    # ---------- 移动状态机 ----------
    def start_trip(self, src, dst, now=None):
        """生成 movement dict（调用方持久化）。走不通返回 None。"""
        now = time.time() if now is None else now
        r = self.route(src, dst)
        if not r:
            return None
        path, total = r
        if len(path) < 2:
            return None
        return {
            # 带随机后缀：同一秒内重起同路线也不撞号（Sol 评审 P0）。
            "trip_id": f"t-{int(now)}-{uuid.uuid4().hex[:6]}-{src}-{dst}",
            "from": src, "to": dst, "edge_path": path,
            "seg_index": 0,
            "seg_started_at": now,
            "seg_seconds": self.edge_seconds(path[0], path[1]),
            "started_at": now, "total_seconds": total,
        }

    def advance(self, mv, now=None):
        """推进 movement：跨过已走完的路段。
        返回 (movement 或 None, 刚到达的地点id 或 None)。
        movement 为 None 表示已到达终点。"""
        if not mv:
            return None, None
        now = time.time() if now is None else now
        mv = dict(mv)
        arrived_here = None
        while now - mv["seg_started_at"] >= mv["seg_seconds"]:
            seg_end = mv["seg_started_at"] + mv["seg_seconds"]
            nxt = mv["edge_path"][mv["seg_index"] + 1]
            arrived_here = nxt
            if mv["seg_index"] + 2 >= len(mv["edge_path"]):
                return None, mv["to"]
            mv["seg_index"] += 1
            mv["seg_started_at"] = seg_end
            a, b = mv["edge_path"][mv["seg_index"]], mv["edge_path"][mv["seg_index"] + 1]
            mv["seg_seconds"] = self.edge_seconds(a, b)
        return mv, arrived_here

    def position_px(self, mv, standing_loc, now=None, map_id="M1"):
        """当前像素位置（脚底锚点）：站定返回地点锚点，途中按路段折线插值。
        内部先按 now 推进一份副本，调用方传未推进的 movement 也不会画错位。"""
        if not mv:
            return tuple(self.locations[standing_loc]["anchors"][map_id]["foot"])
        now = time.time() if now is None else now
        mv, arrived = self.advance(mv, now)
        if mv is None:
            return tuple(self.locations[arrived]["anchors"][map_id]["foot"])
        a = mv["edge_path"][mv["seg_index"]]
        b = mv["edge_path"][mv["seg_index"] + 1]
        pts = self.edge_path_px(a, b, map_id)
        total_len = sum(math.dist(p, q) for p, q in zip(pts, pts[1:])) or 1.0
        frac = min(1.0, max(0.0, (now - mv["seg_started_at"]) / mv["seg_seconds"]))
        target = total_len * frac
        walked = 0.0
        for p, q in zip(pts, pts[1:]):
            seg = math.dist(p, q)
            if walked + seg >= target:
                r = 0 if seg == 0 else (target - walked) / seg
                return (p[0] + (q[0] - p[0]) * r, p[1] + (q[1] - p[1]) * r)
            walked += seg
        return pts[-1]

    # ---------- 给模型的文字 ----------
    def describe_position(self, standing_loc, mv, now=None):
        """一句话位置描述：站定给地标+出口，途中给进度。"""
        now = time.time() if now is None else now
        if mv:
            mv2, _ = self.advance(mv, now)
            if mv2 is None:
                loc = self.locations[mv["to"]]
                return f"你在{loc['name']}。"
            passed = mv2["edge_path"][mv2["seg_index"]]
            rest = 0.0
            p = mv2["edge_path"]
            rest += mv2["seg_seconds"] - (now - mv2["seg_started_at"])
            for i in range(mv2["seg_index"] + 1, len(p) - 1):
                rest += self.edge_seconds(p[i], p[i + 1])
            dst = self.locations[mv2["to"]]["name"]
            here = self.locations[passed]["name"]
            return f"你正在去{dst}，刚经过{here}，还有约{int(round(rest))}秒。"
        loc = self.locations[standing_loc]
        outs = []
        for nxt, e in self.adj.get(standing_loc, []):
            outs.append(f"去{self.locations[nxt]['name']}约{e['seconds']}秒")
        tail = "；".join(outs[:3])
        return f"你在{loc['name']}（{loc['desc']}）。" + (f"从这里：{tail}。" if tail else "")

    def places_brief(self, from_loc):
        """空间决策轮次才附：主要地点 + 到达时间（从 from_loc 沿路网算）。"""
        lines = []
        for lid, loc in self.locations.items():
            if lid == from_loc:
                continue
            r = self.route(from_loc, lid)
            if r:
                lines.append(f"{loc['name']}（{loc['desc']}，走过去约{r[1]}秒）")
        return "院里的地方：" + "；".join(lines) + "。"
