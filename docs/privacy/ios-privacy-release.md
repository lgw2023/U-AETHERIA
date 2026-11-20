# iOS Privacy Release Checklist

This checklist is completed for every TestFlight/App Store release against the actual build and its dependency set.

## App behavior

- [ ] Every permission prompt matches a real, documented feature.
- [ ] Local Network permission purpose is clear for Mac pairing.
- [ ] Microphone, speech recognition, photos/files, notifications and screen sharing are requested only when needed.
- [ ] App remains useful when optional permissions are denied.
- [ ] No background task is described as continuous or guaranteed.
- [ ] Offline drafts and cached content are clearly labeled.
- [ ] Pairing credentials use Keychain and are revocable.
- [ ] Private role data is not included in crash logs or analytics by default.

## Apple declarations

- [ ] PrivacyInfo.xcprivacy reviewed.
- [ ] Third-party SDK privacy manifests and required-reason API declarations reviewed.
- [ ] App Store Connect privacy labels match actual data collection and sharing.
- [ ] Privacy policy URL and support URL are available.
- [ ] Age rating and content declarations match the shipped build.
- [ ] App Review notes explain Mac-host pairing and required local network access.
- [ ] TestFlight build uses the same content restrictions as the intended App Store build.

## Verification

- [ ] Inspect network traffic with synthetic data.
- [ ] Verify no unauthorized content leaves the device.
- [ ] Verify permission revocation stops subsequent access and queued processing.
- [ ] Verify pairing revocation invalidates credentials.
- [ ] Verify diagnostics require user review and confirmation.
- [ ] Archive the release's privacy inventory, dependency list and review evidence.

The checklist does not replace current Apple policy review or legal review.
