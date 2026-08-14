# 交付验证规范

本文只定义实现后的工程、UI、交互和组件验证。生成前失败条件见
[`../workflow/generation-gates.md`](../workflow/generation-gates.md)，评分和报告字段见
[`conversion-audit.md`](conversion-audit.md)。工程正确不等于与 Kuikly 语义等价。

## 1. 固定顺序

1. `sync_mapping_evidence.py` 回填最终目标证据。
2. `validate_pre_delivery.py` 先运行 `validate_taro2_source.py` 源码预检，再检查维护性注释、
   ESLint、语法、import/export、组件入口、路由和 Taro 2 render scope。
3. `validate_ui_source_target_matrix.py --strict` 逐节点、逐条件、逐文案/资产和逐视觉属性
   反查真实 JSX/SCSS。
4. `validate_source_target_contracts.py` 复用 `source-analysis` 做风险自适应静态核对：本地资源
   默认要求字节一致；声明等价 URL 时核对目标证据；仅对复杂集合变换核对筛选谓词、首字符
   分组和排序字段。未命中风险时只做线性扫描，Gate C 复用 pre-delivery 的 hash 证据。
5. `targeted_taro_build.py` 在临时最小应用图中构建目标及其真实依赖闭包；只有用户明确要求
   发布/全应用回归时才额外运行完整 `build:weapp`。
6. 校验编译 JS/JSON/WXML、递归 `usingComponents`、WXML bindings 和 source-target 硬合同；
   编译 JS 还必须拒绝目标源码公开 prop 合同中不存在的 `this.__props.*` 读取，以及被 Taro 2
   生成为空函数体的 `anonymousFuncN`；这两类语义漂移即使 build/WXML 都成功也会造成白屏或交互失效。
   递归校验必须从编译入口 JSON 出发，要求每个本地组件 JS/JSON/WXML 非空，且注册别名真实出现
   在父 WXML；父 JS 静态传入的 `className` 若只在父 WXSS 定义、子 WXML 动态消费且子 WXSS
   未定义，也按样式隔离失败。禁止仅校验顶层页面后声称组件图通过。
   该轮复用同一次构建产物扫描 WXML 指令属性、WXSS UTF-8/ASCII 选择器和同分包入口，不另起
   全量 build；任何一个递归节点失败均按分包白屏风险阻断。
7. 按 UI → 交互 → 组件执行三步 parity，再运行 required/supporting 对抗差集。
8. `enforce_delivery_gates.py` 独立核对新鲜证据；`finalize_conversion_report.py --strict`
   生成最终报告。

Gate C 首先读取 `validation-manifest.json` 的紧凑状态；只有失败、hash 变化或需要诊断时才打开
`validation-evidence/` 的详细 stdout/stderr。没有 resolved business interaction contract 时，
interaction parity 可以 `not-applicable`，但 runtime runner 仍必须执行 `__first_screen__`；没有
driver 时写 `pending-runtime`。三步 parity 仍全部执行。

任何失败先进入“检查 → 安全 fixer → 重检 → Codex 修复 → 重检”。禁止关闭规则、添加
全局 disable、忽略目标或伪造状态。相同残留连续三轮、工具无法恢复或确需外部产品决策时，
才形成最终 blocker。

## 2. 工程检查

- 新写/实质重写文件包含 Kuikly 来源说明；生命周期、业务 action、请求 settle、事件时序、
  adapter/normalizer、imperative ref、复杂 render helper 和平台 workaround 有中文职责说明。
- 使用项目本地锁定 ESLint；默认安全 `--fix` 后无 `--fix` 重检，error/warning 均须为零。
  禁止 `npx eslint` 漂移版本。配置存在但本地 binary 缺失且锁定依赖无法恢复时阻断。
- Babel parser 能解析全部目标 JS/JSX；相对路径与 `@/` import/re-export、默认/具名导出真实存在。
- Taro 2 源码预检拒绝本地组件名与内置组件冲突、`this.props` rest 展开、文件级 ESLint disable、
  JSX-returning render/slot prop，以及把本地导入的 PascalCase 视图当普通函数调用；后者会在
  Babel/Taro 把函数降级为 class 后触发 `Cannot call a class as a function` 白屏，必须用 JSX
  `<Component />` 实例化。视图组件也不得通过控制 API barrel 做
  `export { default as Component }` 具名重导出，页面应直接导入视图入口，barrel 只承载常量与
  Controller。这些问题必须在 ESLint/Babel/隔离构建前修复。
