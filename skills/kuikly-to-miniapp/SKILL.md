---
name: kuikly-to-miniapp
description: Convert a specified Kuikly Kotlin page or ComposeView under /Users/tangli/Desktop/wgcode/kuikly into a business-equivalent Taro 2 miniapp page or component under /Users/tangli/Desktop/wgcode/miniapp/wsxc_miniapp_taro, including dependency analysis, complete mapping classification, state and UI migration, platform-capability adaptation, route registration, conversion reporting, and validation. Use when a user asks to migrate, sync, regenerate, map, audit, or compare a Kuikly page/component with its Taro miniapp counterpart.
---

# Kuikly To Miniapp

把指定 Kuikly `@Page` 或 `ComposeView` 转换为可维护、可构建、证据闭环的 Taro 2
页面或组件。除非用户明确只要脚手架，否则不得停在骨架或未验证实现。

## 输入与事实源

最小输入只有 Kotlin 绝对路径。可选输入为 `create|compare|sync|audit`、目标路径、分包、
slug、共享组件修改权限和验证深度；不要要求用户编写 JSON、IR 或 mapping。

- Kuikly 根：`/Users/tangli/Desktop/wgcode/kuikly`
- Miniapp 根：`/Users/tangli/Desktop/wgcode/miniapp/wsxc_miniapp_taro`
- 工作区：`/tmp/kuikly-to-miniapp/<task-slug>`

Kuikly 源码是业务事实源。保持参数、状态、请求、交互顺序、文案、资产、组件边界、
布局和平台副作用等价；无法等价的差异必须分类、说明影响并留下证据。禁止猜测 API、
路由、桥接结果、复用合同或产品行为。

## 渐进式阅读

先读 [`references/workflow/staged-reading.md`](references/workflow/staged-reading.md)，只加载
当前阶段和源码实际命中的章节。不要一次读取全部 reference，也不要因按需阅读跳过硬门禁。

规范只维护一处：

- 流水线分层：`workflow/toolchain-workflow.md`
- Gate A/B/C：`workflow/generation-gates.md`
- 状态、恢复、输入哈希和耗时：`workflow/pipeline-config.md`
- 拆任务与单写者：`workflow/task-orchestration.md`
- 源收集/分析：`kuikly/source-collection-rules.md`、`kuikly/source-analysis-rules.md`
- 映射和 Taro 2 坑：`mapping/mapping-rules.md`、`mapping/conversion-pitfalls.md`
- 交付校验与评分：`validation/delivery-validation.md`、`validation/conversion-audit.md`

未知 Kuikly API 只在 bundled references 不足时查 `kuikly_doc/basic_reference.md` 与
`extended_reference.md`，不得仅凭名称推断。

## 统一风险自适应原则

所有 Page 和 ComposeView 都走同一固定八阶段与同一 Gate A/B/C。`prepare` 首先运行廉价
`probe_conversion.py`，生成风险向量、能力阅读计划和首轮收集预算；阶段内只处理当前已证明的
能力。任何截断、未解析/动态依赖、新能力、目标合同歧义或验证失败都会提升对应能力切片。
简单任务因没有提升信号自然快速收敛，不另设低标准快流程；具体协议见
[`references/workflow/risk-adaptive-pipeline.md`](references/workflow/risk-adaptive-pipeline.md)。

四类横切风险不新增流水线阶段，只挂入现有门禁：最终 WXML/WXSS 语法归 Build；一级区域的
存在、可见条件和空/有数据行为归 Gate B UI outline 与 Gate C UI 证据；Observable/array-like、
序列化 JSON 等输入形态只在命中动态数据源时生成场景；Popover/ActionSheet/Modal 及原生页、
鉴权 H5、公共 H5 先分类再选 adapter。风险未命中时不得增加对应人工合同或 runtime case；
风险命中但缺合同/证据时，不得用组件存在、Taro build 成功或普通跳转代替等价证明。

## 默认入口与持续恢复

完整转换优先执行：

```bash
python3 /Users/tangli/Desktop/wgcode/.codex/skills/kuikly-to-miniapp/scripts/create_pipeline_config.py \
  <absolute-source.kt> --run
```

