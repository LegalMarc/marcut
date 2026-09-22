# Release 0.5.99 Artifact Verification

Date: 2026-09-22
Branch: `release/0.5.99` (commit `2ca101bf`, tag `v0.5.99`)
Status: Developer ID signed DMG built and verified; **notarization blocked by the same Apple developer agreement as 0.5.98** (account holder must accept it)

Supersedes `release_0_5_98_verification.md`: 0.5.98 was tagged and built but never distributed, and this build carries the five metadata coverage gaps (A-E) and the nested-package rsid fix on top of it.

## Artifact

- Path: `.marcut_artifacts/ignored-resources/MarcutApp-v0.5.99-AppStore.dmg`
- SHA-256: `faa7d8e42c04f56cfed0b3903551b8c384969d1a83c30916c78a695e8e165808`
- Built with `bash scripts/sh/build_devid_release.sh` from the tagged commit.
- `CFBundleShortVersionString` inside the DMG: `0.5.99`

## Preflight

`source .venv/bin/activate && bash scripts/release_preflight.sh` on the tagged commit: eight of nine gates green. The ninth, Version-sync, fails by design once the tag exists (config version equals the latest tag); it passed on 0.5.98's untagged run and the check it performs is satisfied by the tag itself.

| Gate | Result |
|---|---|
| Python test suite | 2,136 passed, 7 skipped |
| Swift test suite | 398 executed, 0 failures |
| Metadata settings parity fixture | pass (94 fields) |
| Metadata hardening doc table | pass |
| SBOM generate + check | pass |
| Dependency vulnerability audit | pass |
| Markdown link check | pass |
| Version-sync check | fails after tagging, by design |
| Secrets check | pass |

## Signature and bundle verification

```
codesign --verify --deep --strict MarcutApp.app   -> OK
bash scripts/verify_bundle.sh MarcutApp-v0.5.99-AppStore.dmg
  11 checks passed, 0 failed (launcher, mock redaction, JSON report, version 0.5.99)
```

## Notarization: blocked

`scripts/notarize_macos.sh` submitted the DMG and Apple refused it before upload:

```
Error: HTTP status code: 403. A required agreement is missing or has expired.
```

The team's Account Holder must accept the pending agreement at
<https://developer.apple.com/account> (also under App Store Connect > Agreements). Then, without rebuilding:

```bash
bash scripts/notarize_macos.sh .marcut_artifacts/ignored-resources/MarcutApp-v0.5.99-AppStore.dmg
```

and re-run `spctl -a -vv -t install` on the DMG (expect `accepted`, `source=Notarized Developer ID`), appending the result here. Do not distribute until that line reads `accepted`.
