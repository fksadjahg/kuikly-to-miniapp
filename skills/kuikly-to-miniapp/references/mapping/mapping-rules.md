# Kuikly → Taro 2 完整映射矩阵

本文档是 `$kuikly-to-miniapp` 唯一的 Kuikly → Taro 映射规则。目标不是逐行翻译 Kotlin，而是遍历分析层的中间模型，把每项源端能力映射为当前工程可运行、可验证的 Taro 2 + NervJS + MobX 4 实现。

执行映射前必须完整读取：

1. `references/kuikly/kuikly-framework.md`：理解源端运行语义；
2. `references/miniapp/miniapp-framework.md`：理解目标工程语法、公共能力、约束和真实实现；
3. 分析层最终 IR/`source-analysis.json`：取得参数、状态、计算状态、生命周期、请求、UI 树、列表、事件、路由、能力、effects、cleanup 和 unresolved；
4. 目标工程候选源码及代表性调用方：验证真实契约。

本文只负责“源对象如何在目标端实现”。源码收集和源端事实提取分别由 `references/kuikly/source-collection-rules.md`、`references/kuikly/source-analysis-rules.md` 负责。

## 目录

1. 输入、遍历算法与映射等级
2. 架构对象映射
3. 页面与组件生命周期
4. 参数、状态与响应式
5. DSL 和控制流
6. 基础与高级组件
7. UI、布局与样式（含 §7.4 **全局**视觉保真三硬规则 A/B/C）
8. 事件、手势、ref、动画与定时器
9. 公共方法、网络与数据模型
10. 路由与页面通信
11. Module、缓存与小程序能力
12. 资源、媒体与平台差异
13. Taro 2 编译约束
14. 官方 Taro 规范合规映射
15. 转换清单与完成门禁

## 1. 输入、遍历算法与映射等级

### 1.1 中间模型遍历

映射引擎必须逐项遍历 IR 的以下集合，不能只处理正则命中的名称：

```text
identity/mounting_paths
params
state/computed/handles
lifecycle/actions/execution_edges
requests/effects
view_tree/lists
events/routes
platform_capabilities/storage_and_cache/assets
cleanup
unresolved
```

处理每项时：

1. 读取源对象、owner、触发关系、消费者、证据和 unresolved。
2. 在目标工程建立候选集：Page、Store、API URL、route helper、公共方法、组件、assets、平台 helper。
3. 打开候选实现和代表性调用方，核对 public contract、side effects、ownership、cleanup 和分包约束。
4. 选择唯一 mapping level，填写目标文件/符号和必要 adapter/composition。
5. 连接目标执行关系：target trigger → action/API → Store write → computed → JSX/component → cleanup。
6. 写出 verification；未验证的候选不得标记 done。

源端未知项不得靠映射阶段猜测消除；必须补充证据后回写分析层并清空 `analysis_blockers`。`unresolved` 只用于已确认源能力在 Taro/小程序侧不能直接等价实现或需要人工决策的差异项。

### 1.2 映射等级

每个 Kuikly 源对象都必须归入下表中的一种类型；未分类的对象必须进入 `analysis_blockers` 并回到分析层解决，不能静默忽略。

| 等级 | 含义 | 处理要求 | 示例 |
|---|---|---|---|
| `direct` | Taro/微信原生语义有直接对应，不依赖项目业务封装 | 映射属性和事件后验证 | `View` → `<View>` |
| `reuse` | 当前工程已有实现且 public contract 能直接满足 IR | 记录具体文件/符号、调用契约和验证证据 | Loading → 已验证的项目 Loading 组件 |
| `composed` | 需要多个 Taro 组件或状态组合 | 重建交互状态机 | `PageList` → `Swiper + SwiperItem` |
| `project-adapter` | 目标工程已有能力但契约不完全一致，需要 wrapper、数据转换、事件桥或补充状态机 | 明确 adapter 边界，不修改共享组件契约除非获准 | Kuikly Bean → 项目组件 props adapter |
| `degraded` | 小程序只能降级实现 | 记录视觉或功能差异并确认 | `Blur` → 半透明背景/模糊图 |
| `manual` | 依赖业务、资源或平台决策 | 阻止“自动完成”声明 | PAG、复杂 Canvas、Native Module |
| `unsupported` | 当前小程序没有安全实现 | 保留明确 TODO 和决策说明 | App 独占原生能力 |

`reuse` 与 `project-adapter` 的分界：可按既有公开契约直接调用是 reuse；需要胶水代码改变输入、输出、时序或副作用是 project-adapter。名称相同、路径相近或“项目里存在”不构成 reuse 证据。

Reuse 扫描结果只能写入 `reuse_search.candidates`，不得提前改写 `mapping_level=reuse`。
只有打开候选实现及代表性调用方，验证 public contract、副作用、ownership、cleanup 和
分包约束后，才能人工确认 `reuse`。

### 1.3 每项映射必须记录的字段

| 字段 | 含义 |
|---|---|
| `source_id` | 跨 Kotlin/Taro 稳定的语义功能 ID，例如 `event.animation_complete` |
| `source` | Kuikly 类、方法、属性或能力 |
| `category` | component/lifecycle/state/method/route/event/module/style/asset |
| `mapping_level` | 上述七种等级之一 |
| `target` | Taro 文件、组件、API 或 helper |
| `decision` | 为什么这样映射，是否存在平台差异 |
| `status` | pending/done/blocked/accepted-difference |
| `verification` | lint/build/WXML/devtools/device/fixture 结果 |
| `source_evidence` | IR/source-analysis 中证明源语义的位置 |
| `target_evidence` | 目标实现与调用方路径/符号 |
| `target_contract` | props/params/response/callback/lifecycle/cleanup 契约；**弹层还必须含 `ui_form`/`anchor`/`items`/`mask`（见 §6.1）**；**导航还必须含 `destination`/`open_helper`/`reuse_evidence`（见 §10.2）** |
| `execution_links` | 目标 trigger/action/state/UI/cleanup 关系 |
| `differences` | 可接受差异、风险和确认人/状态 |

公开方法、扩展 builder、事件、生命周期、请求、参数和 ref/handle 属于契约型能力，`target_contract` 不得为空。每个源方法必须一对一拥有 mapping 条目；禁止用“某文件 helpers”“某组件方法族”等聚合条目代替。核对必须覆盖控件语义、参数及默认值、回调 payload 与触发时机、返回值、命令式方法和副作用；名称相似或静态 UI 相似不能判定 `done`。

每条视觉 constraint 也必须一对一生成 mapping。source ID 必须保留 UI node、
property 和 source location 粒度；禁止按 `height`、`color` 等属性名或 `feature_id`
聚合多个节点。Gate B 与 Gate C 都按原始 visual source ID 求差集。

### 1.4 总原则

| 原则 | 具体要求 |
|---|---|
| 页面文件只是入口 | 递归读取 ViewModel、Bean、ComposeView、Helper、Router、Module、资源和项目 import |
| 业务行为等价 | 不要求源码形状一致，但入参、状态、请求、交互和异常分支必须一致 |
| 先查已有实现 | 优先复用同领域 Taro 页面、组件、Store、API 和路由 helper |
| 不猜测 | 未知路由、接口、桥接能力和组件语义必须进入 `analysis_blockers`；已确认但无法等价实现的目标差异才进入 `unresolved/manual/degraded/unsupported` |
| 不伪造完成 | 空函数、静态占位和 TODO 只算脚手架 |
| 必须验证产物 | 源码构建成功后还要检查编译 WXML、非空列表和真机能力 |

### 1.5 目标能力发现顺序

```text
已有完整业务页面
→ 已有同契约 Store/API/route/helper/component/asset（reuse）
→ Taro/微信直接能力（direct）
→ 已有能力 + adapter（project-adapter）
→ 多能力组合（composed）
→ degraded/manual/unsupported
```

目标工程分析以 `references/miniapp/miniapp-framework.md` 为准。至少搜索 `src/app.jsx`、`src/utils/route_utils.js`、`src/service/api.js`、`src/utils/url`、`src/store`、三个公共组件目录、目标分包和真实调用方。

### 1.6 官方文档与当前工程优先级

本 Skill 迁移目标是当前 Taro 2.1.6 微信小程序工程。映射时按以下优先级决策：

```text
当前目标分包真实页面/组件写法
→ 当前工程公共 helper/component/store/api 公开契约
→ Taro 2 官方文档和 spec-for-taro
→ Taro 当前文档中的概念分类
→ 微信小程序原生能力
```

官方当前文档可能包含 Taro 3/4、React Hooks、Vue 或新版 API；这些内容只能帮助理解能力类别，不得直接覆盖 Taro 2.1.6 的代码形态。若官方文档、Taro 2 文档和本项目事实冲突，以“目标依赖闭包能在当前项目隔离 build、编译 WXML 正确、DevTools/真机可运行”为最终准绳，并在 mapping 的 `differences` 中记录冲突来源。

`reuse` 判定必须同时满足项目契约和官方 Taro 合规性：一个组件即便业务相似，如果它依赖特殊父级、全局 Store、分包资源或未验证的基础库字段，也只能是 `project-adapter` 或 `pending`，不能直接标记 `reuse`。

## 2. 架构对象映射

| Kuikly 对象 | Taro 2 目标 | 等级 | 转换规则 |
|---|---|---|---|
| `@Page("page_id")` | `app.jsx` 中的页面路由 | direct | 保留 pageId 到目标 route 的显式映射，不从类名猜最终业务路由 |
| `Pager` / `BasePager` | `Taro.Component` 页面类 | direct | 页面实例拥有自己的 state、Store、timer、listener 和请求生命周期 |
| `body(): ViewBuilder` | `render()` 与 `render*()` JSX | direct | 只迁移视图描述；请求、订阅和埋点不能放进 render |
| `ComposeView<Attr, Event>` | Taro 子组件 | direct | `Attr → props`，`Event → onXxx callbacks` |
| `ComposeAttr` | props + defaultProps | direct | 区分父传值和组件内部状态，不把所有字段都复制到 state |
| `ComposeEvent` | 回调 props | direct | 命名为 `onTap/onChange/onClose` 等，保留参数和触发时机 |
| `DeclarativeBaseView` | 小程序原生组件/Canvas/WebView/自研组件 | manual | 必须检查真实平台实现和用户可见语义 |
| PagerScope ViewModel | 页面实例级 MobX Store | direct | 默认 `new PageStore()`，不要无理由变成模块单例 |
| Kotlin Bean/data class | JS 对象 + normalize 函数 | direct | 保留默认值、nullable 和字段兼容逻辑 |
| extension builder | 子组件或 render helper | composed | 先解析扩展函数真实目标，不能只按 PascalCase 名称映射 |
| Kuikly Module | Taro/微信 API、项目 adapter 或平台差异 | manual | 每个方法逐项决策，禁止生成空实现 |

