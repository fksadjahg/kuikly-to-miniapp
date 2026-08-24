# Kuikly Source Analysis Rules

## 章节路由

- 核心模型与交付分级：§1–2；最终 blocker/output/gate：§15–17（始终读取）。
- identity、参数、状态、生命周期和 action：§3–8。
- 请求、UI/视觉/资产/文案和列表：§9–11。
- 事件、路由、Module、平台能力、资源与清理：§12–14。

按 [`../workflow/staged-reading.md`](../workflow/staged-reading.md) 根据 collector inventory
选择中间章节；按需阅读只减少无关上下文，不改变 §15–17 的完成门禁。

本文规定如何在源码收集完成后，从 Kuikly 入口责任源码包和依赖图中提取可审计的源端业务模型。规则来自 `references/kuikly/kuikly-framework.md` 的运行语义、真实 Page/ComposeView/ViewModel 分析以及历史上常见的遗漏类型。

分析阶段只描述 Kuikly 源端事实，不决定 Taro、MobX、组件路径或降级方案。无法从证据确认的源端事实必须进入 `analysis_blockers` 并继续查证，不得用名称猜测。`unresolved` 不再表示“我没分析明白”；它只保留给后续映射/审计中“Kuikly 源能力已确认，但 Taro/小程序不能直接等价实现或需要人工决策”的差异项。

## 1. 强制输入与执行顺序

开始 Analyzer 或补全 IR 前必须依次完成：

1. 按 `staged-reading.md` 读取 framework 基础章节和本次能力专题，不加载无关章节。
2. 读取本文件 §1–2、§15–17 和本次能力专题。
3. 读取不超过 16 KiB 的 `source-context.md` 导航索引、`source-slices/manifest.json`、
   `context-budget.json` 和 `source-read-ledger.json`。
4. 读取依赖图/源码索引、`analysis.json` 和 coverage；确认 `truncated=false`、依赖闭包已收敛，
   未解析项目符号、资源和必需调用方已经处理。
5. 每次只读取当前能力或 source ID 对应的不超过 64 KiB packet，提取对象/执行关系并写回
   canonical source analysis；随后执行 `build_capability_slices.py --analysis <analysis.json>
   --mark-read <packet-id>` 更新 read ledger，再处理下一包。该命令必须通过 analysis/packet hash
   校验；禁止同时注入全部 packet 或在未读取时提前记账。

若源码上下文不完整，Analyzer 只能输出 `analysis_status: incomplete-source`，不得把未知内容当作不存在。源码收集规则见 `references/kuikly/source-collection-rules.md`。

自动化入口是 `scripts/analyze_source_semantics.py`。它必须在 Source Collector 和
`build_capability_slices.py` 之后运行，输入收集层 `analysis.json`、导航 `source-context.md` 和
其中的 `dependency_graph`，程序可从 canonical 路径读取责任源码，输出 `source-analysis.json` 与
可读 `source-analysis.md`。Agent 人工复核仍只按 manifest 逐包进行。脚本结果是语义分析草稿，
不是最终人工结论；但凡脚本能证明的对象和边必须结构化输出，凡证明不了的源端事实必须进入
`analysis_blockers` 并被后续解决，不能只留在自然语言说明里，也不能伪装成可接受差异。

标准命令：

```bash
python3 /Users/tangli/Desktop/wgcode/.codex/skills/kuikly-to-miniapp/scripts/analyze_source_semantics.py \
  --analysis /tmp/kuikly-to-miniapp/<slug>/analysis.json \
  --context /tmp/kuikly-to-miniapp/<slug>/source-context.md \
  --output /tmp/kuikly-to-miniapp/<slug>/source-analysis.json \
  --markdown-output /tmp/kuikly-to-miniapp/<slug>/source-analysis.md
```

`prepare_conversion.py` 必须自动调用该脚本。若 `source-analysis.json` 缺失，或缺少 `params/state/computed/lifecycle/actions/requests/view_tree/lists/events/routes/platform_capabilities/cleanup/execution_edges/analysis_blockers/source_coverage` 任一顶层字段，分析层未通过。兼容旧产物时可以保留 `unresolved`，但最终交付不得把源端未知项留在 `unresolved`。

