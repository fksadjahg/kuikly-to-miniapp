# 微购 Codex Skills

当前提供 [`kuikly-to-miniapp`](./skills/kuikly-to-miniapp/SKILL.md)：把指定 Kuikly
Kotlin `@Page` 或 `ComposeView` 转换、同步或审计为业务等价的 Taro 2 小程序页面/组件。

## 使用与入口

必须同时提供 Kuikly 源文件和 Taro 目标目录的绝对路径：

```text
$kuikly-to-miniapp 完成页面（组件）转换。
Kuikly 源文件：
/绝对路径/kuikly/.../ExamplePage.kt
Taro 目标页面（组件）：
/绝对路径/miniapp/src/package-xxx/pages/example
```

可选说明 `create|compare|sync|audit`、slug、共享组件修改权限和验证深度；
使用者不需要编写 JSON、IR 或 mapping。
显式页面目标可位于已注册分包内的任意目录；流水线会把相对分包根的实际 `page_path` 写入
target lock，并用同一路径完成路由注册、隔离构建、runtime 和终态校验。目标路径不可省略。
Kuikly 根从源码祖先的 Gradle/Git 标记识别，Taro 根从目标祖先的 `package.json` 和
`src/app.jsx` 识别，分包取目标相对 `<miniapp-root>/src` 的第一段。

- Skill 入口：[`skills/kuikly-to-miniapp/SKILL.md`](./skills/kuikly-to-miniapp/SKILL.md)
- Codex 发现入口：仓库内 `.agents/skills/kuikly-to-miniapp`，以及用户级
  `$HOME/.agents/skills/kuikly-to-miniapp`、`${CODEX_HOME:-$HOME/.codex}/skills/kuikly-to-miniapp`；
  三者都只用符号链接指向上述唯一 Skill 目录
- 分发时复制/打包 `skills/kuikly-to-miniapp/` 实体目录或整个仓库；不要只分发一个失去相对
  目标的符号链接。安装后的 Skill 必须同时包含 `SKILL.md`、`agents/`、`references/` 和 `scripts/`
- UI 默认提示：[`agents/openai.yaml`](./skills/kuikly-to-miniapp/agents/openai.yaml)
- 完整自动转换入口：`scripts/create_pipeline_config.py <absolute-source.kt> --target <absolute-target-dir> --run`
- 异常布局覆盖：`--kuikly-root <absolute-root>`、`--miniapp-root <absolute-root>`；正常调用无需传根目录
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
| runtime | 自动打开微信开发者工具，检查 IDE/WXML/WXSS/console 与首屏，并循环收口源/目标 UI 和交互差异 | [`interaction-parity.md`](./skills/kuikly-to-miniapp/references/mapping/interaction-parity.md) |
| gate-c | 独立重算 UI、交互、组件、差集和编译证据 | [`generation-gates.md`](./skills/kuikly-to-miniapp/references/workflow/generation-gates.md) |
| finalize | 严格审计、中文报告和终态断言 | [`conversion-audit.md`](./skills/kuikly-to-miniapp/references/validation/conversion-audit.md) |

