# Security Policy

## Supported versions

Security support applies to the latest published stable release unless a release page explicitly lists additional supported versions. During pre-release development, fixes may land on the default development branch only.

## Reporting a vulnerability

Do not open a public issue for an unpatched vulnerability. Use GitHub's private vulnerability reporting feature if enabled for this repository.

If private vulnerability reporting is unavailable, contact the project maintainer through the GitHub profile at https://github.com/lgw2023 and do not publish exploit details in a public issue. Before the first public release, the project must establish and monitor a dedicated security contact route.

Include:
- affected version and platform;
- impact and attack prerequisites;
- reproduction steps or proof of concept;
- logs with secrets and personal data removed;
- suggested mitigation, if known.

## Response process

The Founder or delegated Security Maintainer acknowledges the report, triages severity, coordinates a fix, validates the fix, and agrees on a disclosure date with the reporter. Public advisories should describe affected versions, mitigations and fixed versions without exposing unnecessary exploit detail.

## Scope

Relevant areas include Companion Core, local API, device pairing, DSH integration, plugins, asset package installation, data migration, privacy controls and release/update infrastructure.

Do not submit vulnerabilities involving third-party services without following their own reporting process. Do not access, modify or exfiltrate other users' data during testing.