Analyzer 默认只分析从入口沿 `dependency_graph` 可达的源码子图；组件入口额外纳入被选中的
代表 `called-by` 调用方。整个 feature 只存在于候选索引，Analyzer 不得读取其 candidate-only
原文或把不可达页面/demo 误算成当前入口行为。候选消歧必须按具体 symbol/source ID 定点提升边，
不得用 `--include-all-collected` 之类的全量模式替代责任判定。

## 2. 通用分析模型

分析结果由四部分组成：

### 2.1 对象清单

页面或组件“有什么”：

- identity、mounting paths；
- params；
- state、computed state、handles；
- lifecycle；
- actions/methods；
- requests/effects；
- UI tree、lists；
- events、routes、Modules/platform capabilities；
- storage/cache/assets；
- cleanup；
- `analysis_blockers`：源端未知、证据不足、动态分派或候选冲突，必须解决后才能进入最终映射；
- `unresolved`：已确认的跨端差异和人工决策项。

### 2.2 执行关系图

页面或组件“什么时候做什么”：

```text
trigger
  → guard/decision
  → action
  → request/effect/route
  → state write or event emit
  → computed dependency invalidation
  → UI/list consumer
  → cleanup/settle
```

每条边必须包含 `from`、`to`、`relation`、`condition`、`source_location`。常用 relation：`calls`、`reads`、`writes`、`derives_from`、`renders`、`shows_when`、`emits`、`subscribes`、`navigates`、`schedules`、`cancels`、`forwards_to`。

### 2.3 证据与不确定性

每个重要对象和关系至少保留文件与行号/声明位置。区分：

- `confirmed`：源码直接证明；
- `inferred`：由多处源码关系推导，并写明推导依据；
- `analysis_blockers`：证据不足、动态分派或候选冲突。
- `unresolved`：已确认源能力在 Taro/小程序侧不能直接等价实现，或必须人工决定是否接受。

不得把未被调用的方法、未挂载的组件或仅被 import 的类型当作运行行为。

### 2.4 映射就绪性

`source-analysis.json` 是 Mapping Engine 的输入。每个后续可映射对象必须有稳定 `id`、`category` 可由集合名推断、`owner`、`status`、`evidence`，并通过 `execution_edges` 连接到至少一个触发者或消费者。Mapping 不应再从原始 Kotlin 正则重新猜业务语义；若映射阶段发现字段不够，应回到 Analyzer 补 `source-analysis.json`。

映射就绪的最低条件：

用户交互还必须从对象/边投影为 `interaction-contracts.json`，规则见 `references/mapping/interaction-parity.md`。Analyzer 只发现一个 `click` 或 route call 不代表交互分析完成；必须沿执行边补齐 trigger、guard、有序 action、真实分支、可见结果、导航/回传和 settle。自动草稿中的 `source-review-required`/`unresolved` 是阻断项，不能直接交给 Generator。

- 参数具备 `type/default/read_sites/use_sites/providers`；
- 状态具备 `type/initial_value/write_sites/read_sites/scope`；
- computed 具备 `direct_dependencies/transitive_dependencies/consumers/has_side_effects`；
- lifecycle/action/request/UI/list/route/module/effect 之间有执行边；未知源端关系进入 `analysis_blockers` 并解决；
- 请求具备触发点、传输方式、URL、参数、响应类型、成功/业务失败/网络失败/超时/auth/cancel、settle；
- UI 是父子树，列表从数据源到 row component 有链路；
- `analysis_blockers` 每项都有 `question/why_blocked/searched_evidence/risk/next_action`，最终交付前必须清空。
- 若存在 `unresolved`，每项必须包含 `source_id/source_evidence/mapping_level/status/disposition`，并同步进入差异报告。

### 2.5 源能力分级（Delivery Tiers）

大页 Analyzer 会产出大量 `source_id`。分级用于排除已有证据处置的框架噪声，不得用于静默删除业务辅助能力；完整转换硬门禁默认检查 **required + supporting**。

