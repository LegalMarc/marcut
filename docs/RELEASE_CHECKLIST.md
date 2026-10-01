# Release Checklist

This checklist ensures a consistent, high-quality release process for Marcut.

## 1. Pre-Release Checks
- [ ] **Clean Build**: Run `./build_tui.py` and choose **Build Workflows → Full Release Build (Clean & Archive)**.
- [ ] **Release Preflight**: Run `bash scripts/release_preflight.sh` (point `RELEASE_PREFLIGHT_BUNDLE_ROOT` at the built `MarcutApp.app` for release validation). This gates the Python/Swift test suites, SBOM generate+check, dependency vulnerability audit, markdown link check, version-sync check, and secrets check — it must exit 0 before proceeding.
- [ ] **Integrity Guards**: Confirm build logs include:
    - [ ] `python_site source verified against repo`
    - [ ] `python_site marcut package verified`
    - [ ] No `Nested runtime remains inside resource bundle` errors
- [ ] **Quick Look**: Launch the built app (`.marcut_artifacts/ignored-resources/devid/build/MarcutApp.app`, or `.../appstore/build/MarcutApp.app` for the App Store build).
    - [ ] App opens without crashing.
    - [ ] "About" window shows correct version.
    - [ ] Python environment loads (check logs for `PK_INIT_COMPLETE`).
- [ ] **Functionality**:
    - [ ] Run a Rules-Only redaction.
    - [ ] Run an Enhanced (Ollama) redaction.
    - [ ] Verify `excluded-words.txt` overrides work.

## 2. Security & Compliance
- [ ] **Entitlements**: Run `bash scripts/verify_entitlements.sh <MarcutApp.app>`. It asserts the exact sets: app = sandbox + user-selected read-write + app-scope bookmarks + network client/server (plus `application-identifier`/`team-identifier` only in App Store mode), helper = sandbox + inherit. No `disable-library-validation`, JIT or `get-task-allow`. Nested code carries no entitlements.
- [ ] **Signing**: Verify recursive signing.
    ```bash
    codesign --verify --deep --strict --verbose=2 <MarcutApp.app>
    codesign -d --entitlements - <MarcutApp.app>/Contents/Helpers/Ollama.app
    ```
- [ ] **Secrets Check**: Ensure `config.json` is NOT present/tracked (use `config.example.json`).

## 3. Packaging
- [ ] **Version Sync**: Keep `build-scripts/config.json` `version` and `build_number` identical for release builds.
- [ ] **Optional Auto-Bump**: Use `scripts/sh/build_appstore_release.sh --auto-bump` only when you explicitly want the next release number generated.
- [ ] **DMG Creation** (Developer ID only): Ensure `MarcutApp-v<ver>-DeveloperID.dmg` is generated and signed.
- [ ] **Workflow Validity**: Confirm `.github/workflows/macos-build-verify.yml` and `.github/workflows/macos-full-e2e.yml` run dependency audit, SBOM, Python tests, Swift tests, packaging, and bundle verification.
- [ ] **Notarization**: Mandatory for release. `scripts/notarize_macos.sh` must fail closed unless `MARCUT_ALLOW_NOTARIZATION_SKIP=1` is explicitly set for local/test builds.
- [ ] **Release Commit Consistency**: Confirm the release tag points at the audited branch/commit and matches the built DMG commit.

## 4. Release Assets
- [ ] **Tag**: Create git tag (e.g., `v0.5.32`).
- [ ] **Draft Release**: On GitHub.
- [ ] **Upload**:
    - `.dmg` installer.
    - `checksums.txt` (SHA256 of the DMG).
- [ ] **Changelog**: Update `CHANGELOG.md` with features and fixes.

## 5. Post-Release
- [ ] **Verify Download**: Download the released DMG on a fresh machine (or VM).
- [ ] **Launch**: Ensure Gatekeeper passes (if notarized) or run `xattr -cr` (if ad-hoc).

## 6. Mac App Store Submission
Separate channel from the Developer ID DMG above. It never produces or notarizes a DMG, and its build, archive and output paths (`.marcut_artifacts/ignored-resources/appstore/`) are separate from the Developer ID ones (`.../devid/`).
- [ ] **Identities and profile**: `build-scripts/config.json` names `appstore_default_identity` ("3rd Party Mac Developer Application: ..."), `appstore_default_installer_identity` ("3rd Party Mac Developer Installer: ..."), `appstore_default_team_id`, and `appstore_default_profile` (a Mac App Store provisioning profile for `<team>.com.marclaw.marcutapp`). Both certificates must be in the login keychain.
- [ ] **Build**: `bash scripts/sh/build_appstore_release.sh`. It embeds the profile, signs inside-out (libraries and frameworks with no entitlements, the Ollama helper with sandbox + inherit, the app last with the app entitlements plus the profile's application and team identifiers), writes the `.xcarchive`, and builds the installer package.
- [ ] **Package**: confirm `.marcut_artifacts/ignored-resources/appstore/Archive/Exported/MarcutApp-v<ver>-AppStore.pkg` exists and `pkgutil --check-signature` passes.
- [ ] **Entitlements**: `bash scripts/verify_entitlements.sh --appstore <appstore build>/MarcutApp.app` passes.
- [ ] **Validate**: `bash build-scripts/submit_appstore.sh --validate-only` (altool `--validate-app`; nothing is uploaded). Set `APPSTORE_API_KEY` and `APPSTORE_API_ISSUER` for non-interactive runs. An "agreement missing" 403 means the Apple Developer Program agreement needs accepting, not a package defect.
- [ ] **Upload**: `bash build-scripts/submit_appstore.sh` (drop `--validate-only`). altool is deprecated in favor of Transporter/`iTMSTransporter`; swap it in if altool stops working.
- [ ] **App Privacy (App Store Connect)**: answer "Data Not Collected"; the bundled `PrivacyInfo.xcprivacy` declares no tracking and no collected data, only the required-reason APIs (UserDefaults CA92.1, FileTimestamp C617.1/3B52.1, DiskSpace E174.1, SystemBootTime 35F9.1).
- [ ] **Export compliance**: `ITSAppUsesNonExemptEncryption` is `false` in the app's Info.plist, so no per-build encryption questionnaire is needed.
- [ ] **Helper App ID (ITMS-90889)**: the Ollama helper is an `APPL` nested app (decision D2) with no profile of its own, so App Store Connect may flag the build with ITMS-90889 and make it ineligible for TestFlight. This is not a review rejection. Remedy: register App ID `com.marclaw.marcutapp.ollama-helper`, embed its provisioning profile in the helper, and add `application-identifier` and `team-identifier` to the helper only (never to nested libraries).
- [ ] **Transfer note**: the provisioning profile, team identifiers and both certificates change if the app is transferred to another team; update `config.json` and rebuild.
