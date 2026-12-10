**小流量下，1.6 GB 可以保留单进程 Python + SQLite/WAL。当前版本上线前要补齐访问控制、请求并发上限和数据库失败回滚。** 以下基于方案和现有代码，目标机与真实 API 尚未联调。

## 必须改

- **把私网访问和发言身份一起落实。** 当前入口只绑 `127.0.0.1`，聊天室没有认证，`/api/send` 接受客户端传来的 `author`。建议保留回环监听，用 **Tailscale Serve 提供私网 HTTPS**，用 tailnet Grants 只放行 Tsuki 和绯所需的端口，云安全组关闭公网聊天室端口。Tsuki 用服务端会话、绯用独立 API token，服务端据此决定作者。会话 cookie 用 `Secure`、`HttpOnly`、`SameSite`，并统一保护消息、状态和表情包接口。若选直绑 tailnet IP，冷启动要验证地址就绪后才能绑定。 [启动入口](/home/hatch/workspace/fish-v2/run.py:22) · [聊天室接口](/home/hatch/workspace/fish-v2/fish/server.py:89)
- **先限制请求和上游调用。** 当前 `ThreadingHTTPServer` 没有应用层并发上限，发送接口直接按 `Content-Length` 读，单次发言还串行调用多次模型。读取前执行 64 KB 上限，另设正文长度、连接读取超时、HTTP 接入上限和独立的模型并发上限。上游设整轮截止时间，过载时尽快返回，给拉消息留余量。现有模型失败会返回 `ok: true`、回复为空，联调时要能区分「消息已收」与「鱼回复失败」，避免绯重试写入重复消息。 [发送接口](/home/hatch/workspace/fish-v2/fish/server.py:133) · [聊天调用链](/home/hatch/workspace/fish-v2/fish/life.py:522)
- **共享 SQLite 连接可以保留，但写失败必须回滚。** `check_same_thread=False` 只取消线程检查。继续用同一把锁覆盖连接和游标操作，复合写入用短事务，异常时在释放锁前 `rollback`。远程调用留在锁外。当前检索在锁内把整表读进内存、算余弦、排序，再更新 `last_access`，会一起堵住轮询和写入。按需取列，在锁外评分，再短事务批量更新时间。 [连接管理](/home/hatch/workspace/fish-v2/fish/db.py:87) · [检索实现](/home/hatch/workspace/fish-v2/fish/db.py:132)
- **从第一条向量起记录模型和维度。** 当前 `cosine()` 用 `zip`，维度不同会静默截断点积。查询和写入都校验维度、有限值和非零范数，并记录供应商、模型及版本或配置。同维度换模型也要重嵌。千级库可在维护窗口暂停新增记忆，分批生成到影子表，支持断点续跑，核对覆盖率后原子切换向量与模型配置，保留旧版本供回滚。启动时先验证真实 `/embeddings` 可用，运行中临时故障可降级为两轴并记录待补数据。 [向量实现](/home/hatch/workspace/fish-v2/fish/db.py:69) · [模型接入](/home/hatch/workspace/fish-v2/fish/llm.py:40)
- **重置前验证恢复材料，首轮联调用正式 unit。** 先确认旧机代理脚本、凭据和隧道配置可恢复。重置后验证新 SSH 主机指纹和公钥，收紧安全组，再配置 Tailscale、专用低权限用户、持久数据目录和 `600` 凭据文件。现有入口还硬编码了开发机的模型脚本，须先改成读取部署配置。补头代理用独立 unit，随 SSH 隧道使用时只监听回环。收首批真实聊天前做一次 SQLite 在线备份和恢复演练，备份放到机器外。Git 首次提交前核对暂存清单。 [启动入口](/home/hatch/workspace/fish-v2/run.py:14) · [部署方案](/home/hatch/workspace/fish-v2/DEPLOY-PLAN.md:9)

## 建议改

- **首版保留 `2/2/3`，先解决归一化。** 候选集内 min-max 会把很小的余弦差拉满 3 分，也会随候选集变化重排。新近度直接用已在 `[0,1]` 的衰减值，重要度按固定的 1–10 标尺映射，相关度先用真实中文聊天样本校准固定映射。缺向量单独处理，查询向量失败时整次走两轴。用「刚发生」「旧但高度相关」「都不相关」三组样本验 Top-K，再决定是否调权重。顺手观察 `last_access` 是否让常被召回的旧记忆持续占位。 [打分逻辑](/home/hatch/workspace/fish-v2/fish/db.py:151)
- **监控 WAL 和整机内存。** 自动 checkpoint 是触发阈值，长读事务可能阻碍回收，`-wal` 没有这个大小上限。避免跨网络持有读事务，观察 WAL 大小、checkpoint 进度和 `SQLITE_BUSY`，有维护连接时设有限等待。`MemoryMax=512M` 是最后防线，联调同时看应用 cgroup 峰值、整机余量和 OOM 记录，给重启加间隔。在线备份用 SQLite backup API，避免直接复制运行中的单个 `.db`。
- **602 MB 主要是磁盘和传输，当前整图读取会把并发下载变成内存峰值。** 表情包独立上传校验，目录给服务只读权限，响应分块发送并加缓存。保留现有路径解析后的根目录校验，补图片后缀白名单。40 GB 足够起步，解包前检查归档、展开目录、临时文件、备份和日志的合计占用，同时看 `df -h`、`df -i`。 [图片响应](/home/hatch/workspace/fish-v2/fish/server.py:106) · [路径解析](/home/hatch/workspace/fish-v2/fish/memes.py:73)
- **联调覆盖故障和重启。** 在目标机验证真实聊天与 embedding、种子只初始化一次、反思和计划能落库、绯按消息 ID 续拉、两端同时发言时仍能轮询。再验证上游超时或限流、未授权访问被拒、机器重启后私网入口和代理恢复。生活循环首轮默认等 30 分钟，验收时可临时缩短间隔。 [生活循环](/home/hatch/workspace/fish-v2/fish/server.py:154)

## 可以不改

- 保留 systemd、单进程、SQLite/WAL、BLOB 向量和千级数据全表扫描。按实测检索耗时决定何时需要向量索引。
- 保留绯的轮询和暂不接备用聊天模型。Tailscale 的授权可以承担进房门禁，额外共享口令可选，发言身份仍由服务端确定。