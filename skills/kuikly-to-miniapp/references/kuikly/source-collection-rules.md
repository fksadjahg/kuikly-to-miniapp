# Kuikly Source Collection Rules

本文规定在转换 Kuikly Page 或组件之前，如何尽可能完整地收集能够解释其业务行为的原始源码和资源。它由 `references/kuikly/kuikly-framework.md` 的执行模型、当前工程目录结构和 Kotlin 引用方式推导而来。

本文是源码收集规则，不是 Taro 映射规则。收集阶段只回答“源端实际做了什么、证据在哪里”，不得因为目标端没有直接实现而省略源文件。

## 1. 强制前置顺序

执行 `prepare_conversion.py`、`analyze_kuikly_page.py`、`batch_pages.py detect|sync` 或任何等价源码收集操作前，必须依次读取：

1. `references/workflow/risk-adaptive-pipeline.md` 和工作区 `conversion-probe.json`：确定入口已命中能力和首轮预算。
2. `references/kuikly/kuikly-framework.md` §1–3、§14–15，以及能力计划指向的专题。
3. 本文 §1–4：确定搜索范围、递归边界、调用方检查和覆盖率门禁。

首轮收集出现截断、限制边、未解析/动态依赖、平台实现、Probe 后新能力或 Gate A blocker 时，
必须继续读取本文相关专题并扩展对应事实切片。低风险只允许减少首轮读取和收集，不允许把 Probe
当作能力不存在的证明，也不允许降低本文件的完成定义。

若这两份文档与脚本的默认行为不同，以文档门禁为准；脚本输出只是第一轮候选集，不代表完整上下文。

Collector 必须同时输出并严格区分 `candidate_source_files`（搜索发现的候选）与
`entry_reachable_source_files`（从用户指定入口沿已确认依赖边可达的事实集）。
只有入口可达集能进入默认语义分析和 component inventory。候选集用于消歧和补边，
不能因为“同目录”“同 feature”或“被扫描到”自动成为页面责任。每个可达文件必须带
入口路径证据；缺少可达边时回到 collector 修复，不能让下游用去重掩盖污染。

页面的默认责任前沿是：feature 内的入口可达实现，加上这些实现直接引用的第一层外部公开合同。
外部合同自身完整物化，合同背后的私有传递 import 继续留在候选图。若 Analyzer 从合同源码证明
页面转换依赖其私有状态、副作用、错误/settle 顺序、平台实现或未写明行为，只提升该条边并再次
求闭包；不得把“外部”当成永不分析，也不得让 BasePager/Router/网络门面把整套 core 私有实现
自动变成页面责任。

## 2. 收集目标与完成定义

入口可能是：

- `@Page` 标注的 `Pager` / 项目 `BasePager`；
- `ComposeView<Attr, Event>`；
- `DeclarativeBaseView<Attr, Event>`；
- 用户明确指定、最终由上述入口使用的业务组件。

源码收集完成必须能够从证据回答：

- 页面或组件的公开身份、输入参数和调用方是谁；
- 状态由谁持有、在哪里读取、在哪里写入；
- 生命周期分别启动和清理了什么；
- 完整 UI 树、条件分支、列表数据源、交互和自定义组件是什么；
- 每个请求、路由、事件、Module、Helper、扩展函数和资源最终指向哪里；
- 异步成功、业务失败、网络失败、超时、鉴权和销毁分支如何结束；
- 是否存在平台源码、动态分派或未解析符号。

仅收集入口文件、仅收集 `body()`、仅依赖 import 列表或达到脚本深度上限，均不算完成。

完整收集的交付物必须是一张可审计依赖图，而不只是文件清单。图中每个责任节点都必须能说明“为什么从入口可达”，每条边都必须能说明“从哪个文件、哪个符号或契约追过去”。后续 Analyzer 只读取分配给当前能力的 source packet，并把结论写回 canonical analysis；Mapping 只按 source ID 查询这些事实。没有边的候选不能当作已证明的运行依赖，缺边的行为也不能当作不存在。

