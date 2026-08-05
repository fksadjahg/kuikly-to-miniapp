# 微购 Codex Skills

当前提供 [`kuikly-to-miniapp`](./skills/kuikly-to-miniapp/SKILL.md)：把指定 Kuikly Kotlin `@Page` 或 `ComposeView` 转换、同步或审计为业务等价的 Taro 2 小程序页面/组件。

## 使用

最少只需提供一个绝对源码路径：

```text
使用 $kuikly-to-miniapp，将 /Users/tangli/Desktop/wgcode/kuikly/.../ExamplePage.kt 完整转换成 Taro 小程序页面
```

可选说明模式（`create|compare|sync|audit`）、现有目标路径、分包、slug、是否允许修改共享组件，以及是否要求 DevTools/真机验证。使用者不需要编写 JSON、IR 或 mapping 文件。

## 入口是什么

- 对 Codex / 使用者的入口：`$kuikly-to-miniapp`，对应技能定义文件 [`skills/kuikly-to-miniapp/SKILL.md`](./skills/kuikly-to-miniapp/SKILL.md)。
- 对 Skill UI 的入口提示：[`skills/kuikly-to-miniapp/agents/openai.yaml`](./skills/kuikly-to-miniapp/agents/openai.yaml) 里的 `default_prompt`，它规定这是一个“完整转换到 Taro 2，并且要经过交付门禁”的技能。
- 对完整自动转换的脚本入口：`scripts/create_pipeline_config.py <Page.kt> --run`。
  它创建并启动八阶段流水线；内部第一阶段仍调用 `prepare_conversion.py`。

可以把它理解成两层入口：

1. 人使用时，从 `$kuikly-to-miniapp` 进入。
2. Skill 落到脚本时，从 `create_pipeline_config.py --run` 起跑。

默认工程：

- Kuikly：`/Users/tangli/Desktop/wgcode/kuikly`
- Taro：`/Users/tangli/Desktop/wgcode/miniapp/wsxc_miniapp_taro`
- Skill：`/Users/tangli/Desktop/wgcode/.codex/skills/kuikly-to-miniapp`

## 当前转换流程

### 执行总链路

README 里需要明确区分“入口”和“后续流程”。当前实际执行顺序是：

1. `SKILL.md` 接收用户请求，要求的最小输入只有 Kotlin 绝对路径。
2. `prepare_conversion.py` 创建 `/tmp/kuikly-to-miniapp/<slug>/` 工作区，先用入口 Probe 生成 `conversion-probe.json` 和 `capability-reading-plan.json`，再生成 `conversion-request.json`、`analysis.json`、`source-context.md`、`source-analysis.json`、`kotlin-ast.json`、`component-inventory.json`、`interaction-contracts.draft.json`、IR draft、target candidates 和 mapping draft；多区域页面由 Supervisor 复用这些产物生成轻量 `ui-outline.draft.json`。
3. 所有 Page/ComposeView 使用同一八阶段流水线；Probe 风险只决定首轮读取与 Collector 广度，截断、未解析依赖、新能力和 Gate blocker 会按需提升，不能放宽 Gate A/B/C。Collector 明确分离 `candidate_source_files` 与 `entry_reachable_source_files`；默认语义分析和 component inventory 只消费入口可达集。Gate A 通过后 Supervisor 按风险与未决策能力组拆分证据任务，不再按 AST/视觉原子总数机械启动通用 Agent；多区域页面会保留 `ui-components` 任务，只审核一级模块的顺序、条件、粗布局、数据/资产/文案和目标策略，并合并成 `ui-outline.json`。交互草稿会过滤伪导航，但 Gate I2 拒绝空 action/result、占位文本、未声明的空 guard 和未审阅 branches。
   单个无外部副作用的 ComposeView 会自然收敛为 `L1-component-fast-path`：按公开合同、gesture family、
   正向业务文件和唯一依赖计算 decision score，不按 builtin/视觉原子重复计数；默认单 agent、无
   页面级 outline。确需 worker 时只传不超过 64 KiB 的 planning brief/任务切片；超限时
   完整 source ID 只保存在 `planning-feature-index.json`，brief 自动压缩为计数和有限样本，worker
   只能按能力类别/source ID 定点查询，不能整文件注入。统一使用
   `fork_turns=none`。`source_kind` 与 `target_kind` 分离，组件源码仍可保留用户指定的 Demo page。
   组件入口会先锁定真实 `ComposeView`（即使 Attr/model 声明在前），并识别
   `KPush -> PushView` 一类非同名公开 DSL；调用点随后全量发现（包含
   `BaseVisuals.showXxx` 一类公开 wrapper 的一跳间接调用），
   再按公开合同覆盖、Demo 信号和组件名匹配的专属 Demo 优先级自动排序，最多两个代表调用点进入完整上下文；
   context 超过 2 MiB 或前向候选超过 `max(12, reachable × 4)` 时 Gate A 硬阻断。全项目
   Kotlin 符号索引缓存在 `/tmp/kuikly-to-miniapp/.cache/kotlin-index/`，文件 manifest 或
   collector 实现变化时自动失效，页面扩容和同批组件复用同一索引。
   交付组件覆盖会区分 `inline-allowed` 的 View/Row/List/Text/Image/Input 等框架原子与
   `preserve` 业务组件：前者以目标 JSX + 非空编译 WXML 作为证据，不再误要求独立
   `usingComponents`；后者仍必须验证真实复用组件或明确的平台 adapter。
   `demos|samples` 下无请求、无路由参数且只关闭当前页的展示型 Page 会分类为
   `static-component-demo`：只收集直接组件合同，不递归父类和视觉工具的私有依赖，
   Supervisor 也不会拆并行规划任务。`Module`、`Config` 等通用类型名不能单独形成
   跨包 project-symbol 边，显式 import 仍保持最高优先级。
