---
name: kuikly-to-miniapp
description: Convert a specified Kuikly Kotlin page or ComposeView under /Users/tangli/Desktop/wgcode/kuikly into a business-equivalent Taro 2 miniapp page or component under /Users/tangli/Desktop/wgcode/miniapp/wsxc_miniapp_taro, including dependency analysis, complete mapping classification, state and UI migration, platform-capability adaptation, route registration, conversion reporting, and validation. Use when a user asks to migrate, sync, regenerate, map, audit, or compare a Kuikly page/component with its Taro miniapp counterpart.
---

# Kuikly To Miniapp

把指定 Kuikly Page 或 ComposeView 转换为可维护、可构建、证据闭环的 Taro 2
页面或组件。除非用户明确只要脚手架，否则不得停在生成骨架。

## 输入与边界

只要求 Kotlin 源文件绝对路径。可选输入：`create|compare|sync|audit`、既有目标路径、
分包、slug、共享组件修改权限和验证深度。不要要求用户编写内部 JSON、IR 或 mapping。

默认根目录：

- Kuikly：`/Users/tangli/Desktop/wgcode/kuikly`
- Miniapp：`/Users/tangli/Desktop/wgcode/miniapp/wsxc_miniapp_taro`
- 工作区：`/tmp/kuikly-to-miniapp/<task-slug>`

Kuikly 源码是业务事实源。保持状态迁移、请求、交互顺序、内容、层级、组件边界和视觉
等价；平台差异必须分类、给出处置和证据。不要推测 API、路由、桥接结果或产品行为。

## 分阶段阅读

按 `references/workflow/staged-reading.md` 读取，不要一次加载全部 reference。

1. 会话开始：`toolchain-workflow.md` §1–2、`generation-gates.md`、
   `task-orchestration.md`。
2. 采集前：完整读取 `kuikly-framework.md`、`source-collection-rules.md`。
3. 语义分析前：完整读取 `source-analysis-rules.md`，并审阅 collector、context、
   AST、coverage 和 dependency graph。
4. 映射前：读取 `miniapp-framework.md`、`mapping-rules.md`、
   `interaction-parity.md` 和 `page-route-map.json`。
5. 写目标代码前：完整读取 `conversion-pitfalls.md`。
6. 校验前：读取 `delivery-validation.md`、`conversion-audit.md`。
7. 执行或恢复流水线时：读取 `workflow/pipeline-config.md`。

未知 API 只在 bundled references 不足时查
`kuikly_doc/basic_reference.md` 与 `extended_reference.md`，不得仅凭名称推断。

## 核心流程

### 默认一句话入口

当用户只给出 Kotlin 路径并要求完整转换时，必须优先执行自动流水线，不再停在
`prepare_conversion.py` 草稿：

```bash
python3 /Users/tangli/Desktop/wgcode/.codex/skills/kuikly-to-miniapp/scripts/create_pipeline_config.py \
  <absolute-source.kt> --run
```

它自动推断唯一已注册分包、锁定目标、生成配置，并由
`conversion_supervisor.py` 监督八阶段。监督器生成 `task-graph.json`、分类失败、
对已注册诊断运行最多三轮确定性修复，并用同一配置自动恢复。无法唯一推断分包，或
Gate A/B 发现动态文案、资源、请求、路由、交互和自定义组件合同不足时，必须留下
精确 blocker 和中文报告；禁止用猜测继续生成。用户明确给出目标时追加 `--target`，
必要时追加 `--package-root` 和 `--slug`。

“一句话自动转换”表示用户无需准备 IR 或中途操作，不表示用模板脚本替代业务迁移。
流水线出现以下状态时，调用 Skill 的 Codex 必须继续处理，不能把状态直接交还用户：

- `gate-ab` 阻断：按 `conversion-plan.json.blockers` 审阅源码，补齐 mapping 和
  interaction contracts，然后从 `gate-ab` 恢复。
- `implementation=waiting-codex`：逐项消费
  `conversion-plan.json.implementation_queue`，由 Codex 单写目标页面、Store、API
  adapter 和组件；每批完成后同步 mapping evidence，再恢复流水线。
- `needs-codex-repair`：读取阶段 stdout/stderr，修复目标代码或证据生成器，从最早失败
  阶段恢复。