依赖图最少包含：

- `nodes`：Kotlin 源文件、资源、注册表、调用方、平台实现、动态/未解析占位节点；
- `edges`：`imports`、`same-package-symbol`、`wildcard-import-uses`、`inherits`、`implements`、`delegates-to`、`calls`、`instantiates`、`extends-dsl`、`reads-param`、`reads-state`、`writes-state`、`requests`、`navigates`、`emits`、`subscribes`、`acquires-module`、`uses-resource`、`registered-by`、`called-by`；
- 每条边的 `from`、`to`、`relation`、`symbol`、`reason`、`source_line` 或等价证据；
- 对不能唯一确定的边输出 `status: unresolved|ambiguous|dynamic`，并进入 coverage gate。

若 `analysis.json` 只含 `source_files` 而没有 `dependency_graph`、`unexpanded_dependencies`、`ambiguous_project_symbols`、`unresolved_assets` 和调用方状态，则该收集结果只能视为旧版候选集，不能通过完整依赖图门禁。

## 3. 搜索根与文件优先级

默认项目根是 `/Users/tangli/Desktop/wgcode/kuikly`。从入口文件向上识别 Gradle/KMP 模块，并按以下优先级扩展：

1. 入口文件及其公开合同；
2. Page 所在 feature 根目录下全部 Kotlin 文件的轻量候选索引（路径、声明、hash、命中理由），
   不自动读取或物化原文；
3. 入口及已证明可达文件实际使用的项目 import、同包声明和扩展函数；
4. 跨模块业务依赖，如 core、common、album、customer、bcg 等；
5. `commonMain` 对应的 `androidMain`、`iosMain`、`ohosMain`、`jsMain` 等 `actual` 或平台实现；
6. 被引用资源目录、配置文件和必要的注册表；
7. 代表性调用方和路由入口。

忽略 `build`、`.gradle`、`.kotlin`、`.git`、`node_modules`、`dist` 等生成或缓存目录。框架、Kotlin/Java 标准库通常只作为知识依赖，不打包源码；但项目封装、被覆写父类或行为不明确的框架 API 必须继续查证。

## 4. 通用符号解析算法

对每个入口可达 Kotlin 文件循环执行，直到没有新增业务边；同时保留更宽的候选索引用于消歧：

1. 去除注释后解析 `package`、显式 import、别名 import 和通配 import。
2. 只对正文中真实使用的 import 入队；别名按本地名解析，通配 import 按包内实际命中的声明解析。
3. 解析同包的 class、object、interface、typealias、顶层函数、扩展函数和常量。
4. 对正文中的 PascalCase 类型、函数调用、属性访问、注解参数和字符串契约进行分类。
5. 对每个新增文件记录 `reason`、引用位置、依赖深度、是否跨 feature、类别和公开声明。
6. 对同名多候选不得任选一个；用包名、接收者类型、参数签名、Gradle 模块依赖和调用位置消歧。
7. 找不到声明时记录 `unresolved_project_symbols`，并进行全项目精确搜索；不得静默忽略。

解析必须覆盖以下边来源：

- import 边：显式 import、别名 import、通配 import 的实际命中声明；
- 同包边：未 import 但同包可见的声明；
- 跨包边：必须有显式 import/alias/wildcard、完整 FQN、接收者类型或函数签名证据；全仓
  唯一只可用于提示人工查证，不能单独形成 Kotlin 依赖边；
- 继承边：类声明中的父类、接口、泛型父类和项目自定义基类；
- DSL 边：`ViewContainer<*, *>.Xxx` 扩展 builder（接收者类型可含空格/星号）、未知 PascalCase 组件调用；若只有 `XxxView` 声明则按 `Xxx → XxxView` 回退；
- 调用边：当前文件中调用的项目**顶层/扩展**函数（忽略成员方法名碰撞）、object 方法、service/repository/helper 方法；
- 字符串契约边：Page ID、API path、事件名、Module key、bridge action、资源名、路由参数 key；
- 平台边：`expect` 声明到全部相关 `actual` 实现及 commonMain↔平台 source-set twin；
- 反向边：入口 Page/组件的代表性调用方、注册表、路由打开点和事件消费方。

