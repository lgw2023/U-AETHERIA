# Mock DSH and Perception

**状态：未来测试替身规格，尚非可运行服务清单。**

## Mock DSH
提供可复现 fixture：流式回复、工具开始/成功/失败/unknown、取消确认、Provider timeout、重复回执、迟到 delta。测试使用固定响应，不请求真实模型。

## Mock Perception
提供 window_changed、idle_started、idle_ended、screen_capture_requested、permission_revoked、expired_observation 等合成事件。默认不调用系统捕获 API。

## Determinism
固定 clock、随机种子和事件顺序；测试可注入网络断开、进程崩溃、DB busy 和重复消息。