4. `enforce_generation_gates.py` 负责 Gate A / Gate B，只有通过后才允许进入业务代码生成或实质迁移。外部仍是一个 `gate-ab` 阶段，内部 refine、Gate A、resolve、Gate B 分别保存 hash checkpoint；只合并规划任务时直接复用 Gate A。Gate B 失败时只把 `unresolved-decisions.json` 派发给 Agent，完整 gate report 仍保留在工作区，不再整份注入上下文。
5. `resolve_conversion_plan.py` 只批准可证明的 Gate B 合同；通过后
   `generate_taro_from_ir.py` 生成其已支持合同范围内的 Taro 源码、UI 矩阵和路由。动态合同不足会阻断，
   不会降级成占位业务代码。
6. 实现阶段保持目标业务代码单写者，用 `sync_mapping_evidence.py`、`register_route.py` 等把代码、路由和 mapping 证据补齐。转换目标源码的显式固定长度统一使用大写 `PX`，小写 `px` 会触发 Taro 2 pxtransform，因此所有非大写写法（`px/Px/pX`）与 `rpx/rem/em/vw/vh/vmin/vmax/pt/pc/cm/mm/in/ex/ch` 一并禁止；`%` 仅用于有源码依据的比例布局。大写 `PX` 绕过 pxtransform，SCSS 与 JSX inline 的字体和几何均保持 Kuikly 源数值，不乘 2。
7. 交付前先由 `validate_pre_delivery.py` 扫描本次新增或修改的全部页面、组件、Demo 目标目录，先拦截本地组件与 Taro builtin 重名、`this.props` rest、全局 ESLint 禁用、JSX render/slot prop 以及 `build*` JSX helper 内的 props/state owner，再拒绝任意 `rpx`、非大写 `px/Px/pX` token 和非 `PX` 长度字面量，
   再使用项目本地 ESLint 安全 autofix 并重检，并执行 Babel/import/export 检查；默认用
   `targeted_taro_build.py` 把目标分包源码复制到隔离工程后构建目标及其依赖闭包，避免 Taro 2
   把 symlink 的宿主绝对路径写入 WXML 产物；构建后从入口 JSON 递归遍历 `usingComponents`，
   要求每个本地组件 JS/JSON/WXML 非空且别名真实出现在父 WXML，不能只验顶层页面。
   锚定浮层还必须用固定 rect/content/viewport 覆盖四方向与边界，并显式适配微信
   `left/top` 与 Kuikly `x/y`。UI 矩阵中的 `accepted-difference` 需要产品接受人、证据、影响和
   目标表达式，转换器不得自行批准。validator 统一在工作区
   `validation-evidence/` 记录命令实现、逐输入/输出 hash、退出码和耗时；Gate C 只复用完全
   未失效的成功证据，失败证据和 parity 仍重跑；`validation-manifest.json` 提供紧凑首读索引。
   没有 resolved interaction contract 的基础组件把 runtime runner 标记为 `not-applicable`，但三步
   parity 不跳过。全量 `build:weapp` 仅用于用户明确要求的发布/全应用回归。