| 档位 | 含义 | Gate B / 对抗审 | 典型对象 |
|---|---|---|---|
| `required` | 漏失会改变业务行为或可见 UI 的交付必映射能力 | 必须有 mapping | 页面参数、主生命周期、observable 状态、主请求、列表、业务路由、用户可点入口、主视觉约束、用户可见平台能力 |
| `supporting` | 影响完整性的辅助能力 | 完整转换必须映射；部分交付才可显式排除 | cleanup、effects、handles、简单 computed、次要视觉、非导航内部 helper |
| `noise` | 框架/Foundation 噪声或重复展开 | 不阻断 Gate B；可按白名单自动 disposition | `effective_*`、纯布局度量、基础组件内部实现、语言运行时符号 |

`scripts/refine_source_analysis.py` 按以下顺序打标：

1. `param/lifecycle/state/request/list/route/event/visual/capability` 默认偏 `required`。
2. `*RouterUtil.to*|open*`、邀请/搜索/排序/分组等业务导航和用户入口即使属于 `method` 也上调为 `required`。
3. `effective_*`、非业务 `apply_*`、`case_*` 和纯布局度量降为 `noise`。
4. `references/kuikly/framework-symbol-allowlist.json` 中的框架符号按结构化配置归为 `supporting` 或 `noise`。
5. 入口 Page、主 ContentView、ViewModel 和 feature helper 上调；`kuikly_core` / Foundation 内部实现可下调，但 feature 调用方不得跟着降级。
6. 人工可在 refined 产物中修正 `delivery_tier`，门禁以 refined 结果为准。

分级时必须避免：

- 把所有 `method` 降为 supporting，导致业务 RouterUtil 和用户入口漏出 Gate B。
- 只识别 `openPage` 而漏掉领域 `*RouterUtil.to*`、`toH5CommonPage` 和路由常量。
- 因框架 PopView 内部实现是 noise，就把页面调用方的弹层交互也降为 noise。
- 把单页产品条件提升为全局分级规则；页面特例只进入该页 mapping。

与门禁的关系：

- Gate A 不因分级豁免 `truncated`、未展开依赖、歧义/未解析项目符号或未解析资产。
- Gate B 完整转换默认检查 `required,supporting`；只有用户明确要求部分交付时才可只检查 `required`，报告必须标为 partial。
- Gate C 分别统计 required、supporting、noise 的覆盖与缺失。

## 3. Identity 与挂载路径

提取：

- source kind、class、文件、包名、`@Page` public ID；
- 父类和关键接口；
- Page 根组件；
- ComposeView extension builder、Attr/Event 类型；
- standalone Page、跨域 service、父组件、弹窗或动态创建等每种 mounting path；
- 每种挂载路径实际提供的参数、生命周期、pager event 和 teardown。

Page 是壳时，必须显式记录生命周期/事件/返回键通过 `ViewRef` 转发给哪个组件。组件被多个入口复用时分别分析，不能把 Page host 的生命周期假定为所有入口共有。

若入口是组件，`mounting_paths` 必须来自收集层调用方候选；至少标注每个调用方传入的 Attr/Event、是否覆盖主要配置模式、是否存在 imperative ref。若调用方只是候选而未审查，`analysis_status` 不能是 `complete`。

## 4. 页面与组件参数

对以下来源统一建立 param 对象：

- `pagerData.params` / `pageData.params` 的 `opt*`；
- 参数扩展属性和 Helper；
- ComposeAttr 字段；
- 构造参数、service 入参、router/call-site 传入值；
- pager event、scene/share/deep-link 的输入字段。

每个参数输出：

```json
{
  "name": "userId",
  "type": "String",
  "nullable": false,
  "default": "\"\"",
  "source": "pagerData.params.optString(\"userId\")",
  "read_phase": "created",
  "owner": "UserPage",
  "use_sites": ["loadUser request param", "user area condition"],
  "providers": ["UserRouter.openUser"],
  "evidence": []
}
```

类型以 `optString/Int/...`、属性声明、Bean 字段和调用方共同确认。区分缺省值、业务 fallback 和读取后转换。动态 key、不同调用方传不同形态、只写不读等情况进入 `analysis_blockers`。

参数 `use_sites` 不能只填读取位置；必须指出它进入了请求参数、UI 条件、展示文本、路由参数、Module 输入、storage key、列表过滤或 action guard 中的哪一类。脚本未能确认 use site 时写空数组并产生 `analysis_blockers`。

## 5. 状态、初始值和所有权

状态不只包括 observable。分类提取：

