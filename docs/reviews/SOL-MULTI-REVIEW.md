# Sol 多住户评审（2026-11-30 02:47，Codex/gpt-6.2-sol）

评审对象：多住户改造（prompts {name} 化、chat_catchup、run.py 多 life、llm no_temperature、db busy_timeout）。

## P0 住户隔离（核对后：已满足）
state/identity 查询都带 character_id（v3 已落实），配额 action_counts 存在人物自己的 state 行里，try_consume_action 在实例锁内原子准入。不用改。

## P1
1. anchor 挡不住一次人类发言引发多条跟帖——**按设计接受**：Tsuki 明确要住户互动；每住户每轮（一条人类消息）至多接一次住户的话，chat 日配额 10 封顶。人类发不了贴纸消息，last_human 被贴纸污染的场景不存在。
2. 游标先提交、故障永久跳过——**按设计接受**：只回应最新消息的策略；若改成失败不推进游标，chat_reply 里 perceive 先行会造成重复记忆。取舍已明确。
3. 扣额后抛异常漏退——**已修**：chat_catchup 里 chat_reply 外包 try/except，异常退名额并记日志。
4. 配额竞争——核对后已满足（同上 P0）。

## P2
1. 生成期间新消息留下轮——messages_after 按 id ASC，新消息 id 更大，下轮可见；服务器历史消息少，新住户 200 条/轮的扫描无实际影响。接受。
2. lock_free_tick——旧 run.py 本就没传，无回归；MAIN_CHARACTER 两份配置都有。接受。
