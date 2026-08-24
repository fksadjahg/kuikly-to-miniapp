# 生成硬门禁（Generation Hard Gates）

本文定义 Kuikly → Taro 的 Gate A（源事实）、Gate B（生成前规划）和 Gate C（实现证据）。它们不允许在脏源、空规划或缺少目标/运行证据时假装完成转换。

相关脚本：

- `scripts/refine_source_analysis.py`（大页分级 / 框架符号 disposition）
- `scripts/build_capability_slices.py`（入口责任源码的有界、无损能力包）
- `scripts/kotlin_ast_analyzer.py`（同时生成 AST/UI 树和 component inventory）
- `scripts/draft_mapping_from_analysis.py`（mapping 草稿 + reuse 检索建议）
- `scripts/interaction_contracts.py`（`draft/validate/runtime`）
- `scripts/ui_outline.py`（多区域页面的轻量 UI 模块草稿与校验）
- `scripts/enforce_generation_gates.py`
- `scripts/sync_mapping_evidence.py`（实现后回填 `target_evidence`）
- `scripts/adversarial_gap_check.py`（Gate C 前对抗审）
- `scripts/compare_component_coverage.py` / `scripts/enforce_delivery_gates.py`
- `scripts/validate_ui_source_target_matrix.py`（`--draft` 生成草稿；默认模式独立反查）
- `scripts/finalize_conversion_report.py`
- `scripts/generate_miniapp_page.py`（默认接入门禁）
- 页面专属 DevTools/真机 driver + `scripts/interaction_contracts.py runtime`
- `references/kuikly/source-analysis-rules.md` Delivery Tiers、`references/workflow/staged-reading.md`

## 1. 三道硬门禁

### Gate A — 收集/分析不干净，不准生成

```bash
python3 scripts/refine_source_analysis.py \
  --source-analysis /tmp/kuikly-to-miniapp/<slug>/source-analysis.json \
  --collector-analysis /tmp/kuikly-to-miniapp/<slug>/analysis.json

python3 scripts/enforce_generation_gates.py \
  --stage analyze \
  --use-refined \
  --source-analysis /tmp/kuikly-to-miniapp/<slug>/source-analysis.refined.json \
  --collector-analysis /tmp/kuikly-to-miniapp/<slug>/analysis.json
```

硬失败条件（未使用 refined 时，保持严格全集）：

- `analysis_status != complete`
- `coverage.truncated != false`
- `unexpanded_dependencies` / `ambiguous_project_symbols` / 阻断级 `unresolved_assets` 非空
- `call_site_review_status == required-missing`
- `analysis_blockers` 非空
- `dependency_closure.status != closed`、`fixed_point_reached != true`，或仍有 unresolved business edge
- `capability_context.status != ready`、任一 packet 超过 64 KiB、责任源码区间缺失/不连续，
  或 candidate-only 原文被物化
- `unresolved` 中仍有未写 disposition 的项
- 源能力对象集合为空
- **`view_tree.status` 必须为 `complete-tree`，且 `nested_child_count > 0`**（扁平 `candidate-tree` 禁止进业务生成）
- **页面分析的 `visual_constraints` 不得为空**（ComposeView/几何样式必须进入 required visual source_ids）
- structural AST 的 `ui_tree_node_coverage` 必须为 100%，且 AST blocker 必须为 0
- 可见静态资源常量/getter 未解析到终端类型，或本地 page/common asset 缺唯一文件路径

说明：历史上 brace-naive UI 抽取会把 `attr{}`/`event{}` 误当成节点结束，把 ComposeView 压成兄弟根节点；符号覆盖率仍“绿”，但视觉 mapping 为空，最终交付空壳页。详见 `conversion-pitfalls.md` §24。

**大页 refined 策略**（`--use-refined` 或 analysis 含 `delivery`）：

