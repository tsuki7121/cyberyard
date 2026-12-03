# Sol 评审：聊天面板体验 + 形象标定二轮（含 A 轮聊天响应机制复审）2026-12-03

## P1 · 高

1. **定时 `poll()` 和发送后的 `poll(true)` 会重复追加消息，旧消息还可能排到新消息后面。** 两次请求可以同时发出 `after=10`。如果先返回的一批是 11–15，后返回的一批是 11–13，后者仍会逐条追加到 15 后面。`Math.max` 只防止 `last` 倒退，渲染仍会接受已经显示过的 ID。贴底时，界面还会把用户带到这批重复的旧消息上。 [server.py](/home/hatch/workspace/fish-v2/fish/server.py:130)

2. **`chat_consider` 和 `catchup` 可以重复评估同一条人类消息。** 消息先落库，主住户同步调用模型结束后才启动后台评估。这段时间里，`catchup` 可以已经选中甚至处理完该消息。`chat_lock` 只覆盖 `chat_consider`，而 `msg_id <= last_seen_msg` 时也照样调用模型。结果可能是同一位住户对同一句话调用两次模型，甚至回两次。两个并发发送若按 `msg_id` 逆序进入评估，还会让后完成的旧消息无条件把 `chat_anchor` 写回较小的 ID。 [life.py](/home/hatch/workspace/fish-v2/fish/life.py:998) · [server.py](/home/hatch/workspace/fish-v2/fish/server.py:922)

3. **后台评估的日调用量没有被这里的 `chat` 配额封顶。** 模型每次返回 `[[不接]]` 都会退回名额，失败也会退回。住户一直不接时，每条间隔足够的人类消息仍可触发一次模型调用。每条消息一次只限制单条消息的开销。如果 `_chat` 或供应商层没有独立的硬限额，这条路径能在当天开口次数为零时耗尽免费额度。 [life.py](/home/hatch/workspace/fish-v2/fish/life.py:1014)

## P2 · 中

4. **发送后的强制贴底可能完全没执行。** 用户正在翻旧消息时，定时轮询可以在 `/api/send` 等主住户回复期间先追加消息，并按预期保留滚动位置。随后 `poll(true)` 用更新后的 `last` 发请求，拿到空列表，`d.messages.length && stick` 就会跳过滚动。用户发送成功后仍停在旧消息处。 [server.py](/home/hatch/workspace/fish-v2/fish/server.py:174)

5. **`@大肥鱼` 可能被当作非点名消息。** `_at_target` 对主住户显式返回 `None`。如果省略的路由前置代码没有单独拦截这个情况，`@大肥鱼` 就会落入新增的后台评估分支，连带唤起千问或 Kimi，并增加一次模型调用。 [server.py](/home/hatch/workspace/fish-v2/fish/server.py:647)

6. **`_pick_considerer` 的休息判断会随线程交错失效。** 状态、计划和移动记录分开读取，可以来自生活线程更新前后的不同时间点。即使每次 SQLite 读取都加锁，也可能先读到休息前的状态，再用这份结果启动后台评估。`chat_consider` 拿到自己的锁后没有复查，刚进入休息或达到硬兜底线的住户仍可能被唤起。 [server.py](/home/hatch/workspace/fish-v2/fish/server.py:650) · [life.py](/home/hatch/workspace/fish-v2/fish/life.py:1009)

7. **可选的后台评估能让已完成的发送丢掉成功响应。** `_pick_considerer` 的状态读取和 `Thread.start()` 都在请求线程里，执行位置在消息落库、主住户回复之后，写出成功响应之前。任一步抛异常，本分支就走不到成功响应。若用户因此重发，已经入库的消息和回复可能再来一份。 [server.py](/home/hatch/workspace/fish-v2/fish/server.py:922)

8. **配额扣除后有一段异常路径漏退。** `last_seen_msg` 的读取、整数转换和写入都发生在扣额以后、负责退款的 `try` 以前。旧状态值无法转成整数，或 SQLite 读写抛异常时，线程会释放 `chat_lock`，但会留下一次扣额，尽管模型尚未调用。 [life.py](/home/hatch/workspace/fish-v2/fish/life.py:1014)

