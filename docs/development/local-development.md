# Local Development Topology

开发环境建议使用合成 Owner、Character、Actor、Message 和 Perception fixtures。每位开发者使用独立数据目录和 DSH_HOME。Mock DSH 不连接外部模型；Mock Perception 不读取真实屏幕。开发服务默认只监听 loopback。

## Planned modes（M0/D7 建立后）
- contract-only：仅校验 schema/openapi/sql。
- core-mock：Core + SQLite + Mock DSH。
- macos-integrated：Core + DSH test profile + macOS UI。
- ios-simulator：SwiftUI + Mock API。
- paired-device：仅在明确授权测试设备上运行真实配对。