- tier 只用于分类，不能豁免源覆盖债务
- `truncated` 必须明确为 `false`
- `unexpanded_dependencies`、`ambiguous_project_symbols`、`unresolved_project_symbols` 和阻断级资源债务仍为 hard failure
- `delivery.summary.delivery_ready` 不能覆盖 collector/analyzer 的原始事实
- 框架符号可按 `references/kuikly/framework-symbol-allowlist.json` disposition 为 noise，但必须保留证据
- 页面收集默认 `6/3/400 + --auto-escalate`；组件默认 `3/1/40 + no-auto-escalate`，只有审核后的真实依赖边可显式扩容；升到允许上限仍脏则必须人工补收，不得进业务生成
- 候选数量大不是 hard failure；候选只存轻量索引。Gate A 检查的是“责任闭包是否完整”和
  “原文物化是否干净有界”，不允许为了缩窄上下文丢边，也不允许为了防漏把候选全文塞回去

例外：用户**明确只要 scaffold** 时，可使用 `--scaffold-only`（stage=`scaffold`），只发 soft warning，不得宣称完整转换。

### Gate B — 映射或交互合同未覆盖完整交付范围，不准生成

Gate B 失败时必须生成 `unresolved-decisions.json`，只列未完成规划任务、阻断 mapping、
未审阅 interaction 和 Gate B hard failure。修复任务只读取该增量并按 source ID 定点查询；
不得重新把完整 canonical JSON 注入上下文。增量为空才能进入实现。

```bash
python3 scripts/draft_mapping_from_analysis.py \
  --source-analysis /tmp/kuikly-to-miniapp/<slug>/source-analysis.refined.json \
  --component-inventory /tmp/kuikly-to-miniapp/<slug>/component-inventory.json \
  --miniapp-root /Users/tangli/Desktop/wgcode/miniapp/wsxc_miniapp_taro \
  --tiers required,supporting

python3 scripts/enforce_generation_gates.py \
  --stage plan \
  --use-refined \
  --source-analysis /tmp/kuikly-to-miniapp/<slug>/source-analysis.refined.json \
  --mapping /tmp/kuikly-to-miniapp/<slug>/mapping-inventory.draft.json \
  --interaction-contracts /tmp/kuikly-to-miniapp/<slug>/interaction-contracts.json \
  --ui-outline /tmp/kuikly-to-miniapp/<slug>/ui-outline.json \
  --component-inventory /tmp/kuikly-to-miniapp/<slug>/component-inventory.json
```

硬失败条件：

- `mapping_inventory` 仍是脚手架空分类桶（无真实语义条目）
- 选中档位（完整转换默认 `required,supporting`）内任一 `source_id` 在 mapping 中缺失
- 条目缺少 `source_id/category/source_evidence/mapping_level/decision/status/target_contract`，或非 unsupported/manual/degraded 时缺少 `target`
- required 事件/路由没有交互合同
- 合同没有完整 trigger、guard、有序 action、分支、可见结果、导航参数/模式/helper、失败及返回语义
- 合同仍为 `source-review-required` 或含 `unresolved`
- `boundary_policy=preserve` 的组件没有 `reuse-component/new-component/platform-adapter` 规划
- preserve 边界合同缺 `props/events/state_owner/lifecycle/visual_scope/interaction_scope/child_components`
- 内部条目声明 `covered_by_boundary`，但边界合同未在 `covered_source_ids` 中逐项列出
- inherited asset 缺原子 `target_contract`；至少包含 `source_ref/asset_kind/mapping_strategy`，
  `copy-local` 还必须包含 `local_path/target_asset`
- 多区域页面缺少已审核的 `ui-outline.json`，或仍有 `source-review-required` / `unresolved`
- 一级区域缺少顺序、显示条件、布局摘要、数据源、资产、可见文案、目标策略或源码证据
- 一级区域声明动态 `data_sources`，但没有结构化记录 source shape、目标可接受 shapes、
  normalization，以及 empty / populated 最小场景；array-like 或 serialized-json 风险命中后
  缺对应 observable-array-like、serialized-json / malformed 场景
- 弹层调用方命中 PopViewSelect/PopOver/ActionSheet/Modal，却没有完成 presentation kind、
  anchor/placement/mask/dismissal 和目标 adapter 分类；WebView 导航没有区分原生页、鉴权内部
  H5、公共内部 H5、外部 H5 及 identity strategy
- preserve 一级区域既未进入 outline，也未在 `candidate_dispositions` 中给出明确去向

轻量 UI outline 只在 Gate B 防止整块模块、顺序和显示条件遗漏；它不做像素级判断，
也不替代 Gate C 的逐节点 UI 矩阵、源码反查、截图和 runtime 证据。