8. `run_conversion_pipeline.py` 用 `pipeline-state.json` 串联并恢复全流程，并用 `target_lock` 锁定源码、路由和编译目录；`analysis`、`target`、`artifacts` 输入组分别计算 hash，状态记录失效组、阶段耗时和执行/复用次数。build 除退出码外还原子校验目标 JS/JSON/WXML 与编译路由，生成绑定源码/dist hash 的 `build-evidence.json`；`assert_terminal_delivery.py` 阻止非终态交付；`self_heal_loop.py` 用 `repair-ledger.json` 跨进程记录 Codex 修复轮次；`runtime_scenario_runner.py` 执行交互场景或保留 `pending-runtime`。
   `waiting-codex` 暂停不再强制 finalize；mapping hash 排除 finalize 写入的顶层 audit 投影，避免
   Gate C/finalize 因时间戳自失效反复执行。目标锁同时记录 source/target kind，只有 page 目标
   执行路由检查。
   Gate AB 的外部输入哈希包含 worker 私有 `parallel/` 产物和规划草稿，不把阶段自身生成的
   `task-graph.json` 纳入自失效环；waiting 阶段恢复时，内部仍新鲜的 refine/Gate A checkpoint
   不重跑。
9. 最后通过 `parity_three_step_check.py`、`adversarial_gap_check.py` 和 `finalize_conversion_report.py` 收口；后者统一执行内部审计并强制留下 `conversion-report.md`。
   mapping、Gate、parity 和 audit JSON 只保留在 `/tmp/kuikly-to-miniapp/<slug>/` 工作区，
   目标业务目录不再生成机器版转换报告。

### 简化理解

- `prepare_conversion.py`：准备和分析入口。
- `enforce_generation_gates.py`：生成前门禁入口。
- `validate_pre_delivery.py` / `validate_output.sh`：交付前校验入口。
- `self_heal_loop.py`：已知问题的有界自动修复与重检入口。
- `run_conversion_pipeline.py`：完整转换的统一执行与断点恢复入口。
- `assert_terminal_delivery.py`：最终回复前校验流水线已 `complete` 或具有合规阻断审计。
- `finalize_conversion_report.py`：最终收口入口。

1. `prepare_conversion.py` 规范化请求，递归收集候选和入口可达依赖，并生成语义分析、结构 AST、UI 树、入口可达组件清单、IR 和 mapping 草稿。
2. Gate A 要求源码收集、AST 和语义分析无阻塞，UI 树节点覆盖率达到 100%。`refine_source_analysis.py` 会按 `framework-symbol-allowlist.json` 过滤误报 `unresolved_project_symbols`，并对 supporting 语义 soft-gap 做 disposition。Gate A 通过后可并行做对照页 / mapping / 交互草稿（见 `staged-reading.md`「单页提速」）；写目标页仍须单主线程。
3. 语义分析按副作用拆分 method/computed/route/storage/event/capability，以 source location + owner + signature 去重；同时从 UI 树生成 asset inventory 和 copy matrix，有可见媒体/文案但清单为空或资源源表达式未解析时 Gate A 阻断；`refine_source_analysis.py` 再分 required、supporting、noise。
4. Gate B 只验证转换计划：mapping 草稿一律为 `pending-classification`；页面直接责任逐项映射，preserve 组件用 UI 边界合同、ViewModel/Model/Helper 用 owner contract、密集样式区域用 visual contract 继承内部 source IDs（ID 不删除，事件/路由/平台能力不允许继承隐藏，Gate C 仍逐项反查）；同节点 touch/click/longPress 合并为 gesture family 并附源码窗口，但必须标记 `source_review.status=reviewed` 才能通过。
   Preserve ComposeView 的 props、events、children、状态所有权、视觉和交互范围会优先
   从 component inventory 生成 `source-derived` 合同；目标路径和复用决策仍需审阅。
   多区域页面还必须提交已审核的轻量 UI outline；Gate B 校验一级模块覆盖、顺序与显示条件，
   并把 `ui-region:*` 按顺序放到 implementation queue 前部。像素和逐节点还原仍留在 Gate C。
