#!/usr/bin/env python3
import argparse
import json
import re
import subprocess
import sys
from pathlib import Path


DIRECT_COMPONENT_TARGETS = {
    "View": "@tarojs/components.View",
    "Text": "@tarojs/components.Text",
    "Image": "@tarojs/components.Image",
    "Input": "@tarojs/components.Input",
    "TextArea": "@tarojs/components.Textarea",
    "Button": "@tarojs/components.Button or project button",
    "Switch": "@tarojs/components.Switch",
    "CheckBox": "@tarojs/components.Checkbox/CheckboxGroup",
    "Slider": "@tarojs/components.Slider",
    "Video": "@tarojs/components.Video",
    "Spacer": "margin/padding or a sized Taro View",
}

COMPOSED_COMPONENT_TARGETS = {
    "RichText": "RichText nodes or composed Text/Image/business components",
    "Span": "nested Text or RichText text node",
    "ImageSpan": "RichText image node or composed Image",
    "PlaceholderSpan": "segmented Text/Image/business component layout",
    "List": "page scroll or ScrollView plus pagination/performance plan",
    "Scroller": "@tarojs/components.ScrollView",
    "PageList": "Swiper plus SwiperItem",
    "SliderPage": "Swiper plus SwiperItem",
    "Tabs": "existing project tabs plus Swiper",
    "Refresh": "onPullDownRefresh or verified ScrollView refresher",
    "FooterRefresh": "onReachBottom plus project LoadMore",
    "Hover": "existing sticky component, CSS sticky, or fixed mirror",
    "ScrollPicker": "Picker selector/multiSelector or custom sheet",
    "DatePicker": "Picker date/time or custom date component",
    "WGColor": "SCSS color token or theme variable",
    "WGFont": "SCSS typography token",
    "Link": "Text/View plus route helper",
    "Form": "page state/Store plus field validation",
    "Breadcrumb": "composed View/Text plus route helper",
    "SideBar": "ScrollView plus active index and anchors",
    "ActionArea": "composed action button group",
    "Stepper": "composed step indicator",
    "RenderList": "map, pagination, or existing project list",
}

PROJECT_COMPONENT_TARGETS = {
    "WGButton": "search existing WG or business button component",
    "WGImage": "search existing project image component or use Taro Image",
    "WaterFallList": "search existing GoodsWaterfallList or domain equivalent",
    "Modal": "search existing project Modal/BottomPopup",
    "AlertDialog": "Taro.showModal or existing WgModal",
    "ActionSheet": "Taro.showActionSheet or existing project ActionSheet",
    "ActivityIndicator": "existing loading component or Taro.showLoading",
    "SafeAreaContainer": "existing page/navbar/safe-area pattern",
    "DialogContainer": "existing project Modal/BottomPopup container",
    "WGSwitch": "search existing project Switch or use Taro Switch",
    "Icon": "existing icon-font, SVG, or Image component",
    "Tag": "existing project Tag or composed View/Text",
    "Badge": "existing project Badge or composed View/Text",
    "Loading": "existing Loading/Skeleton component",
    "InputSimple": "existing project Input or controlled Taro Input",
    "InputText": "existing project Input/Textarea with validation",
    "InputNumber": "Taro Input type=number plus normalization",
    "Counter": "existing counter or composed Button/Input",
    "Search": "existing SearchBar or controlled Taro Input",
    "NavBar": "existing project navbar or native navigationBar",
    "NavBarActionButton": "existing navbar action slot/button",
    "ActionBar": "existing page action bar",
    "TabBar": "existing tabs/custom-tab-bar or app tabBar config",
    "SegmentControl": "existing tabs/segment component",
    "Dialog": "Taro.showModal or existing project Modal",
    "ModalFrame": "existing project Modal/BottomPopup",
    "ModalFrameX": "existing project Modal/BottomPopup with reviewed extensions",
    "PopOver": "existing project popover or fixed overlay",
    "PopViewSelect": "existing Picker/Popup selection component",
    "Toast": "existing project Toast or Taro.showToast",
    "SnackBar": "existing project Toast or inline notice",
    "Result": "existing result/empty/error component",
    "Cell": "existing Cell/ListItem or composed View",
    "Footer": "existing footer/LoadMore/safe-area footer",
}

DEGRADED_COMPONENT_TARGETS = {
    "Blur": "CSS blur, blurred image, or accepted translucent fallback",
    "Mask": "CSS clipping/mask, Canvas, or accepted visual fallback",
}

