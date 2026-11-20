# 陪伴 DSH Runtime 运维

DSH 使用独立 DSH_HOME、profile、工作目录、凭据和插件集合。任何情况下不覆盖用户工作 DSH 的配置、插件或数据库。

## 版本固定

每个 Companion 发布清单记录 DSH 兼容版本/commit、SDK profile、插件集合、工具集合和迁移说明。自动更新 DSH 不得先于兼容性验证。

## 健康状态

区分 process_running、sdk_ready、model_configured、provider_reachable、plugin_loaded、tool_available。进程存在不代表模型或插件可用。

## 故障处理

DSH 离线时角色资料仍可读，聊天显示不可用；未知工具结果先查询，不盲目重试。退出时仅停止本安装启动的 DSH 进程。诊断不得导出 API Key、完整私人提示词或工作目录文件。
