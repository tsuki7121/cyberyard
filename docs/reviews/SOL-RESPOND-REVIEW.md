# Sol 聊天响应机制评审（2026-12-03，Codex/gpt-6.2-sol）

评审对象：事件触发评估（chat_consider/_pick_considerer/PASS_MARK）+ 舞台尺寸统一标定（heightPx/VISFRAC/FISHFRAC）+ 同批前端细化（消息时间戳、贴底滚动）。

## P0

未发现 P0。

## P1

- **`chat_lock` 没有覆盖 `chat_catchup`，同一住户仍可能重复评估同一条消息。** 人类消息先落库，后台评估要等主住户回复完成才启动。期间 `catchup` 可以先读到人类原话并开始评估。随后 `chat_consider()` 即使读到 `msg_id <= last_seen_msg`，也只跳过水位更新，仍会调用模型。两条路径可能并发开口，各占一个名额。这个条件也会在两条 `/api/send` 乱序完成时出现，较旧的评估结束后还会把 `chat_anchor` 写回旧 ID。去重需要覆盖两条路径，并保证锚点单调推进。 [life.py](/home/hatch/workspace/fish-v2/fish/life.py:998)
- **模型失败后仍可能触发第二次评估。** `reply is None` 会退配额并保留已推进的水位，但只有成功回复和主动不接才更新 `chat_anchor`。主住户回复的 ID 高于人类消息的水位，旧锚点仍给后续 `catchup` 留下了接主住户回复的机会。接受一次失败后跳过原话的取舍时，失败分支也应兑现同一轮对话的去重承诺。 [life.py](/home/hatch/workspace/fish-v2/fish/life.py:1028)
- **额外评估的 token 开销没有硬上限。** 每条人类消息最多创建一个事件评估，`chat_lock` 限制同一住户的事件评估并发数。连续发送消息、每次等上一轮结束，再持续收到 `[[不接]]`，就能持续发起评估，日计数仍可保持为零。退回开口名额的语义成立。要保护独立的百炼额度，还需要对评估次数或实际 token 消耗设独立上限。 [life.py](/home/hatch/workspace/fish-v2/fish/life.py:1010)
- **显式点名大肥鱼也会进入新增的唤起逻辑。** `_at_target()` 可见的返回分支把主住户折叠为 `None`，因此走这个分支的点名会和未点名消息汇合。主住户回复后，下面的 `_pick_considerer()` 会照常选人，违背仅在未点名时唤起的约定。 [server.py](/home/hatch/workspace/fish-v2/fish/server.py:647) · [发送路径](/home/hatch/workspace/fish-v2/fish/server.py:919)

## P2

- **预扣配额后，水位读写异常会耗掉一个名额。** `get_state()`、`int()` 和 `set_state()` 都在负责退款的 `try` 之前。这里抛异常时，外层只会释放锁并记录错误，当天的名额已经扣减，模型调用却还没开始。 [life.py](/home/hatch/workspace/fish-v2/fish/life.py:1013)
- **组合输出可能把 `[[不接]]` 显示给用户。** `[[不接]] &&开心&&` 按约定应当跳过主动不接分支，但后续即使摘掉表情包标记，也没有新增逻辑摘除剩下的 `[[不接]]`。可以保留全文匹配作为主动不接的唯一判据，同时让普通回复的清理覆盖这个保留标记。 [life.py](/home/hatch/workspace/fish-v2/fish/life.py:910)
- **可选的后台唤起会影响主回复的 HTTP 响应。** `_pick_considerer()` 的 SQLite 读取和 `Thread.start()` 都在 `_json()` 前同步执行。读操作等待锁会延长响应，任何一步抛异常都会跳过正常成功响应，此时人类消息和主住户回复可能已经落库。 [server.py](/home/hatch/workspace/fish-v2/fish/server.py:932)
- **发送后强制贴底会被定时轮询抢先消费。** 用户正在翻历史时，定时 `poll()` 可能先追加刚发送的消息及回复并推进 `last`。随后 `poll(true)` 取到空列表，`d.messages.length && stick` 会让这次强制滚动失效。 [server.py](/home/hatch/workspace/fish-v2/fish/server.py:175)
- **实际 diff 的鱼框宽度与旧公式有差异。** 即使容器严格为 16∶9，新旧宽度比也是 `0.89 / FISHFRAC[curKey]`。按表里的值，四种动画会分别加宽约 0.7%、1.0%、0.9% 和 2.9%。共享目标可见身高的换算成立。若旧框宽恒等仍是验收条件，当前这版逐动画标定达不到它。 [server.py](/home/hatch/workspace/fish-v2/fish/server.py:405)

## 通过项

- **先推进水位、模型失败后保留水位，通过。** 把水位理解为「这条原话已尝试交付」，与点名路径的失败语义一致，也符合失败时保持沉默的纪律。失败后的锚点仍需按上面的意见处理。
- **按状态挑选的阈值和扣分，通过。** 困意、精力、休息计划和两项扣分均符合描述，遍历范围是传入的 `residents`。状态、计划和移动分开读，可能跨一次 `tick`，用作近似排序可以接受。SQLite 连接是否支持跨线程访问、读写是否由同一把锁保护，贴出的 diff 只给出注释，无法核实。
- **纯 `[[不接]]` 的判定位置，通过。** 在移动、表情包和回复落库之前匹配，可以确保这次明确拒绝没有这些副作用。
- **`wrapH` 在单帧内懒读、零尺寸时暂留旧宽，通过。** 按题述缓存仅在单帧内复用，容器恢复正尺寸后下一帧会重算。三位住户共用窄屏加成也符合标定目标。
