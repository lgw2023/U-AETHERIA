# iOS Memories

**Feature IDs:** MEM-001、MEM-002；只消费 Mac 的获准投影，提取/权威提交在 Core。

## 目的
查看 Mac 已同步的记忆和共同经历，发起纠正/遗忘命令。

## 范围
首版以浏览、查看来源和提交命令为主。复杂人格版本编辑和大规模批量管理优先在 macOS 完成。

## 离线
仅展示允许缓存的内容及同步时间。纠正/遗忘命令可否离线排队由权限和冲突策略决定；默认优先在线提交。离线草稿必须标 pending_local，排队资格见 [OD-026](../../implementation/open-decisions.md#od-026)；重连不自动把未提交草稿发送为命令。

## 数据
Cached Memory Projection、Evidence Summary、Persona Version Summary；原始截图/录音不默认缓存。业务操作与 API 缺口沿用 [Memory Center](memory-center.md)，不能在移动端重新定义 Forget/Delete 或清理完成状态。