- `observable`、`observableList/Set/Map`；
- 影响行为/UI 的普通 `var`；
- ViewModel、ComposeView、Pager、Attr 中的状态；
- singleton/companion/file-level 共享状态；
- storage/cache-backed state；
- `ViewRef`、controller、timer、job、subscription、request token 等 handle。

每个状态记录：

- id、owner、Kotlin type、nullability；
- declaration initializer 与实际生效 phase；
- all write sites：赋值、集合变更、Bean 内部变更、clear/addAll、回调写入；
- meaningful read sites：computed、UI、guard、request param、route/event payload；
- persistence/sharing scope；
- reset/cleanup behavior。

集合字段要区分替换、追加、原地 item 修改和强制刷新。`observableList` 不证明 item 内部字段响应式。

状态不能只从 `observable` 提取。普通 `var`、controller/ref/job/timer/subscription handle、companion/file-level 字段、Attr 字段和 ViewModel 字段，只要影响 UI、请求、路由或 cleanup，都进入 `state` 或 `handles`。脚本无法证明其业务影响时标 `candidate`，再由人工根据执行边确认或移入 `analysis_blockers`。

## 6. 计算状态与依赖关系

以下均视为 computed 候选：

- 自定义 getter；
- `isXxx()`、`getXxx()`、过滤/分组/排序函数；
- reactive closure 中由多个状态组成的局部表达式；
- 从 ViewModel 转发的属性；
- 列表 section/group/flatten/visible-items；
- UI mode、empty/loading/content/error 的判定。

对每项读取函数体，输出：

- type、owner、expression/function；
- direct dependencies；
- transitive dependencies；
- branch conditions；
- consumers；
- whether cached/memoized；
- whether it has side effects。

不得只因没有 `computed` 注解就遗漏。若函数同时读状态并写状态，它不是纯 computed，应拆为 action/effect 并标记风险。

分类按实际副作用而不是命名或正则共现决定。navigation、storage、event bus、
platform capability、request 和普通 method 分开建项；toast/loading/vibrate/storage
不得落入 route。统一 source ID 使用 `source location + owner + normalized signature`，
先生成再全局去重，重载方法不得互相覆盖。

计算状态的消费者必须落到 UI 条件、列表 source、请求参数、action guard 或另一个 computed。只有声明但没有消费者时保留为 candidate，并进入 `declared_but_unreached` 或 `analysis_blockers`。

## 7. 生命周期与入口触发

分析 constructor/property init、`init`、`created`、`body`、`pageDidAppear`、`pageDidDisappear`、`pageWillDestroy`、`onReceivePagerEvent`，以及 ComposeView 的 `viewWillLoad/viewDidLoad/viewDidLayout/viewWillUnload/viewDidUnload/viewDestroyed`。

每个生命周期输出：

- 调用阶段、可重复性；
- 直接 action 与间接 action；
- 参数读取、状态写入、请求、订阅、timer、route/event/capability；
- `super` 调用；
- ref forwarding；
- paired cleanup；
- mounting-path differences。

`body()` 顶层代码通常执行一次；其 reactive closures 会重复执行。必须把两者分开。Pager appear/disappear 可重复，不能一律当一次性 mount/unmount。

生命周期节点必须连到 `execution_edges`。例如 `created -> action.load -> request.xxx -> state.items -> computed.visibleItems -> ui.list`。如果生命周期存在但没有任何已知 action/effect/state/UI 边，记录为 `analysis_blockers`，不要假定它无行为。

## 8. Action、方法与调用图

对业务方法、事件 handler、callback 和公开 ref 方法建立 action。每项记录参数、返回值、调用方、guards、读写状态、调用的 action/effect、异常与 early return。

此外必须生成独立的 `public_methods` 契约清单。每个非 `private/internal/protected` 的普通方法、扩展方法和公开 builder 各占一项，稳定 ID 至少包含 owner 与方法名，并记录 receiver、完整参数/默认值、回调参数、返回值和源码证据。`actions` 表示执行图节点，不能替代 `public_methods` API 清单；不得把一个 Kotlin 文件或一组 helper 聚合成单个 mapping。重载方法须使用可区分的签名 ID。目标端每项必须填写 `target_contract`，逐项核对参数、默认值、回调 payload/时机、返回值与副作用。

