import argparse
import json
import os
import shlex
import sys
from collections import Counter

from .docx_pkg.inventory import INVENTORY_ENV_FLAG
from .docx_pkg.settings import CLI_ARG_PAIRS, positive_flag_for
from .preflight import ensure_ollama_ready
from .progress import create_progress_callback, ProgressEvent
from .unified_redactor import run_unified_redaction
from .model_config import default_model_id, default_temperature, default_skip_confidence


def _parse_mode(value: str) -> str:
    normalized = (value or "").strip().lower().replace("-", "_").replace(" ", "_")
    if normalized == "strict":
        normalized = "rules"
    if normalized not in {"rules", "enhanced", "rules_override", "constrained_overrides", "llm_overrides"}:
        raise argparse.ArgumentTypeError(
            f"Invalid mode '{value}'. Choose from rules, enhanced, rules_override, "
            "constrained_overrides, or llm_overrides."
        )
    return normalized


def _add_metadata_flags(parser: argparse.ArgumentParser) -> None:
    """Register the metadata preset/settings/override flags on a subcommand.

    Shared by ``redact`` and ``inspect`` so ``CLI_ARG_PAIRS`` is turned into
    argparse flags in exactly one place -- a new setting reaches both
    subcommands by appearing in that table, and nowhere else.
    """
    parser.add_argument(
        "--metadata-preset",
        choices=["maximum", "balanced", "none", "custom"],
        default=None,
        help="Metadata cleaning preset for scrub behavior."
    )
    parser.add_argument(
        "--metadata-settings-json",
        default=None,
        help="Full metadata settings JSON payload (field->bool) for exact checkbox parity."
    )
    parser.add_argument(
        "--metadata-args",
        default=None,
        help="Raw metadata override flags string (e.g. '--no-clean-headers-footers --clean-created-date')."
    )
    parser.add_argument(
        "--no-clean-review-comments",
        dest="metadata_overrides",
        action="append_const",
        const="--no-clean-review-comments",
        help=argparse.SUPPRESS
    )
    parser.add_argument(
        "--clean-review-comments",
        dest="metadata_overrides",
        action="append_const",
        const="--clean-review-comments",
        help=argparse.SUPPRESS
    )
    for no_clean_flag, _field in CLI_ARG_PAIRS:
        clean_flag = positive_flag_for(no_clean_flag)
        parser.add_argument(
            no_clean_flag,
            dest="metadata_overrides",
            action="append_const",
            const=no_clean_flag,
            help=argparse.SUPPRESS
        )
        parser.add_argument(
            clean_flag,
            dest="metadata_overrides",
            action="append_const",
            const=clean_flag,
            help=argparse.SUPPRESS
        )


def _apply_metadata_env(args: argparse.Namespace) -> None:
    """Translate the metadata flags into the MARCUT_* env the pipeline reads."""
    metadata_overrides = list(getattr(args, "metadata_overrides", []) or [])
    raw_metadata_args = getattr(args, "metadata_args", None)
    if raw_metadata_args:
        metadata_overrides.extend(shlex.split(raw_metadata_args))
    metadata_args_value = " ".join(metadata_overrides).strip()
    if metadata_args_value:
        os.environ["MARCUT_METADATA_ARGS"] = metadata_args_value
    else:
        os.environ.pop("MARCUT_METADATA_ARGS", None)

    if getattr(args, "metadata_preset", None):
        os.environ["MARCUT_METADATA_PRESET"] = args.metadata_preset
    else:
        os.environ.pop("MARCUT_METADATA_PRESET", None)

    if getattr(args, "metadata_settings_json", None):
        os.environ["MARCUT_METADATA_SETTINGS_JSON"] = args.metadata_settings_json
    else:
        os.environ.pop("MARCUT_METADATA_SETTINGS_JSON", None)


