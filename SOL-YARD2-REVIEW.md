# Sol 院子页面 v2 评审（2026-11-30 00:31，Codex 桥）

1. 双 video 竞态：快速连换 key 时同一备用 video 上多个 loadeddata 监听
   都能过 curKey 检查，curVid 翻转两次指回隐藏的 video；curKey 在加载
   成功前就更新，加载失败会卡住且同 key 不再重试；旧 video 只改透明
   度仍在解码耗电。交叉淡入中段两层半透明会透出 25% 底色（可接受）。
2. sig 带 key 足以让 walk 到期切回；但 lastSig 在 DOM 更新前就写入，
   更新中途抛错会留下半更新页面且不再重试。
3. filter 逻辑成立：舞台在当前房间、.here 时 filter:none；但刚搬进
   新房间时视频会随房间 .4s 从压暗过渡到原色（可接受）。若 location
   找不到对应房间，全部房间失 .here、舞台留在旧房被压暗（要防）。
4. 其他：.ricon 图标只隐藏不恢复，走一圈全消失（评审稿里选择器
   `.room.ricon` 是我贴评审时缩写写错，文件里是 `.room .ricon` 没
   问题，图标不恢复是真问题）；气泡在 sig 变化时就重播 pop，文字没
   变也会弹；setInterval 不等上次请求完成，旧响应晚到会回滚状态；
   fetch 对 4xx/5xx 不抛错，错误体可能被当正常数据解析。

## 修复（绯，2026-11-30）
- setAnim：备用 video 的待用 loadeddata 监听先摘再挂（存 el._h）；
  swap 成功后 pause 旧 video；next 报错且仍是当前 key 时清 curKey
  允许下轮重试。
- pollWorld：加在途守卫防重叠；r.ok 检查，错误响应走 catch 显示
  重连中；先确认房间存在再动 DOM；lastSig 改到全部更新成功后才写；
  挪舞台时恢复其他房间图标显示；气泡文字真变了才换字+弹 pop。
