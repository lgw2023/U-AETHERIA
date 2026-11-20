# Device Pairing Threat Model

This document supplements ADR-0015 and ADR-0023.

## Assets

Pairing challenge, device public keys, refresh credentials, active sessions, owner/character scope, sync cursor and cached private content.

## Threats and controls

| Threat | Control |
|---|---|
| Nearby attacker discovers Bonjour service | Discovery reveals no data and grants no access; require one-time user-approved pairing |
| Pairing code guessed or reused | Short lifetime, single use, rate limit, high entropy and invalidation after success |
| QR code photographed | Display host/device identity and requested capabilities; require confirmation on Mac |
| Token stolen from logs/deep link | Never put credentials in URL; redact logs; Keychain storage |
| Replay of old pairing handshake | Nonce, expiry, session binding and replay rejection |
| Revoked device reconnects | Server-side pairing/session revocation checked on every request |
| Client cursor rolled back | Detect stale cursor; require resync; deletion watermarks remain authoritative |
| Malicious LAN peer impersonates Mac | Authenticated TLS and host identity verification; mDNS is discovery only |
| Cached data remains after revocation | Define cache scope, remote revoke state and next-open wipe behavior; test offline revocation limits |
| Cross-owner resource enumeration | Authorize owner/character scope before existence checks |

## Open technical questions

- TLS certificate generation and pinning lifecycle.
- Key agreement and token rotation design.
- Pairing code entropy and retry thresholds.
- Secure Enclave/Keychain usage and device migration.
- How to revoke a lost iPhone when it is offline.
- Whether iPhone caches are encrypted at rest and how cache keys are destroyed.

Do not publish a production pairing implementation until these questions are reviewed and tested.