如果脚本无法用静态解析确认某条边，必须输出未解析或多候选记录，不能为了让 coverage 变绿而省略。

优先使用 `rg`：

```bash
rg -n --glob '*.kt' 'class Foo|object Foo|interface Foo|typealias Foo|fun .*\.Foo\s*\(' <project-root>
rg -n --glob '*.kt' '\bFoo\s*\(|\bFoo\.' <project-root>
```

字符串也可能是公开契约。Page ID、API path、事件名、Module key、bridge action、资源名和路由参数键必须追到其常量声明和消费位置。

## 5. 分类收集规则

### 5.1 Page

必须读取：

- 完整 `@Page` 文件和实际父类；
- `@Page` 参数所引用的 `PageConfig` 常量及注册表；
- `created`、`pageDidAppear`、`pageDidDisappear`、`pageWillDestroy`、`onReceivePagerEvent`、`body`；
- `pagerData.params` / `pageData.params` 的所有直接读取和参数扩展属性；
- Page 调用的 ViewModel、组件、Helper、Router、API、事件、Module 和资源；
- 打开该 Page 的代表性调用方，核对真实参数、编码、scene/share 入口和返回通信。

同 feature 文件默认全部收集，之后只可把“无任何声明或契约关联”的文件标记为无关；不得先按文件名猜测排除。

### 5.2 ViewModel 与状态持有者

文件名不一定包含 `ViewModel`。凡是持有 observable、列表、分页游标、筛选条件、请求状态或业务 action 的 class/object 都按状态持有者处理。

继续追踪：

- 构造参数、PageScope/CoroutineScope 来源和创建位置；
- observable 声明、computed getter、派生列表；
- 每个状态的全部写入点和读取消费点；
- action 调用链、并发保护、去重、分页、缓存和重试；
- listener、reaction、timer、job、callback 的注册与清理；
- 请求返回 Bean、转换器和错误分支。

### 5.3 Bean、DTO、枚举和类型别名

收集请求参数、响应、页面参数、组件 Attr/Event、列表 item 和状态字段可达的业务类型。递归读取其字段类型，直到到达基础类型、标准容器或已知框架类型。

同时检查：

- JSON key、默认值、nullable、枚举值、sealed 分支；
- 自定义序列化/反序列化、`BaseJsonModel`、转换扩展；
- Bean 的 computed 属性和业务方法；
- 同一接口在不同模块的实现。

不要因为 Bean 与 Page 不在同一目录而省略，也不要无界收集与当前字段不可达的整个模型库。

### 5.4 ComposeView 与自定义组件

遇到未知 PascalCase DSL 调用或 `ViewContainer<*, *>.Xxx` 扩展时，必须定位真实 View class。收集：

- extension builder；
- `ComposeView` / `DeclarativeBaseView` 本体及父类；
- Attr、Event 的全部字段和注册方法；
- `body`、生命周期、observable、`bindValueChange`、refs 和公开方法；
- 嵌套自定义组件与资源；
- 至少一个能覆盖主要 Attr/Event 的代表性调用方。

组件作为入口时，调用方审查是强制项。Collector 必须发现全部调用点候选，再按必填/可选
Attr、Event、imperative ref、回调、条件/集合使用和 Demo 路径做贪心覆盖排序。只有排名最高的
两个代表调用点被提升为入口责任并进入对应能力包；其余候选保留路径、命中位置、覆盖信号、
分数和未选状态，不能因未进入上下文而被当成不存在。两个调用点仍无法覆盖公开合同则 Gate A
阻断并要求人工提升具体调用点，禁止简单提高到几十个调用文件。

