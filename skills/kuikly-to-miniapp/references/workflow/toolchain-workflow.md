# Kuikly → Taro 工具链分层与使用协议

## 目录

1. 使用者需要输入什么
2. 分层架构与产物
3. 各层完成门禁
4. IR 与映射的区别
5. 当前自动化边界
6. 标准操作流程

## 1. 使用者需要输入什么

### 1.1 最小输入

使用者只需要提供一个真实 Kuikly Kotlin 源文件绝对路径：

```text
使用 $kuikly-to-miniapp，将 /Users/tangli/Desktop/wgcode/kuikly/.../FriendsPage.kt 完整迁移成 Taro 小程序页面。
```

Skill 必须从源码识别它是 `@Page`、`ComposeView` 还是 `DeclarativeBaseView`。使用者不需要手写 `analysis.json`、IR 或映射清单。

### 1.2 建议补充的输入

| 输入 | 示例 | 何时需要 |
|---|---|---|
| 操作模式 | 新建、比较、同步、审计 | 目标工程可能已有页面时 |
| 目标路径 | `src/package-list/pages/friends` | 已明确目标位置时 |
| 分包 | `package-list` | 新建页面且业务归属明确时 |
| 页面 slug | `friends` | 希望固定路由名称时 |
| 迁移范围 | 页面、组件、完整 feature | 只迁移子组件时 |
| 修改边界 | 是否允许修改公共组件 | 目标组件被多页面复用时 |
| 验证范围 | build、DevTools、真机 | 需要发布级验收时 |

如果使用者没有提供这些信息，Skill 应读取源码和目标工程后采用保守默认值，并把推断写入 `conversion-request.json`。不能因缺少可推断信息而停在询问阶段。

### 1.3 内部标准输入

`scripts/prepare_conversion.py` 会把自然语言请求标准化为：

```json
{
  "schema_version": "1.0",
  "mode": "create",
  "source": {
    "path": "/absolute/path/FriendsPage.kt",
    "kind": "page",
    "kuikly_root": "/Users/tangli/Desktop/wgcode/kuikly"
  },
  "target": {
    "miniapp_root": "/Users/tangli/Desktop/wgcode/miniapp/wsxc_miniapp_taro",
    "path": null,
    "package_root": "package-list",
    "slug": "friends"
  },
  "safety": {
    "allow_overwrite": false,
    "allow_shared_component_changes": false,
    "register_route_after_target_approval": true
  }
}
```

该 JSON 是工具内部协议，不是要求业务使用者填写的表单。

## 2. 分层架构与产物

推荐顺序：

```text
Conversion Request
  → Source Collector
  → Analyzer
  → IR Builder
  → Target Resolver
  → Mapping Engine
  → Generator
  → Migrator / Project Integrator
  → Validator
  → Report / Conversion Audit / Rule Feedback
```

| 模块 | 输入 | 处理 | 输出 |
|---|---|---|---|
| Input Manager | 用户源路径和可选目标 | 校验身份、模式、目标和写入边界 | `conversion-request.json` |
| Source Collector | conversion request | 收集 Page、ViewModel、Bean、ComposeView、Helper、API、Router、Module、资源和调用点，并建立可审计依赖图 | `source-context.md`、`dependency_graph`、依赖与 coverage |
| Analyzer | context bundle + dependency graph | 结构化 AST 提取 feature-owned Compose DSL/组件边界；语义层提取参数、状态、computed、生命周期、请求、列表、事件、路由、cleanup、执行边和 `analysis_blockers` | `kotlin-ast.json`、`component-inventory.json`、`source-analysis.json` |
| IR Builder | source analysis + 完整源码 | 建立与 Kotlin/Taro 无关的页面或组件业务模型 | `page-ir.json` / `component-ir.json` |
| Target Resolver | IR + miniapp 工程 | 搜索已有页面、组件、Store、API、路由和工具方法 | `target-decisions.json` |
| Mapping Engine | IR + 候选 + 规则 | 为每个源对象选择 direct/reuse/composed/project-adapter/degraded/manual/unsupported | `mapping-inventory.json` |
| Generator | 已批准 IR 和映射 | 创建 JSX、SCSS、Store、配置与报告骨架 | scaffold |
| Migrator | scaffold + context + mappings | 补齐 API、状态机、完整 UI、交互和平台适配 | working code |
| Project Integrator | working code + miniapp | 注册路由/分包，接入项目 API、登录、资源和配置 | integrated code |
| Validator | integrated code + 所有清单 | 比较源组件与 mapping/JSX/编译图，并验证覆盖率、源码、构建、WXML、非空数据和运行场景 | `component-coverage.json` + verification result |
| Conversion Audit | final source analysis + final mapping + target/compiled/runtime/visual evidence | 汇总清单、差异、评分和交付门禁 | `conversion-report.json` + 中文 `conversion-report.md` |