从所有运行入口做可达性遍历：

- lifecycle；
- UI/component event；
- reactive binding；
- request/timer/event-bus/Module callback；
- public ref/service call；
- route return/pager event。

未找到运行入口的方法可以保留在 `declared_but_unreached`，不得混入 confirmed execution graph。递归调用、重入锁、防抖节流和请求序列号要显式记录。

## 9. 请求分析

每个请求输出：

```json
{
  "id": "loadUser.request",
  "triggered_by": ["created -> loadUser"],
  "transport": "GET",
  "url": "UserApi.GET_USER",
  "params": [{"name": "userId", "value_from": "param.userId"}],
  "response_type": "UserResponse",
  "before": ["loading = true", "error = null"],
  "branches": {
    "success": ["userInfo = response.data"],
    "business_failure": ["error = response.message"],
    "network_failure": ["error = exception"],
    "timeout": ["unresolved"],
    "auth": [],
    "cancel_or_stale": []
  },
  "settle": ["loading = false"],
  "evidence": []
}
```

必须追踪 Helper/Service/extension 内部调用，解析 URL 常量和响应 Bean。逐分支检查 success、业务失败、网络异常、timeout、auth、取消/过期响应，不能把 `finally` 假定存在。

分页请求额外记录 cursor/page、pageSize、首刷/加载更多差异、append/replace、dedup、hasMore、refresh/footer finish 和并发保护。

请求被路由、平台检测或 AB Helper 内部触发时，仍需作为独立 request 节点进入执行图。

Analyzer 必须保守识别“不完整请求”：只要 URL、method、params、response type、任一失败分支、timeout/auth/cancel 或 settle 缺失，就为该请求添加 `analysis_blockers` 子项。只有 happy path 不足以进入映射。

## 10. UI 组件树、条件和事件

从 Page/ComposeView `body` 和所有 UI builder 还原有序树，而不是组件名平铺列表。节点至少包含：

- id、component、source location、parent、children；
- Attr 中的业务输入和状态读取；
- `vif/velseif/velse` mount 条件；
- `visibility` hidden 条件；
- `vbind` mode 与分支；
- list/repeat context；
- events 与 handler action；
- ref 与 imperative consumers；
- custom component contract。

区分 `body()` 顶层 Kotlin `if/when`、reactive directive 和 event callback。调用 getter/Helper 的 UI 条件必须展开其依赖。UI reactive closure 内的 timer、event emit、状态写入或 navigation 必须同时记录为 effect 和 repeated-execution risk。

脚本生成的 UI tree 可以是候选树，但必须保留父子关系、source location、条件、事件和 state reads。候选树不能直接宣称视觉完整；人工分析要继续修正 Kotlin `if/when`、嵌套 builder、extension builder 和 `vbind` 的真实层级。

### 10.1 弹层 / Feedback 调用方（供 mapping §6.1）

凡出现 `PopViewSelect` / `PopOver` / `showActionSheet` / `Dialog` / `ModalFrame` / `createPopover`，分析产物必须留下**调用方合同**，不能只记框架类名：

| 字段 | 说明 |
|---|---|
| `caller_action` | 如 `showInviteActionSheet` |
| `ui_form` 线索 | 有无 anchor ref、`location`/`align`、是否 `showActionSheet`、遮罩是否变暗 |
| `items` | 选项 id/title 与点击后的 route/action |
| `dismiss` | 点遮罩/取消/选中后是否关闭 |

框架实现（`kuikly_core` PopView*）可标 noise；**缺少调用方合同 → `analysis_blockers`**，不得开始把该入口映射成默认底部 sheet。

### 7.1 视觉约束清单

UI tree 之外，必须为每个可见区域和复用组件建立可逐项验证的视觉约束清单，不能只记录一个笼统的 `style.<component>`：

- 父子布局轴，以及 `flex`、固定尺寸、最小/最大尺寸和占满剩余空间的所有权；
- `alignItems`、`justifyContent`、`allCenter` 由哪一级容器负责，禁止只记录子节点“看起来居中”；
- width/height、margin、padding、gap/Spacer、border radius、border、overflow 和 position；
- 字号、字重、行高、行数、省略方式和文本基线；
- 图标/图片来源、尺寸、缩放方式、颜色和相邻间距；
- `ViewRef`、`viewDidLayout`、frame/layoutWidth 等测量产生的补偿空间或动态尺寸；
- 条件分支、状态变化和不同高度/安全区下会改变的视觉约束。