### 5.5 API、网络和 Service

从 `getRequest`、`postRequest`、`postFormRequest`、`requestGet`、`requestPost`、`httpRequest` 或项目封装继续追踪：

- URL/ApiPaths 常量；
- HTTP 方法、query/body/header、编码方式；
- request/response Bean 和中间转换；
- `send<T>`、`with`、callback/flow/coroutine 的真实封装；
- `response.success`、业务 success/errcode、鉴权和异常处理；
- loading、empty、error、pagination、dedup、timeout、取消与埋点的所有 settle 分支。

若请求被 Helper/Repository/Service 包装，必须追到能确认线上契约的最深项目实现；不必收集通用 HTTP 引擎内部与当前调用无关的全部实现。

### 5.6 Router 与页面通信

对 `openPage`、`navigateToPage`、`toKuiklyPage`、`toNativePage`、`toH5Page`、`closePage`、`wg.*` 和 Router Helper 收集：

- 目标 Page ID/URL/原生 route 常量；
- 路由封装、注册表和目标 Page 声明；
- 参数构造、序列化/编码、navigation mode 和动画；
- 调用方与目标页读取参数的双向证据；
- close result、Notify、`wgEvent` 等返回或实时通信；
- share/scene/deep-link 等非普通入口。

若 Router 文件存在大量无关路由，只提升当前入口实际使用的路由声明和消费边。Router 文件本身
仍属于责任源码时必须整文件或以连续无损区间进入 interaction packet；无关路由只做结构化
disposition，不能把整个 Router 生态继续递归，也不能用随意摘录隐藏遗漏范围。

### 5.7 Helper、Manager、Util 与扩展函数

任何影响展示数据、状态、导航、权限、资源、格式化或副作用的 Helper 都是业务依赖。对扩展函数同时解析：

- 接收者类型；
- 顶层声明所在文件；
- 被扩展方法内部继续调用的业务符号；
- 重载、别名 import 和同名扩展的实际选中版本。

纯数学/字符串工具在语义明确时可停止递归，但仍要保留直接声明文件；涉及金额、时间、权限、实验、平台判断或数据清洗时必须读实现。

### 5.8 Module、bridge 与平台实现

对 `acquireModule<T>`、`getModule<T>`、`commonBridge*`、`appShare`、Notify、缓存、文件、媒体等能力收集：

- Module interface、方法签名、callback 数据结构；
- Module 名称、bridge action/key 常量；
- 项目 wrapper 与调用方；
- 注册位置；
- `expect/actual` 和相关平台 source set 的实现；
- 失败、权限拒绝、取消和销毁行为。

只读接口不足以判断用户可见语义时，必须读取至少一个实际平台实现。平台实现不同则全部记录差异，不能用其中一个代表所有平台。

### 5.9 父类、接口和委托

对业务类的继承链递归读取到已知 Kuikly 框架基类为止。必须检查父类中的：

- 生命周期 override 及是否要求 `super`；
- 共享状态、参数扩展、错误/loading UI；
- 默认 Attr/Event、公开方法和 cleanup；
- 接口默认实现、委托对象和 mixin 式扩展。

框架基类语义已被 `references/kuikly/kuikly-framework.md` 明确覆盖时可停止；项目自定义的 `BasePager`、BaseView、BaseViewModel 不可跳过。

### 5.10 调用方

以下情况必须反向搜索调用方：

- 输入是组件；
- Page/组件公开参数的含义或必填性不清楚；
- 方法、Helper、Router 或扩展函数依赖调用上下文；
- 回调、事件、ref 或 close result 的消费方不在当前 feature；
- 动态字符串、泛型或接口使静态依赖方向不足。

搜索类名、extension builder 名、Page ID、事件名和公开方法名。至少保留一个代表性调用方；存在互斥模式时每种模式至少一个。仅测试/示例调用不能替代线上业务调用。

### 5.11 资源

识别并定位：

