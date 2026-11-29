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
        """按分类随机取一张，返回引用串 pack/分类/文件名，取不到返回 None。
        分类在清单里但目录还没建/读不了时返回 None，不许抛错打断聊天
        （Sol 评审 V2 问题 7）。"""
        cats = self.categories()
        if category not in cats:
            return None
        pack_name = cats[category][0]
        d = self.packs()[pack_name] / "memes" / category
        try:
            files = [f for f in d.iterdir()
                     if f.suffix.lower() in SUFFIXES]
        except OSError:
            return None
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