MANUAL_COMPONENT_TARGETS = {
    "Canvas": "Taro/WeChat Canvas implementation with asset and export plan",
    "PAG": "approved Lottie/video/frame/static replacement",
    "APNG": "verified Image playback or approved animation fallback",
    "Push": "resolve whether this means UI notice, navigation, or subscription messaging",
}

PAGE_JSX_TEMPLATE = """\
/**
 * Kuikly 源页面：{{SOURCE_PATH}}
 * 本文件是转换流程生成的中性页面骨架，不预设源页面不存在的结构、样式或交互。
 */
import Taro, { Component } from '@tarojs/taro';
import { View } from '@tarojs/components';

import './index.scss';

class {{PAGE_CLASS_NAME}} extends Component {
    // 业务迁移阶段必须依据 source analysis 和 mapping 重建完整页面树。
    render() {
        return <View className='{{PAGE_CLASS_NAME_KEBAB}}' />;
    }
}

export default {{PAGE_CLASS_NAME}};
"""

PAGE_SCSS_TEMPLATE = """\
/*
 * 中性样式骨架：业务迁移阶段依据 Kuikly 视觉约束和 mapping 写入实际样式。
 */
"""


def to_snake(name: str) -> str:
    if "_" in name and name.lower() == name:
        return name
    name = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", name)
    return re.sub(r"[^a-zA-Z0-9]+", "_", name).strip("_").lower()


def to_pascal(name: str) -> str:
    tokens = re.split(r"[^a-zA-Z0-9]+", name)
    return "".join(token[:1].upper() + token[1:] for token in tokens if token)


def to_kebab(name: str) -> str:
    return to_snake(name).replace("_", "-")


def load_analysis(analysis_path: Path):
    return json.loads(analysis_path.read_text(encoding="utf-8"))


def render_scaffold_report(report: dict) -> str:
    """Render the only target-side conversion report artifact."""
    unresolved = report.get("unresolved_components") or []
    unresolved_lines = [f"- `{item}`" for item in unresolved] or ["- 无"]
    status = "阻塞：仅生成脚手架" if report["generation_gates"]["scaffold_only"] else "待严格审计"
    return "\n".join([
        "# Kuikly → Taro 转换报告",
        "",
        f"- 源文件：`{report['source_path']}`",
        f"- 目标路由：`{report['target_route']}`",
        f"- 当前状态：{status}",
        "",
        "## 未解析组件",
        "",
        *unresolved_lines,
        "",
        "## 说明",
        "",
        "此文件是目标目录唯一的转换报告。机器映射、门禁和审计证据保留在工作区，不复制到业务源码目录。",
        "",
    ])


def replace_tokens(text: str, mapping):
    for key, value in mapping.items():
        text = text.replace(f"{{{{{key}}}}}", value)
    return text


def classify_component(component: str):
    matrices = (
        (DIRECT_COMPONENT_TARGETS, "direct"),
        (COMPOSED_COMPONENT_TARGETS, "composed"),
        (PROJECT_COMPONENT_TARGETS, "project-adapter"),
        (DEGRADED_COMPONENT_TARGETS, "degraded"),
        (MANUAL_COMPONENT_TARGETS, "manual"),
    )
    for mapping, level in matrices:
        if component in mapping:
            return {
                "source_id": f"component.{to_snake(component)}",
                "source": component,
                "category": "component",
                "mapping_level": level,
                "target": mapping[component],
                "decision": "Review source attrs/events and confirm the candidate against existing miniapp code.",
                "status": "pending",
                "verification": [],
            }
    return {
        "source_id": f"component.{to_snake(component)}",
        "source": component,
        "category": "component",
        "mapping_level": "manual",
        "target": None,
        "decision": "Resolve the custom component declaration, Attr, Event, lifecycle, body, refs, dependencies, and miniapp counterpart.",
        "status": "pending",
        "verification": [],
    }