脚本推断唯一已注册分包、锁定目标并由 `conversion_supervisor.py` 驱动固定八阶段。
用户给出目标时追加 `--target`；无法唯一推断时再传 `--package-root` / `--slug`。

流水线暂停后继续处理，不把内部状态直接交还用户：

- `gate-ab`：优先读取 `unresolved-decisions.json`，只修正列出的 source ID/规划任务；
  `gate-ab-checkpoints.json` 中仍新鲜的 refine/Gate A/resolve/Gate B 子检查点直接复用。
- `implementation=waiting-codex`：逐项消费 `implementation_queue`，由单一写者完成目标代码，
  为每个 source ID 在 `implementation-receipt.json` 写入真实 `target_file` 与 `locator`，同步
  mapping evidence 后恢复。只有 `index.jsx/index.scss` 存在或全局符号搜索命中不算实现完成。
- `needs-codex-repair` / `codex-repair-required`：读取失败阶段和
  `supervisor-state.json.next_action`，修复根因后执行同一配置：

```bash
python3 scripts/conversion_supervisor.py supervise \
  --config /tmp/kuikly-to-miniapp/<slug>/pipeline-config.json
```

直到 `assert_terminal_delivery.py` 接受 `complete`，或报告记录无法从源码和工程内消除的
真实外部 blocker。确定性 generator 覆盖不足不是终止理由，应进入 implementation queue。

## 阶段责任

### 1. Prepare 与 Gate A

`prepare_conversion.py` 先生成 `conversion-probe.json` 与 `capability-reading-plan.json`，再生成
collector、AST/UI tree、语义分析、组件 inventory、IR 和 mapping 草稿。默认分析只消费
`entry_reachable_source_files`；候选文件不得自动成为页面责任。

- Collector 采用“宽发现、准归责”：全项目/同 feature 命中只进入
  `candidate_source_files` 轻量索引；只有从入口沿 import、同包真实使用、调用、继承、资源、
  注册或代表调用点等有证据边可达的文件，才能进入 `entry_reachable_source_files`。
- 页面责任前沿默认包含 feature 内完整可达实现和这些实现直接使用的第一层外部公开合同；外部
  合同背后的私有传递依赖只做索引。Analyzer 发现页面可见副作用、错误/settle 时序、平台实现
  或公开合同解释不了的行为时，按具体边提升并重跑闭包，不能永久忽略，也不能整棵 core 提升。
- 低风险页面首轮收集 `4/2/160` 并自动扩容；中高风险直接从 `6/3/400` 开始。深度和文件数
  是依赖图发现预算，不是 Agent 原文上下文预算；每轮必须跑到业务依赖闭包 fixed point。
- 组件默认收集 `3/1/40` 且不自动扩容；契约边界必须明确复核。
- 组件先发现全部调用点，再按 Attr/Event/ref/回调/条件和 Demo 覆盖自动排序，只有两个代表
  调用点被提升为入口责任并进入对应能力包；其余候选仅保留索引证据。
- `source-context.md` 只是最多 16 KiB 的导航索引，不再承载 Kotlin 全文。入口责任源码由
  `source-slices/manifest.json` 按能力/源码区间物化为最多 64 KiB 的包；大文件使用连续、无遗漏、
  带行号和 hash 的区间拆分，禁止截断。候选多本身不阻断，候选原文被物化才阻断。
- `context-budget.json` 记录峰值包大小，`source-read-ledger.json` 防止无变化源码重复注入，
  `stage-resume.json` 在上下文压缩后只恢复当前阶段、未决 source ID 和包索引，不重读全量产物。
  每次实际注入 packet 后用 `build_capability_slices.py --analysis <analysis.json> --mark-read <packet-id>`
  写账；命令会先校验 collector/packet hash，源码未变时后续阶段复用结构化结论。
- 全项目 Kotlin 符号索引默认缓存在 `/tmp/kuikly-to-miniapp/.cache/kotlin-index/`；项目文件
  manifest 或 collector 实现变化时自动失效。页面自动扩容必须复用同一内存索引。
- collector 截断、依赖/资产/符号未解决、AST/UI 覆盖不足或 `analysis_blockers` 非空时，
  Gate A 必须阻断。