目标工程中已存在且契约验证通过的 Page、Store、component、API URL、route helper 或 asset，应把具体项标记为 `reuse`；本表中的 `project-adapter` 是默认候选等级，不代表无需打开源码验证。

## 3. 页面与组件生命周期

### 3.1 Pager 生命周期

| Kuikly | Taro 2 | 典型职责 | 转换与校验 |
|---|---|---|---|
| constructor/property initializer/`init` | constructor/实例字段 | 同步默认值 | 不读取 `$router`，不发请求，不调用平台 API |
| `created()` | `componentDidMount()` | 读参、初始请求、订阅 | 参数已解码；请求所有分支收口 loading |
| `body()` | `render()` | 描述 UI | 无请求、订阅、setState、埋点副作用 |
| `pageDidAppear()` | `componentDidShow()` | 返回刷新、恢复播放/统计 | 注意会重复触发，操作必须幂等 |
| `pageDidDisappear()` | `componentDidHide()` | 暂停播放、前台任务 | 与 show 对称，不等于最终销毁 |
| `pageWillDestroy()` | `componentWillUnmount()` | 取消请求、timer、reaction、eventBus | 所有资源必须对称释放 |
| `onReceivePagerEvent()` | 生命周期、eventBus、Store 或系统 API | 宿主/原生事件 | 先确认事件来源，再选择目标；不能机械生成回调 |

### 3.2 ComposeView 生命周期

| Kuikly | Taro 组件 | 转换要点 |
|---|---|---|
| `created()` | constructor 或 `componentDidMount()` | 同步字段进 constructor；订阅和异步放 didMount |
| `viewDidLoad()` | `componentDidMount()` | 需要节点/ref 的初始化放挂载后 |
| `viewDidLayout()` | selector query 回调/`componentDidMount` 后测量 | 小程序节点测量是异步的 |
| `viewDidUnload()` | `componentWillUnmount()` 或显隐状态处理 | 确认 Kuikly 是卸载还是暂时离屏 |
| `viewDestroyed()` | `componentWillUnmount()` | 释放组件自有资源 |
| `bindValueChange` | `componentDidUpdate`、MobX reaction 或直接数据流 | reaction 必须保存 disposer 并卸载清理 |

### 3.3 小程序新增生命周期落点

| 小程序生命周期 | 对应的 Kuikly 意图 |
|---|---|
| `onPullDownRefresh()` | `Refresh` 状态机 |
| `onReachBottom()` | `FooterRefresh`/预加载意图 |
| `onPageScroll()` | `List.scroll`、吸顶、曝光 |
| `onShareAppMessage()` | App 分享 bridge 的小程序重建 |
| `onShareTimeline()` | 小程序朋友圈能力，无机械 Kuikly 对应 |

## 4. 参数、状态与响应式

### 4.1 参数和页面环境

| Kuikly | Taro | 规则 |
|---|---|---|
| `pagerData.params.optString("x")` | `(this.$router.params || {}).x` | query 值默认按字符串处理 |
| `optInt/optLong/optDouble` | `Number(value)` + fallback | 显式处理 NaN 和缺省值 |
| `optBoolean` | 显式解析 `'1'/'true'` | 禁止直接 `Boolean('false')` |
| JSON/URL 参数 | `encodeURIComponent/decodeURIComponent` | 发送和接收约定必须一致 |
| `scene` | 项目 `decodeSceneData` 流程 | 分享/扫码入口单独验证 |
| `pageViewWidth/Height` | 系统信息 + 页面容器测量 | 不复制 Kuikly 数值 |
| `statusBarHeight/safeAreaInsets` | 项目 navbar/system info/safe-area | 复用现有实现，不写死常量 |

### 4.2 状态映射

| Kuikly | Taro/MobX 4 | 规则 |
|---|---|---|
| `observable(false)` | `this.state` 或 `@observable` | 单一局部 UI 状态优先 state |
| `observableList<T>()` | `@observable items = []` | 列表、分页和派生状态优先页面 Store |
| `observableSet<T>()` | observable array/set | JSX 使用前转为稳定数组；注意序列化 |
| `observableMap<K,V>()` | `observable.map()` 或普通对象 | 模板只消费扁平派生值 |
| Kotlin getter | JS getter/`@computed` | 有多消费者或昂贵计算时使用 computed |
| 普通变更方法 | `@action` | 当前项目 `enforceActions: observed` |
| suspend 后修改 observable | `runInAction`/action setter | await 后不能随意改被观察字段 |
| PageScope state | 页面实例 state/Store | 不自动映射为全局单例 |
| companion/file observable | 全局 Store/event/storage，人工判断 | 明确共享范围和清理策略 |
| `bindValueChange` | observer/reaction/componentDidUpdate | 若仅为渲染依赖，不额外创建副作用 |

### 4.3 UI 状态机

| Kuikly 状态意图 | Taro Store 字段/视图 | 必须验证 |
|---|---|---|
| 初始加载 | `loading` + skeleton/loading view | 成功、业务错误、网络错误、鉴权、超时都结束 |
| 非空内容 | `items.length > 0` | 使用真实或脱敏非空 fixture 渲染至少一行 |
| 空数据 | `!loading && !error && items.length === 0` | 与请求失败分开 |
| 错误 | `error` + retry | 重试能重新进入 loading 并收口 |
| 加载更多 | `loadingMore` | 防重入，不覆盖首屏 loading |
| 无更多 | `noMore` | 页码只在请求成功后推进 |

## 5. DSL 和控制流

| Kuikly DSL | Taro JSX | 等级 | 语义要求 |
|---|---|---|---|
| `attr {}` | props/className/style | direct | 静态样式进 SCSS，少量动态值进 style/class |
| `event {}` | `onXxx={handler}` | direct | handler 不能在 render 中立即执行 |
| `vif/velseif/velse` | `&&`/三元/render helper | direct | 与 Kuikly 一样会卸载子树 |
| `visibility(false)` | class + display/visibility | direct | 保持挂载和内部状态时不能改成条件卸载 |
| `vbind(mode)` | switch/renderMode | composed | 明确替换范围和状态是否需要保留 |
| `vfor/vforIndex` | `.map()` | direct | 使用稳定业务 key |
| `vforLazy` | 分页/分片/虚拟列表 | manual | 不允许无界全量 `.map` 后声称等价 |
| `renderList(isLazy)` | `.map` 或项目列表适配器 | composed | 根据数量、滚动容器、曝光和回收要求决策 |

## 6. 基础与高级组件

### 6.1 基础组件

| Kuikly | Taro/项目目标 | 等级 | 关键映射 |
|---|---|---|---|
| `View` | `<View>` | direct | 默认 column 必须显式补齐 |
| `Text` | `<Text>` | direct | font、lineHeight、lines、ellipsis、decoration |
| `RichText` | `<RichText nodes>` 或片段组件 | composed | PlaceholderSpan/可交互内嵌 View 需要重构 |
| `Image/WGImage` | `<Image>`/项目图片组件 | direct | cover→aspectFill，contain→aspectFit，stretch→scaleToFill |
| `Input` | `<Input value onInput>` | direct | 使用 `event.detail.value`，验证中文输入、focus、cursor |
| `TextArea` | `<Textarea>` | direct | 验证键盘、maxlength、弹层原生层级 |
| `Button/WGButton` | `<Button>`/项目按钮 | project-adapter | 微信开放能力需合法 `openType` |
| `ActivityIndicator` | 页面 loading/项目组件/`showLoading` | project-adapter | 区分局部加载和全局命令式加载 |

### 6.1.1 Kuikly iconfont 映射

Kuikly 的 `IconUnicodeManager.getIcon(key)`、直接 `"\\uXXXX"` 和经 Attr/Bean 传入的 icon 字段不是普通业务文本。映射前必须同时读取源端 `IconUnicodeManager.kt`/`WGFont.iconFont` 和目标工程 `iconfont.scss`，建立可达图标的逐项映射：

```text
源 icon key + 源 Unicode 码位
  → 目标 `.icon-*:before` class + content 码位
  → 目标字体族/字体文件
```

- 目标存在同名且同码位 class 时，优先使用 `wego-iconfont-s icon-xxx`，mapping level 为 `reuse`。
- 名称不同但码位和图形经核对一致时，记录显式 key/codepoint adapter，mapping level 为 `project-adapter`。
- 运行时字符串 `"\\ue65e"` 必须先解码为单个私有区字符；不得把六个字符直接放入 `<Text>`。
- 只有确认源端和目标端字体版本、码位及图形一致时，才能退回“私有区字符 + font-family”渲染；否则使用目标 class、图片资源或记录差异。
- 图片 URI 与 iconfont 标识必须分支处理；不能用 `contains("http")` 之外的默认文本透传替代 icon 映射。
- 每个可达图标在 mapping inventory 中独立记录源 key/码位、目标 class/资源和 DevTools 视觉验证，不能仅以构建成功判定完成。
- 图标对照表属于转换分析/映射知识和 `mapping_inventory` 证据，不应把某次页面或 demo 命中的少量 `key/codepoint → class` 表硬编码进通用业务组件。静态图标应由生成器直接产出已核对的目标 class；必须保持 Kuikly 动态 glyph 契约的复用组件，只做通用 `\\uXXXX → glyph` 归一化，并使用已核对一致的目标字体。
- `WGFont.iconFont(size, key)` / `Icon.iconSize` 的 `size` 是字体度量，不能因为底层类型同为 Float 就复用盒模型换算。动态 inline 与 SCSS 均使用源数值大写 `PX`，绕过 PostCSS `pxtransform`；mapping 必须记录源值、源码值和编译值并核对编译 WXSS，禁止重复翻倍。
- 还必须核对最终 CSS 级联：目标 app 级 `.wego-iconfont-s` 若含带 `!important` 的默认字号，
  仅在 JSX 写 `fontSize: "22PX"` 不算实现。组件本地 glyph 需以同等优先级承接动态字号（例如
  根盒设置运行时字号、glyph 使用 `font-size/line-height: inherit !important`），并在 DevTools
  检查 computed font-size/line-height 与源值一致。

