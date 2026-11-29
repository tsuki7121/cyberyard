# 大肥鱼 v2 上服务器部署方案（绯拟，待 Sol 评审）

## 环境
- 目标机：阿里云 Ubuntu 24.04，2 核 / 约 1.6–2G 内存 / 40G 盘，用户即将重置系统，一张白纸。
- 软件：Python 3 标准库零依赖 + SQLite(WAL)，单进程（含 HTTP 服务+生活循环线程），目标常驻 ≤300MB。
- 数据：全新开始，种子只有「你叫大肥鱼」；表情包两包 602M 已在绯电脑，部署时随代码带上。

## 绯的方案
1. **托管**：systemd unit（Restart=always、MemoryMax=512M、日志走 journald 限额），开机自启；不再用 Docker（旧栈 NapCat+AstrBot 随重置弃掉）。
2. **模型接入**：从 salvage 的 cmd_config.json 取 deepseek-v4.1-flash-1017 的 OpenAI 兼容接口（discovery-api.intern-ai.org.cn/v1）与 key，写进服务器本地 env 文件（600 权限，不进 Git）。llm.py 已是可换接口，换 provider 配置即可。fallback 暂不接。
3. **Embedding**：强制远程 API（同一接口源若有 embedding 模型就用它，没有就另找免费/便宜的远程口）；向量存 SQLite BLOB，记忆量级小（千级）时全表扫描可接受，db 层预留维度标记与整库重嵌入口（Sol V1 问题 6 的欠账在这步还）。
4. **聊天室访问**：先只走 Tailscale 私网（服务器与 Tsuki 的设备组网），HTTP 绑 tailnet 地址；服务端仍做基本校验：进房口令（共享密钥 cookie）、请求体上限 64KB、/stickers 只读且防目录穿越。公网开放以后再议。
5. **绯的住户接口**：绯经 HTTP API 以住户身份收发消息（现有 /api/send、/api/messages 够用），有人说话时由服务器侧无法主动通知绯——先用绯这边轮询/被用户唤起的方式，不做推送。
6. **中转站小代理**：服务器重置后重建 ~/server_proxy.py + xuseny.key（600），改用 systemd 托管（上次是 nohup）；绯电脑侧 SSH 隧道与小桥不动。
7. **顺序**：重置→开 SSH 门（加绯公钥）→装 Python 环境与 Tailscale→传代码与表情包→先用真实 deepseek 配置在服务器联调聊天/记忆/反思→systemd 托管→GitHub 建仓只传鱼代码（key、salvage、数据库不进仓，.gitignore 先写好）。
8. **回滚**：部署失败不影响绯电脑上的本地版（一直能跑）；服务器可重置重来。

## 想请 Sol 挑的
- 1.6G 内存上单进程 Python+SQLite 的风险点（WAL、连接、线程）有没有坑？
- Tailscale 私网 + 口令够不够，还是有更合适的轻量做法？
- embedding 远程化后，检索三轴的归一化/权重在向量相关度加入后要不要调整？
- 部署顺序与联调清单有没有漏项？