- `ImageUri.commonAssets/pageAssets`、`commonAssetPath/pageAssetPath`；
- `src(...)` 中的本地路径、URL、base64、file/sandbox 路径；
- 动态拼接的图片名、PAG/APNG/视频、字体、颜色、文案和 raw resource；
- `wgRes`、`wgRaw`、多语言 key 和主题/颜色 Manager；
- 资源清单、Page ID scoped 目录和平台专用资源。

动态资源不能只记录表达式；要追踪变量来源、可能值和真实文件。每个资源输出 `reference`、候选文件、资源类型、解析状态；零匹配和多匹配都属于未解决项。
`ImageUri.pageAssets/commonAssets(ASSET_NAME)` 以及 UI 中的 `src(ICON_NAME)` 必须沿唯一
`const val`/getter 继续解析；Collector 资源定位使用终端文件名，Analyzer 同时保留原始符号链。
同名常量有多个不同值时不得任选，必须标记 ambiguous。

## 6. 递归、容量与停止规则

页面默认参数 `max-depth=6`、`max-external-depth=3`、`max-files=400` 并开启 `--auto-escalate`；一旦因限制截断，会沿完备性阶梯自动抬高到 `10/5/800`、再至 `14/8/1200`。组件默认参数为 `3/1/40` 且**关闭自动扩容**，防止一个基础组件沿通用 helper、同名符号或 Demo 反向链吞入整个 core。只有确认 `unexpanded_dependencies` 是真实入口依赖后，组件任务才显式传 `--auto-escalate`，并把理由写入批次工作区。两种模式都把 `escalation_steps` 写入 coverage。这里的阈值只约束图发现，不授权把所有发现文件放进 Agent 上下文。触发阈值或升到顶仍截断时：

Collector/packet builder 还执行三项不可软化的上下文门禁：

- `source-context.md` 必须是最多 16 KiB 的导航索引，不含 Kotlin 原文；
- 单个 `source-slices/*.md` 不得超过 64 KiB；普通文件保持完整，超大文件按连续源码区间
  无损拆包，所有区间必须首尾相接并绑定原文件/区间 hash；
- `candidate-only` 文件不得进入任何原文包，入口责任文件不得遗漏物化。

候选文件很多不是失败；它只说明发现面宽。只有没有入口边却被物化、责任源码未物化、包超预算
或源码区间不连续才失败。失败时保留完整依赖图、候选索引和具体 `collection_blockers`，但
`complete_enough_to_claim_full_context=false`，Gate A 必须阻断。修复方式是移除误物化原文、补齐
真实责任边或修正无损区间；禁止直接提高阈值或截断正文后声称完整。

依赖链必须经过“发现 → 归责 → 分析 → 发现新边 → 再归责”的闭环，直到连续一轮没有新增业务边，
`dependency_closure.status=closed` 且 `fixed_point_reached=true`。Analyzer 在某能力包里发现新 helper、
动态契约或平台实现时，只把该具体边退回 Collector；不得因此把整个目录升级为责任范围。

全项目 Kotlin declaration/import/callable 索引使用 gzip JSON 缓存，默认位于
`/tmp/kuikly-to-miniapp/.cache/kotlin-index/`。缓存绑定项目根、每个 Kotlin 文件的
`path + mtime_ns + size` 和 collector 实现 hash；任一变化自动重建。同一页面自动扩容和同批
组件必须复用已加载索引，不能每轮重新扫描/解析全项目。

组件入口目录外的直接依赖在其完整源文件已收集后可作为 `boundary_leaf` 停止，不因未递归其
私有依赖图而标 `truncated`；组件目录内的 Attr/Event/helper、显式公开合同和资源仍必须
继续展开。若转换依赖 external leaf 的内部副作用、错误时序或平台实现，则人工把该边提升
为真实依赖并显式扩容，不能借 boundary leaf 隐藏所需语义。