- 依赖闭包未达到 fixed point、能力包未 ready、包超 64 KiB、候选原文混入或责任源码区间未完整
  物化时，Gate A 必须阻断；不得靠提高上下文阈值通过。
- 可见资源引用若经过 Kotlin 常量/getter，必须解析到终端 URL、icon key 或本地文件；静态符号
  仍停在 `asset_kind=other`，或本地资源没有唯一 `local_path` 时，Gate A 必须阻断。
- Gate A 成功证据绑定 source analysis、collector、component inventory、validator 实现和输出 hash；
  只合并规划任务时不得重复 refine 或 Gate A。

具体收集与 Delivery Tier 规则只读 source references 和 `generation-gates.md` Gate A。

### 2. Gate B 与任务合并

`resolve_conversion_plan.py` 生成可执行 mapping、交互合同和 implementation queue。
required + supporting 能力、可见 UI、交互链和 preserve 组件合同必须完整；搜索命中只能
产生 reuse candidate，打开目标实现和调用方核对后才能确认复用。
Gate B 失败时只消费 `unresolved-decisions.json`；禁止把完整 mapping/source-analysis 再注入
Agent 上下文。成功时该文件必须为 `status=ready`、`unresolved_count=0`。
边界合同仍用于压缩规划，但不能吞掉资产的原子映射义务；每个 inherited asset 必须保留
`source_ref/asset_kind/mapping_strategy`，`copy-local` 还必须包含源路径与计划目标路径。

当 `task-graph.json.should_split=true` 时，按 `task-orchestration.md` 使用私有
`parallel/<task-id>/` 产物，主线程校验证据并合并；目标业务代码、共享 JSON、路由和报告
始终保持单写者。多区域页面必须先审核 `ui-outline.json`，但 outline 不替代 Gate C 的
逐节点视觉矩阵。

多区域 outline 中只有声明了 `data_sources` 的区域才补数据形态与最小场景：至少覆盖 empty / populated；
目标接受 MobX array-like 或 serialized-json 时，再分别增加 observable-array-like、
serialized-json / malformed。交互合同只在源调用方命中弹层或 WebView 时增加
presentation/navigation adapter 分类；普通静态组件不承担这些字段。

Supervisor 对所有任务统一按风险与未决策能力组规划；单个 ComposeView 无 request、route、
storage/cache、module、event bus 或平台副作用，且正向业务文件、公开合同、gesture family、
入口 UI 节点和唯一 preserve 依赖均在监督器上限内时，会自然收敛为单写者：不拆四个通用
planning worker，不要求页面级 UI outline；完整 source IDs 仍由 mapping、interaction 和 Gate C
逐项验证。复杂度禁止把 AST builtin、视觉原子和已计入 delivery 的 event/visual 重复加权。

`source_kind` 与 `target_kind` 独立：ComposeView 可交付为 component，也可使用用户明确指定的
Demo page。快路径只改变规划方式，不得改变目标目录、路由或 build kind。

### 3. 实现

Gate B 通过后才运行 `generate_taro_from_ir.py` 或由 Codex 实现 queue。不能确定的表达式、
请求、路由或组件合同不得生成占位业务逻辑。每完成一项能力运行
`sync_mapping_evidence.py`。

完整流水线不得把 `implementation` 配成仅检查输出存在的 `manual: true` 阶段。当前
`conversion-plan.json.implementation_queue` 的每个 source ID 都必须由
`validate_implementation_receipt.py` 校验：回执的 queue hash 必须新鲜，状态为 `implemented`，
且至少一个 `target_file + locator` 能在目标源码中反查。确定性 generator 可从刚生成的 UI
source-target matrix 填回执；Codex 实现必须补真实定位符，不能用计划文本或无关同名符号冒充。

实现必须遵守按能力路由后的 `mapping-rules.md` 与 `conversion-pitfalls.md`：