#### 事实源

- Kuikly：`kuikly_h5/kuikly_shared/kuikly_core/src/commonMain/kotlin/com/truedian/wg/core/components/managers/IconUnicodeManager.kt`
- 小程序：`miniapp/wsxc_miniapp_taro/src/assets/styles/iconfont.scss`
- 两端字体族均为 `wego-iconfont-s`，但字体文件版本和 class 命名仍可能变化。每次转换必须读取当前文件重新核对，不能在业务组件内维护局部硬编码表。

#### 当前全量比对结论

当前源码中 Kuikly 有 360 个 key，小程序有 433 个 icon class：

- 345 个名称与码位完全一致；
- 357 个 Kuikly 码位能在小程序中找到相同码位；
- 12 个只有同码位 class，但名称不同，必须结合图形和业务语义复核；
- 3 个码位在小程序中不存在，不能当普通文本透传；
- `gongzhonghao` 同名但码位冲突，禁止仅按名称映射。

##### 同码位但名称不同

| Kuikly key | 码位 | 小程序候选 class |
|---|---|---|
| `a-Pintuding-dingru` | `U+E767` | `icon-xuanze` |
| `a-Pintuding` | `U+E768` | `icon-jianqie` |
| `shoukuan1` | `U+E71A` | `icon-shoukuanma` |
| `tuikuan1` | `U+E702` | `icon-niantie` |
| `fukuan` | `U+E718` | `icon-zhichu` |
| `shoukuan` | `U+E706` | `icon-shouru` |
| `shanghuo` | `U+E610` | `icon-shanghuo_mian` |
| `add` | `U+E6FB` | `icon-youshangjiantou` |
| `piliang` | `U+E637` | `icon-piliang_jiu` |
| `gongzhonghao` | `U+E644` | `icon-renzheng` |
| `saoyisao-weixinzhifu` | `U+E668` | `icon-s-check-s` |
| `xiaoxi-mian` | `U+E690` | `icon-Excel` |

这些只是码位候选，不等于语义已验证；字体版本变化可能复用私有区码位，必须在 DevTools 对照图形。

##### 小程序缺少相同码位

| Kuikly key | 码位 | 处置 |
|---|---|---|
| `xiaxiajiantou1` | `U+E61D` | 查找语义等价 class/资源，否则 manual/degraded |
| `zanting1` | `U+E616` | 查找语义等价 class/资源，否则 manual/degraded |
| `xiaoxi` | `U+E67B` | 查找语义等价 class/资源，否则 manual/degraded |

##### 同名冲突

`gongzhonghao` 在 Kuikly 为 `U+E644`，小程序同名 class 为 `U+E773`。必须按源码用途和视觉结果选择，不能直接生成 `icon-gongzhonghao`。

#### 转换决策

1. 收集所有可达的 `IconUnicodeManager.getIcon(key)`、私有区字符、`"\\uXXXX"` 字面文本及通过 Attr/Bean/接口传入的图标字段。
2. 同时按名称和码位查询两端当前事实源。
3. 名称与码位一致：可使用目标语义 class；若组件公开契约传入的是 glyph，则先把运行时 `"\\uXXXX"` 解码成单字符，再使用已核对的目标字体。
4. 名称不同、同名冲突或仅码位相同：不得自动判等；检查实际图形和调用语义，建立显式 adapter。
5. 目标缺失：使用已验证的语义等价 class、图片/SVG，或分类为 `manual/degraded/unsupported`，禁止文本透传。
6. `mapping_inventory` 为每个可达图标记录源 key、源码位、目标 class/资源、字体版本证据和 DevTools 视觉结果。

ActionSheet 当前使用的 `sandian/U+E65E`、`fenxiang/U+E663`、`fuzhi/U+E6E8`、`shezhi/U+E682` 均属于名称与码位一致集合，因此组件只需通用解码并使用 `wego-iconfont-s` 字体，不应内置项目级映射表。

基础组件映射必须遵守 Taro 2 官方组件边界：组件来自 `@tarojs/components`，属性使用 Taro 2 支持集；不能使用浏览器标签、DOM 属性或新版 Taro 才有的组件属性。若项目内同名业务组件已经封装了样式、埋点、权限或平台差异，应优先评估项目组件，不能只按官方基础组件直译。

常见官方基础组件到项目实践的补充规则：

| 能力 | 目标默认 | 补充规则 |
|---|---|---|
| 普通容器 | `<View>` | Kuikly 默认 column 语义要显式补 `display:flex; flex-direction:column` |
| 文本 | `<Text>` 或项目 Ellipsis/Fold 文本 | 多行、省略、富文本、可点击片段需要拆分验证 |
| 图片 | `<Image>`/项目图片组件/CDN | mode、占位、失败图、懒加载、合法域名和分包资源都要确认 |
| 表单 | `<Input>/<Textarea>/<Switch>/<Picker>` | 值从 `event.detail` 读取，受控值必须有默认值，中文输入和弹层层级需验证 |
| 按钮 | `<Button>`/项目按钮 | 分享、手机号、隐私、客服、打开 App/小程序等只能用合法 `openType`/平台流程 |
| 滚动 | 页面自然滚动或 `<ScrollView>` | `ScrollView` 需要明确高度；不要把页面级触底误映射成局部滚动触底 |
| 画布 | `<Canvas>`/项目绘图组件 | selector query/context、DPR、临时文件、隐藏销毁都需验证 |
| 视频/直播 | `<Video>`/项目直播组件 | 页面隐藏暂停、错误、poster、原生层级和资源释放是 mandatory |

### 6.2 滚动、列表和分页组件

| Kuikly | Taro/项目目标 | 等级 | 关键风险 |
|---|---|---|---|
| `List` | 页面自然滚动或 `<ScrollView>` | composed | 小程序没有等价的 Kuikly 原生回收和懒节点创建 |
| `Scroller` | `<ScrollView scrollY/scrollX>` | direct | 内部滚动必须有可计算高度 |
| `Refresh` | `onPullDownRefresh` 或 ScrollView refresher | composed | 兼容范围和结束刷新必须验证 |
| `FooterRefresh` | `onReachBottom + LoadMore` | composed | 防重、noMore、预加载距离重新设计 |
| `Hover` | 项目吸顶/CSS sticky/fixed 镜像 | composed | 自定义导航栏 top、ScrollView 和真机兼容 |
| `WaterFallList` | 项目 GoodsWaterfallList/双列布局 | project-adapter | 数据模型、列高、分页、曝光和性能需核对 |

### 6.3 分页、轮播和选择组件

| Kuikly | Taro/项目目标 | 等级 | 关键映射 |
|---|---|---|---|
| `PageList` | `Swiper + SwiperItem` | composed | current/onChange、懒页、页状态 |
| `SliderPage` | `Swiper autoplay circular interval` | composed | 自动播放、循环、页面隐藏暂停 |
| `Tabs` | 项目 Tabs + Swiper | project-adapter | tab 与 page index 双向同步 |
| `Switch` | `<Switch checked onChange>` | direct | 外观和事件值需核对 |
| `CheckBox` | `<Checkbox>/<CheckboxGroup>` | direct | value 多为字符串，组选中模型不同 |
| `Slider` | `<Slider>` | direct | Kuikly 0..1 与小程序数值范围可能需换算 |
| `ScrollPicker` | `<Picker mode='selector/multiSelector'>` | composed | 内嵌滚轮 UI 可能需要自定义弹层 |
| `DatePicker` | `<Picker mode='date/time'>` | composed | 日期范围、格式、时区、组合时间重新处理 |

### 6.4 弹层和视觉组件

| Kuikly | Taro/项目目标 | 等级 | 关键映射 |
|---|---|---|---|
| `Modal` | 页面内遮罩/项目 Modal | project-adapter | 背景锁滚动、z-index、原生组件层级 |
| `AlertDialog` | `Taro.showModal`/项目 WgModal | project-adapter | 按钮顺序、取消、异步确认 |
| `ActionSheet` | `Taro.showActionSheet`/项目 BottomPopup | project-adapter | 自定义内容使用组件，不用命令式 API |
| `Blur` | backdrop-filter/模糊图/半透明降级 | degraded | 开发者工具和真机支持可能不同 |
| `Mask` | overflow、渐变遮罩、mask-image、Canvas | degraded | 复杂 alpha 遮罩需视觉确认 |

### 6.5 Canvas、动画和媒体

| Kuikly | Taro/项目目标 | 等级 | 关键映射 |
|---|---|---|---|
| `Canvas` | `<Canvas>` + 微信 Canvas API | manual | DPR、图片下载、字体、测量、导出和并发均需重建 |
| `PAG` | Lottie/视频/帧图/静态图 | manual | PAG 不等于 Lottie，动态替换图层不能自动迁移 |
| `APNG` | Image 实测/Lottie/视频/静态降级 | manual | 播放控制和兼容性没有直接对应 |
| `Video` | `<Video>` + context | direct | autoplay、muted、首帧、页面隐藏、列表回收 |
| 自定义 native view | 小程序组件/Canvas/WebView/删除 | manual | 检查每个平台 actual 实现和业务用途 |

### 6.6 WG 基础组件库

WG 组件不是按名称直接替换。先读取其 Attr、Event、BaseVisuals 入口和调用点，再搜索当前小程序的同业务组件。下表给出默认候选，最终目标必须在工作区 mapping inventory 中落到具体文件或 API。

