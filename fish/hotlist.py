"""热榜感知：贴吧热议榜（公开接口，不用登录）。B 站已停用（Tsuki 2026-11-29 拍板：没有小号能登录，改逛贴吧）。"""
import json
import urllib.request

UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36"
        " (KHTML, like Gecko) Chrome/126.0 Safari/537.36"}


def tieba_hot(limit=20):
    req = urllib.request.Request(
        "https://tieba.baidu.com/hottopic/browse/topicList", headers=UA)
    with urllib.request.urlopen(req, timeout=15) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    topics = data.get("data", {}).get("bang_topic", {}).get("topic_list", [])
    items = []
    for t in topics[:limit]:
        items.append({"id": str(t.get("topic_id", "")),
                      "title": t.get("topic_name", ""),
                      "desc": t.get("abstract", "") or t.get("topic_desc", "")})
    return items


def bilibili_popular(limit=20):
    """旧接口，保留备用，默认不再使用。"""
    req = urllib.request.Request(
        f"https://api.bilibili.com/x/web-interface/popular?ps={limit}",
        headers=UA)
    with urllib.request.urlopen(req, timeout=15) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    items = []
    for v in data.get("data", {}).get("list", []):
        items.append({"id": v.get("bvid", ""),
                      "title": v.get("title", ""),
                      "desc": v.get("desc", "")})
    return items