def enforce_gates(script_dir: Path, args) -> None:
    """Refuse dirty generation unless the user explicitly asked for scaffold-only."""
    source_analysis = args.source_analysis
    if not source_analysis:
        raise SystemExit(
            "Refusing generation: pass --source-analysis <source-analysis.json>. "
            "Use --scaffold-only only when the user explicitly asked for a scaffold."
        )

    cmd = [
        sys.executable,
        str(script_dir / "enforce_generation_gates.py"),
        "--source-analysis",
        str(Path(source_analysis).resolve()),
        "--stage",
        "scaffold" if args.scaffold_only else "generate",
        "--use-refined",
    ]
    if args.collector_analysis:
        cmd.extend(["--collector-analysis", str(Path(args.collector_analysis).resolve())])
    if args.component_inventory:
        cmd.extend(["--component-inventory", str(Path(args.component_inventory).resolve())])
    if args.include_supporting:
        cmd.append("--include-supporting")
    if args.scaffold_only:
        cmd.append("--allow-scaffold-only")
    else:
        if not args.mapping:
            raise SystemExit(
                "Refusing business generation: pass --mapping <mapping inventory JSON> "
                "with every required- and supporting-tier source_id covered for complete conversion "
                "(see source-analysis-rules.md Delivery Tiers). "
                "Complete mapping before generate_miniapp_page / migration."
            )
        cmd.extend(["--mapping", str(Path(args.mapping).resolve())])
        if args.interaction_contracts:
            cmd.extend(
                ["--interaction-contracts", str(Path(args.interaction_contracts).resolve())]
            )

    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.stdout:
        print(result.stdout.strip())
    if result.stderr:
        print(result.stderr.strip(), file=sys.stderr)
    if result.returncode != 0:
        raise SystemExit(
            "Generation hard gate failed. Fix collection/analysis/mapping first "
            "(see enforce_generation_gates.py output / generation-gates.json)."
        )