## P3 · 低

9. **`fmtTime` 对零值、字符串和越界时间的处理不一致。** 数值 `0` 是合法的 epoch 秒，却被当成缺失，字符串 `"0"` 则会显示。空白字符串和 `true` 会被全局 `isFinite` 隐式接受。`1e13` 是有限的秒数，却超出 `Date` 的有效范围，最终会渲染成 `NaN月NaN日 NaN:NaN`。 [server.py](/home/hatch/workspace/fish-v2/fish/server.py:116)

10. **时间标签跨午夜后会过期。** `fmtTime` 只在追加消息时执行。页面跨过午夜，已渲染的昨天消息仍只显示 `HH:MM`，同一天迟到的消息却会带日期。跨年也会遇到这个问题。按当前格式，不同年份的旧消息如果月日和分钟相同，标签也会完全一样。浏览器时区一旦偏离 `Asia/Shanghai`，显示时间和“今天”的边界都会跟着设备时区走。 [server.py](/home/hatch/workspace/fish-v2/fish/server.py:116)

11. **交叉淡入开始时，淡出的鱼也会跟着新动画缩放。** `curKey` 一切换，共用方框就按新动画的比例调整。`walk → tv` 时，仍可见的旧 `walk` 会立刻放大约 **2.20%**，反向切换时旧 `tv` 会缩小约 **2.15%**。帧间误差还能叠加，例如给出的 `sleep` 最高帧即使按自己的系数标定，也比目标高度高约 **4.9%**。 [server.py](/home/hatch/workspace/fish-v2/fish/server.py:405)

12. **公式仿真的 `0.00%` 极差没有覆盖实际像素取整和脚底位置。** 立绘高度取整到像素，并且目标高度变化超过 `1px` 才更新。小尺寸下，三人的实际可见高度仍会有差异。另外，包围盒高度无法反映底部透明留白。如果几段动画的包围盒底边不同，换动画时即使平均可见高度一致，画面里的脚底也会相对地图锚点上下跳。 [server.py](/home/hatch/workspace/fish-v2/fish/server.py:380)
tokens used
17,787
## P1 · 高

1. **定时 `poll()` 和发送后的 `poll(true)` 会重复追加消息，旧消息还可能排到新消息后面。** 两次请求可以同时发出 `after=10`。如果先返回的一批是 11–15，后返回的一批是 11–13，后者仍会逐条追加到 15 后面。`Math.max` 只防止 `last` 倒退，渲染仍会接受已经显示过的 ID。贴底时，界面还会把用户带到这批重复的旧消息上。 [server.py](/home/hatch/workspace/fish-v2/fish/server.py:130)

2. **`chat_consider` 和 `catchup` 可以重复评估同一条人类消息。** 消息先落库，主住户同步调用模型结束后才启动后台评估。这段时间里，`catchup` 可以已经选中甚至处理完该消息。`chat_lock` 只覆盖 `chat_consider`，而 `msg_id <= last_seen_msg` 时也照样调用模型。结果可能是同一位住户对同一句话调用两次模型，甚至回两次。两个并发发送若按 `msg_id` 逆序进入评估，还会让后完成的旧消息无条件把 `chat_anchor` 写回较小的 ID。 [life.py](/home/hatch/workspace/fish-v2/fish/life.py:998) · [server.py](/home/hatch/workspace/fish-v2/fish/server.py:922)

3. **后台评估的日调用量没有被这里的 `chat` 配额封顶。** 模型每次返回 `[[不接]]` 都会退回名额，失败也会退回。住户一直不接时，每条间隔足够的人类消息仍可触发一次模型调用。每条消息一次只限制单条消息的开销。如果 `_chat` 或供应商层没有独立的硬限额，这条路径能在当天开口次数为零时耗尽免费额度。 [life.py](/home/hatch/workspace/fish-v2/fish/life.py:1014)

## P2 · 中