每条约束必须带源文件位置、常量或表达式、适用条件和所属节点。例如 `SearchConstants.SEARCH_HEIGHT=36f`、父导航行 `alignItems(CENTER)`、搜索容器 `borderRadius(6f)` 应成为三个独立事实。依赖的 ComposeView/Foundation 组件未展开到这些约束时，视觉源码覆盖不完整，必须进入 `analysis_blockers`，不能开始最终样式映射。

### 7.2 Asset Inventory 与 Copy Matrix（供 mapping §7.4 **全局**硬规则）

在视觉约束之外，Analyzer / 人工补全还必须产出两类结构化清单，否则映射层无法执行 §7.4。**适用于任意被转换页面/组件**，不限某一业务页。

**`asset_inventory`**（每个可达图像/图标一条）：

- `source_id`、所属 UI 节点、`asset_kind`：`cdn` | `page_assets` | `common_assets` | `iconfont` | `pag` | `other`
- `source_ref`：UI 节点原始文件名、URL、icon key、常量或 `ImageUri.*` 表达式
- `resolved_source_ref`、`resolution_chain`：常量/getter 逐跳解析后的终端表达式和符号链；
  `ImageUri.*(ASSET_NAME)` 的参数常量也必须解析
- `asset_name` 与唯一 `local_path`：仅本地 page/common asset 填写；Collector 资源清单提供路径证据
- 是否出现在 `Image` / `ImageSpan` / `WGImage` / `Icon` / `PAG`
- 本地相对路径（若 `commonMain/assets/<pageId>/...` 可定位；**仅** `page_assets`/`common_assets` 填写；CDN 条填 URL，路径留空）
- 建议字段 `local_copy_required`：`true` 仅当 `asset_kind`∈{`page_assets`,`common_assets`} 且目标尚无可用路径；CDN 一律 `false`

硬要求：同一组件内 CDN 与 `pageAssets` 混用时必须拆成多条。未解析的 `pageAssets` 进入 `analysis_blockers`，不得假设“以后用文字代替”。**CDN 条目不得进入「待拷贝本地资源」清单。**

**`copy_matrix`**（每个多分支可见文案一组）——对应 **规则 B（漏源码条件）**：

- `source_id`、owner 组件/方法
- `branches[]`：`when` 条件、`text`（含 `ReString`/`wgRes` 默认值）、`color`、附属 UI
- **必须包含默认支**（`else` / `n<=0` / `loaded` 后空数据态）；缺默认支 = 分析未完成

空 `Text("")`、透明 placeholder、仅 loading 可见的 footer **也要记录**——对应 **规则 C（无源不渲染）**，禁止目标自创底栏/口号文案。

Gate A 一致性规则：

- 入口可达树含 `Image/WGImage/Icon/PAG/APNG/Video` 时，`asset_inventory` 为空即失败。
- 可见静态资源符号仍为 `asset_kind=other`，或 page/common asset 无唯一 `local_path` 时失败；
  动态接口图片字段可保持 `other`，但必须保留字段来源。
- 入口可达树含 `Text/RichText/Link` 或 `content_inputs` 时，`copy_matrix` 为空即失败。
- 清单必须覆盖默认分支和空文案；不能以“已有 visual constraints”替代。

建议输出简化树：

```text
PageRoot
└─ DialogContainer
   ├─ Loading [mount when loading]
   └─ UserArea [mount when userInfo != null]
      └─ UserCard [onTap -> openUserDetail]
```

## 11. 列表分析

每个列表/repeated region 输出：

- container/directive；
- source state 与从 response/cache 到 rendered rows 的完整变换链；
- item/section 类型；
- row subtree/component；
- key/identity 及证据；
- empty/loading/error/footer；
- lazy/recycling/estimated size；
- refresh trigger、request、state、finish；
- pagination trigger、cursor/page、hasMore、append/replace、dedup、finish；
- scroll ref、restore position、sticky/hover；
- item click/update/delete 和 selection mutation。

必须形成：