监督器返回 `codex-repair-required` 时，不得把状态直接交还用户。读取
`supervisor-state.json.next_action` 和失败阶段日志，修复根因后重复运行：

```bash
python3 scripts/conversion_supervisor.py supervise \
  --config /tmp/kuikly-to-miniapp/<slug>/pipeline-config.json
```

直到 `complete`，或出现无法从源码/工程内消除的真实外部 blocker。

只有 `pipeline-state.json` 通过 `assert_terminal_delivery.py`，或中文报告给出无法由
源码/工程消除的真实外部 blocker，才允许结束本次 Skill 调用。不得因为确定性 generator
覆盖不足而停止；这类能力必须进入 Codex implementation queue。

### 自动拆解与监督闭环

Gate A 产物存在后必须读取 `task-graph.json`。当 `should_split=true` 时，按其中
`tasks` 启动只读规划 worker；每个 worker 只写自己的 `parallel/<task-id>/`，不得修改
目标代码或共享 JSON。主 agent 校验并合并后重跑 Gate B。无法启动 worker 时，主 agent
必须依次消费全部 task，不能跳过。

多区域页面使用轻量 UI outline：监督器复用既有 AST/UI tree 和 component inventory
生成 `ui-outline.draft.json`，并确保有限 worker 名额中包含 `ui-components`。该 worker
只补齐一级区域的顺序、显示条件、布局摘要、主要数据源、资产、文案和目标策略，不重复
Gate C 的逐节点视觉矩阵。主 agent 审核后合并为 `ui-outline.json`，否则 Gate B 不通过。

每次监督循环固定执行：

```text
运行/恢复流水线
→ 生成或更新任务图
→ 独立 validator 发现差集
→ 标准诊断分类
→ 已知安全 fixer
→ 从最早失效阶段重跑
→ 未知问题生成 Codex repair task
→ Codex 修复并继续监督
```

只允许 argv-only、诊断签名精确匹配的确定性 fixer 自动写代码。未知业务语义、共享
组件、API、路由和视觉决策必须由 Codex依据源码修复；禁止监督器猜测实现。

### 1. Prepare

```bash
python3 /Users/tangli/Desktop/wgcode/.codex/skills/kuikly-to-miniapp/scripts/prepare_conversion.py \
  <absolute-source.kt> \
  --mode <create|compare|sync|audit> \
  --work-dir /tmp/kuikly-to-miniapp/<task-slug>
```

逐份阅读生成物。Collector 必须区分：

- `candidate_source_files`：搜索和符号解析发现的候选。
- `entry_reachable_source_files`：从请求入口沿确认依赖边可达的事实集。

组件 inventory 和默认语义分析只消费入口可达集。候选文件不能自动成为页面责任；
需要全量诊断时才显式使用 `--include-all-collected`。

### 2. Gate A：源码事实完整

按 `source-collection-rules.md` 解决截断、未展开依赖、歧义符号、父类、extension、
expect/actual、Module、Router、资源和调用点。大页必须运行：

```bash
python3 /Users/tangli/Desktop/wgcode/.codex/skills/kuikly-to-miniapp/scripts/refine_source_analysis.py \
  --source-analysis <work-dir>/source-analysis.json \
  --collector-analysis <work-dir>/analysis.json
```

语义分类以副作用为准：

- 纯派生值才是 `computed`。
- 导航只包含确认的 navigation helper。
- storage、event、platform capability、request、method 分开记录。
- source ID 以 `source location + owner + normalized signature` 唯一化。
- UI 节点和每条视觉 property 都保留独立 source ID，不按属性名聚合。

`analysis_blockers` 必须清零；`unresolved` 只用于已确认的平台差异并带 disposition。

### 3. Gate B：完整转换计划

自动流水线使用 `resolve_conversion_plan.py` 从 refined analysis 生成并管理可执行
Gate B 工作单元。手工诊断时可先生成 mapping 和交互合同草稿：