状态恢复、输入 hash、target lock、验证缓存和有界自修复只在
[`pipeline-config.md`](./skills/kuikly-to-miniapp/references/workflow/pipeline-config.md) 维护。
Gate B、implementation 和 validation 前会生成 `skill-context/<phase>-request.json` 并暂停为
`waiting-skill-context`；Codex 必须逐项读取其中的 Skill reference 章节与任务事实，再执行
`ack_command`。回执绑定内容 hash，且 `SKILL.md`、`agents/openai.yaml`、`references/`、`scripts/`
全部进入八阶段 fingerprint，因此知识库或脚本变化会让旧证据失效。
用户明确要求组件 Demo 时，Demo 仍是独立页面事实源；preserve 自定义组件的宿主布局合同分别以
[`source-analysis-rules.md`](./skills/kuikly-to-miniapp/references/kuikly/source-analysis-rules.md)、
[`mapping-rules.md`](./skills/kuikly-to-miniapp/references/mapping/mapping-rules.md) 和
[`delivery-validation.md`](./skills/kuikly-to-miniapp/references/validation/delivery-validation.md) 为准。
视觉边界压缩后的内部 source ID 仍保留 `composed` 目标、边界引用和验证合同；人工复核过的
交互可显式声明 `presentation: null`，避免相邻 helper 名称被误判成当前事件的弹层形态。
Gate B 只把 `interaction-contracts.draft.json` 中明确标记为 `reviewed` 的事实叠加到重建合同，
人工调用方复核可以稳定恢复，未复核事件仍保持阻断。
预交付证据同步在找到目标符号时把 `planned`/`inherited` 收口为 `implemented`，并写入 `static-source-evidence`，避免 Gate C 把已实现条目误判成完全没有验证记录；该标记不冒充运行时验证。
语义分析的资源常量解析优先使用 UI 节点所在 Kotlin 文件的同名符号，避免不同组件里的
`ICON_*` 常量互相制造假歧义；无显式类型的布尔调用、枚举常量和泛型集合构造也会保留可审计类型。
源码收集器把 `Owner.NestedType` / `Owner.Member` 中的大写 selector 归入已解析的 owner 依赖，
不再把 selector token 误报为独立未解析项目符号；真正的 bare symbol 仍按严格规则解析。
纯 `renderList`/`vfor*` 重复区若源码未声明刷新或分页，会记录明确的 not-present 结论；
`return@renderList` 标签不再被误识别为第二个列表。
组件覆盖检查把 Kuikly `Scroller` 视为 Taro `ScrollView` 的框架内联别名，编译证据仍要求非空 WXML。
完整转换的 runtime 阶段调用微信开发者工具 CLI 自动打开工作区隔离产物；Codex 使用 GUI 控制
清缓存重编译并进入锁定路由，保存编译面板、控制台、首屏、Kuikly 源页和小程序目标页截图。
`devtools-runtime-receipt.json` 同时绑定 Kuikly 入口、目标源码、编译目标和 DevTools 工程 hash；
IDE/WXML/WXSS/console 任一错误、首屏空白、截图缺失或 UI/交互未解决差异都会阻断并从
pre-delivery/build/runtime 重新修复。没有业务交互也必须执行 `__first_screen__`；完整转换不接受
`pending-runtime`/`static-only`，DevTools、GUI 或源页基准不可用时只能报告外部 blocker。
终态断言还会重新计算所有阶段 fingerprint、输出和 Build/DevTools 回执新鲜度；旧
`status=complete` 无法放行后续修改，监督器会自动重跑失效阶段。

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
| 主入口 | `create_pipeline_config.py`、`project_roots.py`、`conversion_supervisor.py`、`run_conversion_pipeline.py`、`finalize_conversion_report.py`、`skill_execution_context.py` | 从两个绝对路径识别工程、创建、监督、知识阅读回执、恢复和收口完整转换 |
| 分析/规划 | `prepare_conversion.py`、`analyze_kuikly_page.py`、`analyze_source_semantics.py`、`kotlin_ast_analyzer.py`、`enforce_generation_gates.py` | 生成源事实与 Gate A/B 证据 |
| 实现/集成 | `generate_taro_from_ir.py`、`sync_mapping_evidence.py`、`register_route.py` | 生成受支持合同并回填实现证据 |
| 构建/runtime/Gate C | `validate_pre_delivery.py`、`validate_source_target_contracts.py`、`targeted_taro_build.py`、`devtools_runtime_gate.py`、`validate_ui_source_target_matrix.py`、`enforce_delivery_gates.py` | 源码预检、集合语义/资源哈希、隔离构建、强制 DevTools/首屏/截图差异回执、UI 矩阵反查与最终门禁 |

隔离构建会把锁定分包页提升为临时项目 `pages` 条目；流水线同时接受该扁平路由形态与真实项目
`subPackages` 注册形态，但仍要求编译入口路径与锁定 `package_root/page_path` 完全一致。
页面目标会直接作为隔离项目首个启动页；仅组件目标使用 `kuikly-target/index` 测试壳，避免微信
保留目录命名导致产物被忽略，并确保 DevTools 首屏始终对应当前锁定目标。
隔离产物的 DevTools 配置会规范为产物根目录 `./`、测试 AppID 和关闭域名校验，避免复制生产
`miniprogramRoot` 或账号无生产 AppID 权限导致 GUI 把构建成功误报成 `app.json` 缺失。
| 可选工具 | `batch_pages.py`、`generate_miniapp_page.py`、`self_heal_loop.py` | 仅用于显式批量脚手架、旧中性 scaffold 或已注册确定性修复器 |
| 兼容入口 | `validate_output.sh` | 手工校验页面源码和已构建递归 WXML；默认流水线不调用，不能替代 Gate C |

`validate_ui_source_target_matrix.py --draft` 生成或续写 UI 矩阵；不带 `--draft` 时独立反查
JSX/SCSS。旧的独立草稿入口已合并删除。`validate_output.sh` 保留原参数，但源码和
递归 WXML 各只校验一次。

流水线回归集中在 [`tests/test_conversion_pipeline.py`](./skills/kuikly-to-miniapp/tests/test_conversion_pipeline.py)，
知识回执回归见 [`tests/test_skill_execution_context.py`](./skills/kuikly-to-miniapp/tests/test_skill_execution_context.py)；
fixtures 和 golden 只提供可重复输入与期望，不参与实际转换，也不会在调用 Skill 时自动加载。

## 维护与同步

修改 Skill 后至少运行：

```bash
python3 "${CODEX_HOME:-$HOME/.codex}/skills/.system/skill-creator/scripts/quick_validate.py" \
  skills/kuikly-to-miniapp
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover \
  -s skills/kuikly-to-miniapp/tests -p 'test_*.py'
```

任何 `.codex` 行为、路径、脚本、reference、输出或完成标准变更都必须同步检查本文件，并验证
相对链接实际存在。维护约束见 [`AGENTS.md`](./AGENTS.md)。