### Gate B 的两层规划单位

Gate B 不要求为 preserve 组件内部的每个 `createAttr`、helper、局部 state 和视觉原子项
重复填写同一目标文件合同，但也不删除任何 source ID：

1. 页面直接责任和跨边界能力仍逐项填写 mapping。
2. preserve 组件填写完整边界合同；内部条目用 `covered_by_boundary` 指向它。
3. 边界合同必须列出 `covered_source_ids`，并声明 props、events、状态所有者、
   生命周期、视觉范围、交互范围、子组件和 planned target。
4. Gate C 仍按原始 source IDs 校验实现、UI 矩阵、交互与组件覆盖。
5. 资产仍保留轻量原子合同；它不增加 planning task，只防止宽泛边界结论隐藏资源替换或漏拷贝。

同理，ViewModel/Model/Helper/Repository 等非 UI owner 在内部能力不少于 6 项时可用
owner contract 收口 `state/method/computed/request/effect/cleanup/handle/list`。合同必须
包含 `public_api/state/requests/effects/consumers/error_settle/planned_target`。
`route/event/capability/param/lifecycle` 永远保持页面直接责任，不得继承隐藏。

没有独立 ComposeView 的密集视觉区域可使用 visual contract 收口
`visual/asset/copy`，字段必须包含
`nodes/constraints/assets/copy_branches/conditions/planned_target/covered_source_ids`。
这只减少规划重复；Gate C 的逐节点、逐属性、逐资产和逐文案矩阵仍必须覆盖原始 IDs。

Mapping 草稿只可用 `pending-classification`。核验目标能力后，才可改成
direct/reuse/composed/project-adapter 等正式结论。

Gate B 只检查生成前可知的规划合同：`planned_target`、props/events/refs、
state owner、route 和 interaction order。目标源码行、WXML、编译图、runtime
和截图属于 Gate C；禁止为了过 Gate B 伪造尚不存在的实现证据。

交互合同详细规则见 `references/mapping/interaction-parity.md`。逐个 capability 有 mapping 不能替代整条行为链合同。

档位：

| 模式 | Gate B 覆盖 |
|---|---|
| 未 refine（无 `delivery`） | 兼容旧行为：全部 source_id |
| `--use-refined` / 有 `delivery` | 完整转换默认要求 `required,supporting`；明确 partial 才可只选 `required` |

正确顺序：

```text
收集 → refine 分级 → 分析 ready → draft_mapping → 填 target/契约 → generate/migrate
→ 每实现一项 sync_mapping_evidence → adversarial_gap_check → finalize report
```

禁止：先写 JSX，再用 mapping 反向补造源能力。

### Gate C — 实现证据完整，并强制落盘 conversion-report.md

Gate C 前先跑对抗审 + **语义三步校验**（UI → 交互 → 组件，见 `references/validation/delivery-validation.md`）：

