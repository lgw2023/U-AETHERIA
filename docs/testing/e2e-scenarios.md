# E2E Scenarios

1. Fresh Mac install → create character → configure DSH → chat.
2. Chat → memory candidate → review evidence → correct → new session recall.
3. User starts speaking during TTS → audio stops → old delta ignored.
4. Permission revoked while screenshot processing pending → no send/store/remember.
5. Proactive event duplicated during call/DND → no voice delivery.
6. Switch outfit while previous model loading → only latest generation becomes active.
7. Pair iPhone → cache → Mac offline → local draft → reconnect → idempotent submit.
8. Revoke iPhone pairing → credentials invalid → cache wipe on next reachable client.
9. Restore old backup after forget/delete → tombstone prevents resurrection.
10. DSH tool result unknown after crash → query original tool_call_id, no duplicate side effect.