5. Codex 按 mapping 实现页面和组件，并用 `sync_mapping_evidence.py` 回填源码位置、目标位置和验证证据。迁移代码中的来源、生命周期、业务动作、适配层和 Taro 2 workaround 必须有中文维护性注释。
6. 构建前先执行中文维护性注释门禁，再执行源码语法、import/export、路由和 Taro 2 render/build scope 检查；之后隔离构建转换目标并执行 WXML/递归组件产物及父子 WXSS 作用域检查，Taro 的 renderBuild props 告警即使退出码为 0 也按失败处理。
7. Gate C 独立核对最终源码/ESLint、required+supporting 差集、组件覆盖、UI 静态矩阵和严格三步 parity，再验证 runtime 与所有 pending/差异处置；命令实现、输入和输出 hash 均未变化的成功 validator 可复用，parity 和失效项重跑，不能靠手写 `status=pass` 绕过真实命令。
8. `finalize_conversion_report.py --strict` 无论通过或阻塞都生成相邻的中文 `conversion-report.md`。缺报告、关键 pending、missing、partial 或未接受差异时不得宣称转换完成。

Gate B 与 Gate C 分离的原因是：规划阶段不能要求尚未生成的源码/编译证据，但交付阶段必须用真实实现和运行证据闭环。

## 自检、自修复与沉淀

当前 Skill 支持“有边界的自检闭环”，不是无限制自治改码：

1. `self_heal_loop.py` 从 JSON 配置读取 `checks` 和 `fixers`。命令均使用 argv 数组执行，不经过 shell。
2. 检查失败后，只调用 `match` 命中错误签名的已注册确定性修复器；修复成功后从第一项检查重新执行。
3. 默认最多 3 轮，修复器默认不可重复执行，防止死循环和反复改写。
4. 所有轮次写入 `self-heal-report.json`；传入 `--report` 时，还会追加到工作区 mapping JSON 的 `parity_validation.self_heal_log`。
5. 未匹配问题写入 `self-heal-candidates.jsonl`，状态为 `codex-repair-required`，主流程必须由 Codex 修复并重跑；修复器失败、重复失败或超限才进入最终阻断候选。
6. 候选问题不会自动修改共享规则。只有完成稳定复现、增加 validator/fixer 回归测试并经过评审，才能回写 `conversion-pitfalls.md` 或增强公共脚本。

最小配置示例：

```json
{
  "checks": [
    {
      "id": "render-scope",
      "command": ["python3", "/absolute/path/validate_taro2_render_scope.py", "/absolute/target"]
    }
  ],
  "fixers": [
    {
      "id": "known-render-scope-fixer",
      "match": ["unsafe direct instance-field read"],
      "command": ["python3", "/absolute/path/fix_known_render_scope.py", "/absolute/target"]
    }
  ]
}
```

执行：

```bash
python3 /Users/tangli/Desktop/wgcode/.codex/skills/kuikly-to-miniapp/scripts/self_heal_loop.py \
  --config <target>/self-heal-config.json \
  --work-dir <target> \
  --report /tmp/kuikly-to-miniapp/<slug>/mapping-inventory.resolved.json
```

因此，目前能够自动发现命令可检测的问题、自动修复已注册的已知问题、自动重检并沉淀未知问题；业务语义、视觉差异、DevTools/真机证据以及新规则晋升仍需要 Codex 或人工判断。

## 目录与职责