- `validate_pre_delivery.py` 递归扫描 JS/JSX/TS/TSX/SCSS/CSS：任意 `rpx` 或非大写
  `px/Px/pX` token 立即阻断；显式固定长度只允许大写 `PX`，拒绝
  `rem/em/vw/vh/vmin/vmax/pt/pc/cm/mm/in/ex/ch`。大写 `PX` 用于绕过 Taro 2 pxtransform，
  所以保持 Kuikly 源数值，不做二次放大。
  `%` 只用于有源码依据的比例布局；时间、角度和无单位 CSS 值不属于长度门禁。组件与 Demo
  同批转换时必须用重复 `--target` 把全部新增/修改目录传入，不能只扫描 Demo 或页面。
- 新页面路由位于正确分包；新增组件入口只有默认组件导出，Controller/常量/工具拆到独立模块。
- Taro 2 render helper 不直接读取不安全实例字段，不产生空 props、null `wx:for`、循环闭包
  串台、Store 绑定或未调用模板；JSX `build*` helper 必须由主 render 传入纯数据，构建日志出现
  `renderBuild*` / “请先把 this.props 解构出来”即失败，不能只看退出码。
- 模板条件使用最终字段或预计算布尔值；集合 fallback、成员读取和函数调用必须在 JavaScript 层
  先完成。源码 regex + Babel AST 双检拒绝直接控制 JSX 的 `typeof`、call/new、Store member、
  inline object/array、optional/nullish 和 `(sources || []).length`；render helper 不得接收整个 Store。
  编译 WXML 再拒绝 `wx:if/wx:elif` 中残留的 JavaScript-only keyword/operator、fallback-member 或
  函数调用；任一层命中都必须修复并重新构建。
- `render()` 不得把 Store prop 重命名后直接把其方法传给子组件；使用原 prop 名和稳定类方法 adapter。
  render 首屏读取 array-like 的 `[0]` 前必须规范化并检查长度，避免 MobX 空数组索引告警进入派生渲染。
- 编译目标的 JS/JSON/WXML 非空；递归本地组件产物完整且 WXML 校验通过。
- 源 SCSS/CSS 与编译 WXSS 必须可按 UTF-8 严格解码且不含 U+FFFD；可见中文保留为数据/文本，
  class/id 使用稳定 ASCII 业务标识。源码预检和递归编译组件图都拒绝非 ASCII class/id，避免
  Sass/Taro 生成成功后才由微信开发者工具报 `unexpected �`。
- 递归组件图同时核对样式作用域：子 WXML 内部 class 若只定义在父自定义组件 WXSS、子组件未
  生成对应 WXSS，则失败；静态矩阵中写对色值但落在错误 WXSS 作用域不能算视觉通过。
- 递归组件图还要核对 preserve 组件的 `host_layout_contract`。父 Flex 的直接子节点若是自定义
  组件标签，宽高/flex/定位责任只存在于子组件内部根节点时失败；必须提供组件本地 `:host`、
  已验证的 virtual host，或真实命中父 WXML 组件标签的等价证据。叶子组件与填充组件分别抽查
  宿主及内部根节点的 computed geometry，不能用“内部 class 已定义”代替宿主布局验证。
- iconfont 的字号、行高和占位宽度必须核对最终 CSS 级联与 DevTools computed style。app 级
  `.wego-iconfont-s` 的 `!important` 若覆盖组件 inline `PX`，即使源码与编译 WXSS 都含正确数值
  仍判失败；条件 icon 的编译 WXML 不得保留 nullable `renderBuildIcon` template 或空占位节点。
- `validate_source_target_contracts.py` 覆盖 DTO 字段、PageList/Swiper 等硬合同。

`validate_pre_delivery.py` 若带多个 target/component/route，必须显式传入全部入口；不能因只扫
页面文件而漏掉本次新增 Store、adapter 或组件。

## 3. Build 与运行证据

`build-evidence.json` 必须绑定 cwd、argv、退出码、开始/结束/耗时、目标源码路径/hash、
编译产物路径/hash 和目标路由检查。Gate C 对当前源码和产物重算 hash；任一变化即回到 build。
报告或 Gate C 之后再次修改/重建时，旧 manifest、validator pass 与报告结论全部失效；必须从
pre-delivery/build 重跑并重新通过终态断言，不能用旧证据解释新产物。

每个 validator 在 `<work-dir>/validation-evidence/` 保存：

- validator id、完整 argv 和 validator 实现 hash；
- 每个声明输入的路径/hash及聚合 `input_hash`；
- 输出路径/hash、退出码、stdout/stderr 摘要和耗时；
- 本次是 `executed` 还是 `reused`。

