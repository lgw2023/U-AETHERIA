# Spike C：Mac-iPhone 配对与本地同步

## IOS-13 局域网探针归档 · 2026-12-07

在同一 Wi-Fi 上，测试 iPhone 于北京时间 10:07:57.906 取得 `peer_ready`。10:08:06，原签名 Mac R1 通过正常菜单在 `en1` 取得 `resolve / matched` 并完成清理。10:08:16.959，iPhone 停止同次发布，取得 `peer_released`（`user_stop`，`was_ready=true`）。首轮两端处于不同 Wi-Fi，Mac 记录为 `browse / not_observed`。测试后已恢复原网络。

Mac 首次权限提示、系统开关唯一归属及单 App 拒绝后再放行均未获证。活动期退出及 helper 清理有独立回执。历史生产配对准入结论为 **C，暂缓**。2026-12-07 产品范围变更结束局域网验收；以上观察与未观察项一并存档。原始证据留在 Mac SSD。

| 脱敏证据 | SHA-256 |
| --- | --- |
| [R1 跨设备回执（2,310 字节）](https://drive.google.com/file/d/1Xfy4rPDXWid7H2iXx6WqWIdCkpc8_T_U/view) | `7cae271cf5f327a7379535995e2f31d8e859f4e2d696be6e98e8d81effda9d89` |
| [R1 活动期退出回执](https://drive.google.com/file/d/1LCTYaZm6-hWww3xa8KPvUX_vmJoW3ZGo/view) | `779d14becb4933e48ed7c7dda13d2e9ac1ec30a43bfa45a80f0d7b9db6012d2c` |
| [3ddd601 安全评审交接](https://drive.google.com/file/d/1jkHn6NsV0j4xzsIwLfLOLY4cBFe2BKIg/view) | `fe0f8946c8e3c2704d32dbe451e949a15ba90f19e688ac96e04730e9d8c63d60` |

## 原始 Spike 计划

下列内容保留立项时的测试设想。已取得的结果以相应回执为准。

**目标：** 验证设备身份、显式配对、加密连接、撤销、离线缓存和事件游标。

## 关联项

ADR-0015、0021、0022、0023；DEV-001；NFR-008。

## 最小范围

Mac Host 提供短期配对挑战；iPhone 扫码后由 Mac 显式批准；建立认证连接；同步角色摘要和合成事件；断网后保存本地草稿；恢复连接后保留未发送草稿，由用户明确发送；用户已经提交且获准离线排队的命令才按原 request ID 幂等恢复。

## 测试矩阵

1. 配对码过期、重复兑换、猜测速率限制和错误 Host 身份。
2. TLS/主机身份验证、Keychain 保存、凭据轮换。
3. Mac 睡眠、局域网切换、IP 变化、断网和重连。
4. cursor 重复、跳跃、回退、事件乱序和未知 schema。
5. 缓存事务失败时 cursor 不前进。
6. 未发送草稿不自动发送；已提交的获准离线命令重复请求、权限变化和版本冲突。
7. 设备撤销时在线拒绝；离线客户端下次连接时清除缓存。
8. Mac 重装/Host instance ID 变化后的重新配对和全量快照。
9. 多客户端是否支持由产品决策明确；未确认前只验证单 iPhone 配对路径。

## 证据

记录网络拓扑、证书/密钥方案、配对状态转换、API/WS traces、cursor、缓存数据库、Keychain 行为和安全负向测试。

## 退出条件

- 未配对设备无法读取角色数据。
- 撤销后服务端立即拒绝后续请求。
- cursor 只在缓存事务提交后推进。
- 离线草稿不会被误报为权威保存。
- 给出密钥生命周期与离线撤销限制说明，并更新 ADR-0015/0023。
