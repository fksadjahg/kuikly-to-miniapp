#!/usr/bin/env python3
"""Build one converted Taro page/component in an isolated minimal app graph."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path


SOURCE_SUFFIXES = (".jsx", ".js", ".tsx", ".ts")


def write_text(path: Path, value: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(value, encoding="utf-8")


def resolve_entry(target: Path) -> Path:
    if target.is_file() and target.suffix in SOURCE_SUFFIXES:
        return target
    if target.is_dir():
        for name in ("index.jsx", "index.js", "index.tsx", "index.ts"):
            candidate = target / name
            if candidate.is_file():
                return candidate
    raise SystemExit(f"target has no Taro entry: {target}")


def without_suffix(path: Path) -> str:
    return path.with_suffix("").as_posix()


def detect_kind(relative_entry: Path, requested: str) -> str:
    if requested != "auto":
        return requested
    return "page" if "pages" in relative_entry.parts else "component"


def app_config(relative_entry: Path, kind: str) -> str:
    target_route = without_suffix(relative_entry)
    pages = ["__kuikly_target__/index"]
    subpackages = []
    if kind == "page":
        parts = relative_entry.parts
        if "pages" in parts and parts.index("pages") > 0:
            page_index = parts.index("pages")
            root = Path(*parts[:page_index]).as_posix()
            page = without_suffix(Path(*parts[page_index:]))
            subpackages.append({"root": root, "pages": [page]})
        else:
            pages.append(target_route)
    config = {
        "pages": pages,
        "window": {"navigationBarTitleText": "Kuikly Target Build"},
    }
    if subpackages:
        config["subPackages"] = subpackages
    return json.dumps(config, ensure_ascii=False, indent=8)


def app_source(relative_entry: Path, kind: str) -> str:
    config = app_config(relative_entry, kind)
    return f"""import Taro, {{ Component }} from '@tarojs/taro';
import {{ View }} from '@tarojs/components';
import './app.scss';

class TargetBuildApp extends Component {{
    config = {config};

    render() {{
        return <View />;
    }}
}}

Taro.render(<TargetBuildApp />, document.getElementById('app'));
"""


def harness_source(relative_entry: Path, kind: str) -> str:
    if kind == "component":
        target_import = "../" + without_suffix(relative_entry)
        body = f"""import TargetComponent from '{target_import}';

export default class TargetBuildPage extends Component {{
    config = {{ navigationBarTitleText: 'Component Target Build' }};

    render() {{
        return <View><TargetComponent /></View>;
    }}
}}
"""
    else:
        body = """export default class TargetBuildPage extends Component {
    config = { navigationBarTitleText: 'Page Target Build' };

    render() {
        return <View />;
    }
}
"""
    return """import Taro, { Component } from '@tarojs/taro';
import { View } from '@tarojs/components';
""" + body


def prepare_project(project: Path, miniapp_root: Path, entry: Path, kind: str) -> Path:
    source_root = miniapp_root / "src"
    relative_entry = entry.relative_to(source_root)
    for name in ("node_modules", "config", "package.json", "project.config.json"):
        source = miniapp_root / name
        if source.exists():
            (project / name).symlink_to(source, target_is_directory=source.is_dir())

    target_top = relative_entry.parts[0]
    (project / "src").mkdir(parents=True, exist_ok=True)
    (project / "src" / target_top).symlink_to(
        source_root / target_top,
        target_is_directory=(source_root / target_top).is_dir(),
    )
    write_text(project / "src" / "app.jsx", app_source(relative_entry, kind))
    write_text(
        project / "src" / "app.scss",
        "@import '@assets/styles/iconfont.scss';\n",
    )
    write_text(
        project / "src" / "__kuikly_target__" / "index.jsx",
        harness_source(relative_entry, kind),
    )
    return relative_entry


def expected_artifact(output_root: Path, relative_entry: Path) -> Path:
    return output_root / relative_entry.with_suffix("")


def verify_artifact(base: Path) -> list[str]:
    missing = []
    for suffix in (".js", ".json", ".wxml"):
        artifact = Path(f"{base}{suffix}")
        if not artifact.is_file() or artifact.stat().st_size == 0:
            missing.append(str(artifact))
    return missing


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--miniapp-root", required=True)
    parser.add_argument("--target", required=True, help="Converted page/component entry or directory")
    parser.add_argument("--kind", choices=("auto", "page", "component"), default="auto")
    parser.add_argument("--output-root", required=True, help="Isolated weapp output directory")
    parser.add_argument("--manifest", help="Optional target-build evidence JSON")
    parser.add_argument("--prepare-only", action="store_true", help="Create/inspect the isolated graph without invoking Taro")
    args = parser.parse_args()

    miniapp_root = Path(args.miniapp_root).expanduser().resolve()
    source_root = miniapp_root / "src"
    entry = resolve_entry(Path(args.target).expanduser().resolve())
    try:
        relative_entry = entry.relative_to(source_root)
    except ValueError as exc:
        raise SystemExit(f"target must be under {source_root}: {entry}") from exc
    kind = detect_kind(relative_entry, args.kind)
    output_root = Path(args.output_root).expanduser().resolve()
    if output_root in {miniapp_root, source_root, Path("/")} or miniapp_root in output_root.parents:
        raise SystemExit("output-root must be an isolated directory outside the miniapp source tree")

    started = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="kuikly-target-taro-") as temp_value:
        project = Path(temp_value)
        relative_entry = prepare_project(project, miniapp_root, entry, kind)
        if args.prepare_only:
            payload = {
                "status": "prepared",
                "kind": kind,
                "target": str(entry),
                "relative_entry": relative_entry.as_posix(),
                "app_config": json.loads(app_config(relative_entry, kind)),
            }
            print(json.dumps(payload, ensure_ascii=False, indent=2))
            return

        taro = project / "node_modules" / ".bin" / "taro"
        if not taro.is_file():
            raise SystemExit(f"Taro executable is missing: {miniapp_root / 'node_modules/.bin/taro'}")
        command = [str(taro), "build", "--type", "weapp"]
        result = subprocess.run(
            command,
            cwd=project,
            env={**os.environ, "KUIKLY_TARGET_BUILD": "1"},
            check=False,
        )
        if result.returncode:
            raise SystemExit(result.returncode)
        generated = project / "dist" / "weapp"
        if not generated.is_dir():
            raise SystemExit(f"target build did not create {generated}")
        if output_root.exists():
            shutil.rmtree(output_root)
        output_root.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(generated, output_root)

    artifact_base = expected_artifact(output_root, relative_entry)
    missing = verify_artifact(artifact_base)
    if missing:
        raise SystemExit("target build artifacts missing: " + ", ".join(missing))
    payload = {
        "schema_version": 1,
        "status": "passed",
        "scope": "target-only",
        "kind": kind,
        "target": str(entry),
        "relative_entry": relative_entry.as_posix(),
        "output_root": str(output_root),
        "compiled_entry": str(artifact_base),
        "elapsed_seconds": round(time.monotonic() - started, 3),
    }
    if args.manifest:
        manifest = Path(args.manifest).expanduser().resolve()
        manifest.parent.mkdir(parents=True, exist_ok=True)
        manifest.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(payload, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
