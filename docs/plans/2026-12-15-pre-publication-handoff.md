# Handoff: implement the pre-publication tickets

Written 2026-12-15 for a coder with no other context. The sweep that produced the tickets
is finished. Nothing in them is implemented. Your job is to implement them.

## Prompt to start from

> You are implementing the pre-publication tickets for Marcut, a local-first macOS app that
> redacts DOCX files. Read `CLAUDE.md`, then `docs/INDEX.md`, then
> `docs/plans/2026-12-15-pre-publication-handoff.md`. The work is GitHub issues #114 to #173
> and #190 in `LegalMarc/marcut`, tracked by #174. Each issue holds the claim, the implementation
> steps, the tests, the docs to change and the verify commands. Follow the order in the
> handoff. For each issue: reproduce the claim, write the failing test, implement, run the
> issue's verify commands, review your own diff, commit with the issue number, and close the
> issue with the evidence once it is on `main`. Stop only for the items the handoff lists as
> needing the owner.

## State on 2026-12-15

- `main` is pushed to the public repository. Version 0.6.0, not tagged.
- 60 sweep tickets are open: 10 are P0, 36 are P1, 11 are P2 and 3 are P3. #190 is an
  eleventh P0, found while closing the sweep.
- The release preflight is red on one step. The shipped `certifi` has a published advisory
  (#190). On 2026-12-15 the Python suite, the Swift suite (404 tests), the parity fixture,
  the hardening table and the SBOM step passed. The audit then stopped the run.
- Planned work outside the sweep is #176 to #188, label `future-work`. Leave it for later.
- The release itself is #189.
- CI is not a gate yet. `.github/workflows/` still names a runner label that nothing
  answers, so those jobs queue and never run. CI1 and CI2 fix that. Until then the local
  release preflight is the only real gate.

## Order of work

Do the P0 group first, in this order. The notes give the reason when one ticket must wait
for another.

0. **#190**: pin and upgrade `certifi`. The preflight and the hosted audit in CI1 stay red
   until this lands.
1. **CI1 #169 and CI2 #170**, on one branch as separate commits. Rehearse the Linux job in a
   container before changing a workflow. The Python suite has never run on Linux.
2. **AP1 #148**: outputs overwrite each other. AP7 makes same-named inputs more common, so
   AP1 must be in first.
3. **MX1 #131**: a preview can show another document's bytes.
4. **EN1 #162, then EN2 #163**: both edit `rules.py` and the eval corpus.
5. **PV1 #114**, then **PV3 #116**, then **PV2 #115**. PV3 is P1 but changes the sample budget
   that PV2's tests rely on.
6. **MX5 #135** and **MX2 #132**.

Then the P1 group. These orders matter. Anything not listed is independent.

| Do first | Then | Why |
|---|---|---|
| PV1 #114 | MX4 #134, MX3 #133, PV9 #122 | PV1 decides what a session number means. |
| PV10 #123 | PV8 #121 | PV8's paragraph list is complete only after PV10. |
| PV4 #117 | PV5 #118, PV6 #119, PV7 #120, in that order | PV4 writes the design doc. The owner's decision is already in it, so do not wait for an approval. |
| MX1 #131 | MX10 #140 | Both change the Package header. |
| MX11 #141 | MX13 #143, MX9 #139 | All three edit the filter criteria and the toolbar. |
| MX17 #147 part 3 | MX9 #139 last step | The last step of MX9 switches on the rule that MX17 makes readable. |
| AP3 #150 | AP4 #151 | Same setup sheet. |
| EN4 #165 | EN5 #166 | EN5 uses the parser change from EN4. |
| ML1 #124 | ML4 #127, ML2 #125, ML3 #126, in that order | ML1 is the measuring tool. A model judged before ML4 may fail for the wrong reason. |
| ML3 #126 | ML6 #129 | Both edit the three catalog copies. |
| AP10 #157 | #188 | The report footers use the same support address. |

P2 and P3 last.

## Owner decisions

| Topic | Decision |
|---|---|
| CI | GitHub-hosted runners on the public repository only. No self-hosted runner. |
| Publishing | Push `main` once every P0 ticket is merged locally and `scripts/release_preflight.sh` is green. Then fix CI until it is green. Before that point, commit locally. Never force-push. `main` has a ruleset that asks for a pull request and two checks. The owner confirmed on 2026-12-16 that you push directly and let the account's admin bypass apply. Do not edit the ruleset, and keep the check names `smoke` and `build-verify` alive as #169 and #170 describe. |
| Support channel (AP10) | This repository's issue tracker. The "About the author" link stays. |
| Provenance text (PV4 to PV7) | In memory only, built from the source file on demand. Keeping a copy takes an explicit export. |
| Kept comments (EN6) | Redacted like the rest of the document. |

Three questions were asked and not answered:

| Topic | What to do |
|---|---|
| ML3: a newer model passes the gate | Add it beside the old one. Do not change the default model. |
| EN7: delete the five Tkinter modules | Delete them as a separate commit and say so in your report. |
| DC3: close #111 and #81, and settle PR #113 | Ask the owner first. These are public actions. |

## What needs the owner or special hardware

- **Signing and notarization** are unavailable. This blocks #189 and the signed-build steps
  of ML2. An ad-hoc signed local build covers AP14 and everything else.
- **ML2 and ML3** need a Mac with Ollama and enough memory for the largest catalog model
  (24 GB or more), plus large downloads.
- **MX17 and AP14** need the app running. Each issue gives the exact reproduction. Close a
  part with a note if it does not reproduce.
- **AP10** changes wording users read. List old and new strings in your report.

## Working rules

- `source .venv/bin/activate` before anything. `release_preflight.sh` calls `python3` with no
  path and fails on a Homebrew interpreter.
- Tests go in the same commit as the change. Docs and the `docs/INDEX.md` line do too.
- One branch per ticket, merged to local `main` when its checks pass. A change over 200
  lines, or one that touches redaction accuracy, secrets or user-facing text, gets a second
  review by a stronger model first.
- No co-author or attribution lines in commits.
- The v2 metadata inventory is frozen. Additions are optional fields only, and old reports
  must still decode in Swift.
- The three `models.json` copies must stay byte-identical. So must `assets/help.md` and its
  bundle copy.
- The Metadata Explorer contains no `WKWebView` and builds no HTML. A test enforces it.
- Never commit a real document. `sample-files/` is ignored by Git and exists only on the
  maintainer's machine. Tickets that name a file there need a synthetic fixture elsewhere.
- The preflight rewrites the timestamp in the SBOM. Commit that or restore the file.
- The line numbers in the issues were checked at commit `d18d7d7`. They will drift as you
  work. The symbol names are the anchors.
- An issue's "Corrections" section wins over its claim.

## Commands

```bash
source .venv/bin/activate
PYTHONPATH=src/python python3 -m pytest -q
swift test --package-path src/swift/MarcutApp
bash scripts/release_preflight.sh
gh issue list --repo LegalMarc/marcut --label sweep-2026-12 --label P0
```

## Done means

Every issue from #114 to #173, and #190, is closed with evidence or with a note that its claim was
refuted. `main` is pushed, CI is green on hosted runners, and the preflight passes. The next
step after that is the release, #189.