```bash
python3 scripts/adversarial_gap_check.py \
  --source-analysis /tmp/kuikly-to-miniapp/<slug>/source-analysis.refined.json \
  --mapping /tmp/kuikly-to-miniapp/<slug>/mapping-inventory.resolved.json \
  --tiers required,supporting \
  --require-evidence \
  --markdown-out <target>/adversarial-gap.md

python3 scripts/validate_ui_source_target_matrix.py --draft \
  --source-analysis /tmp/kuikly-to-miniapp/<slug>/source-analysis.refined.json \
  --mapping /tmp/kuikly-to-miniapp/<slug>/mapping-inventory.resolved.json \
  --output <target>/ui-static-matrix.json
# 代理逐行补齐 target_file/locator/property/value/conversion 后，独立反查源码：
python3 scripts/validate_ui_source_target_matrix.py \
  --source-analysis /tmp/kuikly-to-miniapp/<slug>/source-analysis.refined.json \
  --matrix <target>/ui-static-matrix.json \
  --target <target> \
  --output <target>/ui-source-target-validation.json \
  --strict

python3 scripts/parity_three_step_check.py \
  --report /tmp/kuikly-to-miniapp/<slug>/mapping-inventory.resolved.json \
  --interaction-contracts <target>/interaction-contracts.json \
  --init
# 代理填完 parity_validation 的 status/evidence/gaps 后：
python3 scripts/parity_three_step_check.py \
  --report /tmp/kuikly-to-miniapp/<slug>/mapping-inventory.resolved.json \
  --interaction-contracts <target>/interaction-contracts.json \
  --ui-static-validation <target>/ui-source-target-validation.json \
  --strict

python3 scripts/compare_component_coverage.py \
  --inventory /tmp/kuikly-to-miniapp/<slug>/component-inventory.json \
  --mapping /tmp/kuikly-to-miniapp/<slug>/mapping-inventory.resolved.json \
  --target <target> \
  --compiled-target <compiled-dir> \
  --output <target>/component-coverage.json \
  --strict

python3 scripts/enforce_delivery_gates.py \
  --miniapp-root /Users/tangli/Desktop/wgcode/miniapp/wsxc_miniapp_taro \
  --build-evidence <target>/build-evidence.json \
  --runtime-results <target>/runtime-results.json \
  --source-analysis /tmp/kuikly-to-miniapp/<slug>/source-analysis.refined.json \
  --mapping /tmp/kuikly-to-miniapp/<slug>/mapping-inventory.resolved.json \
  --component-inventory /tmp/kuikly-to-miniapp/<slug>/component-inventory.json \
  --component-coverage <target>/component-coverage.json \
  --ui-matrix <target>/ui-static-matrix.json \
  --interaction-contracts <target>/interaction-contracts.json \
  --target <target> \
  --compiled-target <compiled-dir> \
  --report-out <target>/delivery-gates.json
# 仅当 DevTools/真机确实不可用时追加 --runtime-unavailable；
# 输出 validation_scope=static-only、runtime_pending=true，不冒充运行通过。

python3 scripts/finalize_conversion_report.py \
  --source-analysis /tmp/kuikly-to-miniapp/<slug>/source-analysis.refined.json \
  --mapping /tmp/kuikly-to-miniapp/<slug>/mapping-inventory.resolved.json \
  --source <kuikly-source.kt> \
  --miniapp-root /Users/tangli/Desktop/wgcode/miniapp/wsxc_miniapp_taro \
  --target <target-dir> \
  --compiled-target <compiled-dir> \
  --output-md <target-dir>/conversion-report.md \
  --strict
```

规则：

- 通过或失败都必须留下 `conversion-report.md`
- `--strict` 失败时 exit non-zero，但报告文件仍必须存在
- **没有 `conversion-report.md` = 会话未完成**，即使 build 已通过
- **没有完整 `parity_validation` 三步证据 = 不得宣称与 Kuikly 等价**；仅工程 build 通过不够
- **逐节点源码矩阵永远必选**：每个源 UI 节点、条件、内容输入和视觉属性必须能在真实 JSX/SCSS 中定位；固定数值必须按 `designWidth/referenceViewport` 校验，不能只写 evidence 文案
- DevTools/真机可用时，`parity_validation.ui` 还应包含同数据同视口截图；不可用时允许已通过的 `ui-source-target-validation.json` 作为 UI runtime 的确定性替代，但纯静态文字自评仍不允许
- 整个运行环境不可用时显式使用 `enforce_delivery_gates.py --runtime-unavailable`：UI 仍须静态通过，interaction 保持 `pending-runtime`，组件静态覆盖须通过；Gate 输出必须标记 `validation_scope=static-only`/`runtime_pending=true`，禁止伪造 runtime pass
- `enforce_delivery_gates.py` 必须独立核对 `validate_pre_delivery.py`、`adversarial_gap_check.py --require-evidence`、`compare_component_coverage.py --strict`、UI 静态验证和 `parity_three_step_check.py --strict`。除会原地更新 mapping 的 parity 外，可复用命令实现、全部输入和输出 hash 均未变化的成功 validator evidence；不得只信任报告中手写的 `status=pass`
- `validate_output.sh` 只代表工程结构与编译产物通过，不能替代逐节点 UI 矩阵、可用时的截图对比或 Gate C
- **audit 若 `visual.no-inventory`（无 visual/layout/style/asset 项）= 交付硬失败**，不得只把视觉分打成 null 后继续宣称完成
- **实现后必须跑 `validate_source_target_contracts.py`**（`validate_output.sh` 第 4 参或 `KUIKLY_SOURCE`）：源含 `PageList`/`SliderPage` 则目标必须有 `Swiper`；源 DTO 字段（如 `vos`/`currentPeriod`/`cardList`）必须原样出现在目标，禁止近义词空壳
- 三步任一步发现缺口：修代码 → 重跑脚本 → 共性回写 `references/mapping/conversion-pitfalls.md` + 增强 validator（自愈闭环）