只有上次成功、命令实现不变、输入 hash 全部相同、输出仍存在且 output hash 相同时才复用。
失败证据永不复用；会原地规范化 mapping 的 parity 检查每次 Gate C 重新执行。流水线分别记录
`analysis`、`target`、`artifacts` 输入组和 `invalidated_groups`，未变化的下游阶段允许复用。

运行环境可用时，每个目标至少有一个 `interaction_id=__first_screen__`、`kind=first-screen` 的
smoke，断言必须含 `visible-root` 和 `no-console-error`；每个 required business interaction 另有
至少一个场景。case 包含非空 evidence 和 `console_errors=[]`。通用场景包括 loading、content、
empty、error-retry、search、sort、modal、pagination 和 navigation。

driver 使用 argv-only：

```json
{"command":["node","/absolute/driver.js","{scenario}","{output}"]}
```

环境不可用时 `runtime_scenario_runner.py --runtime-unavailable` 只生成 `pending-runtime`；
Gate C 标记 `static-only`，不得写成 runtime passed。

## 4. 三步语义等价校验

### Step 1：UI

1. 从 source analysis/mapping 列出所有可见节点、状态分支、条件、文案、资产和视觉属性；用户
   要求组件 Demo 时，Demo 必须有独立 analysis/UI matrix，不能只作为组件的 `mounting_paths`。
2. 生成矩阵并补齐目标文件、locator、property/value、渲染通道和换算依据。
3. `validate_ui_source_target_matrix.py --strict` 从真实 JSX/SCSS 反查；固定值按配置中的
   `designWidth/referenceViewport` 校验。`target_file` 必须指向真实 JSX/TSX/JS/TS/CSS/SCSS
   渲染实现；`ui-evidence.*` 等只保存字符串的证据索引不得作为节点或视觉约束定位目标；
   动态值保留表达式证据。
4. 运行环境可用时追加同账号、同数据、同视口截图；静态矩阵不能证明字体引擎、safe area、
   图片解码和设备渲染。

通过标准：每个 UI source ID 有目标证据/accepted difference，三条全局视觉规则通过，
`ui-source-target-validation.json` 通过，`parity_validation.ui` 为 pass 或 accepted-difference。
声明动态数据源的一级区域还必须把 outline 的 empty / populated 及风险触发场景写入可复现
fixture/runtime cases；“组件文件存在”不能替代区域在对应数据状态下可见且内容正确。

### Step 2：交互

逐条执行 `trigger → guard → ordered actions → branches → visible result → navigation/return →
settle`。分别核对搜索、排序、弹层、列表入口、成功/失败/超时、返回参数和多 destination；
相似路由不能代替源 Router/helper 合同。

通过标准：`interaction_contracts.py validate --stage deliver` 通过；环境可用时 required cases
有 runtime evidence；不可用时明确 `pending-runtime`。

### Step 3：组件

每个 ComposeView/业务组件 source ID 必须是：

- `reuse`：已打开目标实现和调用方核对 props、callbacks、副作用；
- `composed`：页面组合实现并指向原始组件合同；
- `degraded|unsupported|accepted-difference`：记录平台原因、可见差异和接受状态。
  `accepted-difference` 必须包含非转换器本人的 `accepted_by`、可追踪 `acceptance_evidence`、
  `impact` 和可执行 `target_expression`；Codex/agent/auto 自行接受无效。

锚定浮层必须附固定 fixture 的几何验证，至少覆盖四方向、上下边界翻转、`left/top` rect 归一化、
首次内容测量后再显现。DevTools 不可用时这些确定性场景仍需通过；点击按钮、关闭、重开与遮罩行为
保持 `pending-runtime`，不得用 build 或静态矩阵代替。

禁止用裸 View 替代独立组件后仍标 reuse。跨分包组件必须验证入口、递归组件图和必要
placeholder。`parity_validation.component.missing` 必须为空或全部具有已接受说明。

三步结果写入工作区 mapping 的 `parity_validation`；严格命令和 Gate C 组合命令只在
`generation-gates.md` 维护。

## 5. 完成条件

- collector/source analysis/mapping 的 required + supporting 事实已进入最终验证。
- pre-delivery、source-target 语义/资产合同、目标 build、WXML/组件图、UI matrix、interaction、component、adversarial
  和 strict parity 均具有当前输入哈希绑定的成功证据。
- loading 在成功、业务失败、网络失败、鉴权和超时分支均能结束。
- missing、partial、未接受 contract-mismatch 和关键 unverified 为零。
- DevTools/真机不可用的行为仍明确 pending，不被静态证据升级为 verified。
- `finalize_conversion_report.py --strict` 和终态断言通过；否则报告明确“不满足交付门禁”。

缺少截图不得跳过静态 UI，也不得声称未经固定样本、固定视口、可复现评分测量的视觉百分比。
