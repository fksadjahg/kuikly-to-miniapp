#!/usr/bin/env bash
set -euo pipefail

miniapp_root="$1"
package_root="$2"
page_slug="$3"
# Optional 4th arg or env: Kuikly feature dir for DTO/swipe contract checks.
kuikly_source="${4:-${KUIKLY_SOURCE:-}}"

page_dir="$miniapp_root/src/$package_root/pages/$page_slug"
app_file="$miniapp_root/src/app.jsx"
route_snippet="'pages/$page_slug/index'"

test -f "$page_dir/index.jsx"
test -f "$page_dir/index.scss"
test -f "$page_dir/conversion-report.json"
grep -q "$route_snippet" "$app_file"

python3 "$(dirname "$0")/validate_pre_delivery.py" \
    --miniapp-root "$miniapp_root" \
    --target "$page_dir" \
    --route "$package_root/pages/$page_slug/index"

python3 "$(dirname "$0")/validate_taro2_render_scope.py" "$page_dir"

if [[ -n "$kuikly_source" ]]; then
    python3 "$(dirname "$0")/validate_source_target_contracts.py" \
        --source "$kuikly_source" \
        --target "$page_dir"
fi

compiled_page_dir="$miniapp_root/dist/weapp/$package_root/pages/$page_slug"
test -d "$compiled_page_dir" || {
    echo "Compiled page directory does not exist: $compiled_page_dir" >&2
    echo "Run the relevant Taro weapp build before validate_output.sh." >&2
    exit 1
}

compiled_page_wxml="$compiled_page_dir/index.wxml"
compiled_page_js="$compiled_page_dir/index.js"
test -s "$compiled_page_wxml" || {
    echo "Compiled page WXML is missing or empty: $compiled_page_wxml" >&2
    exit 1
}
test -s "$compiled_page_js" || {
    echo "Compiled page JS is missing or empty: $compiled_page_js" >&2
    exit 1
}

python3 "$(dirname "$0")/validate_pre_delivery.py" \
    --miniapp-root "$miniapp_root" \
    --target "$page_dir" \
    --compiled-entry "$package_root/pages/$page_slug/index" \
    --validate-wxml

wxml_count=0
while IFS= read -r compiled_wxml; do
    wxml_count=$((wxml_count + 1))
    python3 "$(dirname "$0")/validate_taro2_wxml_bindings.py" "$compiled_wxml"
done < <(find "$compiled_page_dir" -name '*.wxml' -type f | sort)
test "$wxml_count" -gt 0

echo "Validated engineering source and compiled output for $package_root/pages/$page_slug/index"
echo "NOTE: validate_output.sh does not validate Kuikly visual parity; Gate C still requires exhaustive ui-static-matrix.json plus independent source-target node/pixel validation, with screenshots added when runtime is available."