## 3. 各层完成门禁

### 3.1 Source Collector 门禁

- 执行任何源码收集脚本前，必须先完整读取 `references/kuikly/kuikly-framework.md`，再完整读取 `references/kuikly/source-collection-rules.md`。
- 脚本输出只是第一轮候选集；必须按 `references/kuikly/source-collection-rules.md` 补查父类、扩展函数、API/Router/Module 实现、平台源码、动态资源和要求的调用方。
- `coverage.truncated` 必须为 `false`。
- 未解析项目符号必须找到声明或明确分类为框架/外部能力。
- `dependency_graph.nodes` 和 `dependency_graph.edges` 必须能解释每个收集文件、资源、调用方和平台实现如何从入口可达。
- `coverage.unexpanded_dependencies`、`coverage.ambiguous_project_symbols`、阻断级 `coverage.unresolved_assets` 必须为空，或有明确书面处置和下一步。
- `coverage.call_site_review_status` 不能是 `required-missing`。
- `@Page` 只是入口；必须检查同 feature 和外部业务依赖。
- 组件必须检查 Attr、Event、生命周期、observable、ref、资源和代表性调用点。

### 3.2 Analyzer 门禁

Analyzer 开始前必须依次完整读取 `references/kuikly/kuikly-framework.md`、`references/kuikly/source-analysis-rules.md`、`source-context.md` 和依赖/coverage 输出。`prepare_conversion.py` 会运行 `analyze_source_semantics.py` 生成 `source-analysis.json` 与 `source-analysis.md`；最终结果必须同时包含对象清单、执行关系图、证据和具体 `analysis_blockers` 处置。源端未知不能留在 `unresolved`。

分析不能停在“发现了字段名称”，还要人工或工具补齐关系：

```text
生命周期 → action → request → response normalization → state writes → UI branch
```

至少覆盖参数类型/默认值/使用位置、状态所有权/初值/读写点、计算属性依赖、请求成功/业务失败/网络失败/超时/鉴权/取消及 settle、组件树、列表数据源/item/key/刷新/分页、路由、平台能力和 cleanup。`source-analysis.json` 缺少任一顶层集合或执行边/未解析项时，不能进入最终映射。具体门禁以 `references/kuikly/source-analysis-rules.md` 为准。

### 3.3 IR Builder 门禁

IR 必须与目标技术无关。不得把 `MobX`、`Taro.navigateTo`、具体 Taro 组件路径写成源业务事实。

`*.draft.json` 只代表机器初稿。存在以下任一情况时不能进入 Generator：

- 状态类型、初值、所有权或写入点仍在 `analysis_blockers`；
- action/request 调用图为空；
- 列表数据源或 UI 状态机不清楚；
- 组件契约或页面参数不完整；
- cleanup 所有权未确定。

### 3.4 Target Resolver 门禁

路径或名字相似只算候选。必须打开候选文件，核对业务语义、props、回调、副作用、Store、API 和调用方。优先顺序：

```text
已有完整业务页面
  → 已有业务组件/Store/API/helper
  → Taro/微信直接能力
  → 组合实现
  → 新建实现
  → 降级/人工/不支持
```