| 分类 | Kuikly WG 组件 | Taro/小程序默认候选 | 等级 |
|---|---|---|---|
| Foundation | `WGButton` | 项目按钮或 `<Button>` | project-adapter |
| Foundation | `WGImage` | 项目图片组件或 `<Image>` | project-adapter |
| Foundation | `WGSwitch` | 项目 Switch 或 `<Switch>` | project-adapter |
| Foundation | `WGColor` | SCSS 色值/token/主题变量 | composed |
| Foundation | `WGFont` | SCSS font-family/font-weight/token | composed |
| Foundation | `Icon` | 项目 icon-font、SVG 或 Image | project-adapter |
| Foundation | `Tag` | View/Text 组合或项目 Tag | project-adapter |
| Foundation | `Badge` | View/Text + absolute 或项目 Badge | project-adapter |
| Foundation | `Link` | Text/View + onClick + route helper | composed |
| Foundation | `Loading` | 项目 Loading/Skeleton/`showLoading` | project-adapter |
| Foundation | `Spacer` | margin/padding/固定尺寸 View | direct |
| Input | `InputSimple` | 项目 Input 或受控 `<Input>` | project-adapter |
| Input | `InputText` | 受控 Input/Textarea + 校验 | project-adapter |
| Input | `InputNumber` | `<Input type='number'>` + normalize | composed |
| Input | `Counter` | 项目计数器或 Button/Input 组合 | project-adapter |
| Input | `CheckBox` | 项目 CheckBox 或 CheckboxGroup | project-adapter |
| Input | `Search` | 项目 SearchBar + 受控 Input | project-adapter |
| Input | `Form` | 页面 state/Store + 字段校验 | composed |
| Navigation | `NavBar` | 项目自定义 navbar 或原生 navigationBar | project-adapter |
| Navigation | `NavBarActionButton` | navbar action slot/Button | project-adapter |
| Navigation | `ActionBar` | 页面底部/顶部操作栏组件 | project-adapter |
| Navigation | `TabBar` | 项目 tabs/custom-tab-bar；系统 tab 使用 app 配置 | project-adapter |
| Navigation | `SegmentControl` | 项目 tabs/分段选择组件 | project-adapter |
| Navigation | `Breadcrumb` | View/Text/route 组合 | composed |
| Navigation | `SideBar` | ScrollView + active index/锚点 | composed |
| Feedback | `Dialog` | `Taro.showModal` 或项目 Modal | project-adapter |
| Feedback | `DialogContainer` | 页面级弹层容器/BottomPopup | project-adapter |
| Feedback | `ModalFrame` | 项目 Modal/BottomPopup | project-adapter |
| Feedback | `ModalFrameX` | 项目 Modal/BottomPopup，核对扩展能力 | project-adapter |
| Feedback | `ActionSheet` | `showActionSheet` 或项目 ActionSheet | project-adapter |
| Feedback | `ActionArea` | 弹层操作按钮组 | composed |
| Feedback | `PopOver` | absolute/fixed 浮层或项目 Popover | project-adapter |
| Feedback | `PopViewSelect` | 先读调用方锚点/对齐；映射为锚定浮层或项目等价 Menu；**仅当源就是 ActionSheet 时**才用底部 sheet | project-adapter |
| Feedback | `Toast` | 项目 Toast 或 `Taro.showToast` | project-adapter |
| Feedback | `SnackBar` | 项目 Toast/页面内提示条 | project-adapter |
| Feedback | `Push` | Toast/Notice/系统订阅消息，按真实语义判断 | manual |
| Feedback | `Result` | 项目结果页/空态/错误态 | project-adapter |
| Feedback | `Stepper` | 步骤条 View 组合或项目组件 | composed |
| Layout | `Cell` | 项目 Cell/ListItem 或 View 组合 | project-adapter |
| Layout | `Footer` | 页面 footer/LoadMore/SafeArea footer | project-adapter |
| Layout | `RenderList` | `.map`、分页或项目列表 | composed |

BaseVisuals 的 `showSimpleSuccessToast/showTextDialog/showActionSheet/showModalFrame/createPopover` 等命令式入口必须与其实际组件共同分析，避免只迁移调用而遗漏关闭回调、输入、列表和遮罩行为。

### 6.1 Feedback / 弹层形态合同（防粗映射）

组件名表（上表）只给**候选族**，不能单独作为 `done` 依据。弹层类必须先判 **UI 形态**，再选 Taro/项目实现。

#### 形态枚举（写入 `target_contract.ui_form`）

| `ui_form` | 源端识别线索 | 允许目标 | 禁止默认 |
|---|---|---|---|
| `anchored-popover` | `PopViewSelect`/`PopOver` + anchor ref；`location`/`align` 贴某按钮；遮罩常透明 | fixed/absolute 菜单、项目 InviteMenu/Popover | 底部全宽 ActionSheet |
| `action-sheet` | `BaseVisuals.showActionSheet`、明确从底部滑出、带取消条 | `showActionSheet` / 项目 Bottom sheet | 当成右上角 Menu |
| `center-modal` | Dialog/ModalFrame 居中、遮罩变暗 | `showModal` / 项目 Modal | 无依据改成 sheet |
| `page-overlay` | 盖住内容区、保留底层挂载（如搜索 overlay） | 页面内绝对定位层 | 新开路由页（除非源如此） |
| `toast` | 短时提示、无选项列表 | Toast | Dialog/Sheet |

#### 强制映射步骤

1. **映射调用方，不只映射框架组件**：`PopViewSelectController` 可 noise；`showInviteActionSheet` / `createPopover(...)` 等 feature 调用必须 required，并带本表 `ui_form`。
2. **锚点坐标先归一化**：Kuikly `Frame.x/y` 与微信 `boundingClientRect.left/top` 是不同字段；
   fixed 浮层应和 rect 使用同一可视窗口坐标系，原生导航栏不能重复计入。四方向和边界翻转必须以
   固定 rect/content/viewport fixture 验证，不能只检查公式存在。
3. **先测量再显现**：依赖内容宽高的定位必须在 selector query/layout 完成后再淡入，避免首帧从
   `(0,0)` 或未测量宽高闪现。
4. **视觉资产不擅自近似**：源端若有带描边、圆角尖端或阴影的箭头图片，应复用该资产；CSS 三角形
   等近似属于可见差异，只有具名产品接受证据才能使用 `accepted-difference`。
5. **一源一形态**：同一页可同时有一级 `anchored-popover` + 二级 `action-sheet`（例如「+」菜单 vs「邀请粉丝方式」），禁止合并成一个 sheet。
6. **`target_contract` 最少字段**（缺任一不得 `done`）：

| 字段 | 含义 |
|---|---|
| `ui_form` | 上表枚举之一 |
| `anchor` | 无 / 控件 ref / navbar-action 等 |
| `items[]` | 每项 `id/title` + 点击后的 `route` 或 action（或显式 unsupported） |
| `mask` | transparent / dimmed |
| `reuse_evidence` | 同业务已打开核对的 miniapp 组件路径；无则 `composed` 并说明 |

7. **知识库表项写法**：Feedback 行只写「候选 + 必须先读调用方」；细则以本小节为准。新增 Feedback 组件时同步补一行形态枚举，禁止再写含糊的「Picker/Popup + 选项列表」。
8. **Gate / 人工**：mapping 含弹层调用方且 `ui_form` 空 → 阻断；实现形态与 `ui_form` 不一致 → 不得标完成。

## 7. UI、布局与样式

### 7.1 Flex 和尺寸

| Kuikly attr/语义 | SCSS/JSX | 转换规则 |
|---|---|---|
| 默认 `flexDirection=COLUMN` | `display:flex; flex-direction:column` | 不能依赖 CSS 默认 row |
| `flexDirectionRow/Column` | `flex-direction: row/column` | direct |
| `flex(1f)` | `flex: 1` | 核对父容器主轴和高度约束 |
| `alignItems/justifyContent` | 同名 CSS | 枚举转 kebab-case |
| `flexWrap` | `flex-wrap` | direct |
| `width/height/min/max` | CSS 尺寸 | Kuikly dp/pt 不机械等于 750 设计稿 px |
| `margin/padding` | CSS margin/padding | 叶组件 wrapper 可能仅用于 Kuikly padding 限制 |
| `positionAbsolute` | `position:absolute` | 父容器通常补 `position:relative` |
| `top/right/bottom/left` | 同名 CSS | 安全区和 navbar 高度动态处理 |

### 7.2 视觉样式

| Kuikly | Taro SCSS | 注意事项 |
|---|---|---|
| `backgroundColor` | `background-color` | 动态主题优先 class/变量 |
| gradient | `linear-gradient/radial-gradient` | 方向和 stop 需视觉核对 |
| `border` | `border` | 单边边框单独展开 |
| `borderRadius` | `border-radius` | 与 overflow 裁剪分开处理 |
| `boxShadow` | `box-shadow` | 真机性能和视觉差异 |
| `opacity` | `opacity` | direct |
| `zIndex` | `z-index` | 只有定位/层叠上下文中生效 |
| `overflow(true)` | `overflow:hidden` | Kuikly 布尔语义不能原样输出 |
| `visibility(false)` | `display:none`/`visibility:hidden` | 根据是否保留布局和状态选择 |
| transform | CSS `transform` | translate 百分比参照系需核对 |
| keepAlive | 状态提升/缓存/保留挂载 | 没有通用一对一映射 |

### 7.2.1 几何约束逐项映射门禁

视觉映射必须从最终 source analysis 的视觉约束清单逐项生成 `style.*`/`layout.*` mapping，禁止把整个组件合并成一个“字体和颜色待截图”的宽泛条目。至少分别核对：

1. 外层尺寸和不同状态下的动态高度；
2. 父容器布局轴与对齐责任；
3. 子区域宽高、flex、最小宽度及左右区域是否对称；
4. margin、padding、Spacer 和圆角；
5. 文本字号、行高、字重、截断和基线；
6. 图标/图片资产、尺寸、颜色和缩放；
7. 测量后补偿、绝对定位、safe area 和响应式分支。

单位必须按**属性语义和落点**分类，禁止“一种 converter 处理所有 Float”：

| 源属性 | JSX 动态 style | SCSS（绕过 Taro 2 pxtransform） |
|---|---|---|
| `fontSize` / `WGFont.iconFont` / icon glyph size | 源数值 `PX` | 源数值 `PX`，并检查编译后 WXSS 未变成 `rpx` |
| width/height/padding/margin/radius/image box | 源数值 `PX`，不乘 2 | 源数值 `PX`，不乘 2 |
| 已经是 target 设计值的 preset | 原值 `PX` | 原值 `PX`，禁止再次换算 |