1. 标记 `truncated=true`；
2. 输出尚未展开的队列和原因（必须带具体 `to`/`symbol`，禁止只写“文件未展开”）；
3. 按类别定向继续提高深度/容量或人工补收；高价值类别（viewmodel/router/network/helper/service/component/page/bean）在 `max_external_depth` 边界可再多展开一跳；
4. 重新生成 context 和 coverage。

收集器必须尽量把可达依赖收进图，而不是静默丢掉：

- 跨包符号必须有显式 import/alias/wildcard、完整 FQN、接收者类型或函数签名证据；“全仓唯一同名”本身不是 Kotlin 解析证据，不得入队；
- 继承/接口父类型、`acquireModule<T>`、唯一可解析的 camelCase 顶层/扩展调用、`expect/actual` 与平台 source-set twin，都必须形成边；
- 顶层/扩展 callable 只有同包或显式 import 能自动连边；嵌套 class/object 不得以 `package.Name` 伪装成顶层声明进入全局索引；
- 找不到声明且像业务类型的 PascalCase 符号，一律进入 `unresolved_project_symbols`（不限于 View/Model/Bean 等后缀）；
- 多候选不得任选；字符串路由/事件契约记为 `string-contract` 动态边，供人工追目标。

`unexpanded_dependencies` 必须逐项记录：

- `from`：哪一个已收集节点发现了它；
- `to` 或 `symbol`：未展开的目标；
- `reason`：为什么它是依赖；
- `blocked_by`：`max_depth`、`max_external_depth`、`max_files`、`dynamic-dispatch`、`ambiguous-symbol` 或其他具体原因；
- `next_action`：提高阈值、精确搜索、人工消歧、读取平台实现或接受书面处置。

只有依赖经证明是标准库、已知框架、当前业务无关通用实现，或已有书面处置时，才能从未展开队列中移除。

满足以下条件方可停止某条依赖链：

- 到达标准库或语义已由 `references/kuikly/kuikly-framework.md` 覆盖的框架类型；
- 到达与当前业务无关的通用实现细节，且公开契约、输入、输出、错误和副作用已经明确；
- 到达静态资源实体并已唯一定位；
- 该候选经正文使用检查证明未被入口可达代码使用，并记录排除理由。

不得用“跨模块”“文件很多”“名字像工具类”作为停止理由。

## 7. Source bundle 与覆盖率输出

收集结果至少包含：

- `source-context.md`：最多 16 KiB 的导航索引，只列责任/候选摘要和 canonical 产物路径；
- `analysis.json`：入口身份、参数、状态、生命周期、组件、事件、路由、请求、Module、资源和 coverage；
- `source-slices/manifest.json`：按能力查询的包、源码区间、hash、字节数和 blocker；
- `context-budget.json`：峰值/总物化字节、包预算和是否误收候选；
- `source-read-ledger.json`：源码 hash、所在包、实际读取次数，防止无变化原文重复注入；
- `dependency_graph`：节点、边、relation、符号、证据、状态；
- 每个文件的路径、类别、收集原因、引用位置、depth/external depth；
- `unresolved_project_symbols`；
- `ambiguous_project_symbols`；
- `unresolved_assets`；
- `unexpanded_dependencies`；
- `requires_call_site_review`、`call_site_review_status` 及已发现/已审查调用方；
- `contract_boundary_leaves`、`contract_boundary_review_status` 及人工接受状态；
- `dependency_closure`、`truncated` 和触发的具体阈值。

“不把原文同时塞进一个上下文”不等于“省略源码”。责任源码必须被完整覆盖：普通文件整文件进入
一个包，超大文件的连续区间合起来必须无遗漏还原原文。Agent 每次只读当前能力/区间包，先把事实
写回 source-analysis，再读下一包；不得一次注入全部包或把自然语言摘要当作未读区间的证据。

## 8. 收集验收清单

进入 IR 和映射设计前逐项确认：

