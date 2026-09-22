# User Guide

This guide explains how to run Marcut to produce Word documents with track changes and JSON audit reports.

## macOS App (Embedded Runtime)
- The signed macOS app ships with an embedded Python 3.11 runtime (BeeWare) and an embedded Ollama service. No system Python or Ollama install is required.
- Enhanced mode downloads a local model on first use (Settings > Manage Models). Rules Only works immediately.
- CLI example:
  `/Applications/MarcutApp.app/Contents/MacOS/MarcutApp --cli --redact --in <doc> --out <doc> --report <json> --mode enhanced --model qwen2.5:14b`
- Outputs are written to user-selected locations; the CLI defaults to the input directory when sandbox permissions allow it.
- If the sandbox blocks app-CLI file access, copy inputs into `~/Library/Application Support/MarcutApp/` (for example `Work/Input/`) before invoking the CLI.
- GUI startup runs an embedded-interpreter smoke test and will display a blocking alert if the runtime cannot load, keeping failures obvious.

### Redaction Settings
- **Rules Only vs Enhanced** - The mode picker determines whether documents pass through just the deterministic rules engine or the full rules+LLM pipeline.
- **Rules Engine tweaks** - In any mode you can click **Edit Excluded Terms...** to edit the boilerplate list (`excluded-words.txt`). Changes save under Application Support and apply to both CLI and GUI immediately.
- **Live match preview** - The excluded-words editor includes a preview field: type any phrase and it instantly shows whether the current exclusion rules would match it, using the same matching logic as the redaction pipeline. Useful for checking a new exclusion entry before saving.
- **Advanced AI settings** - When Enhanced is selected, the "Advanced AI Settings" card appears with sliders for temperature, chunk size/overlap, processing timeout, and seed. There is also an **Edit System Prompt...** button for customizing the LLM instruction template. The card is hidden in Rules Only mode to avoid confusion but your values are preserved when you switch back.
- **Future preference** - Consider adding a toggle to default excluded-term spans to "do not redact" in Enhanced, with the validator opting in to redaction when needed.
- New overrides do not require an app restart; both GUI and CLI read the updated files automatically.

### Settings Window
- The Settings window has a **search bar** at the top - type to filter the settings list down to matching sections and individual controls (for example, typing "exif" jumps straight to the metadata EXIF-stripping toggle).
- **Export Profile... / Import Profile...** - Save your current metadata-cleaning and redaction settings to a JSON file, or load a previously saved one. Useful for keeping a consistent configuration across machines or sharing a vetted settings profile with a colleague. Import validates the file and shows an error alert if it isn't a valid profile.
- **View Logs** - Opens an in-app log viewer that reads the app's log files directly, so you can review recent activity without leaving the app or hunting through Finder. **Open App Log**, **Open Ollama Log**, and **Clear Logs** remain available for opening logs externally or resetting them.
- **Notifications** - When enabled (and authorized in System Settings), Marcut posts a native macOS notification when a model download finishes, so you don't have to keep the app in the foreground while a large model pulls.

### Batch Processing
- While processing multiple documents, the toolbar shows an **estimated time remaining** for the batch once enough documents have completed to produce a reliable estimate. Early in a run (too few samples), no estimate is shown rather than a misleading one. The estimate is **weighted by each document's word count** rather than assuming every remaining document takes as long as the ones already done, so a queue that starts with a few small/fast documents no longer produces an over-optimistic figure for the larger documents still to come.
- **Retry Failed** - After a batch finishes with one or more failures, a **Retry Failed** button appears that re-queues only the documents that failed, using their original settings and destination, without touching documents that already succeeded.
- **Resumable batch jobs** - If the app quits or crashes mid-batch, the next launch offers to resume: a "Resume pending documents?" prompt lists how many documents were still pending and lets you resume them with the same settings, or discard the saved job and start fresh.

