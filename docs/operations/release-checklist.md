# Release Checklist

## Shared

- [ ] Version numbers and compatibility manifest updated.
- [ ] ADR and changelog changes included.
- [ ] OpenAPI, JSON Schema and migration checks pass.
- [ ] Dependency lockfiles and SBOM generated.
- [ ] License and third-party asset inventory reviewed.
- [ ] No secrets, personal data or private assets in source/artifacts.
- [ ] Backup and restore test completed.
- [ ] Known issues and rollback plan published.

## macOS Host

- [ ] Clean installation test.
- [ ] Code signature and notarization verified.
- [ ] Core and DSH version compatibility verified.
- [ ] Permission grant/deny/revoke tested.
- [ ] Database migration and rollback tested.
- [ ] Sleep/wake and process shutdown tested.
- [ ] 已安装版本的插件／服务子进程能够启动、取消和退出，验证记录与实际运行版本对应。
- [ ] 桌面外壳与服务的安装、兼容与回退回执已核对。涉及对话数据的实机验收完成测试记录清理与正常上下文恢复。

## iOS Client

- [ ] TestFlight build installed on supported devices.
- [ ] Test API compatibility and offline behavior for the features shipped.
- [ ] If this build stores credentials, verify Keychain storage and revocation for the relevant feature.
- [ ] Privacy manifest and App Store privacy labels reviewed.
- [ ] App Review metadata, age rating and content policy reviewed.
- [ ] Foreground Live2D and the notification capabilities actually shipped are tested; voice is tested if VOI-001 is included in this release. P1/APNs proposals are not promoted to required P0 features by this checklist.
- [ ] App Store submission package archived.

## Community release

- [ ] LICENSE / NOTICE and DCO status checked.
- [ ] Release notes and support matrix published.
- [ ] Security contact and issue templates functional.
- [ ] Community assets have rights evidence and content labels.


## Security and privacy release evidence

逐项门禁见 [Release Security & Privacy Gates](release-security-and-privacy-gates.md)。正式 RC 必须附真实构建的 Provider Register、网络流量核对、签名/公证证据、隐私声明、SBOM、资源权利和恢复测试记录。勾选清单不能替代实测证据。