### 3.5 Mapping Engine 门禁

每项都必须记录：

```text
source + category + mapping_level + target + decision + target_contract + execution_links + status + verification
```

任何未分类项进入 `analysis_blockers` 并返回分析层解决；任何 manual/degraded/unsupported/unresolved 差异项必须有书面处置。

`reuse` 必须有目标实现和代表性调用方证据；需要 wrapper、数据转换、事件桥或时序补丁时应使用 `project-adapter`。

### 3.6 Generator/Migrator 门禁

- **硬门禁**：进入业务代码生成/迁移前必须通过 `scripts/enforce_generation_gates.py --stage generate --use-refined`（详见 `references/workflow/generation-gates.md`、`references/kuikly/source-analysis-rules.md` Delivery Tiers）。
- 大页先跑 `refine_source_analysis.py`；框架/噪声符号可 disposition，但 Gate A 绝不放行截断或未解析覆盖债务；完整转换 Gate B 默认要求 `required,supporting` 档 `source_id`。
- 用 `draft_mapping_from_analysis.py` 生成 mapping 草稿；实现后用 `sync_mapping_evidence.py` 回填 `target_evidence`。
- 收集/分析不干净时禁止业务生成；refine 不能改变这一事实。
- mapping 未覆盖完整交付范围内的 `source_id`、或仍是脚手架空分类桶时禁止业务生成。
- 用户明确只要 scaffold 时才允许 `--scaffold-only`；不得借 scaffold 宣称完整转换。
- Gate C 前必须跑 `adversarial_gap_check.py`；页面专属 driver 采集运行结果，再用 `interaction_contracts.py runtime` 校验证据。
- 目标存在时默认比较或同步，不能覆盖。
- Scaffold 中的 TODO 不算完成。
- API 必须走目标项目已有封装。
- 复杂页面使用页面实例级 Store，不默认创建全局单例。
- loading/content/empty/error/retry/pagination 必须形成闭环。
- timer、listener、reaction 和可取消请求必须 teardown。
- **会话结束硬门禁**：无论通过或阻塞，必须运行 `scripts/finalize_conversion_report.py`，保证同目录存在中文 `conversion-report.md`。没有 Markdown 报告视为会话未完成。

### 3.7 Validator 门禁

- 在最终构建和最终代码交付前，使用 `validate_pre_delivery.py` 对本次改动执行目标项目 Babel 语法解析、本地 import/export 契约、组件入口默认导出和路由检查。
- 新增 Taro 组件入口必须显式使用 `--component-entry`；入口不得混合常量、Controller、helper 等具名导出，否则旧编译器可能生成 `usingComponents` 引用却不生成组件模板和注册代码。
- 结构、路由、Lint/语法检查和相关 Taro weapp 实际构建通过。
- 必须执行完整 Taro weapp 构建作为回归门禁，证明原有页面与新增代码共同完成模块解析和编译；定向解析不能替代完整构建。
- 编译后的页面 `index.js`、`index.wxml` 存在且非空；缺少编译产物时验证直接失败。
- 递归遍历编译页面 `usingComponents`，每个本地组件的 JS、JSON、WXML 必须存在且非空，禁止悬空组件路径。
- Taro 2 `render*` 本地解构规则通过。
- 构建后的 WXML 不绑定整个 `store.*` 或 `pageStore.*`。
- 每个 `render*` helper 模板既有 declaration 也有 invocation，不存在构建成功但运行区域空白。
- 列表用非空真实数据或脱敏 fixture 验证至少一行。
- 追踪 `response → normalized list → computed/grouped list → render row → WXML loop`。
- 请求所有结束分支均能退出首屏 loading。
- 在 DevTools/可用运行环境打开真实 route，确认根节点挂载、首屏至少一个预期分支可见、控制台无未捕获异常和 `_createData` 自由变量。无法运行时必须标记 pending，不能宣称完成。
- DevTools/真机才能验证的能力必须明确标记，而不是假定通过。