### Progress and Reliability
- **Live progress within a document** - During AI analysis the progress bar advances continuously as the model works through each chunk, reflecting real token-level progress instead of jumping only when a whole chunk finishes. On a long document you now see steady movement rather than the bar sitting still for a minute and then leaping ahead.
- **Pre-flight checks before long runs and downloads** - Before starting a redaction run or a model download, Marcut confirms the destination folder is actually writable and that the volume has enough free disk space for the expected output (or the model being pulled). If not, you get a clear message upfront - for example "Cannot write to selected destination - please choose a different folder" or a "Not enough free disk space..." notice stating roughly how much is needed versus available - instead of the run failing partway through. (When free space genuinely can't be determined, Marcut lets the run proceed rather than blocking on a guess.)
- **Ollama port-conflict detection** - If another Ollama (or other) process is already listening on the port Marcut expects to use for its embedded AI service, Marcut detects the conflict and reports it clearly (naming the port and process) and tries a different port, rather than silently talking to - or waiting on a timeout from - a server it did not start.
- **Friendlier error messages** - When a document fails, the alert shows a short, plain-English explanation with a suggested next step (for example "The AI service isn't reachable. Make sure Ollama is running, then try again."), not a raw Python traceback. Every failure still logs the full technical detail; use **View Logs** / **Open App Log** in Settings to see it.
- **Recovery from a wedged AI worker** - If the embedded Python worker that runs the AI stops responding, Marcut now detects the stall (via an internal heartbeat) and fails the affected document with "Processing stalled - the embedded engine stopped responding. Restart Marcut to resume processing." rather than freezing the app indefinitely.
- **Sleep/wake handling** - While any document is processing, Marcut holds the Mac awake so a long run isn't interrupted by system sleep. If the machine does sleep and wake mid-run, Marcut health-checks the AI service on wake: if it's still responsive, processing continues; if it isn't, the in-flight document is failed cleanly with a message to restart Marcut, rather than hanging.

## Source / CLI (from repo)

### Requirements
- Python 3.9+ (3.11 recommended)
- Ollama running locally (http://localhost:11434) for enhanced modes
- Model pulled in Ollama (recommended: `qwen2.5:14b`)

### Install
```
python3 -m venv .venv
source .venv/bin/activate
pip install -U pip
pip install -e .
```

### Start Ollama
```
ollama serve &
ollama pull qwen2.5:14b
```

### Run redaction (CLI)
```
marcut redact \
  --in sample-files/Sample 123 Consent.docx \
  --out runs/out.docx \
  --report runs/out.json \
  --mode enhanced \
  --backend ollama \
  --model qwen2.5:14b \
  --debug
```

Notes:
- Use `--mode rules` for rules-only processing (no Ollama required).
- Use `--mode enhanced` for the two-pass LLM pipeline (`rules_override`, `constrained_overrides`, and `llm_overrides` are related variants of the rules+AI pipeline).
- Use `--backend llama_cpp` with `--llama-gguf <path>` to run a local GGUF model instead of Ollama.
- `--threads <n>` sets the worker thread count used by the local `llama_cpp` backend (default 4); it has no effect with `--backend ollama`.
- `--timing` prints a phase-by-phase timing breakdown; `--llm-detail` additionally breaks the LLM phase into sub-components (model load, prompt eval, generation, network overhead, parsing, entity location) and implies `--timing`. See `docs/PERFORMANCE_OPTIMIZATION.md` for details.
- If the CLI preflight says Ollama is not installed but the server is running, add the `ollama` binary to PATH.

### Remote Ollama is locked down by default
By default Marcut only talks to a **loopback** Ollama instance (`127.0.0.1`, `localhost`, or `::1`), regardless of what `OLLAMA_HOST` is set to - any non-loopback host is silently rewritten back to `127.0.0.1`. This is a safety measure: redaction input is often confidential, and it should never be sent to a remote Ollama server by accident.

An escape hatch exists for developers who genuinely need to point at a remote/networked Ollama host during development:
```
export MARCUT_DEVELOPER_UNSAFE_ALLOW_REMOTE_OLLAMA=1
```
This is an **explicit, unsafe, developer-only override**. Do not set it when processing confidential or client documents - it disables the loopback guarantee and allows document text to be sent to whatever host `OLLAMA_HOST` points to.

### Run redaction (programmatically)
```python
from marcut.pipeline import run_redaction

exit_code, timings = run_redaction(
    input_path='sample-files/Sample 123 Consent.docx',
    output_path='runs/out.docx',
    report_path='runs/out.json',
    mode='enhanced',
    model_id='qwen2.5:14b',
    chunk_tokens=1000,
    overlap=150,
    temperature=0.1,
    seed=42,
    debug=True,
)
```

### Inspect a document's metadata without changing it
```
marcut inspect --in sample-files/Sample123.docx --report runs/inspect.json
```
Writes a JSON (and, unless `--no-html` is given, an HTML) metadata report --
the v2 inventory of everything the document's metadata surfaces expose --
without modifying the input. Exit codes: `0` success (every part inspected),
`2` failure (the report could not be built at all), `3` partial success --
the report was still written, but the inventory is incomplete: either at
least one XML part exceeded the parse size limit
(`MARCUT_OPC_XML_PARSE_MAX_BYTES`) and was skipped, or the document is
password-protected and only its encryption scheme could be reported
(`PACKAGE_ENCRYPTED`); the reason is printed as a warning and recorded in
the report's `warnings`.

### Container normalization and revision-author anonymization
Two settings, on by default in the `maximum` and `balanced` presets (off
under `none`), reshape the output package rather than a single metadata
field:

- **`normalize_container`** (`--normalize-container` / `--no-normalize-container`)
  rewrites the output into one canonical ZIP shape -- fixed entry order,
  1980-01-01 timestamps on every entry, pruned `[Content_Types].xml`, and
  more (`docs/METADATA_HARDENING.md`). **User-visible effect:** because
  Marcut's own redaction track-changes marks (`w:ins`/`w:del`) are stamped
  with that same 1980-01-01 sentinel when this setting is on, Word's Review
  pane shows *1 January 1980* as the date of every redaction Marcut made --
  this is expected, not a bug. The revision's author name is unaffected and
  stays whatever Marcut is configured to write, so redlines remain
  attributable to Marcut even though the date reads as 1980.
- **`anonymize_revision_authors`** (`--anonymize-revision-authors` /
  `--no-anonymize-revision-authors`) only touches *pre-existing* tracked
  changes and comments that a scrub retains: their `w:author` becomes
  "Author", initials become "A", and dates are removed. It does not affect
  Marcut's own redaction revisions (those keep their real author either
  way), so the two settings' effects on "who wrote this revision" are
  independent of each other.

## Outputs
- Track-changes DOCX with redactions applied
- JSON report with spans, labels, entity IDs (for NAME/ORG/BRAND), confidence, and sources
- Optional metadata scrub report (`*_scrub_report.json`) with before/after values

  The report's grouped before/after table lists a row for every metadata
  surface your document actually carries, and only those: it is derived
  from the same inspection that produces the inventory below, so a row you
  see is a surface that is really there. (Before September 2026 it listed
  every field Marcut knows about on every document, so most rows only ever
  said "this document has no VBA macros".)

### Metadata Explorer

Every Extract Metadata and Scrub Metadata run writes a typed *inventory* into the
report JSON -- everything Marcut found on the document's metadata surfaces, where
it found it, and what the scrub did about it -- and the app reads that inventory
natively. The HTML report is still the shareable artifact; the explorer is the
window you read it in.

#### Opening it

Four ways, all equivalent:

- the **Explore Metadata** button on the document's row in the main list, once a
  redaction has finished;
- the same **Explore Metadata** button beside **View Metadata Report** on a row
  whose only artifact so far is a metadata report;
- **Metadata > Explore Metadata...** in the menu bar, or **⌘⇧E**;
- automatically, after a single-document Extract Metadata run. A batch never
  opens windows on its own -- a dozen windows at the end of a run is not a
  feature, and there is no "the" document to pick. Turn the auto-open off in
  Settings if you would rather not have it.

A document can hold up to three reports, and the window's subtitle says which
one you are reading: **Inspection** (Extract Metadata -- the document is not
touched), **Scrub** (Scrub Metadata -- has a Before and an After side), and
**Verification** (a fresh inspection of the file the scrub wrote, see
*Re-inspect* below). Opening the explorer shows the most recent of the three.

#### The sidebar

Thirteen sections, grouped: **Summary** (Overview, Observations), **Who / When /
Where** (Identities, Timeline, Locations & Paths), **How** (Software & Device,
Editing Sessions), **What Leaks** (Content Leakage, Correlation IDs, Lineage,
Residuals & Integrity) and **Container** (Package, Warnings). Each carries a count, and the
search box and filters at the top of the window reach every section that can
sensibly be filtered.

**Overview** -- the worst severity found, the package-integrity result, a
breakdown by category and a list of what is still in the document. Each category
card jumps to the section that owns it.

**Observations** -- every individual finding as a sortable table: what was found,
which package part it lives in, its exact location inside that part, its before
and after values, the severity, what the scrub did about it (removed, changed,
preserved, report only, not present, unsupported, failed) and the setting that
governs it. Search matches free text; four filter menus narrow by severity,
category, action and part, and they intersect. This is the section everything
else reveals into: *Reveal* on a row anywhere in the explorer brings you here
with the table scoped to that row's findings.

**Identities** -- everyone the document names (people, email addresses,
usernames, organizations, Microsoft 365 tenants, devices), grouped by kind on the
left, with the package parts each was found in on the right and curves between
them. Hovering or selecting either side lights the other. The table underneath is
the same data with Copy and Reveal, and is what VoiceOver reads. *Caveat:* a
dotted purple link is Marcut's own guess, not something the document says -- it is
drawn when a username equals the local part of an email address (`mjones` and
`mjones@example.com`). Two people at different organizations can share a
username, so treat it as a lead, not an identification.

**Timeline** -- every timestamp plotted by kind, annotated with ×N above the point
when identical events were folded together, coloured by the severity of the
observation it came from, with the created and modified dates drawn as reference
lines. Hovering a point shows its raw value, its source part, the actor and a
link to the underlying observation. Timestamps that do not parse are listed under
"Could not place on axis" exactly as written. Six anomaly rules run over the whole
timeline (not over your search results, which would invent anomalies that are not
there): created after modified, printed after modified, an embedded photo
captured after the document was created, a revision or comment dated outside the
document's lifetime, a future date, and a date before 1995. *Caveat:* these are
**indicators, not proof** -- a machine with a wrong clock, a file restored from
backup or text pasted from another document each produce them innocently. A
**1980-01-01** date is labelled *normalized by Marcut* rather than flagged: that
is the sentinel our own container normalization writes, not a claim the document
makes (see *Container normalization* above).

**Locations & Paths** -- filesystem paths, UNC shares, template paths and URLs,
with the usernames and hostnames derived from them summarized above the table. A
path like `C:\Users\jsmith\...` identifies a person and a machine even when every
author field is blank.

**Software & Device** -- the producing application and version, compatibility
mode, OS and producer guesses, theme family, style and font-table sizes, the ZIP
writer's own habits, the XML declaration each part carries and (in a disclosure)
the markup-compatibility prefixes per part. None of it is personal data on its
own; together it narrows which machine wrote the file.

**Editing Sessions** -- Word stamps every run of text with the revision-save id
(an *rsid*) of the editing session that wrote it, and keeps every one of them for
the life of the file. The section draws the document as a horizontal strip, one
column per paragraph in document order, coloured by the session that wrote it, so
a document assembled from several sittings, or from someone else's file, looks
different at a glance from one written in one pass. Hovering a column names the
paragraph, its package part and its session on one line under the strip; clicking
a column pins it and opens a panel with the session's rsid, its authors and any
date the document associates with it. Clicking the pinned column again unpins it.
Hatched grey is text carrying no rsid at all -- or, occasionally, text attributed
to a session the report does not describe, which the caption says in as many
words. Vertical ticks mark where one part's paragraphs end and the next part's
begin, each labelled underneath. A bar per session below shows how much it did --
characters written, text deleted, paragraphs touched or tracked changes,
whichever you pick; clicking a bar selects that session and dims the others in the
strip. The table lists every session with its rsid, whether it is the document's
root session, whether `settings.xml` declares it, its character, paragraph, run
and formatting-change counts, its authors and its date hint.

*Two caveats, both of which matter:*

- **An rsid identifies a save, not a person.** Two people editing the same copy of
  a file share its sessions; one person's two sittings are two sessions. Text
  pasted in from another document keeps *that* document's ids -- which is why an
  rsid the document's own `settings.xml` never declares (flagged **unlisted** in
  the table) is worth a look.