def run_inspect(args: argparse.Namespace) -> int:
    """``marcut inspect``: write a metadata report without touching the document.

    Returns the process exit code: 0 on success (every part inspected);
    2 on failure (the report could not be built at all); 3 on a partial
    success -- the report was written, but at least one XML part exceeded
    ``MARCUT_OPC_XML_PARSE_MAX_BYTES`` and was skipped
    (``INVENTORY_PART_TOO_LARGE``), so the inventory is incomplete for
    that part, or the package is password-protected and only its
    encryption scheme could be reported (``PACKAGE_ENCRYPTED``).
    """
    from . import pipeline

    _apply_metadata_env(args)
    # The inspect subcommand exists to surface the v2 inventory, so it opts in
    # for the caller rather than making them remember the env var.
    os.environ[INVENTORY_ENV_FLAG] = "1"

    ok, error, report, json_path, html_path = pipeline.metadata_report_only(
        args.inp,
        args.report,
        getattr(args, "debug", False),
        generate_html=not args.no_html,
    )
    if not ok:
        print(f"Metadata inspection failed: {error}", file=sys.stderr)
        return 2

    inventory = report.get("inventory") or {}
    observations = inventory.get("observations") or []
    print(f"Inspected: {args.inp}")
    print(f"JSON report: {json_path}")
    if html_path:
        print(f"HTML report: {html_path}")
    print(f"Observations: {len(observations)}")
    counts = Counter(str(obs.get("severity", "unknown")) for obs in observations)
    for severity in ("critical", "high", "medium", "low", "info"):
        if counts.get(severity):
            print(f"  {severity:<8} {counts[severity]}")
    identities = inventory.get("identities") or []
    if identities:
        print(f"Identities: {len(identities)}")
    # N6: report["warnings"] now carries the inventory builder's own
    # warnings too (INVENTORY_PART_TOO_LARGE, INVENTORY_OVER_BUDGET,
    # SCRUB_ACTION_UNMATCHED, truncation warnings) -- pipeline._attach_inventory
    # merges them in, deduplicated, so a single pass over this one list is
    # enough; no separate read of report["inventory"]["warnings"] needed.
    report_warnings = report.get("warnings") or []
    for warning in report_warnings:
        print(f"  warning: {warning.get('code')}: {warning.get('message')}", file=sys.stderr)
    # Partial: the report exists but the inventory could not cover the
    # whole document -- a part too large to parse, or a package whose every
    # part is ciphertext (PACKAGE_ENCRYPTED, coverage gap C).
    partial = any(
        w.get("code") in ("INVENTORY_PART_TOO_LARGE", "PACKAGE_ENCRYPTED")
        for w in report_warnings
    )
    return 3 if partial else 0


