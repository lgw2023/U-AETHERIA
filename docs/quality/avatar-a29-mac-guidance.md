# AVA-A29 · Mac 配置与记忆使用引导

开发基线为 `d2b1b45b6f445039cd697c096a14fb1455795a89`。本轮沿用快捷聊天的创建回执、服务的离线核对和应用、记忆的准确版本用途授权。A28 历史结果及各次原受测 SHA 见 [A28 验收记录](avatar-a28-memory-relevance-acceptance.md)。

## 本机复验

在 macOS 登录会话下使用项目 Python 3.12 和已锁定的本地 DSH。输出路径须为仓库外的新目录。脚本创建独立 Host、Core、Renderer 资料和本机 Messages 接收器，渲染素材为合成图像。默认连续常驻 1800 秒。`--seconds 0` 可单跑功能路径。

```sh
export PYTHONPATH="$PWD:$PWD/spikes/avatar:$PWD/spikes/avatar/pet"
python3 -B spikes/avatar/pet/mac_guidance_acceptance.py --dsh "$DSH" --output "$QA_OUTPUT"
```

| 操作 | 核对依据 |
| --- | --- |
| 从空资料创建角色、设置服务、开始会话，再点发送 | 原生引导、实际绑定、Messages POST 计数 |
| 保存草稿后退出，重开、核对、编辑、再核对并应用 | 恢复的模型、当前应用的模型、应用按钮状态及服务 revision |
| 新建成功后丢弃第一份回执，点「继续新建」 | 两次请求使用同一 request_key、同一会话 ID，数据库只增加一行 |
| 接受模型辅助候选，查看、核对、取消和确认用途 | 候选指向的 ID、版本、授权表、实际 POST 正文和该回合的 Manifest |
| 从另一连接纠正、改变服务 revision，切换角色和 Core，关闭再重开 | 过期入口、当前版本提示、用途核对失效、聊天草稿及绑定 |
| 常驻后退出 | 单调时钟、起止时间、CPU、RSS、请求计数、进程退出和剩余计时器 |

每次运行的脱敏文字回执在 `summary.json`，三个 PNG 为 QA 窗口自身控件的局部图。完整本机记录包括原生事件、测试库、回环正文和常驻资源样本。最终提交与工程门禁的对应关系记入 PR 和本次交付回执。