- **The ordering is a heuristic, not a timeline.** Sessions are numbered in the
  order `settings.xml` happens to list their ids, and Word does not promise that
  order is chronological. Session 1 is not necessarily the first sitting, and the
  section labels which ordering the report used.

The session map describes the document Marcut read. A scrub does not rewrite
rsids, so the same map is shown on both sides of a Before/After switch, marked
*(input document)*.

**Correlation IDs** -- document GUIDs, revision-save ids and similar identifiers
that would tie this document to another one. Before/After does not apply
here -- these are identifiers the input carries, and the section shows the
same list on both sides. The comparison itself lives in the next section.

**Lineage** -- when two or more documents are inspected or scrubbed in *one*
run (Extract Metadata or Scrub Metadata on several files at once), Marcut
compares their correlation ids with each other, exactly and nothing else, and
writes what they share into every report of that run. The section names the
batch, the other documents it was compared with (file name and a short hash),
any that were the same bytes (listed, not compared), and each shared
identifier grouped by how much it says: *strong* (the same origin or a copied
object), *moderate* (a shared editing session, building block or data item),
*organizational* (the same tenant, label policy or library), *weak* (the same
tools, which many unrelated documents share). *What it is not:* names are never
compared, nothing is kept after the run, and a report written on its own says
"Not compared". A run that mixes files from two matters will truthfully
report what they share, so keep a batch to one matter. List and theme
identifiers are not compared yet (their stock values would match everything).