```text
request response array
  → normalization
  → state list
  → computed filter/group/sort
  → repeat source
  → item variable
  → row component
```

索引只有在源码证明数据顺序稳定且无业务 identity 时才可描述为当前 identity；不得直接宣称它是稳定 key。

列表是映射高风险对象。`key`、`refresh`、`pagination` 三项中任何一项无法确认，都必须进入 `analysis_blockers` 并阻断“完整分析”状态；映射阶段可以选择降级或人工实现，但不能认为源语义完整。

## 12. 事件、路由和页面通信

### 12.1 UI 与组件事件

记录 source node/component、event name、payload type、handler、guards、actions 和 side effects。ComposeEvent 要同时连接子组件 emit 与父组件 handler。

### 12.2 事件总线与 Pager event

对每个 `wgEvent`/Notify/host event 记录 event constant、isolate key、payload、subscriber owner、注册阶段、emitters、handler 和 cleanup。空 isolate 与 page-scoped isolate 不能合并。

### 12.3 Router

记录 trigger、helper、平台/AB decision、destination ID/URL/native route、params/encoding、navigation mode、callback/close result。必须连接调用方传参和目标页读取证据。

## 13. Module、平台能力、存储和资源

对 Module/bridge/`wg.*` 能力记录：

- user-visible purpose；
- interface/method/key/action；
- input/output/callback；
- permission、cancel、failure；
- platform guard 与 `expect/actual` 差异；
- lifecycle/cleanup；
- consuming UI/action。

存储/cache 记录 key、scope、序列化、读写/清除点、过期规则和对初始 UI/请求的影响。资源记录动态表达式的来源以及真实候选文件；资源是否可迁移属于后续映射阶段。

## 14. 清理行为与生命周期对称性

建立 effect-handle-cleanup 表：

| Effect | Owner | Created at | Handle | Cleanup | Status |
|---|---|---|---|---|---|
| event subscription | View | created | event + isolate key | viewDestroyed cleanup | paired |
| timer | Page | UI reactive closure | none found | unresolved | leak/repeat risk |

检查：

- event/notify listener unregister；
- timer cancel；
- coroutine/job/request cancel 或 late-write guard；
- reaction/`bindValueChange` disposal；
- ref/controller/media/canvas release；
- orientation/swipe-back/window state restore；
- loading/refresh/footer/lock settle；
- cache/temporary state reset。

没有 cleanup 证据时写 `analysis_blockers`，不因框架“可能自动处理”而假定安全；若 `references/kuikly/kuikly-framework.md` 明确保证自动处理，可引用该语义并标记 `framework-owned`。

## 15. Analysis blockers 与 unresolved 规则

以下内容必须进入 `analysis_blockers`，并在最终交付前解决：

- 参数类型/default/provider 冲突；
- 状态 owner、初值、写入点或 item 响应性不明；
- computed 依赖无法展开；
- action 无调用入口或动态分派目标不明；
- 请求 URL/方法/参数/Bean/失败/timeout/settle 不完整；
- UI parent/condition、列表 source/item/key/分页不明；
- route 目标、event payload/isolate、Module 行为或平台实现不明；
- effect 没有已证实 cleanup；
- source coverage 截断或依赖图仍有未解析符号。

每项包含 `id`、`question`、`why_blocked`、`searched_evidence`、`risk`、`next_action`。不要只写笼统的“业务待确认”。

`unresolved` 只记录已确认的跨端差异：

- Kuikly 侧能力已经确认；
- Taro/小程序侧不能直接等价实现，或需要业务/测试/产品人工决定是否接受；
- 已分类为 `manual`、`degraded`、`unsupported` 或 `accepted-difference`；
- 写明 `disposition`、`manual_decision`、`accepted_reason` 或后续处理人/处理状态；
- 同步进入工作区 `mapping-inventory.resolved.json` 的 differences，并渲染到中文 `conversion-report.md`。

这类 `unresolved` 是差异管理项，不等于转换不准确。它不应被计为 `missing` 或未接受的 `contract-mismatch`；但如果缺少人工处置说明，仍会阻塞最终交付。

## 16. 最终输出结构

最终分析建议输出 `source-analysis.json` 和便于审阅的 `source-analysis.md`：