4. **发送后的强制贴底可能完全没执行。** 用户正在翻旧消息时，定时轮询可以在 `/api/send` 等主住户回复期间先追加消息，并按预期保留滚动位置。随后 `poll(true)` 用更新后的 `last` 发请求，拿到空列表，`d.messages.length && stick` 就会跳过滚动。用户发送成功后仍停在旧消息处。 [server.py](/home/hatch/workspace/fish-v2/fish/server.py:174)

5. **`@大肥鱼` 可能被当作非点名消息。** `_at_target` 对主住户显式返回 `None`。如果省略的路由前置代码没有单独拦截这个情况，`@大肥鱼` 就会落入新增的后台评估分支，连带唤起千问或 Kimi，并增加一次模型调用。 [server.py](/home/hatch/workspace/fish-v2/fish/server.py:647)

6. **`_pick_considerer` 的休息判断会随线程交错失效。** 状态、计划和移动记录分开读取，可以来自生活线程更新前后的不同时间点。即使每次 SQLite 读取都加锁，也可能先读到休息前的状态，再用这份结果启动后台评估。`chat_consider` 拿到自己的锁后没有复查，刚进入休息或达到硬兜底线的住户仍可能被唤起。 [server.py](/home/hatch/workspace/fish-v2/fish/server.py:650) · [life.py](/home/hatch/workspace/fish-v2/fish/life.py:1009)

7. **可选的后台评估能让已完成的发送丢掉成功响应。** `_pick_considerer` 的状态读取和 `Thread.start()` 都在请求线程里，执行位置在消息落库、主住户回复之后，写出成功响应之前。任一步抛异常，本分支就走不到成功响应。若用户因此重发，已经入库的消息和回复可能再来一份。 [server.py](/home/hatch/workspace/fish-v2/fish/server.py:922)

8. **配额扣除后有一段异常路径漏退。** `last_seen_msg` 的读取、整数转换和写入都发生在扣额以后、负责退款的 `try` 以前。旧状态值无法转成整数，或 SQLite 读写抛异常时，线程会释放 `chat_lock`，但会留下一次扣额，尽管模型尚未调用。 [life.py](/home/hatch/workspace/fish-v2/fish/life.py:1014)

## P3 · 低

9. **`fmtTime` 对零值、字符串和越界时间的处理不一致。** 数值 `0` 是合法的 epoch 秒，却被当成缺失，字符串 `"0"` 则会显示。空白字符串和 `true` 会被全局 `isFinite` 隐式接受。`1e13` 是有限的秒数，却超出 `Date` 的有效范围，最终会渲染成 `NaN月NaN日 NaN:NaN`。 [server.py](/home/hatch/workspace/fish-v2/fish/server.py:116)

10. **时间标签跨午夜后会过期。** `fmtTime` 只在追加消息时执行。页面跨过午夜，已渲染的昨天消息仍只显示 `HH:MM`，同一天迟到的消息却会带日期。跨年也会遇到这个问题。按当前格式，不同年份的旧消息如果月日和分钟相同，标签也会完全一样。浏览器时区一旦偏离 `Asia/Shanghai`，显示时间和“今天”的边界都会跟着设备时区走。 [server.py](/home/hatch/workspace/fish-v2/fish/server.py:116)

11. **交叉淡入开始时，淡出的鱼也会跟着新动画缩放。** `curKey` 一切换，共用方框就按新动画的比例调整。`walk → tv` 时，仍可见的旧 `walk` 会立刻放大约 **2.20%**，反向切换时旧 `tv` 会缩小约 **2.15%**。帧间误差还能叠加，例如给出的 `sleep` 最高帧即使按自己的系数标定，也比目标高度高约 **4.9%**。 [server.py](/home/hatch/workspace/fish-v2/fish/server.py:405)

12. **公式仿真的 `0.00%` 极差没有覆盖实际像素取整和脚底位置。** 立绘高度取整到像素，并且目标高度变化超过 `1px` 才更新。小尺寸下，三人的实际可见高度仍会有差异。另外，包围盒高度无法反映底部透明留白。如果几段动画的包围盒底边不同，换动画时即使平均可见高度一致，画面里的脚底也会相对地图锚点上下跳。 [server.py](/home/hatch/workspace/fish-v2/fish/server.py:380)