```text
skills/kuikly-to-miniapp/
├── SKILL.md                                      # Skill 主入口、阶段流程、硬门禁、安全规则和完成标准
├── agents/
│   └── openai.yaml                               # Skill UI 名称、简介和默认调用提示
├── references/
│   ├── workflow/
│   │   ├── risk-adaptive-pipeline.md              # 统一 Probe、风险向量、动态提升和 Agent 看门狗
│   │   ├── staged-reading.md                     # 按转换阶段选择必读 reference，控制上下文成本
│   │   ├── task-orchestration.md                 # 自动拆任务、并行窗口、单写者和结果合并规则
│   │   ├── toolchain-workflow.md                 # 请求、分析、IR、映射、生成、验证和报告的分层协议
│   │   ├── generation-gates.md                   # Gate A/B/C 的输入、失败条件、命令和证据要求
│   │   └── pipeline-config.md                    # 八阶段、target lock、恢复、hash 和自修复配置
│   ├── kuikly/
│   │   ├── kuikly-framework.md                   # Kuikly Page/ComposeView、DSL、Module、资源和生命周期模型
│   │   ├── source-collection-rules.md             # 源码递归收集、依赖图、调用点和覆盖完整性规则
│   │   ├── source-analysis-rules.md               # 参数、状态、请求、UI 树、交互、执行边及能力分级规范
│   │   └── framework-symbol-allowlist.json        # 可判定为框架/噪声的 Kuikly 符号白名单
│   ├── miniapp/
│   │   ├── miniapp-framework.md                   # Taro 2/NervJS/MobX 约束及项目 API、路由、布局和复用模式
│   │   └── page-route-map.json                    # Kuikly pageId 到现有小程序分包和页面 slug 的映射
│   ├── mapping/
│   │   ├── mapping-rules.md                       # Kuikly 能力到 Taro 的完整映射矩阵和定义完成标准
│   │   ├── interaction-parity.md                  # 交互合同、分支、导航、返回和 runtime 证据规则
│   │   └── conversion-pitfalls.md                 # 已知转换失败模式、正确写法、自愈和规则回写规范
│   └── validation/
│       ├── delivery-validation.md                 # 构建前工程检查及 UI、交互、组件三步语义等价校验
│       └── conversion-audit.md                     # 转换清单、评分、差异、证据和最终交付审计标准
├── scripts/
│   ├── prepare_conversion.py                      # 总入口：规范化请求并生成工作区全部分析草稿
│   ├── probe_conversion.py                        # 廉价入口探测、风险向量和能力阅读计划
│   ├── create_pipeline_config.py                   # 单 Kotlin 路径生成并启动完整八阶段流水线
│   ├── resolve_conversion_plan.py                  # 解析 Gate B 工作单元或输出精确 blocker
│   ├── build_gate_delta.py                         # 把 Gate B blocker 压缩为 source ID 未决策增量
│   ├── generate_taro_from_ir.py                    # 从批准计划生成 Taro 源码、UI 矩阵和路由
│   ├── run_conversion_pipeline.py                 # 锁定目标、恢复全流程并原子校验 build 产物
│   ├── targeted_taro_build.py                      # 在隔离最小应用图中构建本次目标依赖闭包
│   ├── assert_terminal_delivery.py                 # 阻止非终态流水线被交付
│   ├── analyze_kuikly_page.py                     # 递归收集 Kuikly 源码、依赖、调用点、资源和 coverage
│   ├── kotlin_ast_analyzer.py                     # 提取 Kotlin AST/UI 树；支持 Kotlin 嵌套块注释，并拒绝跨块吞并的伪 DSL 调用
│   ├── analyze_source_semantics.py                # 分析入口前向语义；代表调用方只进入挂载合同，不污染组件业务责任
│   ├── refine_source_analysis.py                  # 分配能力档位；框架私有对象降噪、可见 UI/资产/文案继续纳入合同
│   ├── draft_mapping_from_analysis.py             # 根据 refined analysis 生成 mapping 草稿和复用候选
│   ├── interaction_contracts.py                   # 草拟、校验并核对交互合同及 runtime 结果
│   ├── ui_outline.py                              # 草拟并校验一级 UI 模块、顺序、条件和粗布局
│   ├── enforce_generation_gates.py                # 执行生成前 Gate A/B，阻止脏分析或不完整规划
│   ├── generate_miniapp_page.py                   # 生成中性 Taro 页面骨架和唯一 Markdown 报告
│   ├── register_route.py                          # 向 app.jsx 指定分包安全追加页面路由
│   ├── sync_mapping_evidence.py                   # 根据目标源码回填 mapping 实现状态和双向证据
│   ├── compare_component_coverage.py              # 比较源组件边界、mapping、目标 JSX 和递归 usingComponents 编译图
│   ├── validate_ui_static_matrix.py               # 从源分析生成并保留逐节点、内容、条件和视觉属性矩阵草稿
│   ├── validate_ui_source_target_matrix.py        # 反查页面及项目内导入组件的真实 JSX/SCSS，校验所有节点证据和 dp→设计稿像素合同
│   ├── adversarial_gap_check.py                   # 对 required/supporting 源能力执行独立差集检查
│   ├── parity_three_step_check.py                 # 初始化并严格校验 UI/交互/组件三步 parity 结果
│   ├── enforce_delivery_gates.py                  # 独立重算源码、差集、组件、UI/parity 后执行 Gate C
│   ├── validate_maintainability_comments.py       # 检查中文来源说明及关键方法职责注释
│   ├── validate_pre_delivery.py                   # ESLint 自动修复/重检后检查最终语法、导入导出、组件和路由
│   ├── validate_taro2_source.py                   # 构建前拦截 Taro builtin 冲突、props rest 和 render prop
│   ├── validate_taro2_render_scope.py             # 拒绝 Taro 2 render/build helper 中不安全的实例字段读取
│   ├── validate_taro2_wxml_bindings.py            # 校验 WXML/模板，并检查编译 JS 临时变量和空事件函数
│   ├── validate_source_target_contracts.py        # 校验 DTO 字段、PageList/Swiper 等源目标硬合同
│   ├── validate_output.sh                         # 校验路由、页面产物和组件编译图；不替代视觉验收
│   ├── self_heal_loop.py                          # 有界执行检查、白名单修复器、重检和候选沉淀
│   ├── runtime_scenario_runner.py                  # 通过 driver 执行状态场景或落盘 pending-runtime
│   ├── finalize_conversion_report.py              # 强制收口：成功或阻塞都保证 conversion-report.md 落盘
│   ├── batch_pages.py                             # detect/sync 子命令统一批量发现、脚手架、报告和路由
│   └── internal/
│       ├── conversion_audit.py                    # finalize 专用审计；识别 ComposeAttr 字段并计算覆盖、差异和评分
│       └── validation_cache.py                    # 绑定命令/输入/输出 hash 的 validator 证据复用
└── tests/
    ├── test_conversion_pipeline.py                # AST、Gate、注释、自愈、批量链路和文档契约回归测试
    ├── golden/
    │   └── component-boundary-summary.json        # 组件边界与覆盖率的 Golden 期望
    └── fixtures/
        └── component-boundary/
            ├── SamplePage.kt                      # 包含嵌套 ComposeView 的 Kuikly 测试源
            ├── target/
            │   ├── index.jsx                      # 页面级目标 JSX fixture
            │   ├── friend-card/index.jsx          # preserve FriendCard 目标组件 fixture
            │   └── search-bar/index.jsx           # preserve SearchBar 目标组件 fixture
            └── compiled/
                └── index.json                     # 编译 usingComponents 图 fixture
```

