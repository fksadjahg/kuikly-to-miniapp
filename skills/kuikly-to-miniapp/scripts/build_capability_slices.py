#!/usr/bin/env python3
"""Materialize entry-responsibility Kotlin as bounded capability packets.

The repository-wide candidate/dependency index stays in analysis.json. This
script is the only default bridge from that canonical index into Agent-readable
raw source. It never materializes candidate-only files, never silently truncates
a Kotlin file, and records byte/range/hash evidence for Gate A and recovery.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import re
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path


DEFAULT_MAX_PACKET_BYTES = 64 * 1024

REQUEST_RE = re.compile(
    r"\b(?:getRequest|postRequest|postFormRequest|requestGet|requestPost|httpRequest|"
    r"elegantNetWorkRequest|ApiPaths|ResponseBean|ResponseData)\b"
)
INTERACTION_RE = re.compile(
    r"\b(?:openPage|toKuiklyPage|navigateToPage|toH5Page|toNativePage|closePage|"
    r"postNotify|addNotify|wgEvent|acquireModule|getModule|RouterUtil)\b"
)
STATE_RE = re.compile(
    r"\b(?:observable|observableList|observableMap|observableSet|ViewModel|state|computed)\b",
    re.IGNORECASE,
)
ASSET_RE = re.compile(
    r"\b(?:ImageUri|pageAssets|commonAssets|wgRes|wgRaw|src\s*\(|fontFamily)\b"
)
UI_RE = re.compile(
    r"\b(?:ComposeView|DeclarativeBaseView|ViewBuilder|View|Text|Image|List|Scroller|"
    r"PageList|attr\s*\{|event\s*\{|vif\s*\(|vfor\s*\()"
)
DECLARATION_LINE_RE = re.compile(
    r"^\s*(?:(?:public|private|protected|internal|open|final|abstract|sealed|data|"
    r"enum|annotation|value|inline|tailrec|suspend|operator|infix|override|expect|"
    r"actual|const|lateinit)\s+)*(?:class|object|interface|typealias|fun|val|var|"
    r"constructor|init)\b"
)


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def analysis_input_sha256(analysis: dict) -> str:
    """Hash collector facts while excluding slicer's own generated coverage."""
    stable = copy.deepcopy(analysis)
    coverage = stable.get("coverage") or {}
    coverage.pop("capability_context", None)
    generated_kinds = {
        "capability-source-missing",
        "candidate-only-materialization-attempt",
        "responsibility-source-not-materialized",
        "capability-packet-too-large",
    }
    coverage["collection_blockers"] = [
        item for item in coverage.get("collection_blockers") or []
        if not isinstance(item, dict) or item.get("kind") not in generated_kinds
    ]
    payload = json.dumps(stable, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return sha256_bytes(payload.encode("utf-8"))


def primary_capability(item: dict, source_path: str, text: str) -> str:
    path = str(item.get("path") or "")
    category = str(item.get("category") or "source")
    if path == source_path:
        return "entry"
    if category == "call-site" or item.get("depth") == "reverse":
        return "component-contract"
    if category in {"component", "page"}:
        return "ui"
    if category == "viewmodel":
        return "state"
    if category in {"network", "service", "bean"}:
        return "request"
    if category in {"router", "track"}:
        return "interaction"
    scores = {
        "request": len(REQUEST_RE.findall(text)),
        "interaction": len(INTERACTION_RE.findall(text)),
        "state": len(STATE_RE.findall(text)),
        "asset": len(ASSET_RE.findall(text)),
        "ui": len(UI_RE.findall(text)),
    }
    capability, score = max(scores.items(), key=lambda value: (value[1], value[0]))
    return capability if score else "supporting"


def packet_header(capability: str, index: int, max_packet_bytes: int) -> str:
    return "\n".join([
        f"# Kuikly capability packet: {capability}-{index}",
        "",
        "This packet contains complete Kotlin files or lossless source ranges selected",
        "from the entry-responsibility graph. Analyze only its assigned capability;",
        "query canonical artifacts by source ID when another capability is needed.",
        f"Packet budget: {max_packet_bytes} bytes. Candidate-only files are forbidden.",
        "",
    ]) + "\n"


def render_source(item: dict, text: str) -> str:
    fragment = item.get("_fragment") or {}
    range_note = ""
    if fragment:
        range_note = (
            f" Source range: chars {fragment['char_start']}..{fragment['char_end']} "
            f"(lines {fragment['line_start']}..{fragment['line_end']}, "
            f"part {fragment['part_index']}/{fragment['part_count']}); "
            f"fragment sha256: `{fragment['sha256']}`."
        )
    return "\n".join([
        f"## {item.get('relative_path') or item.get('path')}",
        "",
        f"Category: `{item.get('category')}`; depth: `{item.get('depth')}`; "
        f"reason: {item.get('reason')}.{range_note}",
        "",
        "```kotlin",
        text.rstrip(),
        "```",
        "",
    ])


def _max_end_for_bytes(text: str, start: int, byte_budget: int) -> int:
    """Return the largest character boundary whose UTF-8 bytes fit the budget."""
    low, high = start + 1, len(text)
    best = start
    while low <= high:
        middle = (low + high) // 2
        if len(text[start:middle].encode("utf-8")) <= byte_budget:
            best = middle
            low = middle + 1
        else:
            high = middle - 1
    return best


def split_source_losslessly(text: str, byte_budget: int) -> list[dict]:
    """Split source without dropping characters, preferring declaration boundaries.

    This is deliberately a materialization split, not a semantic omission. Normal
    files remain whole. Oversized files are partitioned into contiguous ranges;
    declaration or line boundaries are preferred, with a character-boundary
    fallback for generated literals/lines that individually exceed the budget.
    """
    if len(text.encode("utf-8")) <= byte_budget:
        return [{"char_start": 0, "char_end": len(text), "text": text}]

    line_starts = [0]
    for match in re.finditer(r"\n", text):
        if match.end() < len(text):
            line_starts.append(match.end())
    declaration_starts = [
        start for start in line_starts
        if DECLARATION_LINE_RE.match(text[start:text.find("\n", start) if "\n" in text[start:] else len(text)])
    ]

    ranges = []
    start = 0
    while start < len(text):
        hard_end = _max_end_for_bytes(text, start, byte_budget)
        if hard_end <= start:
            raise ValueError("source fragment budget cannot fit one UTF-8 character")
        if hard_end >= len(text):
            end = len(text)
        else:
            preferred_floor = start + max(1, (hard_end - start) * 3 // 5)
            boundaries = [
                value for value in declaration_starts
                if preferred_floor <= value <= hard_end
            ]
            if not boundaries:
                boundaries = [
                    value for value in line_starts
                    if preferred_floor <= value <= hard_end
                ]
            end = max(boundaries) if boundaries else hard_end
        ranges.append({"char_start": start, "char_end": end, "text": text[start:end]})
        start = end
    return ranges


def line_number_at(text: str, offset: int) -> int:
    return text.count("\n", 0, offset) + 1


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Build bounded Agent-readable capability packets from collector responsibility files."
    )
    parser.add_argument("--analysis", required=True, help="Collector analysis.json")
    parser.add_argument("--output-dir", help="Packet directory; default: <work>/source-slices")
    parser.add_argument("--manifest", help="Manifest path; default: <output-dir>/manifest.json")
    parser.add_argument("--context-budget", help="Budget report; default: <work>/context-budget.json")
    parser.add_argument("--read-ledger", help="Read ledger; default: <work>/source-read-ledger.json")
    parser.add_argument("--max-packet-bytes", type=int, default=DEFAULT_MAX_PACKET_BYTES)
    parser.add_argument(
        "--update-analysis",
        action="store_true",
        help="Write capability-context coverage and blockers back to analysis.json",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Exit 2 when packet/context blockers exist (Gate A uses the persisted blockers either way)",
    )
    parser.add_argument(
        "--mark-read",
        metavar="PACKET_ID",
        help="Record one packet injection/read after verifying analysis and packet hashes; do not rebuild",
    )
    args = parser.parse_args()

    analysis_path = Path(args.analysis).expanduser().resolve()
    analysis = read_json(analysis_path)
    work_dir = analysis_path.parent
    output_dir = (
        Path(args.output_dir).expanduser().resolve()
        if args.output_dir else work_dir / "source-slices"
    )
    output_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = (
        Path(args.manifest).expanduser().resolve()
        if args.manifest else output_dir / "manifest.json"
    )
    budget_path = (
        Path(args.context_budget).expanduser().resolve()
        if args.context_budget else work_dir / "context-budget.json"
    )
    ledger_path = (
        Path(args.read_ledger).expanduser().resolve()
        if args.read_ledger else work_dir / "source-read-ledger.json"
    )
    max_packet_bytes = max(4096, int(args.max_packet_bytes))
    if args.mark_read:
        if not manifest_path.is_file() or not ledger_path.is_file():
            raise SystemExit("cannot mark read before manifest and source-read-ledger.json exist")
        manifest = read_json(manifest_path)
        if manifest.get("analysis_sha256") != analysis_input_sha256(analysis):
            raise SystemExit("cannot mark stale packet read: analysis.json hash changed")
        packet = next(
            (
                item for item in manifest.get("packets") or []
                if item.get("packet_id") == args.mark_read
            ),
            None,
        )
        if not packet:
            raise SystemExit(f"unknown capability packet: {args.mark_read}")
        packet_path = Path(packet["path"])
        if not packet_path.is_file() or packet.get("sha256") != sha256_bytes(packet_path.read_bytes()):
            raise SystemExit(f"cannot mark stale/missing packet read: {args.mark_read}")
        ledger = read_json(ledger_path)
        read_at = datetime.now(timezone.utc).isoformat()
        for source in packet.get("source_paths") or []:
            entry = (ledger.get("sources") or {}).get(source)
            if not entry:
                raise SystemExit(f"packet source is missing from read ledger: {source}")
            entry["agent_read_count"] = int(entry.get("agent_read_count") or 0) + 1
            entry["read_status"] = "read"
            entry["last_read_at"] = read_at
            entry["last_packet_id"] = args.mark_read
            entry["last_packet_sha256"] = packet["sha256"]
        ledger.setdefault("packet_reads", []).append({
            "packet_id": args.mark_read,
            "packet_sha256": packet["sha256"],
            "read_at": read_at,
        })
        write_json(ledger_path, ledger)
        print(json.dumps({
            "status": "recorded",
            "packet_id": args.mark_read,
            "read_ledger": str(ledger_path),
        }, ensure_ascii=False, indent=2))
        return
    source_path = str(analysis.get("source_path") or "")
    reachable = analysis.get("entry_reachable_source_files") or []
    candidate_only_paths = {
        str(item.get("path"))
        for item in analysis.get("candidate_source_files") or []
        if item.get("discovery_status") == "candidate-only"
        or item.get("materialization") == "index-only"
    }

    previous_ledger = read_json(ledger_path) if ledger_path.is_file() else {}
    previous_ledger_sources = previous_ledger.get("sources") or {}
    grouped: dict[str, list[tuple[dict, str]]] = defaultdict(list)
    missing_sources = []
    forbidden_candidates = []
    seen_paths = set()
    for item in reachable:
        path_value = str(item.get("path") or "")
        if not path_value or path_value in seen_paths:
            continue
        seen_paths.add(path_value)
        if path_value in candidate_only_paths:
            forbidden_candidates.append(path_value)
            continue
        path = Path(path_value)
        if not path.is_file():
            missing_sources.append(path_value)
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        capability = primary_capability(item, source_path, text)
        # Leave enough room for packet/source metadata. Every source character
        # still appears in exactly one range when the file needs splitting.
        fragments = split_source_losslessly(text, max_packet_bytes - 4096)
        part_count = len(fragments)
        for part_index, fragment in enumerate(fragments, start=1):
            fragment_text = fragment.pop("text")
            fragment_item = dict(item)
            fragment_item["_fragment"] = {
                **fragment,
                "line_start": line_number_at(text, fragment["char_start"]),
                "line_end": line_number_at(text, fragment["char_end"]),
                "part_index": part_index,
                "part_count": part_count,
                "sha256": sha256_bytes(fragment_text.encode("utf-8")),
            }
            grouped[capability].append((fragment_item, fragment_text))

    packets = []
    over_budget_packets = []
    materialized_paths = set()
    ledger_sources = {}
    for capability in sorted(grouped, key=lambda value: (value != "entry", value)):
        packet_index = 1
        header = packet_header(capability, packet_index, max_packet_bytes)
        current_parts = [header]
        current_items = []

        def flush() -> None:
            nonlocal packet_index, header, current_parts, current_items
            if not current_items:
                return
            content = "".join(current_parts)
            payload = content.encode("utf-8")
            packet_id = f"{capability}-{packet_index}"
            packet_path = output_dir / f"{packet_id}.md"
            packet_path.write_bytes(payload)
            over_budget = len(payload) > max_packet_bytes
            packet_sources = sorted({str(item["path"]) for item in current_items})
            packet = {
                "packet_id": packet_id,
                "capability": capability,
                "path": str(packet_path),
                "bytes": len(payload),
                "sha256": sha256_bytes(payload),
                "over_budget": over_budget,
                "source_paths": packet_sources,
                "source_ranges": [
                    {
                        "source_path": str(item["path"]),
                        **(item.get("_fragment") or {}),
                    }
                    for item in current_items
                ],
                "policy": "read only when this capability/source ID is assigned",
            }
            packets.append(packet)
            if over_budget:
                over_budget_packets.append({
                    "packet_id": packet_id,
                    "bytes": len(payload),
                    "max_bytes": max_packet_bytes,
                    "source_paths": packet["source_paths"],
                    "next_action": "fix packet accounting; never truncate source or raise the Agent budget",
                })
            for item in current_items:
                source = str(item["path"])
                materialized_paths.add(source)
                previous = ledger_sources.get(source) or {}
                persisted = previous_ledger_sources.get(source) or {}
                source_sha = sha256_bytes(Path(source).read_bytes())
                persisted_is_fresh = persisted.get("sha256") == source_sha
                ledger_sources[source] = {
                    "sha256": source_sha,
                    "packet_ids": sorted(set(previous.get("packet_ids", [])) | {packet_id}),
                    "materialization_count": int(previous.get("materialization_count") or 0) + 1,
                    "agent_read_count": (
                        int(persisted.get("agent_read_count") or 0) if persisted_is_fresh else 0
                    ),
                    "read_status": (
                        persisted.get("read_status") if persisted_is_fresh
                        else "available-on-demand"
                    ),
                }
                if persisted_is_fresh:
                    for key in ("last_read_at", "last_packet_id", "last_packet_sha256"):
                        if persisted.get(key):
                            ledger_sources[source][key] = persisted[key]
            packet_index += 1
            header = packet_header(capability, packet_index, max_packet_bytes)
            current_parts = [header]
            current_items = []

        for item, text in grouped[capability]:
            section = render_source(item, text)
            projected = len(("".join(current_parts) + section).encode("utf-8"))
            if current_items and projected > max_packet_bytes:
                flush()
            current_parts.append(section)
            current_items.append(item)
            # This should only fire if metadata accounting changes. Large files
            # have already been partitioned into lossless source ranges.
            if len("".join(current_parts).encode("utf-8")) > max_packet_bytes:
                flush()
        flush()

    reachable_paths = {
        str(item.get("path")) for item in reachable if item.get("path")
    }
    missing_materialization = sorted(reachable_paths - materialized_paths - set(missing_sources))
    blockers = []
    if missing_sources:
        blockers.append({"kind": "capability-source-missing", "paths": sorted(missing_sources)})
    if forbidden_candidates:
        blockers.append({
            "kind": "candidate-only-materialization-attempt",
            "paths": sorted(forbidden_candidates),
        })
    if missing_materialization:
        blockers.append({
            "kind": "responsibility-source-not-materialized",
            "paths": missing_materialization,
        })
    blockers.extend({"kind": "capability-packet-too-large", **item} for item in over_budget_packets)

    manifest = {
        "schema_version": 1,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "status": "blocked" if blockers else "ready",
        "policy": "wide-index-narrow-materialization; packets are queried by capability/source ID",
        "analysis": str(analysis_path),
        "analysis_sha256": analysis_input_sha256(analysis),
        "max_packet_bytes": max_packet_bytes,
        "candidate_only_materialized_count": len(forbidden_candidates),
        "responsibility_source_count": len(reachable_paths),
        "materialized_source_count": len(materialized_paths),
        "lossless_range_policy": {
            "source_characters_omitted": 0,
            "normal_files_remain_whole": True,
            "oversized_files_use_contiguous_ranges": True,
        },
        "packets": packets,
        "blockers": blockers,
    }
    write_json(manifest_path, manifest)

    budget = {
        "schema_version": 1,
        "status": manifest["status"],
        "policy": {
            "simultaneous_packet_max_bytes": max_packet_bytes,
            "candidate_only_raw_source_allowed": False,
            "silent_truncation_allowed": False,
            "repeat_raw_source_without_hash_change_allowed": False,
        },
        "packet_count": len(packets),
        "peak_packet_bytes": max((item["bytes"] for item in packets), default=0),
        "total_materialized_bytes": sum(item["bytes"] for item in packets),
        "over_budget_packet_count": len(over_budget_packets),
        "candidate_only_materialized_count": len(forbidden_candidates),
        "blockers": blockers,
    }
    write_json(budget_path, budget)
    write_json(ledger_path, {
        "schema_version": 1,
        "policy": "use --mark-read only when a hash-verified packet is actually injected/read",
        "manifest": str(manifest_path),
        "sources": ledger_sources,
        "packet_reads": previous_ledger.get("packet_reads") or [],
    })

    if args.update_analysis:
        coverage = analysis.setdefault("coverage", {})
        coverage["capability_context"] = {
            "status": manifest["status"],
            "manifest": str(manifest_path),
            "manifest_sha256": sha256_bytes(manifest_path.read_bytes()),
            "context_budget": str(budget_path),
            "read_ledger": str(ledger_path),
            "packet_count": len(packets),
            "peak_packet_bytes": budget["peak_packet_bytes"],
            "max_packet_bytes": max_packet_bytes,
            "candidate_only_materialized_count": len(forbidden_candidates),
            "blockers": blockers,
        }
        existing = [
            item for item in coverage.get("collection_blockers") or []
            if not isinstance(item, dict)
            or item.get("kind") not in {
                "capability-source-missing",
                "candidate-only-materialization-attempt",
                "responsibility-source-not-materialized",
                "capability-packet-too-large",
            }
        ]
        coverage["collection_blockers"] = existing + blockers
        if blockers:
            coverage["complete_enough_to_claim_full_context"] = False
        write_json(analysis_path, analysis)

    print(json.dumps({
        "manifest": str(manifest_path),
        "context_budget": str(budget_path),
        "read_ledger": str(ledger_path),
        "status": manifest["status"],
        "packet_count": len(packets),
        "blocker_count": len(blockers),
    }, ensure_ascii=False, indent=2))
    if blockers and args.strict:
        raise SystemExit(2)


if __name__ == "__main__":
    main()
