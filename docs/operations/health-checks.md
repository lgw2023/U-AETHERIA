# 健康检查与状态诊断

| Component | 状态 | 检查内容 |
|---|---|---|
| Desktop Shell | ready/degraded | Host supervisor、窗口、IPC（Electron 候选中含 Main）|
| Companion Core | ready/degraded/offline | API、数据库、任务队列 |
| SQLite | ready/readonly/error | schema、WAL、foreign_key_check |
| DSH | running/ready/model_unconfigured/error | profile、SDK、模型和工具 |
| Perception | available/not_authorized/unsupported/error | 每项 OS capability |
| Avatar | ready/degraded/missing_assets | 模型加载和资源版本 |
| Pairing API | listening/paired/offline | listener、证书、配对设备 |
| iPhone | online/offline/stale_cache | 最近 cursor、缓存时间、凭据状态 |

总体状态不能用一个简单绿灯覆盖局部故障。UI 显示最后成功时间和受影响能力。