视觉矩阵的精确数值行必须声明渲染通道与源语义：`render_channel` 取
`scss-uppercase-px` 或 `jsx-inline`，`source_semantic` 取 `geometry`、`font-metric` 或
经批准的 target 设计值语义。`jsx-inline` 还必须提供可在目标源码中定位的
`target_expression`。门禁要求 SCSS 与 JSX inline 字体和几何都保持源数值大写 `PX`，并扫描
本次全部页面、组件、Demo 和新增依赖：拒绝任意 `rpx`、小写 `px` token，以及
`rem/em/vw/vh/vmin/vmax/pt/pc/cm/mm/in/ex/ch` 长度字面量。`%` 仅表达有源码依据的比例，
不能用来逃避固定像素合同；不能再仅凭 `fontSize`/`width` 的数字类型猜测单位。

跨组件边界时，布局责任必须落在实际参与父布局的节点上；不能假设子组件内部根节点样式
会自动约束父框架中的组件宿主。源端若依赖测量、自然宽度或补偿，目标必须保留同等责任，
不能改成与源码无关的固定估算。该规则适用于所有复合组件，不绑定某种导航或栏位结构。
Taro/微信会在父布局与组件内部根节点之间增加自定义组件宿主，因此每个 preserve 组件还必须
明确 `host_layout_contract`：`content-sized`、`fixed-size`、`flex-fill` 或 `absolute-overlay`。
对应责任必须落到 `:host`、已验证的 virtual host，或父级中真实命中组件标签的布局规则；
只给组件内部第一个 `View` 写宽高、flex 或居中，不算跨边界布局证据。

源端 `child.width(parentWidth - constant)` 还要判断它表达的是叶子绝对宽度，还是父盒对称
内边距形成的可用内容区。对动态百分比 cell 中的居中、多行 Text，优先映射为父级左右各
`constant / 2` 的 padding，加上子 Text stretch 与 `text-align:center`；不得仅因表达式字面相似
就生成 `width: calc(100% - constant)`。保留 `calc` 必须有目标 computed width、中心轴和断行证据。

源端存在明确常量或表达式时，目标端数值或布局责任不同必须写明单位换算依据、平台限制或产品接受证据。没有依据的 `36 -> 32`、`radius 6 -> 16`、父级 `alignItems(CENTER)` 改成子元素 margin 等变化属于 `partial`/`contract-mismatch`，不能以“需视觉回归”掩盖。截图用于发现隐式字体度量和平台渲染差异，不替代可从源码静态证明的几何一致性检查。

同一 attr 块内多个 setter/组合方法写入同一布局属性时，必须按源码调用顺序求最终值，不能把
较早的条件计算结果直接映射为目标 class。比如 `justifyContent(dynamic)` 后调用 `allCenter()`，
最终 justify 是 `CENTER`；目标不得仍按 dynamic 分支生成 `justify-content:flex-start`。mapping
需记录组合方法展开后的最终属性写入顺序，视觉矩阵检查最终值而不是中间变量名。

### 7.3 文本与图片

| Kuikly | Taro | 规则 |
|---|---|---|
| `fontSize/fontWeight/color` | 对应 CSS | 字体度量需要视觉回归 |
| `lines(1)+tail` | nowrap + overflow + ellipsis | 单行省略三件套 |
| `lines(n)`（无 tail） | block + `max-height: lineHeight * n` + overflow hidden | 只限制行数，不额外制造省略语义 |
| `lines(n)+tail` | `-webkit-line-clamp` | 仅源端明确 tail 时使用，并在微信端实测居中/断行 |
| `textAlign` | `text-align` | Text 宽度必须可计算 |
| `resizeCover` | `mode='aspectFill'` | direct |
| `resizeContain` | `mode='aspectFit'` | direct |
| `resizeStretch` | `mode='scaleToFill'` | direct |
| 长图按比例 | `mode='widthFix'` | 结合容器宽度 |

### 7.4 视觉保真三硬规则（**全局共性**，适用于任意页面/组件）

以下三条是 **全 Skill 共用的 mapping 硬规则**，不是某一页的特例。任意 Kuikly→Taro 转换（Page / ComposeView / 子组件）都必须遵守。某次事故里出现的具体文案（如「推上新…」「没有更多了」）只作**举例**，回写 pitfalls 时须抽象成共性断点，禁止写成「仅好友页规则」。

分析侧产出见 `references/kuikly/source-analysis-rules.md` §7.2；审计见 `references/validation/conversion-audit.md`。共性抽象原则见 `references/mapping/conversion-pitfalls.md` 文首「回写规范」。

#### 规则 A — Asset Inventory（禁止 Image → Text 静默降级；CDN 不落盘）

每个可达图像资源必须先分类再映射：

| 源端形态 | 识别线索 | 允许的 mapping |
|---|---|---|
| CDN / HTTPS | 字面量 `https://`、`http://`、工程 CDN 常量 | **仅** `direct`/`reuse` 到同一或工程等价 **URL**；`<Image src="https://...">` |
| `ImageUri.pageAssets` / `commonAssets` | `.pageAssets(` / `.commonAssets(` / `assets/<pageId>/` | **仅此类**可 `copy-local`（拷入分包 `assets/`）或 `reuse-miniapp-path`（工程已有同路径/`require`）；若工程已有等价 CDN URL 可 `reuse` URL，**仍禁止**为 CDN 再下一份本地副本 |
| iconfont / `WGFont.iconFont` / `Icon(iconName=)` | icon key + Unicode | 按 §6.1.1 映射到 `wego-iconfont-s` |
| PAG / APNG / GIF | `.pag` / 动画资源 | `degraded` 须书面说明静态替代；禁止改成无关汉字 |

**本地落盘边界（硬规则）**：

- **CDN / 远程 URL 资源不需要、也不允许转换成包内本地文件。** 禁止对 `asset_kind=cdn` 做下载、另存、`require` 打包或写入 `target/assets/`。
- **只有源端本地资源**（`page_assets` / `common_assets` / 可定位的 `commonMain/assets/...`）在目标尚无可用路径时，才允许新增本地资源（`copy-local`）。
- 用户头像、店铺图、接口返回的图片字段一律按远程 URL 渲染，不得因「转换完整性」而缓存进分包。

硬禁止：

- 源端是 `Image` / `ImageSpan` / `WGImage` 时，**默认不得**映射为语义 `Text`（如把图标改成「粉」「供」或角标改成汉字说明）。
- 仅当资产确实无法取得且产品书面接受时，才可 `degraded`，并在 `differences` 写清原因；`status` 不得标 `done`。
- `shortLabel` / emoji / 单字缩写 **不是** 合法的图标 fallback，只能作临时 scaffold。
- **禁止**把已是 `https://` 的图标「为了统一」拷进 `pages/<slug>/assets/`。

每条资产 mapping 必填：`source_id`、`asset_kind`（cdn/page_assets/common_assets/iconfont/pag）、`source_ref`、`target`、`mapping_level`、视觉验证。`asset_kind=cdn` 的 `target` 必须是 URL 或已有 CDN 常量引用，不得是新建本地相对路径。
若 `source_ref` 是 Kotlin 常量/getter，mapping 同时保留 `resolved_source_ref/resolution_chain`。
本地资源默认 `mapping_strategy=copy-local` 并在交付前按 SHA-256/字节内容核对；改用工程等价 URL
必须显式写 `reuse-equivalent-url`、目标 URL 和等价证据，不能只因文件名/视觉用途相近而替换。

检索顺序（**仅** `page_assets` / `common_assets`）：源 `commonMain/assets/<pageId>/` → 目标工程同名/`require` 路径 → 工程已有**等价 CDN URL**（优先复用 URL，不落盘）→ H5 同源本地文件 → 仍无则 `manual`/`degraded`。CDN 源项跳过拷贝检索，直接写 URL。

#### 规则 B — Copy Matrix（**共性：漏源码条件 = 丢默认/分支文案**）

**共性根因**：源端有多分支可见文案（`when` / `if-else` / `resolveStatus` / `formatWith` / `ReString` 默认值），转换时只实现「有数据 / 主路径」分支，用更严条件（如 `count > 0`）吞掉 **else / n<=0 / 空数据默认支** → 目标缺引导文案或状态色。

**全局要求**（任意页面）：

1. Analyzer 必须产出该控件的完整 `copy_matrix`，**每一支含默认支**。
2. 映射时每一支都有目标实现或 `accepted-difference`；禁止「没数据就不渲染」替代源端「没数据也显示默认句」。
3. 颜色、箭头、附属头像等与文案同属矩阵，不得只迁 text。
4. `ReString` / `wgRes.*` 字面默认值必须进矩阵，不能只跟接口字段猜。

`copy_matrix` 形状示例（字段通用；文案随页替换）：

```json
{
  "source_id": "copy.<owner>.<status_fn>",
  "branches": [
    { "when": "loaded && n <= 0", "text": "<源默认引导文案>", "color": "<源色>" },
    { "when": "<其它条件>", "text": "<源分支文案>", "color": "<源色>" }
  ]
}
```

（举例：某页跟图提示在 `n<=0` 时为「推上新让客户来跟图」——这是默认支实例，不是「仅该页规则」。）

#### 规则 C — 无源不渲染（**共性：自创源端没有的可见 UI**）

**共性根因**：套用项目其它页习惯（列表底栏、空态口号、角标文案等），在目标写出源 UI 树 / `copy_matrix` / `asset_inventory` / 源字面量中**不存在**的用户可见文案或控件。

**全局要求**（任意页面）：

1. 目标可见中文/控件 ⊆ 源清单 ∪ 平台强制 ∪ 已接受差异。
2. Loading / Empty / Error / Footer 文案必须对照**本页源组件实际 `Text`**；源为空/`Text("")`/透明占位 → 目标也不得写「没有更多了」等自创句。
3. 差集 `target_visible_copy − (source_copy_matrix ∪ source_literals)` 非空 → `extra-ui`，Gate C 视觉不通过。

允许例外仅：(1) 小程序平台强制（系统导航栏、授权弹窗等）；(2) mapping 明确 `accepted-difference` 且报告可见。

## 8. 事件、手势、ref、动画与定时器

### 8.1 事件映射