```bash
python3 /Users/tangli/Desktop/wgcode/.codex/skills/kuikly-to-miniapp/scripts/draft_mapping_from_analysis.py \
  --source-analysis <work-dir>/source-analysis.refined.json \
  --component-inventory <work-dir>/component-inventory.json \
  --miniapp-root /Users/tangli/Desktop/wgcode/miniapp/wsxc_miniapp_taro \
  --output <work-dir>/mapping-inventory.draft.json

python3 /Users/tangli/Desktop/wgcode/.codex/skills/kuikly-to-miniapp/scripts/interaction_contracts.py \
  draft --source-analysis <work-dir>/source-analysis.refined.json \
  --output <work-dir>/interaction-contracts.json

python3 /Users/tangli/Desktop/wgcode/.codex/skills/kuikly-to-miniapp/scripts/ui_outline.py \
  validate --outline <work-dir>/ui-outline.json \
  --component-inventory <work-dir>/component-inventory.json
```

Mapping 字段、层级、状态和一对一矩阵只以 `mapping-rules.md` 为准。草稿必须使用
`pending-classification`，不得预判 direct/reuse。搜索命中只能产生 reuse candidate；
打开实现和调用方、验证合同与副作用后才能标记 reuse。`boundary_policy=preserve`
的组件允许用完整边界合同覆盖内部 source IDs，但不得删除这些 IDs；Gate C 仍逐项反查。

逐条审阅交互的 trigger → guard → ordered actions → branches → visible results →
navigation/return。Gate I2 拒绝空 action/result、TODO/placeholder、未声明的空 guard、
未审阅 branches 和 `source-review-required`。草稿不是通过证据。

运行 `enforce_generation_gates.py --stage generate --use-refined`。完整转换默认覆盖
required + supporting；失败时禁止写业务代码。

`conversion-plan.json` 分开记录：

- `blockers`：源码或规划合同仍不完整，必须先解决；
- `automation_blockers`：计划已知，但确定性生成器不覆盖；
- `implementation_queue`：交给 Codex Migrator 的可执行工作单元。

存在审核后的轻量 UI outline 时，`implementation_queue` 必须先按 `order` 列出
`ui-region:*` 工作单元，使页面先形成完整模块骨架，再实现区域内部能力。

不得把“生成器不支持”混成 Gate B 源码未知；也不得因为存在 implementation queue
就把空壳代码标为完成。

### 4. 实现

自动流水线只在 Gate B `status=ready` 后调用 `generate_taro_from_ir.py`，生成当前
合同可证明的 JSX、SCSS、组件状态、UI 对照矩阵和路由。请求 Store、API、复杂交互与
组件边界只有在对应代码合成器实现后才允许 ready。生成器采用 closed-world 策略：不能确定的 Kotlin
表达式或 preserve 组件不会写成占位实现，而是在 Gate B 阻断。

先查既有手写页面、组件、API、route helper 和 store；路径或字符串命中不是语义证明。
保持单一目标业务代码写者。每完成一项能力运行 `sync_mapping_evidence.py`。

每个公开方法/extension/builder、状态能力和 preserve 组件边界都必须一对一映射并有
非空 `target_contract`。具体 Taro 2、MobX、Swiper、DTO、资源和平台能力规则只遵循
`mapping-rules.md` 与 `conversion-pitfalls.md`。

新写或重写文件必须包含中文来源/迁移说明；生命周期、业务动作、请求 settle、适配器、
imperative ref、复杂 render helper 和平台 workaround 必须有说明责任、时序、状态变化
与约束的中文注释。英文空泛注释不算证据。

### 5. Pre-delivery、Build 与 Runtime

按顺序运行：

1. `validate_maintainability_comments.py`
2. `validate_pre_delivery.py`
3. 完整 `build:weapp`
4. `validate_output.sh`
5. `validate_ui_source_target_matrix.py`
6. `interaction_contracts.py validate`
7. `compare_component_coverage.py`
8. `parity_three_step_check.py --strict`

Build 绿色不等于视觉或交互等价。UI 必须逐节点、逐属性双向验证；DevTools/真机不可用
时允许完整静态矩阵作为确定性替代，但必须标记 `static-only` 与 `runtime_pending=true`，
不得手写 runtime pass。

### 6. Gate C 与报告

先运行 `adversarial_gap_check.py`，再运行 `enforce_delivery_gates.py`，最后：