def main():
    parser = argparse.ArgumentParser(description="Generate a miniapp page scaffold from a Kuikly analysis report.")
    parser.add_argument("--source", required=True, help="Path to the Kuikly page .kt file")
    parser.add_argument("--analysis", required=True, help="Path to the JSON analysis file")
    parser.add_argument("--miniapp-root", required=True, help="Miniapp project root")
    parser.add_argument("--package-root", default="package-list", help="Miniapp package root")
    parser.add_argument("--slug", help="Override page slug")
    parser.add_argument("--force", action="store_true", help="Overwrite existing output files")
    parser.add_argument(
        "--source-analysis",
        help="Final source-analysis.json used by generation hard gates",
    )
    parser.add_argument(
        "--collector-analysis",
        help="Optional collector analysis.json for coverage fallback",
    )
    parser.add_argument(
        "--component-inventory",
        help="AST-derived component-inventory.json required by Gate B",
    )
    parser.add_argument(
        "--mapping",
        help="Work-directory mapping inventory covering every source_id",
    )
    parser.add_argument(
        "--interaction-contracts",
        help="Reviewed interaction contracts covering required user gestures/routes",
    )
    parser.add_argument(
        "--scaffold-only",
        action="store_true",
        help="Allow scaffold when user explicitly asked only for a scaffold; soft-check coverage",
    )
    parser.add_argument(
        "--include-supporting",
        action="store_true",
        help="Also require supporting-tier source_ids in Gate B",
    )
    args = parser.parse_args()

    source_path = Path(args.source).resolve()
    analysis_path = Path(args.analysis).resolve()
    miniapp_root = Path(args.miniapp_root).resolve()
    package_root = args.package_root.strip("/")
    skill_root = Path(__file__).resolve().parents[1]
    script_dir = Path(__file__).resolve().parent

    enforce_gates(script_dir, args)

    analysis = load_analysis(analysis_path)
    slug = args.slug or analysis.get("suggested_slug") or to_snake(source_path.stem)
    class_name = to_pascal(slug)
    kebab_name = to_kebab(class_name)
    output_dir = miniapp_root / "src" / package_root / "pages" / slug

    if output_dir.exists() and not args.force:
        raise SystemExit(f"Output directory already exists: {output_dir}. Re-run with --force to overwrite.")

    output_dir.mkdir(parents=True, exist_ok=True)

    mapping = {
        "PAGE_CLASS_NAME": class_name,
        "PAGE_CLASS_NAME_KEBAB": kebab_name,
        "SOURCE_PATH": str(source_path),
    }

    index_jsx = replace_tokens(PAGE_JSX_TEMPLATE, mapping)
    component_mapping = [classify_component(component) for component in analysis.get("components", [])]
    unresolved = [
        item["source"]
        for item in component_mapping
        if item["target"] is None
    ]
    report = {
        "mapping_matrix": str(skill_root / "references" / "mapping" / "mapping-rules.md"),
        "source_path": str(source_path),
        "page_id": analysis.get("page_id"),
        "class_name": analysis.get("class_name"),
        "package_root": package_root,
        "page_slug": slug,
        "target_route": f"{package_root}/pages/{slug}/index",
        "params": analysis.get("params", []),
        "methods": analysis.get("methods", []),
        "observables": analysis.get("observables", []),
        "events": analysis.get("events", []),
        "navigation": analysis.get("navigation", {}),
        "network_calls": analysis.get("network_calls", []),
        "modules": analysis.get("modules", []),
        "directives": analysis.get("directives", []),
        "assets": analysis.get("assets", []),
        "urls": analysis.get("urls", []),
        "source_files": analysis.get("source_files", []),
        "coverage": analysis.get("coverage", {}),
        "dependency_summary": analysis.get("dependency_summary", {}),
        "unresolved_components": unresolved,
        "unsupported_hints": analysis.get("unsupported_hints", {}),
        "mapping_inventory": {
            "lifecycles": [],
            "states": [],
            "components": component_mapping,
            "methods": [],
            "requests": [],
            "routes": [],
            "events": [],
            "modules": [],
            "styles": [],
            "assets": [],
            "platform_differences": [],
        },
        "unresolved": [
            {
                "category": "component",
                "source": component,
                "reason": "No verified Taro or project target has been selected yet.",
                "status": "pending",
            }
            for component in unresolved
        ],
        "verification": {
            "lint": "pending",
            "pre_delivery_syntax": "pending",
            "pre_delivery_import_export": "pending",
            "pre_delivery_component_entries": "pending",
            "pre_delivery_routes": "pending",
            "build_weapp": "pending",
            "compiled_page_js_non_empty": "pending",
            "compiled_page_wxml_non_empty": "pending",
            "taro2_render_scope": "pending",
            "compiled_wxml_bindings": "pending",
            "compiled_component_graph": "pending",
            "render_helpers_declared_and_invoked": "pending",
            "non_empty_fixture": "pending",
            "runtime_route_opened": "pending",
            "runtime_root_mounted": "pending",
            "runtime_initial_ui_visible": "pending",
            "runtime_console_no_uncaught_error": "pending",
            "runtime_no_white_screen": "pending",
            "loading_settles_all_branches": "pending",
            "wechat_devtools": "pending",
            "ios_device": "pending",
            "android_device": "pending",
        },
        "notes": [
            "This is a scaffold, not a full business-equivalent conversion.",
            "Hard gates: truncated/incomplete source-analysis blocks business generation; mapping must cover every source_id before migration; every session must end with conversion-report.md via finalize_conversion_report.py.",
            "Do not start business migration until enforce_generation_gates.py --stage generate passes.",
            "Classify every discovered item using references/mapping/mapping-rules.md and complete mapping_inventory.",
            "Use every collected Kuikly source and existing miniapp pages as references to complete logic.",
            "Do not mark the conversion complete until the relevant Taro build and runtime no-white-screen gates pass, and finalize_conversion_report.py has written conversion-report.md.",
        ],
        "generation_gates": {
            "scaffold_only": bool(args.scaffold_only),
            "source_analysis": args.source_analysis,
            "mapping": args.mapping,
        },
    }

    # 业务生成必须保留已经通过 Gate B 的逐项语义映射。历史实现会丢弃输入
    # mapping 并重新写回空分类桶，导致审计报告看不到真实缺口。
    if args.mapping and not args.scaffold_only:
        reviewed_mapping = load_analysis(Path(args.mapping).resolve())
        report["mapping_inventory"] = reviewed_mapping.get(
            "mapping_inventory", reviewed_mapping
        )

    if unresolved:
        unresolved_comment = "\n".join([f" * - {item}" for item in unresolved])
        marker = "import './index.scss';"
        index_jsx = index_jsx.replace(
            marker,
            marker + f"\n\n/*\n * 尚未解析的 Kuikly 组件：\n{unresolved_comment}\n */",
        )

    (output_dir / "index.jsx").write_text(index_jsx, encoding="utf-8")
    (output_dir / "index.scss").write_text(
        replace_tokens(PAGE_SCSS_TEMPLATE, mapping),
        encoding="utf-8",
    )
    (output_dir / "conversion-report.md").write_text(
        render_scaffold_report(report), encoding="utf-8"
    )

    print(json.dumps({"output_dir": str(output_dir), "target_route": report["target_route"]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