- 目标页面、Store、API adapter 和组件保持单一写者。
- UI 节点、条件、文案、资产和每条视觉属性保留独立 source ID 与目标证据。
- **单位硬约束**：目标 JS/JSX/TS/TSX/SCSS/CSS 的显式固定长度只能使用大写 `PX`；非大写
  写法（`px`/`Px`/`pX`）同样禁止，其中小写 `px` 会被 Taro 2 pxtransform 重写为 `rpx`。另禁止
  `rpx`、`rem`、`em`、`vw`、`vh`、`vmin`、`vmax`、`pt`、`pc`、`cm`、`mm`、`in`、
  `ex`、`ch`，动态 helper 也只能输出大写 `PX`。`%` 只用于有源码依据的比例布局；`ms/s`、
  `deg` 和无单位 CSS 值不属于长度单位。大写 `PX` 绕过 pxtransform，数值保持 Kuikly 源值，
  禁止再乘 2；源码值、编译值和视口换算必须在矩阵中分开记录。
- 新写或实质重写文件包含中文来源说明；生命周期、业务 action、请求 settle、适配器、
  imperative ref、复杂 render helper 和平台 workaround 说明职责、时序与约束。
- Taro 2 自定义组件只能用 JSX `<Component />` 渲染，禁止 `Component()` 普通函数调用；非组件
  helper 使用 camelCase 命名。条件所需的集合归一化、成员读取和函数计算必须先在 JS 中得到
  稳定局部值/布尔值，JSX 分支只消费最终标量/列表/布尔标识；禁止让 `typeof`、函数调用、
  `pageStore.*`、`(sources || []).length`、可选链或空值合并泄漏进编译 WXML 指令。JSX render
  helper 禁止接收整个 Store，只传预计算后的 plain 值。
- 自定义组件内部 class 的样式必须由该组件自身 import 并生成 WXSS，或有已验证的页面/app
  全局样式合同；父自定义组件的 SCSS 不能作为子组件内部样式证据，`addGlobalClass` 不能替代
  父→子组件隔离边界验证。

### 4. Pre-delivery、Build、Runtime 与 Gate C

验证顺序和命令只以 `delivery-validation.md` 为准。默认流水线会：

1. 对本次新增或修改的页面、组件、Demo 等全部目标根目录先执行 Taro 2 源码预检与单位门禁，
   拒绝 builtin 名冲突、props rest、全局 ESLint 禁用、JSX render prop、任意 `rpx` token、
   非大写 `px/Px/pX` token 和非 `PX` 长度字面量，再校验 ESLint、import/export、路由、组件入口和 render scope。
2. 反查 UI source-target 矩阵。
3. 运行风险自适应 source-target 合同检查：本地资源按字节哈希核对；仅当源函数命中
   筛选/分组/排序等复杂变换时，核对谓词、分组键和排序字段见证。结果按输入 hash 缓存。
4. 用 `targeted_taro_build.py` 隔离构建转换目标及其真实依赖闭包。
5. 校验编译 JS/JSON/WXML/WXSS、递归组件图、父子样式作用域和 source-target 硬合同；编译 JS
   中出现源码 prop 合同不存在的 `this.__props.*` 或空 `anonymousFuncN` 同样按白屏/交互风险失败；Taro
   输出“请先把 this.props 解构出来”的 renderBuild* 警告即失败，不得因进程退出码为 0 放行。
6. 校验交互场景、组件覆盖、required/supporting 差集和三步 parity。
7. 执行 Gate C 与严格审计。

每个确定性 validator 把命令、输入路径/哈希、输出哈希、退出码和耗时写入工作区
`validation-evidence/`。Gate C 只复用命令实现、输入和输出均未变化的成功证据；失败证据、
缺失产物和会原地更新 mapping 的 parity 检查不得复用。流水线分别记录 `analysis`、
`target`、`artifacts` 输入组，只有实际失效的阶段重跑。
Gate C/报告生成后只要目标源码或编译产物再次变化，旧 `validation-manifest.json`、报告和 pass
状态立即失效，必须至少从 pre-delivery/build 恢复并重新达到 `complete`；不得把
`codex-repair-required`、旧 hash 证据或手工重建后的产物交付给用户。
Gate C 另生成紧凑 `validation-manifest.json` 作为首读索引；详细 stdout/stderr 与逐路径 hash
仍留在 `validation-evidence/`。无论 resolved business interaction contract 是否为空，runtime
runner 都必须包含 `__first_screen__` 场景，断言根节点可见且 `console_errors=[]`；业务交互维度可
`not-applicable`，但首屏 smoke、UI/interaction/component 三步 parity 不得省略。

