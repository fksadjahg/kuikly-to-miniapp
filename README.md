# 微购 Codex Skills

当前提供 [`kuikly-to-miniapp`](./skills/kuikly-to-miniapp/SKILL.md)：把指定 Kuikly
Kotlin `@Page` 或 `ComposeView` 转换、同步或审计为业务等价的 Taro 2 小程序页面/组件。

## 使用与入口

最少只需提供一个绝对源码路径：

```text
使用 $kuikly-to-miniapp，将 /Users/tangli/Desktop/wgcode/kuikly/.../ExamplePage.kt 完整转换成 Taro 小程序页面
```

可选说明 `create|compare|sync|audit`、现有目标路径、分包、slug、共享组件修改权限和验证深度；
使用者不需要编写 JSON、IR 或 mapping。

- Skill 入口：[`skills/kuikly-to-miniapp/SKILL.md`](./skills/kuikly-to-miniapp/SKILL.md)
- UI 默认提示：[`agents/openai.yaml`](./skills/kuikly-to-miniapp/agents/openai.yaml)
- 完整自动转换入口：`scripts/create_pipeline_config.py <absolute-source.kt> --run`
- 默认 Kuikly 根：`/Users/tangli/Desktop/wgcode/kuikly`
- 默认 Taro 根：`/Users/tangli/Desktop/wgcode/miniapp/wsxc_miniapp_taro`
- 临时工作区：`/tmp/kuikly-to-miniapp/<slug>/`

## 固定流程

页面和组件共用同一八阶段、同一 Gate A/B/C；Probe 只控制首轮读取和收集预算，不降低门禁。
简单组件通常自然收敛为单写者快路径，复杂页面按未决能力扩大分析或任务切片。

| 阶段 | 主要职责 | Canonical 说明 |
|---|---|---|
| prepare | Probe、源码收集、AST/UI、语义、组件与交互草稿；按命中标记 data-shape、弹层、鉴权 H5 风险 | [`toolchain-workflow.md`](./skills/kuikly-to-miniapp/references/workflow/toolchain-workflow.md) |
| gate-ab | refine、Gate A、计划解析、Gate B；动态一级区域和平台 adapter 采用风险触发合同 | [`generation-gates.md`](./skills/kuikly-to-miniapp/references/workflow/generation-gates.md) |
| implementation | 确定性生成或 Codex 单写者实现，并同步 mapping evidence | [`mapping-rules.md`](./skills/kuikly-to-miniapp/references/mapping/mapping-rules.md) |
| pre-delivery | 源码、单位、UTF-8/ASCII 样式标识、注释、ESLint、UI 与风险自适应语义/资产 source-target 合同 | [`delivery-validation.md`](./skills/kuikly-to-miniapp/references/validation/delivery-validation.md) |
| build | 隔离构建目标依赖闭包，校验递归组件产物及 WXSS 编码/选择器安全 | [`miniapp-framework.md`](./skills/kuikly-to-miniapp/references/miniapp/miniapp-framework.md) |
| runtime | 执行交互场景；不可用时保留真实 `pending-runtime` | [`interaction-parity.md`](./skills/kuikly-to-miniapp/references/mapping/interaction-parity.md) |
| gate-c | 独立重算 UI、交互、组件、差集和编译证据 | [`generation-gates.md`](./skills/kuikly-to-miniapp/references/workflow/generation-gates.md) |
| finalize | 严格审计、中文报告和终态断言 | [`conversion-audit.md`](./skills/kuikly-to-miniapp/references/validation/conversion-audit.md) |

