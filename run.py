#!/usr/bin/env python3
"""《赛博小院》入口。模型、端口、节律都读 config.json：
一个人物一份配置（characters 里按名字取），换模型改配置即可，代码不动。
配置里有几个住户就起几个 FishLife，共用一个库（聊天记录共享、
记忆/状态按人物隔离）。主住户大肥鱼走 /api/send 同步回复并撑
/api/world 与管理页；其余住户各自一条生活线，每轮先瞄一眼聊天室。"""
import json
import os
import threading

from fish.db import FishDB
from fish.hotlist import tieba_hot
from fish.life import FishLife
from fish.llm import CountingProvider, load_provider
from fish.server import life_loop, make_server
from fish.world import World, load_config as load_world_config

BASE = os.path.dirname(os.path.abspath(__file__))
MAIN_CHARACTER = "大肥鱼"


def load_config():
    path = os.environ.get("FISH_CONFIG", os.path.join(BASE, "config.json"))
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def character_cfg(cfg, name):
    raw = dict(cfg["characters"][name])
    env = raw.pop("api_key_env", None)
    if env and not raw.get("api_key"):
        raw["api_key"] = os.environ.get(env, "")
    eenv = raw.pop("embed_api_key_env", None)
    if eenv and not raw.get("embed_api_key"):
        raw["embed_api_key"] = os.environ.get(eenv, "")
    return raw


def build_life(cfg, name, db_path, meme_root):
    raw = cfg["characters"][name]
    db = FishDB(db_path,
                character_id=raw.get("id", name),
                character_name=name)
    llm = CountingProvider(
        load_provider(character_cfg(cfg, name)),
        lambda kind, prompt, reply: db.log_usage(
            kind, len(prompt), len(reply)))
    if raw.get("embed_model"):
        # 把向量签名（接口/模型/维度）记进库：以后换向量模型时，
        # 老向量靠维度守卫自动失效，不会混着算（Sol 部署评审）。
        db.set_state("embed_sig", {
            "base": raw.get("embed_base_url", raw.get("base_url")),
            "model": raw["embed_model"],
            "dimensions": raw.get("embed_dimensions")})
    # 地图移动试点：配置里 world=true 的住户才启用（先只给大肥鱼），
    # 其余住户继续 v6 逻辑，world=None 时 FishLife 行为不变。
    world = None
    if raw.get("world"):
        world = World(load_world_config())
    return FishLife(db, llm, hotlist_fetch=tieba_hot,
                    meme_root=meme_root, quotas=raw.get("quotas"),
                    world=world)


if __name__ == "__main__":
    cfg = load_config()
    server_cfg = cfg.get("server", {})
    os.makedirs(os.path.join(BASE, "data"), exist_ok=True)
    db_path = os.path.join(BASE, "data", "fish.db")
    meme_root = server_cfg.get(
        "meme_root", "/home/hatch/workspace/stickers/packs")
    tick = int(server_cfg.get("tick_secs", 1800))
    lives = {name: build_life(cfg, name, db_path, meme_root)
             for name in cfg["characters"]}
    life = lives[MAIN_CHARACTER]
    for name, lf in lives.items():
        threading.Thread(
            target=life_loop, args=(lf,),
            kwargs={"interval": tick,
                    "catchup": name != MAIN_CHARACTER},
            daemon=True).start()
    port = int(server_cfg.get("port", 8765))
    print(f"赛博小院：http://127.0.0.1:{port}")
    char_raw = cfg["characters"][MAIN_CHARACTER]
    admin_cfg = {
        "config_path": os.environ.get(
            "FISH_CONFIG", os.path.join(BASE, "config.json")),
        "character": MAIN_CHARACTER,
        "model": char_raw.get("model", "?"),
    }
    make_server(life, port=port, admin_cfg=admin_cfg,
                residents={n: lf for n, lf in lives.items()
                           if n != MAIN_CHARACTER},
                all_lives=lives).serve_forever()