| Kuikly | Taro | 等级 | 注意事项 |
|---|---|---|---|
| `click` | `onClick` | direct | 防重复点击按业务补节流 |
| `doubleClick` | 自定义时间窗口 | composed | 小程序无统一等价事件 |
| `longPress` | `onLongPress` | direct | 与 click 冲突需实测 |
| `touchDown` | `onTouchStart` | direct | 坐标字段重新读取 |
| `touchMove` | `onTouchMove` | direct | 注意页面滚动冲突 |
| `touchUp/touchCancel` | `onTouchEnd/onTouchCancel` | direct | 结束状态必须收口 |
| `pan` | touch 状态机/MovableView | composed | 方向锁、死区、锚点、吸附动画不可遗漏 |
| `layoutFrameDidChange` | selector query | composed | 异步测量，避免 render 内查询 |
| `appearPercentage` | IntersectionObserver | composed | observer 在卸载时 disconnect |
| `List.scroll` | `onPageScroll/onScroll` | direct | 页面滚动与 ScrollView 事件结构不同 |

### 8.2 ref 与命令式调用

| Kuikly ViewRef 用途 | Taro 目标 |
|---|---|
| 调用子组件方法 | React ref 或改为受控 props |
| 获取节点尺寸 | `Taro.createSelectorQuery().boundingClientRect()` |
| 列表滚动 | `scrollTop/scrollIntoView/Taro.pageScrollTo` |
| Input focus/text | 受控 `value/focus` props |
| Canvas 绘制 | Canvas context |
| Video 控制 | video context/受控属性 |
| 动画 | CSS class/Taro animation/状态机 |

### 8.3 动画和 timer

| Kuikly | Taro | 规则 |
|---|---|---|
| `animate(Animation.*, trigger)` | CSS transition/animation class | transform/opacity 优先 CSS |
| `animateToAttr` | Taro animation/CSS/JS 状态机 | 串行、并行和 completion 语义需重建 |
| `setTimeout` | `setTimeout` | 保存 handle，卸载时 clear |
| `setTimeout(0)` next tick | `setTimeout(...,0)`/nextTick | 验证是否依赖布局完成 |
| lifecycle coroutine | Promise/async + abort/unmounted/requestId | JS Promise 不会自动随页面销毁取消 |

## 9. 公共方法、网络与数据模型

### 9.1 Kotlin/Kuikly 常用方法

| Kuikly/Kotlin | JS/Taro | 规则 |
|---|---|---|
| `isNullOrEmpty/isNullOrBlank` | `!value` 或显式 trim | 数字 0 与字符串空值分开 |
| `orEmpty()` | `value || ''`/`[]` | 根据类型选择 |
| `let/run/apply/also` | 局部变量、helper、对象字面量 | 不为保持语法形状制造无意义 helper |
| `map/filter/flatMap` | JS 同名数组方法 | nullable 集合先标准化 |
| `distinctBy` | Map/Set 去重 helper | 保留原顺序和 key 语义 |
| `groupBy` | reduce/项目 helper | 输出对象或数组要适合模板 |
| `sortedBy/sortedWith` | `slice().sort()` | 避免原地修改 observable 数组 |
| `coerceAtLeast/coerceIn` | `Math.max/min` | direct |
| `String.format` | 模板字符串/项目格式化工具 | 金额和国际化优先现有工具 |
| `JSONObject/JSONArray` | JS object/array | 不保留无意义 JSON wrapper |
| `BaseJsonModel/@Serializable` | normalize + 默认值 | 不假设嵌套字段存在 |
| `async/suspend` | async/await | 错误、超时、取消和迟到响应必须处理 |
| debounce/throttle helper | 项目 helper | timer 必须可取消 |

### 9.2 网络请求

| Kuikly | 当前 Taro 工程 | 规则 |
|---|---|---|
| `getRequest().urlParams().send<T>()` | `api.get(url, params)` | 复用 `src/service/api.js` |
| `postFormRequest().bodyParams()` | `api.post(url, params)` | 确认 content-type |
| `postRequest().json/bodyParams()` | `api.postJson(url, params)` | 对照现有 API wrapper |
| `NetworkModule.httpRequest` | 项目 api 或必要的底层能力 | 不默认改用 `Taro.request` |
| `ApiPaths.kt` | `src/utils/url/*-url.js` | 优先复用已有 URL 常量 |
| `response.success` | 网络层 Promise 结果 | 与业务 errcode 分开 |
| `data.success/errcode` | response data 业务状态 | 每个分支必须结束 loading |

请求迁移必须记录：method、URL、query/body、header/token、返回路径、业务成功条件、错误提示、分页游标、去重、超时、鉴权、取消和埋点。

### 9.3 项目公共工具与适配层

| Kuikly/原 Kotlin 能力 | Taro/小程序候选 | 等级 | 转换要求 |
|---|---|---|---|
| `Common.kt` debounce | 项目 debounce/throttle helper | project-adapter | 保留 leading/trailing 和取消语义 |
| `Common.kt` cookie/token/UA/device | api wrapper、globalStore、system info | project-adapter | 不访问浏览器 cookie/window/navigator |
| `Client.kt` window/top-window | 页面栈、系统信息、WebView adapter | manual | 小程序没有 DOM window 层级 |
| `Container.kt` H5 容器操作 | Taro 页面生命周期/route/eventBus | manual | 先识别宿主交互的用户可见目的 |
| `File.kt` 文件选择/Blob | chooseMedia/FileSystemManager/临时文件 | manual | Blob/浏览器下载不能直接使用 |
| `JsonExtensions.kt` | JS 原生对象 + normalize | direct | 保留 opt/default/nullable 语义 |
| `Http.kt` | `src/service/api.js` | project-adapter | 复用 token、headers、错误和鉴权拦截 |
| `COS.kt` | 项目上传封装/`Taro.uploadFile` | project-adapter | 临时密钥、分片、并发、进度、取消和结果 URL |
| `WeChat.kt` H5 JS SDK | 小程序原生 API/页面分享生命周期 | manual | JS SDK config 不迁移到小程序 |
| `IM.kt/IMAdapter` | 当前 miniapp IM service/store | project-adapter | 登录、会话、listener、消息模型和注销逐项对齐 |
| `CustomImageProcessor.kt` | CDN 图片参数/SVG 处理/Canvas/样式 | composed | tint、SVG、asset scheme 和裁剪分别处理 |
| `WGEventManager`/全局事件 | 项目 eventBus/Store/页面重请求 | project-adapter | 注册与注销对称，记录事件载荷 |

### 9.4 当前工程已知复用入口

以下只提供搜索入口；仍须核对具体业务契约。完全匹配时用 `reuse`，需要转换时用 `project-adapter`。

| 能力 | 入口 | 核对重点 |
|---|---|---|
| 网络 | `src/service/api.js` | method、token/header、auth、频控、abort、response shape |
| URL | `src/utils/url/*-url.js` | 环境、path、query/body 契约 |
| 路由 | `src/utils/route_utils.js` | pagesRoute、permission、stack、params、navigation type |
| global Store | `src/store` | ownership、observable/action/computed、初始化、dispose |
| 基础公共组件 | `src/components` | props、callbacks、page assumptions |
| 跨业务组件 | `package-common/components` | 分包依赖、global side effects、包体 |
| 公共业务组件 | `package-components/components` | domain model、Store/API、cleanup |
| 外部 UI | `wego-ui` | 当前版本 API、编译/基础库兼容 |

## 10. 路由与页面通信

### 10.1 页面身份与参数

| Kuikly | Taro | 规则 |
|---|---|---|
| `@Page` pageId | `references/miniapp/page-route-map.json` + `app.jsx` route | route map 是显式合同 |
| `pagerData.params` | `$router.params` | 参数名、别名、编码、默认值逐项记录 |
| 打开页时 params | query/scene/EventChannel | 不适合 URL 的大对象不能直接塞 query |

### 10.2 导航操作

| Kuikly/业务 helper | Taro | 使用条件 |
|---|---|---|
| `RouterModule.openPage`/`wg.openPage` | 项目 `route_utils` 或 `Taro.navigateTo` | 普通非 tab 页面 |
| 替换当前页面 | `Taro.redirectTo` | 不需要保留当前页 |
| 打开 tab 页 | `Taro.switchTab` | 目标必须是 tabBar 页面 |
| 清空栈打开 | `Taro.reLaunch` | 登录态切换等明确场景 |
| `closePage/closeKuiklyPage` | `Taro.navigateBack` | 核对 delta 和返回前保存 |
| 打开 H5（`*RouterUtil.toH5*` / `toH5CommonPage` / 领域 `*RouterUtil.to*`） | 以分析产物 `routes[].destination`（`ROUTE_H5_*` 原样）+ 项目已验证 WebView 打开方式为准；先搜同业务 miniapp reuse | destination 未解析或 reuse 未打开源码 → mapping 保持 pending，禁止臆造 path |
| 打开其他小程序 | `Taro.navigateToMiniProgram` | appId、路径和平台限制需确认 |

导航映射硬规则（流程，见 `references/mapping/conversion-pitfalls.md` §14）：

1. 每个用户可点入口在 Gate B required 集内，且 `target_contract` 含 `destination` + `open_helper` + `reuse_evidence`（或书面 unsupported）。
2. Prefer 打开同业务已有实现核对契约，再 reuse/project-adapter；禁止在 pending 时手写 fallback path。
3. Gate C / 人工：对 required 导航与主弹层各抽测一条真实跳转。
4. 选用 `route_utils` 的 `navigateToPage/redirectToPage` 时，`target_contract` 必须记录其调用契约：`option.url` 是 `pagesRoute` 的 key（非完整路径），query 走第 2 个 `params`。普通第三方 H5 可走 `pagesRoute.webview`；`${getNetBaseUrl()}/static/index.html#...` 形式的内部相册 H5 必须走带小程序身份注入的 `/package-increase/pages/webview/index?encodeToken=0` 合同，禁止用普通 WebView 触发公众号 OAuth。详见 `references/miniapp/miniapp-framework.md` §11。

### 10.3 页面通信