DevTools/真机不可用时，静态 UI 矩阵仍必须通过，interaction 保持
`pending-runtime`，Gate C 标记 `static-only`；不得伪造 runtime pass 或未经固定样本测量的
准确率。Build 绿色不等于语义或视觉等价。

锚定浮层（PopOver/Tooltip/Menu/Dropdown）另有硬门禁：必须覆盖 `Top/Bottom/Left/Right`、
近屏幕边缘、内容首次测量和滚动/原生导航栏坐标系；`boundingClientRect` 的 `left/top` 不得按
Kuikly `Frame.x/y` 直接读取，fixed 浮层不得重复扣除已排除在 `windowHeight` 外的原生导航栏。
四方向至少有固定矩形的确定性几何回归；淡入前必须完成内容测量。源端箭头/阴影/描边存在资产时
优先复用原资产，转换器不得自行用 CSS 近似后标记 accepted-difference。

### 5. 报告

最后运行 `finalize_conversion_report.py --strict`。无论通过或阻塞，目标目录必须留下唯一
中文 `conversion-report.md`；mapping、Gate、parity、validator 和 audit JSON 仅留工作区。
报告必须记录覆盖数量、差异、构建/runtime/视觉证据、评分依据和交付结论。

## 独立组件批量轻量模式

仅当用户明确把多个互不依赖组件分片时使用：

- 主线程一次扫描目标组件规范、Demo/路由和构建基线；worker 复用批次摘要。
- 每个组件只处理入口、公开 Attr/Event/Controller/helper、明确 Demo 和最多两个代表调用点，
  默认 `3/1/40`；命中发现上限时先确认未展开边。原文仍只按责任图生成 64 KiB 能力包，
  不因候选数量扩大 Agent 上下文。
- worker 只写独占组件和 Demo，不运行完整 Gate C、报告或全应用 build。
- 合并后由主线程执行目标隔离构建、共享路由校验和批次收口；只有用户明确要求发布回归时
  才运行全量 `build:weapp`。

该模式只减少重复扫描和构建，不放松 props/events、UI、交互、组件图或报告门禁。

单组件快路径默认不启动子 agent；确需拆分时使用 `fork_turns=none`，先读
`planning-brief.json`，每个 worker 声明输入不超过 64 KiB，并仅按分配的 `source_id` 定点查询
canonical JSON。基础组件被判为 L3/L4、worker 输入超限或整文件被重复加载时，视为编排异常并
停止派发。

## 硬停止条件

出现任一项必须停止生成或交付：

- collector 截断、入口可达性不确定，依赖、项目符号、资产或调用点未解决；
- AST/UI tree、visual/copy/asset inventory 或 required/supporting mapping 覆盖不完整；
- preserve 组件、owner/visual contract、交互链或 UI outline 仍为空壳/未审阅；
- Gate A/B/C、严格 audit、build evidence 或终态断言失败；
- 目标产物/路由/递归组件图为空，loading/error settle 或白屏风险未解决；
- UI 节点/属性/条件/文案/资产无双向证据，或目标出现无来源可见内容；
- 任一转换页面、组件、Demo 或其本次新增依赖含 `rpx`、非大写 `px/Px/pX` token 或非 `PX` 长度字面量；
- 缺少 `conversion-report.md`。

部分交付必须记录 `partial_reason`，不得称为完整转换。不得用 `--force` 覆盖既有页面，
除非用户明确授权且已审阅 diff；保留 miniapp worktree 中无关改动。

## 维护

主入口脚本为 `create_pipeline_config.py`、`prepare_conversion.py`、
`conversion_supervisor.py`、`run_conversion_pipeline.py` 和
`finalize_conversion_report.py`；其余脚本由阶段配置调用，不在这里重复维护完整索引。

改变行为、路径、reference、脚本、产物或完成标准时同步
`/Users/tangli/Desktop/wgcode/.codex/README.md`。修改 Collector、Analyzer、mapping 或门禁时，
按 `source-collection-rules.md` 的 page/component、正向解析和负向排除矩阵运行回归；不得只修
当前样例而破坏合法 Kotlin 解析路径。
