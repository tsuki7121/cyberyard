"""模型层：可换接口。行为逻辑只认 chat() / embed()，不绑任何一家。

- 本地开发：SubprocessProvider 借绯现有的连接脚本调模型（凭据不进本项目）。
- 正式部署：OpenAIHttpProvider 指向 deepseek-v4.1-flash-1017 的接口。
embed() 拿不到向量时返回 None，检索自动降级为新近度+重要度两轴。
"""
import json
import subprocess
import urllib.request


class LLMError(Exception):
    pass


class SubprocessProvider:
    """通过外部脚本调用：script chat <model> <prompt>，输出 JSON。"""

    def __init__(self, script, model):
        self.script = script
        self.model = model

    def chat(self, prompt, temperature=0.7):
        try:
            out = subprocess.run(
                ["python3", self.script, "chat", self.model, prompt],
                capture_output=True, text=True, timeout=300)
            data = json.loads(out.stdout)
            reply = data.get("reply", "")
        except Exception as e:
            raise LLMError(f"subprocess chat failed: {e}")
        if not reply:
            raise LLMError("empty reply")
        return reply

    def embed(self, text):
        return None


class OpenAIHttpProvider:
    """OpenAI 兼容 HTTP 接口，部署时用。"""

    def __init__(self, base_url, api_key, model, embed_model=None,
                 embed_base_url=None, embed_api_key=None,
                 embed_dimensions=None, no_temperature=False):
        self.base = base_url.rstrip("/")
        self.key = api_key
        self.model = model
        # 有的模型不收 temperature 参数（kimi-k3.1-pro 实测：带了直接
        # 400）。配置里标 no_temperature 就整个不发这个字段。
        self.no_temperature = no_temperature
        self.embed_model = embed_model
        # 向量接口可以是另一家（部署实况：聊天走 deepseek，向量走
        # 硅基流动），base 和 key 各走各的。
        self.embed_base = (embed_base_url or base_url).rstrip("/")
        self.embed_key = embed_api_key or api_key
        self.embed_dimensions = embed_dimensions

    def _post(self, path, payload, timeout=300, base=None, key=None):
        req = urllib.request.Request(
            (base or self.base) + path,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json",
                     "Authorization": f"Bearer {key or self.key}"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except Exception as e:
            raise LLMError(f"http failed: {e}")

    def chat(self, prompt, temperature=0.7):
        payload = {
            "model": self.model,
            "messages": [{"role": "user", "content": prompt}],
        }
        if not self.no_temperature:
            payload["temperature"] = temperature
        out = self._post("/chat/completions", payload)
        reply = out["choices"][0]["message"]["content"]
        if not reply:
            raise LLMError("empty reply")
        return reply

    def embed(self, text):
        if not self.embed_model:
            return None
        out = self._post("/embeddings",
                         {"model": self.embed_model, "input": text},
                         timeout=60,
                         base=self.embed_base, key=self.embed_key)
        vec = out["data"][0]["embedding"]
        # 维度对不上就是换错模型/接口了，宁可降级两轴也不许把
        # 错维度的向量存进库里污染检索（Sol 部署评审）。
        if (self.embed_dimensions
                and len(vec) != int(self.embed_dimensions)):
            raise LLMError(
                f"embedding dims {len(vec)} != {self.embed_dimensions}")
        return vec


class CountingProvider:
    """包一层记账：每次调用把字符数报给 sink(kind, prompt, reply)。
    记账失败绝不打断正事（Tsuki 的原则：软件只记账，不做判断）。"""

    def __init__(self, inner, sink):
        self.inner = inner
        self.sink = sink

    def _report(self, kind, prompt, reply):
        try:
            self.sink(kind, prompt, reply)
        except Exception:
            pass

    def chat(self, prompt, temperature=0.7, kind="chat"):
        reply = self.inner.chat(prompt, temperature=temperature)
        self._report(kind, prompt, reply)
        return reply

    def embed(self, text):
        vec = self.inner.embed(text)
        # 没配 embedding 的 provider 直接返回 None、根本没发请求，
        # 这种空操作不记账，免得 calls 虚高（Sol 评审）。
        if vec is not None:
            self._report("embed", text, "")
        return vec


def load_provider(cfg):
    kind = cfg.get("kind")
    if kind == "subprocess":
        return SubprocessProvider(cfg["script"], cfg["model"])
    if kind == "openai_http":
        return OpenAIHttpProvider(
            cfg["base_url"], cfg["api_key"], cfg["model"],
            cfg.get("embed_model"), cfg.get("embed_base_url"),
            cfg.get("embed_api_key"), cfg.get("embed_dimensions"),
            cfg.get("no_temperature", False))
    raise LLMError(f"unknown provider kind: {kind}")
