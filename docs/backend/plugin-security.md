# Plugin Security

## Trust levels
Official bundled extension、user-installed extension、remote MCP/tool provider、asset-only package 必须区分。Asset-only 包不得执行代码。

## Permission manifest
每个插件声明 capability、data scopes、network access、filesystem access、other-character access、side effects、external provider、retention 和 version compatibility。

## Enforcement
Core 在每次调用时执行授权，不只在安装时检查。高影响工具要求用户确认；撤权时取消后续调用并隔离未知状态。第三方扩展不在 Core 进程内以完全信任方式加载；具体沙箱/子进程方案待安全 Spike。

## Lifecycle
安装、审核、授权、加载、升级、禁用、卸载、撤权均有状态和回执。卸载不删除已经形成的标准历史事件，但可以按用户要求清除扩展私有数据。
