# N.E.K.O 本地定制证据

以下材料取自桌宠工作区 `work/neko-source` 的 `local/desktop`，固定在 2026-11-19 盘点时的提交 `d755af2bbd8442daf3665727c6141139abc9a5a4`。

[全程定制与官方对照](customization-audit.md) 补充了首装以来的来源、后续变更和新项目规格落点。

- [本地功能索引](FEATURES.md) 来自 `local-desktop-ui/FEATURES.md`，涵盖近期对话、Live2D、历史记录、语音和本地回归入口。
- 衣装清单记录 Origin、Lolita、Sister 的模型校验值及动作盘点数。与上述本机版本的文件内容一致。[固定版本的衣装清单](https://github.com/lgw2023/N.E.K.O/blob/fbc4c567ac32b90f277bc103ed5cc789af0b6e49/local-desktop-ui/models/yui-outfits.json)

## 近期对话窗口

`config/conversation_settings.py` 将近期窗口设为 30 条发言，按消息计数。恢复、清空和附件记录的行为见[近期对话的功能说明](FEATURES.md#shared-recent-dialogue)。

```python
"""Shared ordinary dialogue retention policy (messages, not user/AI pairs)."""
CONVERSATION_MESSAGE_LIMIT = 30
```
