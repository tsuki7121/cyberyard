# Sol 页面评审：v7 前端（2026-12-01 凌晨）与修复记录

## Sol 指出（8 条）
1. 地点配置与首轮轮询初始化竞态：配置后到时高亮/头像牌要等状态变化才补上。
2. 走完路线后位置与动画各走各的：posAt 已到终点，pickAnim/气泡仍按快照 movement 显示在路上。
3. 每轮重设 serverSkew 会跳步/倒退（传输耗时算进时差、Date.now 校时跳变）。
4. 视频 loadeddata 监听残留，同 key 再触发会重复翻槽；error 清 curKey 后 lastSig 挡重试。
5. 坏配置（缺 path）抛异常杀死 rAF 循环；posAt 返回空时舞台停在旧位。
6. 头像牌移除后 markers 缓存残留，住户回来挂不上。
7. 手机端视频自动播放与头像牌抄近路（记录，真机验收时看）。
8. fetch 挂起会卡死后续轮询。

## 修复
- loadLoc 完成後强制 lastSig 清空并重跑 pollWorld。
- 新增 advanceLocal()：客户端先推演到达，动画/气泡/高亮统一用推演后状态。
- skew 改往返中点估计 + 平滑（大偏差直达、小偏差 0.3 融合），校验有限数。
- swap 进入时自解绑 loadeddata；error 时连 lastSig 一起清。
- posAt 缺折线回退两锚点直线（与后端一致）；frame 先约下一帧再干活并 try/catch。
- 移除头像牌时同步 delete markers。
- pollWorld 的 fetch 加 8 秒 AbortController 超时。
- 第 7 条未改代码：自动播放属性（muted/playsinline/poster）原本齐全；头像牌拐角抄近路等真机验收时再看。