### 3.8 Conversion Audit 门禁

- 按 `references/validation/conversion-audit.md` 为每个源功能分配稳定 `source_id`。
- 目标扫描只提供证据，不能用名称命中代替 mapping contract。
- `conversion-report.json` 含完整 `audit` 字段，且同目录中文 `conversion-report.md` 存在。
- 报告必须给出发现、映射、实现、验证数量，缺失/降级/人工项，构建/WXML结果，功能/视觉分数和低分原因。
- `missing`、`partial`、未接受的 `contract-mismatch`、失败检查和关键 `unverified` 必须为 0。
- 功能、视觉和综合准确度均有有效证据且不低于80分，才能通过 `--strict`。

## 4. IR 与映射的区别

| 产物 | 回答的问题 | 示例 |
|---|---|---|
| analysis | Kotlin 中发现了什么 | `friendList` 是 observable，`created` 存在请求 |
| IR | 页面业务是什么 | 页面加载时请求好友，结果进入列表，失败进入错误态 |
| target decisions | miniapp 已有什么可复用 | 找到 `UserItem`、已有 API URL、详情路由 |
| mapping inventory | 在 Taro 中最终怎么实现 | `friendList → pageStore.friends`，`FriendItem → UserItem` |

IR 不等于映射。IR 是目标无关的业务模型，映射才包含 Taro、MobX、项目文件和平台差异决策。

## 5. 当前自动化边界

| 模块 | 当前实现 |
|---|---|
| Input Manager | `prepare_conversion.py` 自动规范化请求和安全边界 |
| Source Collector | `analyze_kuikly_page.py` 递归收集 feature/import/同包依赖，输出 `dependency_graph`、调用方候选、未展开依赖、多候选符号、资源解析状态和 coverage |
| Analyzer | `analyze_source_semantics.py` 从收集层产物生成 `source-analysis.json`/`source-analysis.md`，提取参数、状态、computed、生命周期、请求、UI、列表、路由、能力、cleanup、执行边和 `analysis_blockers`；不是 Kotlin 编译器级完整语义分析 |
| IR Builder | `prepare_conversion.py` 基于 `source-analysis.json` 生成明确标注 `analysis_blockers` 的 IR 草稿，必须审阅补全 |
| Target Resolver | 生成路径关键词候选；Codex 必须再打开源码验证契约 |
| Mapping Engine | `draft_mapping_from_analysis.py` 生成 required + supporting 档草稿 + reuse 检索建议；Codex 按 `references/mapping/mapping-rules.md` 完成决策与契约核验 |
| Generator | 页面 JSX/SCSS/report 基础脚手架；复杂 Store 和业务代码仍由 Migrator 完成 |
| Migrator | 由 Codex 按 Skill、context、IR 和映射清单实现；每批实现后 `sync_mapping_evidence.py` |
| Validator | 已自动检查 Babel 语法、本地 import/export、组件入口、路由、Taro 2 render 作用域、递归组件产物和 WXML 绑定；页面 driver 结果由 `interaction_contracts.py runtime` 校验；Gate C 前 `adversarial_gap_check.py` |

不得把“生成了 IR 草稿/脚手架”描述为“全自动迁移完成”。

## 6. 标准操作流程

完整转换先由 Codex 在工作区生成 `pipeline-config.json`，然后始终复用同一命令：

```bash
python3 scripts/run_conversion_pipeline.py \
  --config /tmp/kuikly-to-miniapp/<slug>/pipeline-config.json
```

配置固定包含 `prepare`、`gate-ab`、`implementation`、`pre-delivery`、`build`、`runtime`、`gate-c`、`finalize`。每个自动阶段提供 argv `command`、真实 `inputs` 和 `outputs`；`implementation` 使用 `manual: true`。build 阶段还必须提供：