**Content Leakage** -- document text that lives where the redaction pass does not
reach: SmartArt and diagram text, chart data caches, embedded `altChunk`
documents and text inside nested packages. Every entry that was not scanned for
PII carries a warning icon. An empty list means this document carries none of it.

**Residuals & Integrity** -- the two answers to "did the scrub actually work".
After every scrub Marcut collects the names, addresses, usernames, paths and
identifiers it found in the *original* document and searches the *cleaned* one
for them, in the XML and in the raw bytes of embedded objects and images alike.
Anything still found is listed here, marked "expected" when it is something you
asked Marcut to keep (a sensitivity label, say) and flagged as a problem when it
is not. Underneath, the package-integrity validator's result: the errors and
warnings it found in the container Marcut wrote, and which of them the input
already had. A clean scrub shows an empty residual list and an integrity result
with nothing new.

**Package** -- the container itself: every entry in the DOCX's ZIP, as a folder
tree. Each row shows the part's size, what the scrub did to it (**+ added**,
**− removed**, **Δ ±N bytes** changed) and a coloured dot when an observation was
found in it, so an embedded object, a thumbnail of the unredacted first page or a
printer-settings blob nobody knew was there is visible even when nothing flagged
it. A part that contains other parts -- an embedded document, an OLE container --
expands into its own subtree.