```bash
python3 /Users/tangli/Desktop/wgcode/.codex/skills/kuikly-to-miniapp/scripts/finalize_conversion_report.py \
  --source-analysis <work-dir>/source-analysis.refined.json \
  --mapping <work-dir>/mapping-inventory.resolved.json \
  --source <absolute-source.kt> \
  --miniapp-root /Users/tangli/Desktop/wgcode/miniapp/wsxc_miniapp_taro \
  --target <absolute-target-dir> \
  --compiled-target <absolute-compiled-dir> \
  --strict
```

无论通过或阻塞，都必须留下中文 `conversion-report.md`。报告需记录事实数量、差集、
映射状态、构建/runtime/视觉证据、接受差异和本次流程发现的问题。

## 流水线与恢复

完整转换由 `conversion_supervisor.py` 监督 `run_conversion_pipeline.py` 串行执行固定
八阶段，并用
`assert_terminal_delivery.py` 校验终态。配置、target lock、hash 失效、暂停恢复和
自修复协议只维护在 `references/workflow/pipeline-config.md`。

已知错误可由 `self_heal_loop.py` 做最多三轮、诊断签名匹配的确定性修复；未知问题保留
为 `codex-repair-required`，修复后从受影响的最早阶段重跑。

## 硬停止条件

出现任一项必须停止生成或停止交付：

- collector 截断、入口可达性不确定、项目符号/资产/依赖未解决；
- AST/UI 覆盖不足，或候选文件污染组件 inventory；
- required/supporting mapping 缺失、聚合或无实现证据；
- preserve 组件无明确目标策略；
- required 交互为空壳、占位、误分类或未审阅；
- Gate A/B/C、严格 audit 或终态断言失败；
- 目标未构建、产物为空、路由未注册、白屏风险未解决；
- UI 节点/视觉约束未逐项验证，或 target 可见内容无来源；
- 缺少 `conversion-report.md`。

部分交付必须有明确范围和 `partial_reason`，不得称为完整转换。不得用 `--force` 覆盖
既有页面，除非用户明确授权且已审阅 diff。保留 miniapp worktree 中无关的用户改动。

## 脚本索引

- `prepare_conversion.py`：请求规范化和分析入口。
- `create_pipeline_config.py`：仅凭 Kotlin 路径创建并可启动完整八阶段流水线。
- `analyze_kuikly_page.py`：候选收集、入口可达图和覆盖信息。
- `kotlin_ast_analyzer.py`：入口可达结构 AST、UI 树和组件 inventory。
- `analyze_source_semantics.py`：语义分类、稳定 source ID 与执行边。
- `refine_source_analysis.py`：delivery tier 和 blocker 处置。
- `draft_mapping_from_analysis.py`：逐项 mapping 草稿与 reuse 候选。
- `interaction_contracts.py`：交互草稿、I1–I4 和 runtime 验证。
- `ui_outline.py`：多区域页面的一级模块草稿与 Gate B 轻量校验。
- `enforce_generation_gates.py`：Gate A/B。
- `resolve_conversion_plan.py`：解析 mapping/交互草稿并生成可执行 Gate B 计划或 blocker。
- `generate_taro_from_ir.py`：从已批准计划保守生成其支持范围内的 Taro 源码、UI 矩阵和路由。
- `sync_mapping_evidence.py`：实现证据回填。
- `validate_pre_delivery.py`、`validate_output.sh`：源码和编译产物校验。
- `fix_taro2_render_scope.py`：自动修复 render helper 中可安全提升的实例成员读取。
- `enforce_delivery_gates.py`：Gate C。
- `run_conversion_pipeline.py`：执行与恢复。
- `conversion_supervisor.py`：生成任务图、分类问题、执行已知修复并持续恢复。
- `finalize_conversion_report.py`：严格审计和中文报告。

## 文档维护

改变 Skill 行为、路径、reference、脚本或输出时，同步检查并更新
`/Users/tangli/Desktop/wgcode/.codex/README.md`。详细规则只维护在其 canonical
reference：映射在 `mapping-rules.md`，Taro 2 坑在 `conversion-pitfalls.md`，
pipeline 配置在 `pipeline-config.md`，门禁定义在 `generation-gates.md`。
