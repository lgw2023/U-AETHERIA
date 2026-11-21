# 配置参考（设计草案）

配置分为应用级、设备级、角色级、Provider 级和 DSH profile 级。密钥只放系统凭据库。

| 配置域 | 示例 | 权威位置 |
|---|---|---|
| app | locale、theme、startup | 按字段区分本机 UI 偏好与 Host 配置；不得据此授予 UI 领域写入权 |
| host | bind policy、data directory、backup policy | macOS Host |
| device | device name、capabilities、pairing status | Device Registry |
| character | active persona、avatar、outfit、proactive preferences | Core DB |
| provider | provider ID、model ID、endpoint、retention metadata | DSH/Provider config |
| permission | purpose、recipient、scope、expiry、version | Permission Service |
| release | API version、DSH range、asset API | Release manifest |

实际 YAML/JSON 字段、默认值和环境变量前缀待实现前确定。不得把示例密钥写入配置文件或仓库。