Selecting a part opens its details -- content type, size before and after,
SHA-256, nesting depth and the ZIP entry's own metadata -- and a preview.
**What is previewed is decided by the part's actual bytes, never by its name or by
what the document claims it is.** Text and XML parts show their text (with *Load
full text* when the report exported the part). Still images -- PNG, JPEG, GIF,
TIFF, BMP -- are shown with the properties ImageIO reads out of them, the camera
and capture date and coordinates included. Everything else is **deliberately never
rendered** -- SVG, EMF and WMF are instruction formats the document controls, and a
forensic viewer must not execute them. An SVG is XML, so it is shown as its XML text,
never handed to an image decoder; an EMF or WMF is binary and is shown as a short hex
dump. Neither is drawn. A file named `.png` that is really an EMF is treated as an EMF; a file
named `.bin` that is really a PNG is shown as a PNG. Marcut can reveal an exported
part in Finder, but never opens one.

**Warnings** -- everything the run itself wants to tell you: a part too large to
parse, an inventory list truncated against its budget, a format Marcut could not
read and left alone. A warning here means the report is incomplete in a named
way, rather than silently short.

#### Before, After, and verifying the scrub

A Scrub report has two sides, and the toolbar switch picks one. **Before** is the
document Marcut read; **After** is the document it wrote. In the Package tree the
After side still lists the parts the scrub removed, dimmed and struck through: a
deleted part is itself a finding. Sections describing the input alone -- Editing
Sessions, Correlation IDs -- say so rather than pretending to a second side.