def build():
    p = argparse.ArgumentParser(prog="marcut", description="Marcut: local DOCX redaction")
    sp = p.add_subparsers(dest="cmd", required=True)
    r = sp.add_parser("redact", help="Redact a DOCX file")
    r.add_argument("--in", dest="inp", required=True)
    r.add_argument("--out", dest="out", required=True)
    r.add_argument("--report", dest="report", required=True)
    r.add_argument(
        "--mode",
        type=_parse_mode,
        choices=["rules", "enhanced", "rules_override", "constrained_overrides", "llm_overrides"],
        default="enhanced",
        help="rules (rules-only), enhanced/rules_override (rules + AI), constrained_overrides, llm_overrides.",
    )
    r.add_argument("--backend", choices=["ollama", "llama_cpp", "mock"], default="ollama")
    r.add_argument("--model", default=default_model_id())
    r.add_argument("--llama-gguf", default=None)
    r.add_argument("--threads", type=int, default=4)
    r.add_argument("--chunk-tokens", type=int, default=1000)
    r.add_argument("--overlap", type=int, default=150)
    r.add_argument("--temp", type=float, default=default_temperature())
    r.add_argument("--seed", type=int, default=42)
    r.add_argument("--llm-skip-confidence", type=float, default=default_skip_confidence())
    r.add_argument("--llm-concurrency", type=int, default=2)
    r.add_argument("--think", action="store_true", help="Enable Ollama thinking mode when the selected model supports it.")
    r.add_argument("--format-schema", default=None, help="JSON schema path or inline JSON for Ollama structured output.")
    r.add_argument(
        "--rationale",
        action="store_true",
        default=None,
        help=(
            "Generate a redaction rationale for each entity in the audit report. "
            "Omit to fall back to the MARCUT_GENERATE_RATIONALE environment variable "
            "(default: off)."
        ),
    )
    r.add_argument("--no-qa", action="store_true")
    r.add_argument("--debug", action="store_true")
    r.add_argument("--timing", action="store_true", help="Show detailed phase timing breakdown")
    r.add_argument("--llm-detail", action="store_true", help="Show detailed LLM sub-phase timing (implies --timing)")
    _add_metadata_flags(r)

    i = sp.add_parser(
        "inspect",
        help="Report a DOCX file's metadata without modifying it",
        description=(
            "Report a DOCX file's metadata without modifying it. "
            "Exit codes: 0 success, 2 failure, 3 partial success (an XML part "
            "exceeded MARCUT_OPC_XML_PARSE_MAX_BYTES and was skipped)."
        ),
    )
    i.add_argument("--in", dest="inp", required=True)
    i.add_argument("--report", dest="report", required=True)
    i.add_argument("--no-html", action="store_true", help="Write only the JSON report.")
    i.add_argument("--debug", action="store_true")
    _add_metadata_flags(i)

    return p


