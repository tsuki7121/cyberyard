"""赛博小院的门房：公网只开这两道门，凭口令进。

小院本体只听 127.0.0.1:8765。门房分两个进程（Tsuki 定的端口，
都是阿里云防火墙早就放行的口子，不新开端口）：
  gate.py chat  38625 —— 聊天室和接口，唯独不放 /admin
  gate.py admin 49736 —— 只放 /admin（管理页和它的配额提交）
请求必须带对的口令：?k=口令 命中后种 cookie 并跳回干净地址；
之后靠 cookie 通行。其他请求一律 403。
口令从同目录 gate_token.txt 读（600 权限），换口令改文件重启即可。
"""
import http.client
import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

BASE = os.path.dirname(os.path.abspath(__file__))
with open(os.path.join(BASE, "gate_token.txt"), encoding="utf-8") as f:
    TOKEN = f.read().strip()
BACKEND = ("127.0.0.1", 8765)
MODE = sys.argv[1] if len(sys.argv) > 1 else "chat"
PORT = int(sys.argv[2]) if len(sys.argv) > 2 else 38625


def path_allowed(path):
    if MODE == "admin":
        return path == "/admin" or path.startswith("/admin/")
    return not (path == "/admin" or path.startswith("/admin/"))


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def _authed(self):
        cookie = self.headers.get("Cookie", "")
        return f"yard_key={TOKEN}" in cookie

    def _handle(self):
        parsed = urlparse(self.path)
        if not path_allowed(parsed.path):
            body = "这道门不通。".encode("utf-8")
            self.send_response(404)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        qs = parse_qs(parsed.query)
        if qs.get("k", [""])[0] == TOKEN:
            self.send_response(302)
            self.send_header(
                "Set-Cookie",
                f"yard_key={TOKEN}; Path=/; Max-Age=31536000; HttpOnly")
            self.send_header("Location", parsed.path or "/")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if not self._authed():
            body = ("小院门房：没有口令不能进。"
                    "请用带口令的完整链接打开。").encode("utf-8")
            self.send_response(403)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        length = int(self.headers.get("Content-Length", 0) or 0)
        body = self.rfile.read(length) if length > 0 else None
        headers = {k: v for k, v in self.headers.items()
                   if k.lower() not in ("host", "cookie", "connection")}
        conn = http.client.HTTPConnection(*BACKEND, timeout=300)
        try:
            conn.request(self.command, self.path, body=body,
                         headers=headers)
            resp = conn.getresponse()
            data = resp.read()
            self.send_response(resp.status)
            for k, v in resp.getheaders():
                if k.lower() not in ("connection", "transfer-encoding",
                                     "content-length"):
                    self.send_header(k, v)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        except Exception:
            body = "小院暂时没应答，稍后再试。".encode("utf-8")
            self.send_response(502)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        finally:
            conn.close()

    do_GET = _handle
    do_POST = _handle


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