When the document has a scrubbed output, the Package toolbar carries two more
actions. **Reveal Scrubbed Output in Finder** shows you the file (Marcut reveals
it; it never launches a document in another application). **Re-inspect Scrubbed
Output** runs a fresh inspection over the file Marcut wrote and files the result
as a separate **Verification** report, which opens on its own when it finishes.
That is the honest way to check a scrub: read the output as if it were someone
else's document. Both actions are unavailable while Marcut is busy with another
document -- every Python call shares one queue, so starting one then would only
make it wait.

#### Sensitivity labels are kept unless you ask

If a document carries a Microsoft Information Protection label
("Confidential", "Highly Confidential \\ Legal"), Marcut **keeps it** --
under every preset, including Maximum. The label names the Microsoft 365
tenant it was applied in, the moment it was applied and the labelling
action, so the explorer reports it as an identity that survived the
scrub and the run warns `SENSITIVITY_LABEL_RETAINED`. It is kept anyway
because removing it strips the document's own classification, and your
mail gateway, DLP rules and rights management may be enforcing that
classification: an unlabelled copy can travel where the labelled
original could not.

To remove it, turn on **Clean sensitivity labels** in the metadata
settings (or pass `--clean-sensitivity-labels` on the command line).
That removes the `docMetadata/LabelInfo.xml` part and the `MSIP_Label_*`
properties. While the option is off, a scrub that removes custom
properties keeps the label properties behind rather than taking the
classification with them.

#### Scrub with Recommended Settings

The Actions menu can turn what a report found into the settings that would have
removed it. **Scrub with Recommended Settings...** reads every finding the report
marked *preserved* or *report only* at medium severity or above, maps each to the
metadata option that governs it, and shows you the list before anything runs.

Three things are true of that list, by design:

- **It only ever turns options on.** Options you have switched off deliberately
  are never switched back on by accepting a recommendation, and nothing you have
  on is turned off.
- **Sensitivity labels are their own checkbox.** If the document carries a
  Microsoft Information Protection label, removing it is offered separately and
  left off unless you tick it, for the reasons above.
- **It does not change your saved settings** unless you tick *Save these as my
  settings*. Without that, the run uses the recommended options once and your own
  settings are untouched.

Findings that name an option this version of Marcut does not have are counted at
the bottom of the sheet rather than silently ignored. The action is unavailable
while Marcut is busy with another document.

#### Jump to setting