References 不再维护第二份目录 README。按 [`staged-reading.md`](./skills/kuikly-to-miniapp/references/workflow/staged-reading.md) 的阶段表和能力章节路由按需读取；不再要求为当前页面加载无关 mapping/pitfalls：

- [`toolchain-workflow.md`](./skills/kuikly-to-miniapp/references/workflow/toolchain-workflow.md)：层级输入输出和自动化边界。
- [`generation-gates.md`](./skills/kuikly-to-miniapp/references/workflow/generation-gates.md)：Gate A/B/C 的证据要求。
- [`pipeline-config.md`](./skills/kuikly-to-miniapp/references/workflow/pipeline-config.md)：流水线配置、恢复、target lock、hash 与终态协议。
- [`task-orchestration.md`](./skills/kuikly-to-miniapp/references/workflow/task-orchestration.md)：自动拆解阈值、worker 输入输出、单写者约束、合并和降级规则。
- [`kuikly-framework.md`](./skills/kuikly-to-miniapp/references/kuikly/kuikly-framework.md)、[`source-collection-rules.md`](./skills/kuikly-to-miniapp/references/kuikly/source-collection-rules.md)、[`source-analysis-rules.md`](./skills/kuikly-to-miniapp/references/kuikly/source-analysis-rules.md)：源端理解和覆盖规则。
- [`miniapp-framework.md`](./skills/kuikly-to-miniapp/references/miniapp/miniapp-framework.md)：当前 Taro 2/NervJS/MobX 工程约束。
- [`mapping-rules.md`](./skills/kuikly-to-miniapp/references/mapping/mapping-rules.md)、[`interaction-parity.md`](./skills/kuikly-to-miniapp/references/mapping/interaction-parity.md)、[`conversion-pitfalls.md`](./skills/kuikly-to-miniapp/references/mapping/conversion-pitfalls.md)：转换决策、交互合同和已知失败模式。
- [`delivery-validation.md`](./skills/kuikly-to-miniapp/references/validation/delivery-validation.md)、[`conversion-audit.md`](./skills/kuikly-to-miniapp/references/validation/conversion-audit.md)：最终工程、三步语义验证与报告。