- [ ] 已按顺序完整读取两份前置文档。
- [ ] 入口全文、feature 文件和 Page ID 已解析。
- [ ] ViewModel/状态所有者及全部关键读写点已收集。
- [ ] Bean、组件 Attr/Event、父类和扩展函数已解析。
- [ ] API 方法、路径、参数、响应和所有结束分支已解析。
- [ ] Router 目标、参数、调用方、返回通信和注册已解析。
- [ ] Helper、Module、bridge、expect/actual 和 cleanup 已按需解析。
- [ ] 组件或上下文敏感契约已有代表性调用方证据。
- [ ] 所有资源已唯一定位或明确列为未解决。
- [ ] `dependency_graph.nodes` 覆盖入口、业务依赖、资源、调用方和平台实现；`dependency_graph.edges` 能解释每个节点从入口可达。
- [ ] `ambiguous_project_symbols` 为空，或每项已有包名/接收者/签名/Gradle 模块证据完成消歧。
- [ ] `unexpanded_dependencies` 为空，或每项已有书面处置和下一步。
- [ ] `truncated=false`，无未展开依赖。
- [ ] `unresolved_project_symbols` 为空，或每项已有明确人工处置。
- [ ] 每个能力包中的文件/区间可从“收集原因”和入口责任边追溯到入口；candidate-only 原文为零。

任一项不满足时，源码收集门禁未通过。后续可以继续调查，但不得宣称页面/组件已经被完整理解，也不得据此宣称转换完成。

## 9. `truncated` 与 `unexpanded_dependencies` 的解决方法

`coverage.truncated=true` 和 `unexpanded_dependencies` 非空是源码收集层问题，不是可接受差异。它们表示 Kuikly 入口的真实依赖图还没建立完整，必须先解决，不能直接进入“转换准确性”结论。

### 9.1 `coverage.truncated=true`

处理流程：

1. 找出触发截断的具体阈值：`max-depth`、`max-external-depth`、`max-files`、上下文字符数、资源数量或调用点数量。
2. 判断是“真实依赖太多”还是“过收集”。组件转换只保留组件自身、Attr/Event、直接依赖、资源和代表性调用方；不要因为类名相同把全仓同名组件纳入最终源语义。
3. 对真实依赖分批补收：父类/扩展函数、ViewModel、API、Router、Module、资源、平台实现、调用方分别补齐。
4. 对过收集候选写 `excluded-overcollection` 处置，说明为什么它不属于当前入口运行图。
5. 重新生成最终 `source-analysis.final.json` 或同等最终源分析产物；最终产物必须标记 `coverage.truncated=false`。

如果仍无法在一次任务里完整收集，必须拆分为多个子组件/子页面任务；不能用截断产物做最终审计。

### 9.2 `unexpanded_dependencies` 非空

每个未展开依赖必须逐项处置：

- `resolved`：已找到源码并加入依赖图；
- `external-framework-owned`：已由 Kuikly 框架文档或外部库契约覆盖，无需继续展开；
- `excluded-overcollection`：经证据证明不是当前入口运行图依赖；
- `manual-split`：依赖过大，拆为独立转换/审计任务，并记录边界。

处置步骤：

1. 根据 import、包名、接收者类型、函数签名、扩展函数、父类、expect/actual 和 Gradle 模块定位声明。
2. 读取真实实现，而不是只记录名字。
3. 把入口到依赖的边写入 `dependency_graph.edges`，包括 relation、source location 和 resolved status。
4. 若依赖代表平台能力或项目封装，补读平台实现或项目 adapter。
5. 重新运行 Analyzer，确保最终 `unexpanded_dependencies` 为空或只保留非阻断处置记录。

### 9.3 不要把源端未知写入 `unresolved`

收集阶段或分析阶段没弄清楚的东西，使用 `collection_blockers` 或 `analysis_blockers` 临时记录，并继续解决。`unresolved` 保留给后续映射/审计中的目标差异：即“Kuikly 源能力已确认，但 Taro/小程序不能直接等价实现或需要人工决策”。
