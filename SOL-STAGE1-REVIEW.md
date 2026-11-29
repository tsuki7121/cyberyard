按本次读到的工作区评审，包含新增的管理页手动操作入口。

## 必须改

- **配额现在有竞态。** 单独跑生活循环和普通聊天时，聊天只写用量，不写 `action_counts`。但管理页手动逛贴吧在请求线程查额度，再开线程执行，并且能和生活循环重叠。内存库复现 `limit=1` 时跑了两次。并发 `bump_action()` 也复现了两次只记一次。所有逛贴吧入口应共用同一个原子准入点，先占名额，失败按口径释放，网络调用放在 DB 锁外。 [server.py](/home/hatch/workspace/fish-v2/fish/server.py:223) · [db.py](/home/hatch/workspace/fish-v2/fish/db.py:395)
- **检查和扣额用了两个日期。** 北京时间 `23:59:59` 查当天余额，跨零点完成就扣次日额度。内存库复现旧日 `0`、次日 `1`。准入时固定北京时间日期，结算复用。 [life.py](/home/hatch/workspace/fish-v2/fish/life.py:461) · [life.py](/home/hatch/workspace/fish-v2/fish/life.py:519)
- **“成功才计数”的判定前后不一。** 合法空选、目标消失、非法 JSON、编号越界都会计一次，拿到热榜后生成反应失败却计零。应明确成功指「看到有效热榜」还是「完成浏览处理」，用明确结果区分。普通失败走 `finally` 后会清计划，下一轮重新规划。若已扣额但清计划失败，同一计划会重跑再扣，我已模拟复现。结算应按计划 ID 幂等，扣额与计划完成一起提交。 [life.py](/home/hatch/workspace/fish-v2/fish/life.py:191) · [life.py](/home/hatch/workspace/fish-v2/fish/life.py:461) · [life.py](/home/hatch/workspace/fish-v2/fish/life.py:488)
- **`calls` 会把未发出的 embedding 算进去。** 当前本地 provider 和未配置 embedding 的 HTTP provider 都直接返回 `None`，包装层仍记一笔。反过来，provider 抛异常就没有记录，超时请求仍可能已在上游计费。先排除空操作，再把指标明确为「成功返回且已记账的模型调用次数」。 [llm.py](/home/hatch/workspace/fish-v2/fish/llm.py:36) · [llm.py](/home/hatch/workspace/fish-v2/fish/llm.py:72) · [llm.py](/home/hatch/workspace/fish-v2/fish/llm.py:95)
- **人物迁移会卡住旧库启动。** 用仓库的旧库备份复制到内存复现了 `duplicate column name: character_id`。初始化先建出带该列的 `plans` 和 `usage`，迁移随后又对它们加列。迁移应逐表判断，并在一个事务内完成。 [db.py](/home/hatch/workspace/fish-v2/fish/db.py:120)

## 建议改

- **字符数只作文本量指标。** `len()` 统计 Unicode 码点，中英文、表情和不同模型的分词比例会变，还可能漏掉消息封装和推理 token。界面保留「字符数」。需要 token 时优先取 provider 的 `usage`，回退估算时按模型标记 `estimated`。 [run.py](/home/hatch/workspace/fish-v2/run.py:42) · [llm.py](/home/hatch/workspace/fish-v2/fish/llm.py:61)
- **记账失败应回滚并留日志。** 共享 SQLite 连接上，我模拟了 `commit()` 失败，模型仍正常返回，但事务留在连接上，后来被一次无关的状态写入提交。应在锁内回滚失败的记账事务，并保留失败日志。 [db.py](/home/hatch/workspace/fish-v2/fish/db.py:370) · [llm.py](/home/hatch/workspace/fish-v2/fish/llm.py:89)

## 可以不改

- `usage_today` 用的是**北京时间零点**，按记账时间归日，这个口径可以保留。`try_speak` 的 `spoken_days` 可以继续独立计每天一次，当前配额只覆盖 `browse`。 [life.py](/home/hatch/workspace/fish-v2/fish/life.py:531) · [life.py](/home/hatch/workspace/fish-v2/fish/life.py:543)