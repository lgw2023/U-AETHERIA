# Release Security & Privacy Gates

**状态：Proposed release gate; complete against actual signed artifacts and current platform rules.**  
关联：ADR-0024、ADR-0027；CI/CD、iOS Privacy Checklist、Threat Model。

## 1. Release evidence bundle

Every release candidate must archive:
- commit SHA, build environment and toolchain versions;
- dependency lockfiles, SBOM and license report;
- secret scan and vulnerability scan results;
- signed artifact hashes and signature/notarization verification;
- OpenAPI/Schema/DB migration compatibility report;
- provider processing register and actual network-recipient review;
- privacy inventory and data-flow changes;
- macOS entitlements/TCC purpose strings and iOS privacy manifest/declarations;
- asset manifest, provenance, license and distribution eligibility report;
- test reports, known issues, rollback/recovery plan and approval record.

## 2. macOS release gates

- Developer ID signature and notarization verified on the exact distributed artifact.
- Hardened runtime/entitlements are minimal and reviewed.
- For an Electron build, Renderer sandbox, context isolation, CSP and preload allowlist are checked; another approved shell must verify equivalent process/UI privilege boundaries. This gate does not select the shell ([OD-014](../implementation/open-decisions.md#od-014)).
- Core/DSH/Perception processes have explicit data directories and least-privilege access.
- Local API listener binds only to the intended interface and requires authenticated sessions.
- Installation, first launch, TCC prompts, update and uninstall behavior are verified on supported macOS versions.
- User data removal is a separate explicit action from application uninstall.
- No unauthorized local YUI/test assets are included in public package.

## 3. iOS release gates

- App Store/TestFlight build uses only approved capabilities and content.
- Local Network, notifications, microphone, speech, photos/files permission descriptions match actual feature use.
- PrivacyInfo.xcprivacy, SDK privacy manifests, required-reason APIs, privacy labels and policy URL match the exact build.
- No DSH runtime or macOS perception provider is bundled.
- Pairing credentials use Keychain; cache scope and revocation disclosure are accurate.
- Background/lock-screen claims match actual iOS lifecycle behavior.
- TestFlight is not used to bypass App Store content rules.
- App Review notes explain Mac-host pairing and local network use.

## 4. Cross-platform and content gates

- API/Core/DB/DSH/Asset manifest compatibility matrix is published.
- Adult/content eligibility is evaluated per distribution channel; no hidden remote unlock.
- Every shipped asset has rights evidence and correct attribution/NOTICE.
- User-imported resources are distinguished from officially reviewed assets.
- No third-party provider is active without a provider register entry and user control.
- Local-only mode is verified by observed network traffic, not UI text alone.

## 5. Release blockers

Stop release if any of the following is true:
- critical/high exploitable vulnerability without accepted mitigation;
- secret found in artifact, logs or diagnostic export;
- cross-owner/character data leak;
- permission revocation race allows new capture or delivery;
- backup restore resurrects forgotten/deleted data;
- signature/notarization/App Store declaration mismatch;
- unlicensed asset or prohibited content in release package;
- migration cannot be safely interrupted/recovered;
- privacy declarations differ from actual collection or sharing.

## 6. Post-release

Monitor only approved minimal telemetry; local diagnostics remain user-initiated unless a separate consented service is approved. Security incident triggers may pause release rollout, revoke credentials, disable affected capability and publish a coordinated advisory.