状态恢复、输入 hash、target lock、验证缓存和有界自修复只在
[`pipeline-config.md`](./skills/kuikly-to-miniapp/references/workflow/pipeline-config.md) 维护。
用户明确要求组件 Demo 时，Demo 仍是独立页面事实源；preserve 自定义组件的宿主布局合同分别以
[`source-analysis-rules.md`](./skills/kuikly-to-miniapp/references/kuikly/source-analysis-rules.md)、
[`mapping-rules.md`](./skills/kuikly-to-miniapp/references/mapping/mapping-rules.md) 和
[`delivery-validation.md`](./skills/kuikly-to-miniapp/references/validation/delivery-validation.md) 为准。
视觉边界压缩后的内部 source ID 仍保留 `composed` 目标、边界引用和验证合同；人工复核过的
交互可显式声明 `presentation: null`，避免相邻 helper 名称被误判成当前事件的弹层形态。
Gate B 只把 `interaction-contracts.draft.json` 中明确标记为 `reviewed` 的事实叠加到重建合同，
人工调用方复核可以稳定恢复，未复核事件仍保持阻断。
预交付证据同步在找到目标符号时把 `planned`/`inherited` 收口为 `implemented`，并写入 `static-source-evidence`，避免 Gate C 把已实现条目误判成完全没有验证记录；该标记不冒充运行时验证。
组件覆盖检查把 Kuikly `Scroller` 视为 Taro `ScrollView` 的框架内联别名，编译证据仍要求非空 WXML。
Taro 2 render-scope 预检同时拒绝 JSX helper 混用 `return null` 与 JSX，避免条件 Icon 被提升为
共享 WXML template 后仍产生空宿主；Icon 视觉验收还需核对 app 级默认级联之后的最终 computed
字号/行高，以及自定义组件宿主与页面真实 flex item 的几何合同。
Taro 2 render-scope 预检还拒绝 `const state = this.state` 这类整体 state 别名；该写法可被
编译为根 page data 对自身的循环引用，导致微信序列化时 `Maximum call stack size exceeded`
并首屏白屏；渲染使用的状态必须按字段解构。
Taro 2 自定义组件统一通过 `<Component />` 使用，源码预检拒绝相对路径、`@/` 路径导入或同文件
声明的 PascalCase JSX 视图被 `Component()` 直接调用。条件的集合归一化、成员读取和函数计算先在
JavaScript 层形成最终字段/布尔值；regex + Babel AST 拒绝直接控制 JSX 的 `typeof`、call/new、
Store member、inline object/array、optional/nullish，render helper 不接收整个 Store；编译 WXML 再拒绝
JavaScript-only keyword/operator、fallback-member 和模板函数调用。目标或编译产物在 Gate C 后变化时，
旧 manifest/报告立即失效，必须从 pre-delivery/build 重跑到终态。
源端只有 `lines(n)`、没有 tail 时使用普通文本盒按行高裁切，不用 `-webkit-line-clamp` 额外引入
旧 WebKit box 布局和省略语义。
Kuikly attr 内多个 setter/组合方法命中同一布局属性时按调用顺序取最后写入值；不得把已被
`allCenter()` 等后续组合方法覆盖的中间 `justifyContent` 分支继续生成到目标 WXSS。
复杂页面的 `planning-brief.json` 在固定抽样后仍可能因长 source ID、证据路径或调用点定位符
超过 64 KiB；监督器会继续按稳定顺序缩减简报样本，完整事实仍保留在 canonical feature/component
索引中供按 source ID 查询，不通过放宽 worker 输入上限解决。
源码收集采用“宽发现、准归责、能力切片、闭环扩展”：同 feature/全项目命中先进入轻量候选
索引，只有从入口沿可证明依赖边可达的文件才成为页面责任。`source-context.md` 固定为最多
16 KiB 的导航索引；责任源码按能力生成最多 64 KiB 的 packet，超大文件用连续、带 hash 的
源码区间无损拆分。每包分析结论写回 canonical JSON，发现新边再定点扩展到 dependency fixed
point；候选原文混入、责任源码遗漏或包超预算都会被 Gate A 阻断。
`context-budget.json` 和 `source-read-ledger.json` 记录预算/hash/实际读取，`stage-resume.json`
让上下文压缩后只恢复当前阶段和未决 source ID，不重放全量源码、mapping 或历史对话。
Collector 会把 Kotlin wildcard import 实际命中的声明记为已导入，且不会把 `Owner.Member` 的
成员名再次当成裸跨包类型；语义分析按 Kuikly JSON `opt*` 合同补全无显式参数时的默认值，并将
动态传给 `ImageUri.pageAssets/commonAssets` 的命名实参展开为逐资产原子义务。

## Reference 路由

转换时先读 [`staged-reading.md`](./skills/kuikly-to-miniapp/references/workflow/staged-reading.md)，
再按实际能力命中加载，禁止一次读完全部知识库。