```json
{
  "schema_version": "1.0",
  "analysis_status": "complete|incomplete-source|unresolved",
  "identity": {},
  "mounting_paths": [],
  "params": [],
  "state": [],
  "computed": [],
  "handles": [],
  "lifecycle": [],
  "actions": [],
  "requests": [],
  "effects": [],
  "view_tree": {},
  "lists": [],
  "events": [],
  "routes": [],
  "platform_capabilities": [],
  "storage_and_cache": [],
  "cleanup": [],
  "execution_edges": [],
  "declared_but_unreached": [],
  "analysis_blockers": [],
  "unresolved": [],
  "source_coverage": {},
  "source_dependency_graph": {},
  "analyzed_source_files": []
}
```

字段含义：

| 字段 | 映射用途 | 不完整时 |
|---|---|---|
| `params` | 页面 route/query/props 和 API 参数 | 参数映射不可生成最终结论 |
| `state/computed/handles` | Store、state、ref、controller 设计 | 状态所有权和更新链不可靠 |
| `lifecycle/actions/execution_edges` | Taro 生命周期和事件绑定 | 容易漏初始化、刷新或 cleanup |
| `requests` | API wrapper、loading/error/pagination 实现 | 请求只剩 happy path |
| `view_tree/lists/events` | JSX、组件 props、事件回调 | 只能生成平铺 UI，不能保证行为 |
| `routes/platform_capabilities/storage_and_cache` | 小程序路由、桥接、能力映射 | 需要 manual/degraded/unsupported |
| `cleanup` | unmount/dispose/abort/off | 运行期泄漏或重复回调风险 |
| `analysis_blockers` | 源端未知、证据不足、动态分派或候选冲突 | 不得宣称 complete |
| `unresolved` | 已确认的 Taro/小程序差异和人工决策项 | 写入差异报告，不等同于转换不准确 |
| `source_dependency_graph/analyzed_source_files` | 追溯分析输入和入口可达范围 | 无法判断是否误收/漏收 |

### 16.1 对象清单摘要

输出适合人读的页面清单，例如：

```text
页面参数：userId (String, default "")
生命周期：created
方法：loadUser
请求：UserApi.getUser
状态：loading、userInfo
计算状态：showUserArea = userInfo != null
UI：Loading、用户信息区域
```

### 16.2 执行关系摘要

```text
created → loadUser
loadUser → UserApi.getUser
loadUser 开始 → loading = true
请求成功 → userInfo = response.data
请求业务失败/网络失败/超时 → error state 或 analysis_blockers
请求结束 → loading = false
userInfo → showUserArea → 用户信息区域
loading → Loading 区域
```

摘要不能替代结构化对象、执行边和证据。

## 17. Analyzer 完成门禁

- [ ] 已按阶段读取运行语义/分析规则、导航索引、依赖图和全部被分配的能力包。
- [ ] `dependency_closure` 已到 fixed point；能力包全部在预算内、区间连续无遗漏，候选原文未混入。
- [ ] `source-read-ledger.json` 能证明每个责任源码包已处理，且无变化源码没有重复注入。
- [ ] source coverage 完整，或状态明确为 `incomplete-source`。
- [ ] 所有参数都有类型、默认值、读取和使用位置。
- [ ] 所有状态都有 owner、初值、读写点；computed 有依赖和消费者。
- [ ] lifecycle/action/request/state/UI 已连接成执行图。
- [ ] 每个请求的成功、业务失败、网络失败、timeout、auth/cancel 和 settle 均有结论；未知项进入 `analysis_blockers` 并解决。
- [ ] UI 是父子树，条件语义和事件 handler 已解析；`asset_inventory` 与 `copy_matrix`（含默认支与空 footer 占位）已产出。
- [ ] 每个列表有 source、item、identity、刷新和分页结论。
- [ ] route、event、Module、平台能力、storage/cache 已连接到业务用途。
- [ ] 所有效果都有 cleanup、framework-owned 或已确认的 manual/degraded/unsupported 差异处置。
- [ ] 不可确认项具体写入 `analysis_blockers`，且包含下一步；最终交付前清空。
- [ ] 输出同时包含对象清单与执行关系摘要。

任一关系仍为空但源码中存在对应对象时，Analyzer 门禁未通过，不得把 draft IR 当作完整业务模型。