Every observation names the setting that governs it, and **Jump to setting** (on
the row's context menu) opens Settings > Metadata Cleaning with that option's
group expanded and the row itself highlighted. If the report names a setting this
version of Marcut does not have -- a report written by a newer build -- the
explorer says so instead of opening the sheet on nothing in particular.

#### Exporting and burning a report

The Actions menu holds the rest: **Open HTML Report**, **Save HTML + JSON...** and
**Share HTML Report...** (the HTML report is unchanged, and remains the artifact
to send someone), **Export Inventory JSON...** which writes the raw inventory out
byte-for-byte for your own tooling, and **Burn Report**.

Burning is for when the report itself is sensitive -- it lists, by design,
exactly the identities the document was carrying. It overwrites the report files
with random bytes and deletes them: the HTML, the JSON, and every part the report
exported for the explorer's previews. It then drops the document's entry from the
explorer. Two limits are worth knowing, because neither can be fixed from inside
the app:

- **If something else on your disk is a second name for one of those files (a
  hard link), Marcut deletes its own name and stops.** Overwriting would destroy
  data through a name Marcut does not own and cannot see. So the file's contents
  survive under the other name -- the burn removed the report, not the data.
- **A symbolic link inside the report folder is deleted, never followed.** Writing
  through one would overwrite whatever it points at, somewhere else entirely,
  while leaving the report untouched.


### Metadata cleaning options

Settings > Metadata Cleaning lists all 94 options in eight groups, each with a
short description and -- where turning it on changes something the reader of the
document can see -- an orange consequence line. The search box at the top of the
Settings window filters them, and the explorer's *Jump to setting* lands on an
individual row.

The first six groups cover the classic document properties and the parts Marcut
has always cleaned:

- **App Properties** (13) -- what the producing application wrote about the
  document: company, manager, total editing time, application and version,
  template, hyperlink base, document statistics, document security, and the
  shared/links/hyperlinks flags.
- **Core Properties** (15) -- the fields Word shows in Document Properties:
  author, last-modified-by, title, subject, keywords, comments, category,
  content status, created/modified/last-printed dates, revision number,
  identifier, language and version.
- **Custom Properties** (1) -- the arbitrary name/value pairs and custom XML a
  document-management system or a template attaches. (Sensitivity-label
  properties are held back from this one by their own option, in group 7.)
- **Document Structure** (15) -- things inside the document rather than around
  it: visible and hidden review comments, tracked changes, rsids, the document
  GUID, spell/grammar state, document variables, mail-merge data, data bindings,
  document versions, ink annotations, hidden text, invisible objects, headers
  and footers, and watermarks.
- **Embedded Content** (10) -- the thumbnail image, hyperlink URLs, image alt
  text, OLE objects, VBA macros, digital signatures, printer settings, embedded
  fonts, glossary/AutoText and fast-save data.
- **Advanced Hardening** (17) -- external link, UNC, user-profile and OLE source
  paths, internal URLs, image EXIF, custom style names, chart labels, form-field
  defaults, language settings, ActiveX controls, and six "nuclear option"
  switches that strip whole classes of markup (custom XML parts, non-standard
  and Microsoft extension namespaces, unknown relationships, orphaned parts,
  alternate-content blocks).

The two newest groups cover the surfaces beyond all of that:

- **Fingerprints & Identifiers** (16) -- who and which machine, rather than what the
  document says: the comment/revision author roster and its directory user ids,
  revision-author anonymization, editing-range editors, paragraph and list ids,
  the editor state (view, zoom, proofing locale, track-changes state), the style,
  font and theme fingerprints, Word's automatic bookmarks, identity and path
  field codes, date and revision field caches, hidden paste provenance, original
  image filenames, the extended Dublin Core properties a document-management
  system writes, and sensitivity labels.
- **Container & Nested Content** (6) -- the package rather than the text:
  normalizing the output container, scrubbing inside embedded objects and nested
  Office packages, chart source formulas and cached workbooks, Office add-in
  state, imported `altChunk` content, and replacing images Marcut could not
  parse.

Six of the options in those two groups are off under **Balanced** because they change how the document
reads or renders -- field caches, imported `altChunk` content, the editor state,
the style and font fingerprints, and chart sources -- and on under **Maximum**.
Two are off under *every* preset: **Sensitivity Labels**, for the policy reason
above, and **Replace Unparseable Images**, which drops a picture rather than
shipping one Marcut could not read.

### Redaction coverage by document part

The rules/LLM detection pipeline scans -- and, when a match is found, writes
track changes (`w:ins`/`w:del`) into -- every part of the DOCX that can carry
running text:

| Document part | Scanned for PII | Redacted with track changes |
| --- | --- | --- |
| Main body (paragraphs) | Yes | Yes |
| Tables (including nested tables, and tables inside headers/footers/footnotes/endnotes) | Yes | Yes |
| Headers and footers (default, first-page, even-page) | Yes | Yes |
| Footnotes | Yes | Yes |
| Endnotes | Yes | Yes |
| Textboxes / drawings (legacy VML and modern DrawingML) | Yes | Yes |
| Content controls / structured document tags (block-level and inline) | Yes | Yes |
| SmartArt diagram text (`word/diagrams/data*.xml`, `drawing*.xml`) | Yes | No -- replaced in place (see below) |
| Review comments (`word/comments.xml`) | No | No (see below) |

**SmartArt text is redacted, but not with track changes.** Text inside a
SmartArt diagram is scanned like any other text and replaced with the same
`[NAME_1]`-style placeholders. The replacement is written straight into the
diagram, because the diagram markup Word uses has no way to represent a
tracked change -- so those edits do **not** appear in Word's review pane and
cannot be accepted or rejected there. Word keeps the same text twice (the
diagram's data and its cached drawing) and Marcut redacts both copies, and
ships both: until this release the strongest metadata settings emptied the
cached drawing outright, so what reached the reader was the redacted data
copy and an empty rendering. Any run
that edits a diagram says so in the JSON report with a
`SMARTART_REDACTED_WITHOUT_TRACKING` warning naming the parts it changed;
review those diagrams visually in the output before sending it.

**Review comments are a documented exception.** Comment text itself (as
opposed to the body text a comment is anchored to) is never scanned by the
redaction pipeline. By default this is safe: the metadata-cleaning defaults
(`clean_review_comments_visible` and `clean_review_comments_hidden`, both
`True`) remove the entire comments part from the output, so no comment text
-- redacted or not -- ships at all. If you explicitly retain comments (for
example with `--no-clean-review-comments-visible`), any PII inside a
retained comment is **not** redacted and ships verbatim. In that case the
JSON report includes a `REVIEW_COMMENTS_NOT_SCANNED` warning so the gap is
disclosed rather than silent -- treat retained comments as unreviewed and
redact them manually in Word if they may contain sensitive information.

Similarly, `clean_headers_footers` (`True` by default) wholesale-removes
headers/footers as a metadata-hardening measure (a common letterhead/
branding leakage vector). If you disable it with `--no-clean-headers-footers`
to keep a required legend or page-numbering header, the table above applies:
any PII in the retained header/footer is redacted with track changes like
any other part.

### AI extraction failures fail the run closed

In `enhanced` (and other LLM-using) modes, long documents are split into
overlapping chunks and each chunk is analyzed by the local model
independently. If the model extraction for a chunk never succeeds -- after
its automatic retries -- Marcut does **not** fall back to redacting only
what the other chunks found. The entire run fails closed: no output DOCX is
written, and the JSON report is a failure report (`"status": "error"`) with
`"error_code": "AI_CHUNK_EXTRACTION_INCOMPLETE"` whose `technical_details`
names the exact document character range(s) that were never analyzed. This
is deliberate: for a privacy tool, silently shipping a "redacted" document
that skipped an unanalyzed range would be worse than failing the run --
retry with a smaller chunk size, a different model, or check that Ollama is
reachable, then re-run. This is separate from a processing-deadline abort
(`AI_PROCESSING_TIMEOUT`), which continues to fail the run the same way it
always has.

### Structured-PII rules are US-centric

The deterministic rules engine's structured-identifier patterns (`rules.py`:
SSN, phone, account/routing numbers, address) are scoped to **US formats**.
There is no dedicated pattern for non-US structured identifiers such as a UK
National Insurance number, an IBAN, or a non-US passport number. This is a
known, deliberate scope limit rather than an oversight -- these identifiers
follow country-specific formats/checksums that would need their own
validated patterns (and counter-example tests) to add safely, and a naive
pattern risks either high false positives or a false sense of coverage.

In practice this mostly matters for the `Rules Only` mode; in `Enhanced` mode
the LLM pass is not restricted to US formats and can still catch non-US
identifiers as free-text NAME/ORG/LOC-adjacent context, though it has no
dedicated validator for them either. If your documents contain non-US
structured identifiers you need redacted with confidence, treat that as
currently **unvalidated** for this tool -- review those fields manually
rather than relying on automatic detection.

## Troubleshooting
- "Ollama not installed": The CLI checks for the `ollama` binary in PATH. If your server is running but the binary is missing, install Ollama or fix PATH.
- Empty/low ORG or NAME detection: Ensure the model is running and selected (e.g., `--model qwen2.5:14b`).
- Excessive ORG detections: Use `--mode enhanced` and tune excluded words and system prompt.
