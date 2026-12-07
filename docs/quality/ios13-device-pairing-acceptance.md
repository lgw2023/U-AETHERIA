# IOS-13 设备配对与撤销 · 范围变更记录

2026-12-07 起，U-AETHERIA 正式产品移除基于局域网的设备发现与直连。当前生产配对关闭。产品决定见 [ADR-0023](../decisions/0023-device-pairing-and-local-sync.md)。

## 产品验收与发布准入

正式 Mac 与 iPhone 版本均移除为局域网发现或直连设置的入口、连接引导、服务声明及本地网络权限申请。同一 Wi-Fi、Bonjour 发布、发现、解析、系统权限条目归属及拒绝后再放行，从产品验收与发布清单移除。Mac 本机 Host/Core IPC 与 iPhone 本机预览继续按各自已有契约验收。

## 实验归档

IOS-13 R1 在受控 Mac 和 iPhone 上取得从 `peer_ready` 到 `resolve / matched`、Mac 清理及同次 `peer_released` 的回执。Mac 系统权限开关状态未知。原评审决定为 **C，暂缓生产配对**。历史结果、失败样本、未观察项与原始计划见 [Spike C 归档](../spikes/spike-c-pairing-sync.md)。

[原实施契约与 PAIR-01 至 PAIR-16](https://github.com/lgw2023/U-AETHERIA/blob/7b1ac6f67bfd56d124519fa6006165840497ec3b/docs/quality/ios13-device-pairing-acceptance.md)记录当时的设计基线。历史矩阵已退出当前发布准入。

## 未来配对或同步

若产品再次需要跨设备能力，先明确用户场景、实际连接方式、交换的数据及权限，再为该方案建立验收矩阵。可复用的设计问题包括 Host 与安装身份、显式批准、会话撤销和恢复。同步还需定义缓存、删除传播和冲突处理。新方案单独评审上线。[Issue #236](https://github.com/lgw2023/U-AETHERIA/issues/236)