### Gate C validator evidence 复用

每个可复用 validator 在 `<work-dir>/validation-evidence/` 保存命令实现 hash、逐输入 hash、
聚合输入 hash、输出 hash、退出码和耗时。Gate C 只有在上次通过、输入/输出/实现均未变化时
复用；失败证据、缺失/空产物和 parity 原地写 mapping 的检查必须重跑。Gate 输出同时记录
本次每项是 `executed` 还是 `reused`，因此复用不会降低独立审计可追溯性。

流水线阶段用 `analysis`、`target`、`artifacts` 三类输入组分别计算 hash，并记录
`invalidated_groups`。某上游命令重跑但 canonical 输出字节未变化时，依赖这些输出的下游成功
阶段可以继续复用；任一真实输入变化时从最早受影响阶段重跑。

Gate C 同时写出 `validation-manifest.json`，仅汇总 build 与各 validator 的 pass/fail、
executed/reused、input/output/command hash 和耗时；Agent 默认先读 manifest，不读取所有证据。
resolved business interaction contract 集为空时 interaction 维度可记录 `not-applicable`，但
runtime 仍需执行 `__first_screen__` no-white-screen smoke；strict parity 继续校验 UI、interaction、
component 三个结构和已有证据，不提供调用方跳过维度的开关。

## 2. 接入点

| 动作 | 必须先过的门禁 |
|---|---|
| 业务迁移 / 实质改写目标代码 | Gate A + Gate B（`--stage generate --use-refined`） |
| `generate_miniapp_page.py` 默认 | Gate A + Gate B；仅 `--scaffold-only` 可降级 |
| 实现过程 | 每完成一项能力 → `sync_mapping_evidence.py` |
| Gate C 前 | `adversarial_gap_check.py` + `parity_three_step_check.py`（UI/交互/组件） |
| 会话结束 / 宣称完成 | Gate C（`finalize_conversion_report.py`） |
| 运行验证 | 页面专属 driver 采集结果，`interaction_contracts.py runtime` 独立校验证据；结果写入 `parity_validation` |

## 3. 与普通大模型直转的差异

普通大模型常做：读一个 Kotlin 文件 → 直接写 JSX → 口头说“完成了”。

本 Skill 强制：

```text
Kuikly 有什么（收集）
  → 怎么分层/降噪（refine tiers）
  → 怎么关联（分析 + 执行图）
  → 小程序用什么实现（draft mapping + source_id）
  → 证据证明实现了（sync evidence / build / runtime）
  → 对抗审缺口（missing list）
  → 中文验收文档落盘（pass 或 blocked）
```

任何一步脏数据都会被脚本挡住，而不是靠模型自觉。

## 4. 产物

- `source-analysis.refined.json`：分级 + 自动 disposition
- `mapping-inventory.draft.json`：带 reuse 检索建议的 mapping 草稿
- `interaction-contracts.draft.json`：待源码复核的用户交互链草稿
- `interaction-contract-validation.json`：交互覆盖及完整性门禁结果
- `generation-gates.json`：门禁结果
- `adversarial-gap.json` / `adversarial-gap.md`：对抗审缺口
- `mapping-inventory.resolved.json.audit`：工作区审计结构化结果（须含 asset_inventory / copy_matrix / extra-ui 覆盖）
- `conversion-report.md`：中文验收/阻塞报告（强制存在）
- `runtime-*.json`：拆分后的运行验证结果

视觉保真硬规则见 `references/mapping/mapping-rules.md` §7.4（**全局共性** A Asset Inventory / B Copy Matrix 全分支含默认 / C 无源不渲染）。新问题回写须抽象成共性，见 `references/mapping/conversion-pitfalls.md` 文首「回写规范」。