- 流程：[`risk-adaptive-pipeline.md`](./skills/kuikly-to-miniapp/references/workflow/risk-adaptive-pipeline.md)、
  [`toolchain-workflow.md`](./skills/kuikly-to-miniapp/references/workflow/toolchain-workflow.md)、
  [`generation-gates.md`](./skills/kuikly-to-miniapp/references/workflow/generation-gates.md)、
  [`pipeline-config.md`](./skills/kuikly-to-miniapp/references/workflow/pipeline-config.md)、
  [`task-orchestration.md`](./skills/kuikly-to-miniapp/references/workflow/task-orchestration.md)
- 源端：[`kuikly-framework.md`](./skills/kuikly-to-miniapp/references/kuikly/kuikly-framework.md)、
  [`source-collection-rules.md`](./skills/kuikly-to-miniapp/references/kuikly/source-collection-rules.md)、
  [`source-analysis-rules.md`](./skills/kuikly-to-miniapp/references/kuikly/source-analysis-rules.md)
- 目标端：[`miniapp-framework.md`](./skills/kuikly-to-miniapp/references/miniapp/miniapp-framework.md)
- 映射：[`mapping-rules.md`](./skills/kuikly-to-miniapp/references/mapping/mapping-rules.md)、
  [`interaction-parity.md`](./skills/kuikly-to-miniapp/references/mapping/interaction-parity.md)、
  [`conversion-pitfalls.md`](./skills/kuikly-to-miniapp/references/mapping/conversion-pitfalls.md)
- 验收：[`delivery-validation.md`](./skills/kuikly-to-miniapp/references/validation/delivery-validation.md)、
  [`conversion-audit.md`](./skills/kuikly-to-miniapp/references/validation/conversion-audit.md)

## 脚本分类

日常转换只直接调用总入口；阶段脚本由 pipeline 配置调用。脚本按产物和故障边界拆分，避免一个
超大脚本同时修改分析、业务代码、路由和报告。

| 类型 | 脚本 | 说明 |
|---|---|---|
| 主入口 | `create_pipeline_config.py`、`conversion_supervisor.py`、`run_conversion_pipeline.py`、`finalize_conversion_report.py` | 创建、监督、恢复和收口完整转换 |
| 分析/规划 | `prepare_conversion.py`、`analyze_kuikly_page.py`、`build_capability_slices.py`、`analyze_source_semantics.py`、`kotlin_ast_analyzer.py`、`enforce_generation_gates.py` | 生成候选/责任图、有界源码包、源事实与 Gate A/B 证据 |
| 实现/集成 | `generate_taro_from_ir.py`、`sync_mapping_evidence.py`、`register_route.py` | 生成受支持合同并回填实现证据 |
| 构建/Gate C | `validate_pre_delivery.py`、`validate_source_target_contracts.py`、`targeted_taro_build.py`、`validate_ui_source_target_matrix.py`、`enforce_delivery_gates.py` | 源码预检、集合语义/资源哈希、隔离构建及完整可达 WXML 指令校验、UI 矩阵反查与最终门禁 |
| 可选工具 | `batch_pages.py`、`generate_miniapp_page.py`、`self_heal_loop.py` | 仅用于显式批量脚手架、旧中性 scaffold 或已注册确定性修复器 |
| 兼容入口 | `validate_output.sh` | 手工校验页面源码和已构建递归 WXML；默认流水线不调用，不能替代 Gate C |

`validate_ui_source_target_matrix.py --draft` 生成或续写 UI 矩阵；不带 `--draft` 时独立反查
JSX/SCSS。旧的独立草稿入口已合并删除。`validate_output.sh` 保留原参数，但源码和
递归 WXML 各只校验一次。

测试集中在 [`tests/test_conversion_pipeline.py`](./skills/kuikly-to-miniapp/tests/test_conversion_pipeline.py)，
fixtures 和 golden 只提供可重复输入与期望，不参与实际转换，也不会在调用 Skill 时自动加载。

## 维护与同步

修改 Skill 后至少运行：

```bash
python3 /Users/tangli/.codex/skills/.system/skill-creator/scripts/quick_validate.py \
  /Users/tangli/Desktop/wgcode/.codex/skills/kuikly-to-miniapp
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest \
  skills/kuikly-to-miniapp/tests/test_conversion_pipeline.py
```

任何 `.codex` 行为、路径、脚本、reference、输出或完成标准变更都必须同步检查本文件，并验证
相对链接实际存在。维护约束见 [`AGENTS.md`](./AGENTS.md)。