```json
{
  "target_lock": {
    "miniapp_root": "/Users/tangli/Desktop/wgcode/miniapp/wsxc_miniapp_taro",
    "package_root": "package-list",
    "page_slug": "example",
    "source_dir": "/Users/tangli/Desktop/wgcode/miniapp/wsxc_miniapp_taro/src/package-list/pages/example",
    "route": "package-list/pages/example/index",
    "compiled_dir": "/Users/tangli/Desktop/wgcode/miniapp/wsxc_miniapp_taro/dist/weapp/package-list/pages/example"
  },
  "stages": [{
    "id": "build",
    "cwd": "/Users/tangli/Desktop/wgcode/miniapp/wsxc_miniapp_taro",
    "command": ["npm", "run", "build:weapp"],
    "inputs": ["src/package-list/pages/example"],
    "hash_paths": ["src/package-list/pages/example"],
    "outputs": ["dist/weapp/package-list/pages/example"],
    "artifact_paths": ["dist/weapp/package-list/pages/example"],
    "evidence_out": "/tmp/kuikly-to-miniapp/example/build-evidence.json"
  }]
}
```

runner 在 `pipeline-state.json` 记录每阶段 fingerprint、命令、输出和恢复点。`waiting-codex`/`needs-codex-repair` 后修改源码，再执行同一命令；不要另起一套无状态命令链。
退出码 0 只有在锁定编译目录的 `index.js`、`index.json`、`index.wxml` 非空且编译后
`app.json` 含锁定路由时才算 build 通过。最终答复前运行
`assert_terminal_delivery.py --state <pipeline-state.json>`；门禁不通过时必须按 state
中的 `next_command` 继续，不得中断为“已完成”。

### 6.1 准备工作区

```bash
python3 .codex/skills/kuikly-to-miniapp/scripts/prepare_conversion.py \
  /absolute/path/to/FriendsPage.kt \
  --mode create \
  --package-root package-list \
  --slug friends \
  --work-dir /tmp/kuikly-to-miniapp/friends
```

生成：

```text
/tmp/kuikly-to-miniapp/friends/
├── conversion-request.json
├── analysis.json
├── source-context.md
├── source-analysis.json
├── source-analysis.md
├── kotlin-ast.json
├── component-inventory.json
├── interaction-contracts.draft.json
├── page-ir.draft.json
├── target-decisions.draft.json
├── mapping-inventory.draft.json
└── README.md
```

### 6.2 审阅并补全

1. 完整阅读 `references/kuikly/kuikly-framework.md` 和 `references/kuikly/source-analysis-rules.md`。
2. 完整阅读 `source-context.md`、`dependency_graph`、`source-analysis.json`/`.md` 和 coverage，解决未展开依赖、多候选符号、资源和调用点问题。
3. 按 `source-analysis.json` 的对象清单、执行关系图和 `analysis_blockers` 将 IR 草稿补成完整业务模型；无法等价映射到 Taro/小程序的已确认能力，进入 mapping/report 的 `unresolved` 差异项。
4. 打开并验证所有目标候选。
5. 完成 mapping inventory。
6. 所有生成前门禁通过后，才运行 Generator。

### 6.3 实现和验证

1. 生成安全 scaffold。
2. Migrator 完成业务代码。
3. 注册路由并接入真实入口。
4. 先运行 `validate_pre_delivery.py` 检查语法、import/export、组件入口和路由，再运行项目 Lint、测试及完整 weapp Build。
5. 构建后运行 `validate_pre_delivery.py --compiled-entry ...` 和 `validate_output.sh`，递归检查页面与 `usingComponents` 组件产物。
6. 对列表执行非空 fixture；对平台能力执行 DevTools/真机检查。
7. 打开真实 route 验证首屏非白屏和控制台无运行异常；更新 `conversion-report.json`，保留预交付、完整构建、运行证据、未支持项和 pending 项。
8. 运行 `finalize_conversion_report.py --strict`，更新目标目录的 `conversion-report.json` 并强制生成中文 `conversion-report.md`；失败时根据低分/待验证原因修复后重跑。
