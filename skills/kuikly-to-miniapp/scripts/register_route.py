#!/usr/bin/env python3
import argparse
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description="Register a page route inside miniapp src/app.jsx.")
    parser.add_argument("--app-file", required=True, help="Path to src/app.jsx")
    parser.add_argument("--package-root", required=True, help="Subpackage root, for example package-list")
    parser.add_argument("--page-path", required=True, help="Relative path under the package root, for example pages/foo/index")
    args = parser.parse_args()

    app_file = Path(args.app_file).resolve()
    package_root = args.package_root.strip("/")
    page_path = args.page_path.strip("/")
    text = app_file.read_text(encoding="utf-8")

    if f"root: '{package_root}'" not in text:
        raise SystemExit(f"Could not find subpackage root '{package_root}' in {app_file}")
    if f"'{page_path}'" in text:
        print("Route already registered.")
        return

    anchor = f"root: '{package_root}'"
    anchor_index = text.find(anchor)
    pages_index = text.find("pages: [", anchor_index)
    close_index = text.find("]", pages_index)
    close_line_start = text.rfind("\n", 0, close_index) + 1
    close_indent = text[close_line_start:close_index]
    insertion = f"{close_indent}    '{page_path}',\n"
    text = text[:close_line_start] + insertion + text[close_line_start:]

    app_file.write_text(text, encoding="utf-8")
    print(f"Registered {package_root}/{page_path}")


if __name__ == "__main__":
    main()
