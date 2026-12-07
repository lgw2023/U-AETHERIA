# E2E Scenarios

本文是测试关注点摘要，不另设与产品场景竞争的E2E编号。正式E2E-01..09见[场景目录](../architecture/end-to-end-scenario-catalog.md)，E2E-T01..20见[验收矩阵](../quality/end-to-end-acceptance-matrix.md)。语音等可选场景仅在对应Feature获批范围适用；全部仍为Planned。

1. Fresh Mac install → create character → configure DSH → chat.
2. Chat → memory candidate → review evidence → correct → new session recall.
3. User starts speaking during TTS → audio stops → old delta ignored.
4. Permission revoked while screenshot processing pending → no send/store/remember.
5. Proactive event duplicated during call/DND → no voice delivery.
6. Switch outfit while previous model loading → only latest generation becomes active.
7. Future device scope (transport decision required): pair iPhone → cache → Mac offline → local draft → reconnect → explicit user submit (or resume an already submitted, eligible queued command).
8. Under the same future scope: revoke iPhone pairing → credentials invalid → cache wipe on next reachable client.
9. Restore old backup after forget/delete → tombstone prevents resurrection.
10. DSH tool result unknown after crash → query original tool_call_id, no duplicate side effect.
