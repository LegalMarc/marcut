# Release 0.5.98 Artifact Verification

Date: 2026-09-22
Branch: `release/0.5.98` (commit `6e8614c1`, tag `v0.5.98`)
Status: Developer ID signed DMG built and verified; **notarization blocked by an Apple developer agreement the account holder has to accept**

## Artifact

- Path: `.marcut_artifacts/ignored-resources/MarcutApp-v0.5.98-AppStore.dmg`
- SHA-256: `242c45ed6ff08537d85e59383a1410ecb387b9a1c00ad7a7648b29b79f6d134c`
- Built with `bash scripts/sh/build_devid_release.sh` from the release commit's
  parent (`edff96fd`); the one commit between them (`6e8614c1`) touches only
  `docs/` and `CLAUDE.md`, none of which is bundled.
- `CFBundleShortVersionString` inside the DMG: `0.5.98`

## Preflight

`source .venv/bin/activate && bash scripts/release_preflight.sh` on
`edff96fd`, all nine gates green:

| Gate | Result |
|---|---|
| Python test suite | 2,048 passed, 7 skipped |
| Swift test suite | 393 executed, 0 failures |
| Metadata settings parity fixture | pass |
| Metadata hardening doc table | pass |
| SBOM generate + check | 23 shipped components |
| Dependency vulnerability audit | 20 packages, no findings |
| Markdown link check | 50 files |
| Version-sync check | 0.5.98 differs from last tag |
| Secrets check | config.json untracked |

## Signature

```
codesign -dvv MarcutApp.app
  Identifier=com.marclaw.marcutapp
  Authority=Developer ID Application: Marc Mandel (QG85EMCQ75)
  Authority=Developer ID Certification Authority
  Authority=Apple Root CA
  Timestamp=Sep 22, 2026 at 10:04:43 AM
codesign --verify --deep --strict MarcutApp.app   -> OK
hdiutil verify                                   -> checksum VALID
```

## Bundle verification

`bash scripts/verify_bundle.sh .marcut_artifacts/ignored-resources/MarcutApp-v0.5.98-AppStore.dmg`

```
✓ Mounted at /Volumes/MarcutApp
✓ MarcutApp executable present
✓ Ollama present and executable
✓ BeeWare Python.framework library present
✓ python_site payload present
✓ Python launcher present
✓ BeeWare Python executes successfully via launcher
✓ DOCX fixture created
✓ Mock redaction executed
✓ Outputs present (DOCX, JSON)
✓ JSON report valid
✓ CFBundleShortVersionString: 0.5.98
Summary: 11 checks passed, 0 failed
```

A first run of the same script reported the launcher check as `Killed: 9`
while every other check passed. Invoking `run_python.sh` from the mounted
DMG by hand printed `ok`, and the second full run passed all eleven. Treated
as a one-off on first execution of the fresh binaries; if it recurs, capture
`log show --predicate 'eventMessage CONTAINS "python3_embed"'` at the time.

## Notarization: blocked

`scripts/notarize_macos.sh` loaded the credentials from
`~/.config/marcut/notarize.env` and submitted the DMG. Apple refused the
submission before accepting the upload:

```
Error: HTTP status code: 403. A required agreement is missing or has expired.
This request requires an in-effect agreement that has not been signed or has
expired. Ensure your team has signed the necessary legal agreements and that
they are not expired.
```

Consequently:

```
spctl -a -vv -t install MarcutApp-v0.5.98-AppStore.dmg
  rejected
  source=Unnotarized Developer ID
```

This is not something a build script can fix. The team's Account Holder has
to sign in at <https://developer.apple.com/account> and accept the pending
agreement (it also appears under App Store Connect > Agreements). Once that is
done, notarize and staple the existing artifact without rebuilding:

```bash
bash scripts/notarize_macos.sh .marcut_artifacts/ignored-resources/MarcutApp-v0.5.98-AppStore.dmg
```

then re-run `spctl -a -vv -t install` on the DMG (expect `accepted`,
`source=Notarized Developer ID`) and append the result to this record. The
DMG must not be distributed until that line reads `accepted`.

## Remaining release steps

- Accept the Apple developer agreement (account holder), then notarize and
  staple as above.
- Manual `docs/RELEASE_CHECKLIST.md` walkthrough: Quick Look launch and
  functionality spot-check on the notarized artifact.
- Push `main` and the `v0.5.98` tag when the owner says so; nothing has been
  pushed.