def main():
    a = build().parse_args()

    if a.cmd == "inspect":
        sys.exit(run_inspect(a))

    format_schema = None
    if getattr(a, "format_schema", None):
        schema_arg = a.format_schema
        if os.path.exists(schema_arg):
            with open(schema_arg, "r", encoding="utf-8") as fh:
                format_schema = json.load(fh)
        else:
            try:
                format_schema = json.loads(schema_arg)
            except json.JSONDecodeError as exc:
                raise SystemExit(f"--format-schema must be a JSON file path or inline JSON: {exc}") from exc

    _apply_metadata_env(a)

    # Create CLI progress callback that outputs messages for SwiftUI parsing.
    # The single progress_callback registered for a run (bridge schema
    # migration follow-up, issue #96) now receives every `ProgressEvent`
    # variant -- the rich phase_update as well as the mass-event types
    # emitted during LLM extraction -- so this must check `.type` before
    # touching phase-only fields like `phase_name`/`overall_progress`,
    # which only exist on the phase_update variant. Mass events are not
    # printed again here: the unified emission helper already put their raw
    # JSON on stdout unconditionally (the channel `ingestProgressPayload`
    # on the Swift side parses), so re-printing them as MARCUT_STATUS would
    # just duplicate that line.
    def cli_progress_callback(update: ProgressEvent):
        try:
            if update.type != "phase_update":
                return
            # Output structured progress messages that SwiftUI can parse
            print(f"MARCUT_PROGRESS: {update.phase_name} | Stage: {update.phase_progress:.1%} | Overall: {update.overall_progress:.1%} | Remaining: {update.estimated_remaining:.0f}s")
            if update.message:
                print(f"MARCUT_STATUS: {update.message}")
            sys.stdout.flush()  # Ensure immediate output for real-time parsing
        except Exception as e:
            if a.debug:
                print(f"Progress callback error: {e}")
    
    progress_callback = create_progress_callback(cli_progress_callback)
    
    # Run preflight checks only when using real LLM backends
    if a.cmd == "redact":
        if a.mode != "rules" and a.backend == "ollama":
            print(f"Running Ollama preflight checks for {a.mode} mode...")
            ensure_ollama_ready(model_name=a.model)
            print("")
        else:
            print(f"Skipping Ollama preflight checks (mode: {a.mode}, backend: {a.backend})")

    try:
        # Use unified redactor for consistent behavior between GUI and CLI
        result = run_unified_redaction(
            input_path=a.inp,
            output_path=a.out,
            report_path=a.report,
            mode=a.mode,
            model=a.model,
            backend=a.backend,
            debug=a.debug,
            chunk_tokens=a.chunk_tokens,
            overlap=a.overlap,
            temperature=a.temp,
            seed=a.seed,
            llm_skip_confidence=a.llm_skip_confidence,
            llama_gguf=a.llama_gguf,
            threads=a.threads,
            llm_concurrency=a.llm_concurrency,
            log_path=f"/tmp/marcut_cli_{a.mode}_{a.model.replace(':', '_')}.log" if a.debug else None,
            timing=getattr(a, 'timing', False) or getattr(a, 'llm_detail', False),
            llm_detail=getattr(a, 'llm_detail', False),
            progress_callback=progress_callback,
            think_mode=a.think,
            format_schema=format_schema,
            generate_rationale=a.rationale,
        )

        if result['success']:
            print("✅ Redaction completed successfully")
            print(f"   Entities detected: {result['entity_count']}")
            print(f"   Processing time: {result['duration']:.2f}s")
            
            # Show timing breakdown if requested
            if (getattr(a, 'timing', False) or getattr(a, 'llm_detail', False)) and 'phase_timings' in result:
                total = result['duration']
                print("\n📊 Phase Timing Breakdown:")
                print(f"   {'Phase':<20} {'Time':>8} {'Pct':>6}")
                print(f"   {'-'*20} {'-'*8} {'-'*6}")
                for phase, duration in result['phase_timings'].items():
                    pct = (duration / total * 100) if total > 0 else 0
                    print(f"   {phase:<20} {duration:>7.2f}s {pct:>5.1f}%")
                # Identify bottleneck
                if result['phase_timings']:
                    bottleneck = max(result['phase_timings'].items(), key=lambda x: x[1])
                    print(f"\n   ⚡ Bottleneck: {bottleneck[0]} ({bottleneck[1]:.2f}s, {bottleneck[1]/total*100:.0f}%)")
            
            # Show LLM sub-phase detail if requested
            if getattr(a, 'llm_detail', False) and 'llm_timing' in result:
                llm = result['llm_timing']
                llm_total = llm.get('http_request', 0)
                print("\n🔬 LLM Sub-Phase Detail:")
                print(f"   {'Sub-Phase':<22} {'Time':>8} {'Pct':>6}")
                print(f"   {'-'*22} {'-'*8} {'-'*6}")
                sub_phases = [
                    ('Model Load', llm.get('ollama_model_load', 0)),
                    ('Prompt Processing', llm.get('ollama_prompt_eval', 0)),
                    ('Token Generation', llm.get('ollama_generation', 0)),
                    ('Network Overhead', llm.get('network_overhead', 0)),
                    ('Response Parsing', llm.get('response_parse', 0)),
                    ('Entity Location', llm.get('entity_locate', 0)),
                ]
                for name, dur in sub_phases:
                    pct = (dur / llm_total * 100) if llm_total > 0 else 0
                    print(f"   {name:<22} {dur:>7.3f}s {pct:>5.1f}%")
                print(f"\n   📈 Tokens: {llm.get('prompt_tokens', 0)} in → {llm.get('output_tokens', 0)} out")
                if llm.get('ollama_generation', 0) > 0:
                    tok_per_sec = llm.get('output_tokens', 0) / llm.get('ollama_generation', 1)
                    print(f"   ⚡ Speed: {tok_per_sec:.1f} tokens/sec")
            sys.exit(0)
        else:
            print(f"❌ Redaction failed: {result['error']}", file=sys.stderr)
            sys.exit(result['exit_code'])

    except KeyboardInterrupt:
        print("Operation cancelled by user", file=sys.stderr)
        sys.exit(130)


if __name__ == "__main__":
    main()
