#!/usr/bin/env python3
"""Detect missing Kuikly pages and optionally create explicit batch scaffolds."""

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory


def run(cmd):
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        raise SystemExit(result.stderr.strip() or result.stdout.strip())
    return result.stdout.strip()


def to_snake(name: str) -> str:
    if "_" in name and name.lower() == name:
        return name
    name = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", name)
    return re.sub(r"[^a-zA-Z0-9]+", "_", name).strip("_").lower()


def strip_comments(text: str) -> str:
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    return re.sub(r"^\s*//.*$", "", text, flags=re.M)


def resolve_constant_value(kuikly_root: Path, constant_name: str, object_name=None):
    pattern = re.compile(
        rf'const\s+val\s+{re.escape(constant_name)}\s*=\s*"([^"]+)"'
    )
    for config_path in kuikly_root.rglob("PageConfig.kt"):
        text = config_path.read_text(encoding="utf-8")
        if object_name:
            object_pattern = re.compile(
                rf"object\s+{re.escape(object_name)}\s*\{{(.*?)\n\s*\}}",
                re.S,
            )
            object_match = object_pattern.search(text)
            if object_match:
                match = pattern.search(object_match.group(1))
                if match:
                    return match.group(1)
        match = pattern.search(text)
        if match:
            return match.group(1)
    return None


def parse_page_id(text: str, kuikly_root: Path):
    match = re.search(r"@Page\(([^)]+)\)", text)
    if not match:
        return None
    raw = match.group(1).split(",")[0].strip()
    if raw.startswith('"') and raw.endswith('"'):
        return raw.strip('"')
    parts = [item.strip() for item in raw.split(".") if item.strip()]
    constant_name = parts[-1] if parts else raw
    object_name = parts[-2] if len(parts) >= 2 else None
    return resolve_constant_value(
        kuikly_root, constant_name, object_name
    ) or constant_name


def load_route_map(skill_root: Path):
    path = skill_root / "references" / "miniapp" / "page-route-map.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def detect_payload(kuikly_root: Path, miniapp_root: Path, package_root: str):
    route_map = load_route_map(Path(__file__).resolve().parents[1])
    missing = []
    for file_path in kuikly_root.rglob("*.kt"):
        text = strip_comments(file_path.read_text(encoding="utf-8"))
        if "@Page(" not in text or "class " not in text:
            continue
        page_id = parse_page_id(text, kuikly_root)
        if not page_id:
            continue
        route_info = route_map.get(page_id, {})
        route_package = route_info.get("package_root", package_root)
        slug = route_info.get("page_slug", to_snake(page_id))
        target_dir = miniapp_root / "src" / route_package / "pages" / slug
        if not target_dir.exists():
            missing.append({
                "source_path": str(file_path),
                "page_id": page_id,
                "suggested_slug": slug,
                "package_root": route_package,
                "target_dir": str(target_dir),
            })
    return {
        "kuikly_root": str(kuikly_root),
        "miniapp_root": str(miniapp_root),
        "package_root": package_root,
        "missing_pages": missing,
    }


def detect(args):
    payload = detect_payload(
        Path(args.kuikly_root).resolve(),
        Path(args.miniapp_root).resolve(),
        args.package_root.strip("/"),
    )
    text = json.dumps(payload, ensure_ascii=False, indent=2)
    if args.output:
        output = Path(args.output).resolve()
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(text, encoding="utf-8")
    else:
        print(text)


def sync(args):
    script_dir = Path(__file__).resolve().parent
    kuikly_root = Path(args.kuikly_root).resolve()
    miniapp_root = Path(args.miniapp_root).resolve()
    package_root = args.package_root.strip("/")
    pages = detect_payload(
        kuikly_root, miniapp_root, package_root
    )["missing_pages"][:args.limit]
    if not pages:
        print("No missing pages detected.")
        return
    app_file = miniapp_root / "src" / "app.jsx"
    for page in pages:
        page_package_root = page.get("package_root") or package_root
        target_dir = (
            miniapp_root / "src" / page_package_root
            / "pages" / page["suggested_slug"]
        )
        with TemporaryDirectory(prefix="kuikly-sync-page-") as temp_value:
            work_dir = Path(temp_value)
            run([
                sys.executable, str(script_dir / "prepare_conversion.py"),
                page["source_path"], "--mode", "create",
                "--kuikly-root", str(kuikly_root),
                "--miniapp-root", str(miniapp_root),
                "--package-root", page_package_root,
                "--slug", page["suggested_slug"],
                "--target", str(target_dir),
                "--work-dir", str(work_dir),
            ])
            command = [
                sys.executable, str(script_dir / "generate_miniapp_page.py"),
                "--source", page["source_path"],
                "--analysis", str(work_dir / "analysis.json"),
                "--source-analysis", str(work_dir / "source-analysis.json"),
                "--miniapp-root", str(miniapp_root),
                "--package-root", page_package_root,
                "--slug", page["suggested_slug"],
                "--scaffold-only",
            ]
            if args.force:
                command.append("--force")
            run(command)
            report_path = target_dir / "conversion-report.md"
            report_result = subprocess.run([
                sys.executable, str(script_dir / "finalize_conversion_report.py"),
                "--source-analysis", str(work_dir / "source-analysis.json"),
                "--mapping", str(work_dir / "mapping-inventory.draft.json"),
                "--source", page["source_path"],
                "--miniapp-root", str(miniapp_root),
                "--target", str(target_dir),
                "--output-md", str(report_path),
            ], capture_output=True, text=True)
            if not report_path.is_file():
                raise SystemExit(
                    report_result.stderr.strip()
                    or report_result.stdout.strip()
                    or f"Failed to write scaffold report: {report_path}"
                )
        run([
            sys.executable, str(script_dir / "register_route.py"),
            "--app-file", str(app_file),
            "--package-root", page_package_root,
            "--page-path", f"pages/{page['suggested_slug']}/index",
        ])
        print(
            f"Synced {page['page_id']} -> "
            f"{page_package_root}/pages/{page['suggested_slug']}/index"
        )


def add_common_arguments(parser):
    parser.add_argument("--kuikly-root", required=True)
    parser.add_argument("--miniapp-root", required=True)
    parser.add_argument("--package-root", default="package-list")


def main():
    parser = argparse.ArgumentParser(
        description="Detect or scaffold missing Kuikly pages."
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    detect_parser = subparsers.add_parser("detect")
    add_common_arguments(detect_parser)
    detect_parser.add_argument("--output")
    detect_parser.set_defaults(handler=detect)
    sync_parser = subparsers.add_parser("sync")
    add_common_arguments(sync_parser)
    sync_parser.add_argument("--limit", type=int, default=1)
    sync_parser.add_argument("--force", action="store_true")
    sync_parser.set_defaults(handler=sync)
    args = parser.parse_args()
    args.handler(args)


if __name__ == "__main__":
    main()