| Kuikly | Taro 候选 | 选择顺序 |
|---|---|---|
| `NotifyModule/wgEvent` | 返回后重请求 | 服务端已保存状态时优先 |
| 一次性父子页回传 | EventChannel | 打开页与被打开页直接通信 |
| 广播事件 | 项目 eventBus | 必须对称取消 |
| 真正共享状态 | 全局 MobX Store | 不用于临时页面回传 |
| 跨会话数据 | Storage | 仅持久化需求 |
| `onReceivePagerEvent` | 生命周期/系统 API/eventBus | 按真实来源重建 |

## 11. Module、缓存与小程序能力

| Kuikly Module/能力 | Taro/小程序候选 | 等级 | 迁移要求 |
|---|---|---|---|
| `RouterModule` | route_utils/Taro 导航 | project-adapter | 参见路由矩阵 |
| `NotifyModule` | 重请求/EventChannel/eventBus/Store | composed | 订阅必须卸载 |
| `NetworkModule` | 项目 api | project-adapter | 保留 token/header/错误拦截 |
| `MemoryCacheModule` | 页面 Store/模块变量/global data | composed | 明确缓存生命周期 |
| `SharedPreferencesModule` | `Taro.set/get/removeStorage` | direct | key、序列化、版本和清理策略 |
| `CodecModule` | encode/decode、项目 crypto/helper | composed | MD5/SHA/二进制需确认库兼容 |
| `CalendarModule` | JS Date + 项目日期工具 | project-adapter | 时区、locale、格式语义 |
| `FileModule` | FileSystemManager/download/upload | manual | 临时/持久路径和配额不同 |
| `SnapshotModule` | 通常删除或重新设计 | unsupported | App 首帧快照通常无小程序等价需求 |
| `PerformanceModule` | 小程序性能 API/项目监控 | degraded | 指标口径不等价 |
| Toast | `Taro.showToast`/项目 Toast | project-adapter | icon、duration、并发覆盖 |
| Loading | `showLoading/hideLoading`/页内 loading | project-adapter | 确保所有分支 hide |
| Dialog | `showModal`/项目 Modal | project-adapter | 复杂内容使用组件 |
| ActionSheet | `showActionSheet`/项目组件 | project-adapter | 自定义项和异步操作 |
| 剪贴板 | clipboard API | direct | 成功/失败提示 |
| 选图/拍照 | 项目媒体 helper/Taro API | project-adapter | 数量、压缩、来源和隐私权限 |
| 上传 | 项目上传封装/`uploadFile` | project-adapter | token、进度、取消、并发和重试 |
| 保存相册 | 下载 + 授权 + save API | composed | 拒绝后 openSetting 和真机验证 |
| 定位 | 位置 API + 授权流程 | manual | 隐私声明、拒绝、精度和降级 |
| 扫码 | `Taro.scanCode` | direct | 类型和结果解析 |
| 蓝牙 | 微信蓝牙 API 状态机 | manual | 不能只映射一个方法调用 |
| App 分享 | `onShareAppMessage/openType=share/海报` | manual | 标题、path、image、scene、审核态 |
| custom Module/commonBridge | 项目 helper/API/插件/WebView/删除 | manual | 逐方法记录用户可见目的和平台决策 |

## 12. 资源、媒体与平台差异

| Kuikly 来源 | Taro 目标 | 规则 |
|---|---|---|
| `commonMain/assets/common` | 公共 assets 或工程已有 CDN URL | 跨分包先查现有本地文件；**无本地才** `copy-local`；已有 CDN 则复用 URL |
| `assets/<pageId>` | 页面/分包 assets | 控制分包体积；**必须**进入 asset inventory（§7.4 规则 A）；仅本地源可新增文件 |
| `ImageUri.commonAssets/pageAssets` | 拷贝到分包/`require`，或复用工程等价 CDN **URL** | **禁止**因解析失败改成 `Text`/`shortLabel`；见 §7.4 |
| HTTPS / CDN 图片 | `<Image src={url}>` | **不落盘**；域名须在小程序合法域名中；禁止下载进 `assets/` |
| base64 | 小数据 URI | 大字符串不能直接进入 JS bundle |
| `file://` | 临时文件/持久文件/下载流程 | App 沙箱路径不能复用；pageAssets 的 file URL 不能原样进小程序 |
| PAG 文件 | Lottie/视频/帧图/静态 | 需要设计资源转换决策；静态替代必须 `degraded` 书面说明 |
| 视频 | Video 支持格式/CDN | 首帧、错误、隐藏暂停、流量策略 |

`pageAssets` 与 CDN 混用同一组件时（如好友行 VIP 用 CDN、微信支付用 pageAssets），必须分别建 `source_id`，不能“同组角标一起 done”。CDN 条目标 `direct`/`reuse`+URL；本地条目标 `copy-local`/`reuse-miniapp-path`。

## 13. Taro 2 编译约束

| 风险写法 | 正确写法 | 验证 |
|---|---|---|
| render helper 中直接使用 `this.pageStore.items` | `const { items } = this.pageStore` 后在 JSX 用 `items` | `validate_taro2_render_scope.py` |
| `const store = this.pageStore; store.loading` | 解构每个 observable/computed 为独立变量 | 编译 WXML 不含 `store.*` |
| `this._faqList = list; this._faqList.map` | Store `@computed` 或解构后的局部变量 | 同脚本拒绝 `this._*`；运行无 `_xxx is not defined` |
| 嵌套 `(group.items \|\| []).map` / `[].concat(x).map` | 内层先 `const items = ...` 或拆 `renderGroup` | 同脚本 + weapp build |
| `let node = <Text/>; if (..) node = <../>` | `let node = null;` 再 if 赋 JSX | 同脚本 + weapp build |
| `.map(([key, title]) =>` | 对象数组 + `item.key` | 同脚本 |
| `render*(item)` 内 `onClick={() => foo(item.x)}` | `data-*` + dataset handler | 同脚本 §23；多入口不可跳同一 URL |
| render helper 内 list 动态 ref 捕获 item/index | 拆行组件、selector query 或主 render ref | 检查编译 chunk 的自由变量 |
| JSX `buildHeader/buildItem` 内读取或解构 `this.props/state` | 主 `render()` 解构后传入纯数据；事件使用稳定类方法 | `validate_taro2_render_scope.py`；构建不得出现 `renderBuild*` 解构告警 |
| 只验证 build | 非空 fixture 跑完整数据链 | WXML loop + 真实行组件 |

每个 `render*` 方法必须局部解构它使用的 `this.state`、`this.props` 和 Store 字段。返回 JSX 的
`build*` 方法会被 Taro 2 内部提升为 `renderBuild*`，不得在 helper 内访问这些 owner；必须从主
`render()` 传入纯数据。编译后运行 `validate_taro2_wxml_bindings.py`，确认没有 `store.*` 或
`pageStore.*`。命中上表任一行时，按 `references/mapping/conversion-pitfalls.md` §17–21
**自愈闭环**修复后再交付。

## 14. 官方 Taro 规范合规映射

官方 `spec-for-taro` 是生成代码前的硬约束层；它不替代业务映射，但会否决不符合 Taro 编译/运行模型的目标实现。

### 14.1 不允许的映射

| 源端意图 | 禁止目标 | 正确处理 |
|---|---|---|
| 任意节点测量/DOM 操作 | `document/querySelector/getBoundingClientRect` | `Taro.createSelectorQuery`/微信 selector query，挂载后异步读取 |
| 本地缓存 | `localStorage/sessionStorage` | `Taro.getStorageSync/setStorageSync` 或项目 storage helper |
| 运行时动态组件 | `<DynamicComponent />` 由变量决定 | 静态分支、显式组件表或拆子组件 |
| 同文件堆多个组件 | 页面入口内定义多个独立组件类/函数组件 | 只保留默认导出入口；复杂子树拆独立文件或 render helper |
| 浏览器事件模型 | `event.target.value`、DOM bubbling 假设 | `event.detail.value`、`event.currentTarget.dataset`、callback payload |
| 裸网络请求 | `fetch/axios/Taro.request` 直连业务 API | 项目 `@service/api`，除非明确是外部 SDK/插件要求 |
| 裸路由 | 随意 `Taro.navigateTo` | 先查 `route_utils` 和领域 helper；无 helper 才 direct |
| React/Taro 新版范式 | Hooks、Taro 3/4 API、React 18 写法 | 当前项目类组件、Taro 2.1.6 API |
| CSS Web 特性 | 浏览器全局选择器/复杂层叠/DOM 伪类依赖 | SCSS + 小程序 WXSS 支持集 + 真机验证 |
| 渲染副作用 | render 中请求/订阅/timer/setState | 生命周期/action/event 中执行并清理 |

任何命中“禁止目标”的代码，即使语法通过，也必须回退修改；若业务必须保留，应进入 `manual` 或 `unsupported`，并在 `unresolved`/报告中写明原因、差异和人工决策状态。

### 14.2 Kuikly 语义到 Taro 官方模型的桥接

| Kuikly 语义 | 官方/Taro 模型 | 项目映射准则 |
|---|---|---|
| 声明式树 | JSX → WXML | 用静态可编译结构表达；复杂动态树拆 helper/子组件 |
| 响应式变量 | React state/MobX observable → 小程序 setData | render 中解构字段，验证 WXML 绑定，不传整个 Store |
| 生命周期 | App/Page/Component lifecycle | 页面事件只放 Page；子组件 show/hide 需显式转发或事件桥 |
| 事件 | Taro 事件代理 + 小程序 detail/dataset | 保留 payload 时机，不能假设 Web DOM 对象 |
| 路由 | 小程序页面栈 API | 使用项目 route_utils 保留权限、栈深、编码和已有页面返回策略 |
| Module | Taro/微信 API 或项目封装 | 逐方法分类 direct/reuse/project-adapter/manual，禁止空桥 |
| 样式 | WXSS + pxtransform | Kuikly dp/布局语义需映射成 750 设计稿和项目 navbar/safe-area |
| 平台原生能力 | 小程序授权/原生组件/异步 API | 写完整状态机、失败分支和 cleanup，并安排真机验证 |

### 14.3 项目优先 mapping 决策表