这些 reference 各自负责“流程、源端、目标端、映射、验收”中的一个边界；详细规则不在本 README 重复维护。

## Scripts 为什么仍然较多

脚本按产物边界拆分，不按文档章节拆分。日常转换一般只直接调用总入口和组合校验，其余由流程按阶段调用。

| 组 | 主脚本 | 职责 |
|---|---|---|
| 准备与源码事实 | `prepare_conversion.py`、`analyze_kuikly_page.py`、`analyze_source_semantics.py`、`kotlin_ast_analyzer.py` | 请求规范化、依赖收集、语义事实、AST/UI 树 |
| 分级与规划 | `refine_source_analysis.py`、`draft_mapping_from_analysis.py`、`kotlin_ast_analyzer.py`、`interaction_contracts.py`、`ui_outline.py` | required/supporting 分级、mapping 草稿、组件边界、交互合同和轻量 UI 模块顺序 |
| 生成与集成 | `generate_miniapp_page.py`、`sync_mapping_evidence.py`、`register_route.py` | 安全脚手架、实现证据同步、路由注册 |
| Gate A/B/C | `enforce_generation_gates.py`、`compare_component_coverage.py`、`validate_ui_static_matrix.py`、`validate_ui_source_target_matrix.py`、`enforce_delivery_gates.py` | 分别验证分析/规划、组件、UI 矩阵草稿、逐节点源码/像素合同和最终交付 |
| 构建与产物 | `targeted_taro_build.py`、`validate_maintainability_comments.py`、`validate_pre_delivery.py`、`validate_taro2_render_scope.py`、`validate_taro2_wxml_bindings.py`、`validate_source_target_contracts.py`、`validate_output.sh` | 目标隔离构建、中文维护性注释门禁、源码工程正确性、Taro 2/WXML、DTO/Swiper 和递归组件产物 |
| 流水线与自检 | `create_pipeline_config.py`、`run_conversion_pipeline.py`、`assert_terminal_delivery.py`、`self_heal_loop.py`、`internal/validation_cache.py` | 生成绑定 canonical 分析路径的八阶段配置并透传已人工审查的组件 contract boundary，处理分组输入失效、阶段耗时/恢复、hash 绑定 validator 复用、终态门禁和有界修复 |
| 运行场景 | `runtime_scenario_runner.py`、`interaction_contracts.py` | 搜索/排序/弹框/loading/error 等 driver 场景和 runtime 合同证据 |
| 审计与报告 | `adversarial_gap_check.py`、`parity_three_step_check.py`、`finalize_conversion_report.py` | 独立缺口检查、UI/交互/组件 parity、内部评分和中文报告 |
| 批量辅助 | `batch_pages.py detect|sync` | 只用于明确要求的批量发现/脚手架；逐页执行 prepare、显式 scaffold 门禁、路由注册和阻塞报告落盘，不代表完整转换 |

其中看似相近但不能合并的边界：

- `analyze_kuikly_page.py` 收集“有哪些源码”，`analyze_source_semantics.py` 提取“源码表达了什么”，AST 分析负责结构证据。
- `enforce_generation_gates.py` 检查生成前事实和计划，`enforce_delivery_gates.py` 检查实现后的编译/runtime/视觉证据。
- `validate_maintainability_comments.py` 先拦截缺少来源说明或关键职责中文注释的迁移文件，`validate_pre_delivery.py` 再检查目标源码工程合同。
- `validate_taro2_wxml_bindings.py` 检查编译后 WXML，和源码层校验输入不同。
- `finalize_conversion_report.py` 是唯一公开报告入口；内部审计负责计算结果，入口负责即使阻塞也一定落盘报告。

## README 同步规则

任何 `.codex` 行为、路径、脚本、reference、输出或完成标准变更，都必须同步检查本文件，并验证这里的相对链接实际存在。维护约束见 [`AGENTS.md`](./AGENTS.md)。