| IR 类别 | 首选目标 | fallback | 必填证据 |
|---|---|---|---|
| params/scene | `this.$router.params` + 项目 scene/route helper | 手动 parse + encode/decode | 参数默认值、类型转换、调用入口 |
| local UI state | `this.state` | 组件私有 Store | 初始值、所有 setState 点、消费 JSX |
| 业务列表/分页 | 页面实例 Store | 页面 state + helper | datasource、key、refresh、loadMore、noMore |
| 领域请求 | `@service/api` + `utils/url` | SDK/Taro API adapter | URL、method、params、success/fail/finally |
| 领域跳转 | `route_utils` 领域 helper | `navigateToPage/redirectToPage` → Taro API | route、query、权限、栈策略 |
| 公共 UI | 当前分包/公共组件/wego-ui | Taro 基础组件组合 | props/default/callback/side effect/分包可引用性 |
| 分享 | 页面 `onShareAppMessage` + `openType='share'` | 项目分享组件/海报流程 | menu/button 来源、path、image、埋点 |
| 媒体/Canvas | 项目封装 | Taro/微信 API | context、权限、文件、隐藏/销毁释放 |
| 全局事件 | 项目 eventBus/global Store | EventChannel/返回后重请求 | 注册与注销、late write guard |

### 14.4 生成前合规校验

进入代码生成或最终代码补丁前，mapping 清单必须额外通过：

1. 每个目标 API/组件在 Taro 2.1.6 或当前工程中存在；不是只在新版文档存在。
2. 每个基础组件 import/export 正确，默认导出与页面/组件入口一致。
3. 页面入口只默认导出一个 Page/Component；每个 render helper 的字段来源都能被 Taro 2 编译器追踪。
4. 每个路线目标已能映射到 `app.jsx` 或待注册分包路径。
5. 每个复用组件的 public contract 已由实现和调用方证明。
6. 每个微信能力有失败/拒绝/取消/隐藏/销毁分支。
7. 每个没有处置的 unresolved/manual/unsupported 都阻止“完整迁移完成”的结论；已有书面说明并由用户/业务接受的差异不计为转换不准确，但必须出现在报告中。

## 15. 转换清单与完成门禁

### 15.0 Preserve 组件的边界继承

大页应以“页面直接责任 + preserve 组件边界合同”规划，而不是把公共组件内部每个
helper/createAttr/局部 state 重复映射到页面文件。边界合同至少包含：

| 字段 | 要求 |
|---|---|
| `planned_target` | 独立目标组件或经核验的复用组件 |
| `props` | Attr 名称、类型、默认值、受控/只读语义 |
| `events` | 回调 payload、时机、顺序和关闭/返回语义 |
| `state_owner` | 页面、组件或共享 Store 的明确所有权 |
| `lifecycle` | mount/show/hide/unmount 与 cleanup |
| `visual_scope` | UI 节点、视觉 source IDs、资产和文案分支 |
| `interaction_scope` | interaction IDs、手势族和弹层/导航形态 |
| `child_components` | preserve 子边界或明确内联节点 |
| `covered_source_ids` | 被该合同继承的全部内部 source IDs |

内部条目保留 `source_id/source_evidence`，并用 `covered_by_boundary` 引用边界。若内部
能力跨越边界、改变页面路由/全局状态/平台能力，必须提升为页面直接 mapping。Gate C
仍逐项核对所有 source IDs。
资产是边界压缩的例外：可继续 `covered_by_boundary`，但自身必须保留原子资产合同
`source_ref/asset_kind/mapping_strategy`；这不创建额外实现任务，只让 Gate B/C 能独立核验文件或 URL。

ViewModel/Model/Helper/Repository 可使用 owner contract，最少声明
`planned_target/public_api/state/requests/effects/consumers/error_settle/covered_source_ids`。
它只可继承 `state/method/computed/request/effect/cleanup/handle/list`；参数、生命周期、
事件、路由和平台能力仍逐项映射。

没有独立 ComposeView 的密集视觉 owner 可使用 visual contract，声明
`planned_target/nodes/constraints/assets/copy_branches/conditions/covered_source_ids`。
所有原始视觉、资源和文案 ID 继续进入 Gate C 静态矩阵，不能用区域合同替代像素/分支证据。

### 15.0 可维护性注释映射

最终 Taro 页面/组件不能只保证运行，还必须让后续维护者不重新打开 Kotlin 源码也能理解关键职责：

- 文件顶部注明 Kuikly 来源、目标职责和主要适配边界；
- 生命周期方法说明初始化、同步、重复触发和清理责任；
- 业务 action、请求及 settle 方法说明触发条件、状态写入和异常收口；
- 事件 handler 说明冒泡隔离、回调 payload、触发顺序等非直观契约；
- normalizer/adapter、imperative ref、复杂 `render*` helper 说明源端映射和目标限制；
- 平台差异、accepted difference、Taro 2/WXML workaround 必须就地注明原因。

注释应解释“为什么、何时、归谁负责、与 Kuikly 哪个契约对应”，禁止逐行翻译代码或用注释掩盖未实现逻辑。上述对象缺少维护性注释时，mapping 状态不得标记为完成。

### 15.1 转换前必须建立的映射清单

| 类别 | 必须盘点 |
|---|---|
| identity | source path、pageId、class、feature、目标分包/route |
| lifecycle | 页面和所有自定义组件生命周期 |
| params | 普通 query、别名、scene、编码和默认值 |
| state | observable、collection、computed、ViewModel、共享范围 |
| data-shape | 动态一级区域的数据源形态、normalization、empty/populated；仅命中时补 array-like、serialized-json/malformed |
| components | 全部内置/WG/ComposeView/native view |
| UI | 根布局、分区、条件、列表、弹层、状态视图 |
| events | click、input、scroll、gesture、visibility、ref |
| methods | helper、格式化、异步、timer、debounce |
| network | URL、method、params、response、error、timeout、auth |
| routes | 打开、关闭、回传、H5、tab、小程序间跳转 |
| adapter-class | 弹层 kind/anchor/placement 与 WebView destination kind/identity strategy；只为命中能力建立 |
| modules | bridge、storage、file、media、permission、share |
| assets | image、font、PAG/APNG、video、file/CDN；含 `asset_inventory`（cdn/page_assets/iconfont/pag 分类） |
| copy | `copy_matrix` 全分支可见文案（含默认支、颜色、附属 UI） |
| verification | lint、实际 build、非空 JS/WXML、非空 fixture、真实 route 首屏、DevTools、device |
| execution | target lifecycle/action/request/state/computed/UI/cleanup links |
| taro_spec | Taro 2 API/组件存在性、编译器可追踪性、事件模型、平台差异 |
| visual_fidelity | §7.4 三硬规则：Asset Inventory / Copy Matrix / 无源不渲染 |

### 15.2 完成门禁

只有满足以下全部条件才能标记完整迁移：

1. `coverage.truncated=false`，业务符号已解析或明确分类。
2. 每个源对象都有 `direct/reuse/composed/project-adapter/degraded/manual/unsupported` 唯一等级、具体目标、目标契约、执行关系、状态和验证结果。
3. 所有 `manual/unsupported/degraded` 项已有书面决策。
4. 页面参数、生命周期、状态、请求、组件、路由和 Module 没有遗漏。
5. loading/content/empty/error/pagination/retry 全部可达且收口。
6. 每个 listener、eventBus、reaction、timer 和请求都有 teardown。
7. lint、相关 Taro weapp 实际 build、结构检查和 Taro 2 render 检查通过；编译页面 `index.js/index.wxml` 存在且非空。
8. 列表用非空真实数据或脱敏 fixture 渲染至少一行。
9. 编译 WXML 不包含整个 Store 对象绑定。
10. 需要微信环境的分享、权限、媒体、Canvas 和层级问题已在 DevTools/真机验证或明确标记待验。
11. 所有 `reuse` 项均打开过目标实现和代表性调用方，不存在仅凭名称/路径判定复用。
12. 每个使用的 JSX `render*` helper 在编译 WXML 中同时存在模板声明与调用，不存在运行时空白区域。
13. 已在 DevTools 或可用小程序运行环境打开真实 route，确认页面根节点挂载、首屏至少一个预期 UI 分支可见、控制台无未捕获异常或 `_createData` 自由变量。
14. 首屏请求的成功、业务失败、网络失败、鉴权和超时均能离开 loading；无法执行 runtime/no-white-screen 验证时状态必须是 pending，不能标记完整迁移。
15. 已按 `references/validation/conversion-audit.md` 更新工作区机器证据并在目标目录生成唯一中文 `conversion-report.md`；报告包含能力数量、差异、构建/WXML检查、功能/视觉准确度、低于80分或待验证原因和交付门禁；未实现、部分实现、未接受契约差异、失败检查及关键待验证项均已清零。
16. 官方 Taro 规范合规检查通过：无浏览器 DOM/BOM、无 Taro 3/4 API、无裸网络/裸路由误用、无动态组件名、无 render 副作用，事件和表单值读取符合小程序模型。
17. 维护性注释门禁通过：文件级来源说明存在，生命周期、业务 action、请求收口、事件时序、adapter/normalizer、imperative ref、复杂 render helper 和平台兼容代码均有职责或约束注释；不存在只复述语法的噪声注释。
18. **视觉保真 §7.4**：`asset_inventory` 中每个 pageAssets/CDN/iconfont/pag 均有非 Text 降级目标（或书面 degraded）；**CDN 目标为 URL 且未落盘，仅本地源可 copy-local**；`copy_matrix` 每支含默认态已实现；目标无未接受的 `extra-ui`（如无源「没有更多了」）。
19. 交互合同门禁通过：每个 required 用户入口均有完整 trigger、guard、有序 action、结束分支、可见结果、导航/回传语义、目标证据和运行 case；能力点 mapping 齐全但行为链断裂仍判失败。
20. 动态一级区域在 empty/populated 及实际命中的 array-like/serialized-json/malformed 场景下保持源码可见性；弹层与 WebView 已按能力族选择 adapter，未用“能弹/能跳”替代形态和身份等价。

### 15.3 自定义组件处理流程

任何未知 PascalCase 组件都按以下顺序处理：

1. 定位扩展 builder 和真实 ComposeView/DeclarativeBaseView。
2. 读取 Attr、Event、observable、生命周期、body、ref 方法和 Module。
3. 搜索小程序同名、同业务或同视觉组件。
4. 填写映射等级和目标。
5. 没有直接目标时拆成基础组件或平台适配。
6. 未完成上述步骤前保留在 `unresolved_components`，不得自动宣称完成。
