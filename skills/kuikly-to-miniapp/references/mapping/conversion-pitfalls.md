# 转换避坑记录

## 章节路由

实现前始终读取“回写规范”、§6、§9、§10；其余按能力和诊断读取：

- render/循环/条件/组件函数调用/白屏：§1、§7–8、§17–21、§23、§29、§41.2–41.3、§43.1。
- 组件/slot/跨分包/样式作用域：§2–3、§16、§27、末尾“页面 SCSS”。
- icon/图片/文案/几何/截图：§5、§11–13、§24、§26、§28、§32、§34。
- request/MobX/loading：§14.3、§15、§31；路由：§4、§14.1、§35。
- DTO/Swiper：§25；弹层/交互形态：§14.2、§33。

完整选择规则见 [`../workflow/staged-reading.md`](../workflow/staged-reading.md)。命中错误标题
关键词时读取完整条目和关联 validator，不得只复制修复片段。

本文记录 Kuikly → Taro 2 转换过程中已经踩过、容易复发、或可能“构建通过但运行失败”的问题。它不是交付前总校验规范；交付前检查顺序见 `references/validation/delivery-validation.md`。

使用方式：

1. 写最终代码前读取本文，检查是否命中已知坑。
2. 遇到新的转换报错、白屏、编译异常、运行异常、组件不渲染、状态不刷新、路由/导入、**视觉文案或多出来的 UI** 时，把“现象、原因、错误写法、正确写法、校验方式”补到本文。
3. 若某个坑可以脚本化检查，再同步增强对应 validator；若只是人工经验，也要留下可搜索关键词。

## 回写规范（后续所有问题一律记成共性）

### Gate B 大页规划膨胀与空壳合同

- 症状：递归大页产生上千 mapping、数十到上百份空交互合同；为过门禁批量填写
  `direct`、`none` 或泛化文案，最终 UI/交互准确率下降。
- 正确写法：草稿只用 `pending-classification`；preserve 组件用完整边界合同继承内部
  source IDs；同节点 touch/click/longPress 可组成 gesture family；草稿附源码窗口但
  必须经 `source_review.status=reviewed`；有图片/文本却缺 asset/copy 清单时 Gate A 停止。
- 禁止：删除内部 source IDs、用边界继承隐藏跨边界路由/全局状态/平台能力、把不同
  可见结果或弹层形态合成一条交互。

**禁止**把某页验收句直接升成 Skill 全局产品规则（如「好友搜索后必须显示 Header」「某页必须有某某文案」）。

每次回写必须：

| 步骤 | 要求 |
|---|---|
| 1. 抽象共性 | 写成「漏了源码条件 / 自创源没有的东西 / 合同空时臆造」这类**跨页**断点 |
| 2. 挂硬规则 | 能归入 `references/mapping/mapping-rules.md` §7.4 A/B/C、交互合同、导航合同的，改对应专章；pitfalls 只保留流程说明 |
| 3. 举例可点名页面 | 「现象」里可用具体文案作例子，标题与根因必须是共性 |
| 4. 模板字段 | 现象 / 共性根因 / 流水线断点 / 错误写法 / 正确写法 / 校验 / 关联专章 |

与视觉相关的两条全局硬规则（任意页）：

- **规则 B**：条件文案必须抄全源分支（含默认支）——共性是「漏源码条件」。
- **规则 C**：源端没有的可见 UI 不得自创——共性是「加了原本没有的东西」。

详见 `references/mapping/mapping-rules.md` §7.4。

## Taro 2 descriptor 分支提前返回被提升为全局条件

- 现象：源码先判断 `content.type`，分支内部再按字段提前返回空节点；构建成功，但 WXML 把内部条件放到后续类型分支之前，导致其他 descriptor 被渲染为空。
- 原因：Taro 2 对 `render*` 中嵌套 `if + return` 的条件链扁平化不保留外层类型守卫。
- 错误写法：`if (content.type === TYPE) { if (!content.visible) return <View />; return <Content />; }`。
- 正确写法：先用完整组合条件 `if (content.type === TYPE && !content.visible) return <View />;`，再用独立类型条件返回内容。
- 校验方式：构建后检查对应 template 的 `wx:if/wx:elif` 顺序，确认字段条件包含类型守卫，并运行 WXML validator。

## 1. Taro 2 render 编译器作用域坑

Taro 2 rewrites class `render*` methods into `_createData` helpers. Instance-field reads that are valid JavaScript can compile into a free identifier and fail only when MobX first evaluates the observer.

### Required pattern

Destructure `state`, `props`, and every render-used Store value before using them in any method whose name starts with `render`:

```jsx
renderList = () => {
    const { items } = this.pageStore;
    const { activeId } = this.state;
    const { compact } = this.props;
    return items.map((item) => (
        <Row active={activeId === item.id} compact={compact} />
    ));
};
```

Do not use these fields directly inside render helpers:

```jsx
renderList = () => this.pageStore.items.map(...);
```

The unsafe form can produce compiled output such as `pageStore: pageStore` without declaring `pageStore`, causing `ReferenceError: pageStore is not defined` inside `_createData`.

Also do **not** re-access `this.props` / `this.state` inside nested callbacks of a `render*` helper, even if you already destructured once. WeChat / Taro 2 will warn:

> 在形如以 render 开头的 renderPages() 类函数中，请先把 this.props 解构出来才进行使用。

`validate_taro2_render_scope.py` 命中直接成员读取时，监督器必须先运行
`fix_taro2_render_scope.py`，把可证明安全的
`this.props.foo`、`this.state.foo`、`this.pageStore.foo` 提升为 helper 顶部解构，
然后自动重跑 validator 和流水线。变量冲突、写操作、计算属性或其他结构性坑不得
正则猜改，保留为 Codex repair task。

更稳妥的写法：在主 `render()` 里解构，再把字段作为参数传给 `render*`（helper 内完全不要出现 `this.props`）：

```jsx
renderPages(pages, onItemClick, onChange) {
    const list = pages || [];
    return (
        <Swiper onChange={(event) => {
            onChange && onChange(event.detail.current);
        }}>
            {list.map((page) => (
                <SwiperItem key={page.key}>
                    <TodoPageItems page={page} onItemClick={onItemClick} />
                </SwiperItem>
            ))}
        </Swiper>
    );
}

render() {
    const { pages, onItemClick, onChange } = this.props;
    return this.renderPages(pages, onItemClick, onChange);
}
```

仅在 helper 顶部解构、回调里再用局部变量，有时仍会被静态分析误报；参数传入可彻底消掉该提示。

返回 JSX 的 `buildHeader/buildItem` 也不能绕开这条规则：Taro 2 会把它们内部提升为
`renderBuildHeader/renderBuildItem`。已在 helper 顶部写 `const {...} = this.props` 仍可能输出同一
告警；正确方式是主 `render()` 解构并把纯数据参数传入 build helper，事件继续绑定稳定类方法。
`validate_taro2_render_scope.py` 必须扫描 `render*` 与 `build*`，`targeted_taro_build.py` 必须把
“请先把 this.props 解构出来”告警升级为失败，即使 Taro 进程退出码为 0。

Do not replace it with `const store = this.pageStore` and then bind `store.loading`, `store.items`, or other Store members in JSX. Taro 2 can emit the whole Store as one WXML data field. Because its object reference stays stable, a later MobX update can rerun the Reaction without sending changed nested values through `setData`; WXML then keeps the initial value, commonly leaving a list page on its loading skeleton forever. Destructure observable/computed values so the compiler emits independent primitives and arrays. Destructure action functions too when a JSX callback needs them.

Do not declare JSX `ref` callbacks inside nested `renderFoo` helpers, especially inside list loops. Taro 2 can hoist the ref registration into the page `_createData` method while leaving helper parameters such as `item`, `index`, or `prefix` behind as undeclared identifiers. Move the ref to the main `render`, isolate the row as a child component, replace it with `Taro.createSelectorQuery`, or remove it when unused.

Every class helper whose name starts with `render` must return JSX on every branch. Use `<View />` for an intentionally empty branch instead of `null`. Conversely, do not rename a JSX helper to `buildFoo` or another ordinary method name merely to bypass this check: Taro 2 can then serialize the returned JSX as an ordinary expression and emit text placeholders instead of `<template is="renderFoo">`, producing a successful build with blank runtime sections.

`buildIcon/renderIcon` 这类会被同一组件多次调用的 JSX helper 也不得混用 `return null` 与 JSX。
Taro 2 会把它提升为共享 template；空调用的 `data` 可能为 `null`，但模板中的 `wx:else`
仍生成空图标/零宽宿主，导致相邻文字重叠或左右 padding 失真。条件图标应在主 `render()` 中
以稳定的左右 JSX 节点分别表达，编译后不得再出现对应 `renderBuildIcon` template。

For nested loops, each inner `.map` source must be a variable or member expression. Assign compound expressions such as `(card.values || [])` to a local `values` variable first, and define constant option arrays outside the component. When a `render*` helper dispatches JSX by source type, prefer sequential `if` returns. Taro 2 applies extra structural rules to JSX inside `switch` cases that ordinary Babel and ESLint do not enforce.

When a conditional `render*` helper returns a mapped collection, wrap the collection in a stable JSX container. Do not return `list.map(...)` directly after an empty-branch return. Taro 2 may attach `wx:else` to the first repeated node, producing one tag with both `wx:for` and `wx:else`; WeChat then rejects the WXML because the conditional sibling relationship is lost.

## Validation

Before the final build, run `scripts/validate_pre_delivery.py` for syntax, local import/export contracts, routes, and default-export-only Taro component entries. This catches component entries that Taro 2 references through `usingComponents` but silently fails to transform when the entry mixes component and helper exports.

Run `scripts/validate_taro2_render_scope.py` before building. `validate_output.sh` runs both pre-delivery and render checks automatically for the converted page directory and rejects whole-Store aliases.

After a successful Taro build, run `scripts/validate_taro2_wxml_bindings.py <compiled-page-or-component.wxml>`. It rejects empty WXML, `store.*` or `pageStore.*` bindings, nodes combining `wx:for` with `wx:else/wx:elif`, and `render*` templates declared without an invocation. Also inspect the emitted JS when needed: every returned identifier in the affected `_create*Data` function must have a local declaration, and `pushRefs` blocks must not contain loop variables hoisted out of scope. `validate_output.sh` requires non-empty compiled page `index.js/index.wxml`, recursively follows `usingComponents`, requires every local component JS/JSON/WXML, and applies the WXML check to all reachable WXML files.

Also open the compiled child-component WXML. Each JSX helper used by the main template must appear both as `<template name="renderFoo">` and as `<template is="renderFoo" ...>`. A template declaration without a corresponding invocation is a build-success/runtime-blank failure and must block completion.

For list pages, validate the non-empty branch with a real response or sanitized fixture. Check all four stages separately:

1. The response array path contains items.
2. Normalization preserves the stable ID and display fields.
3. Computed grouping returns at least one group containing at least one row.
4. The emitted WXML loop receives the generated loop array and the row component renders.

A successful build or a visible empty state does not prove the list branch works. Finally open the real route in WeChat DevTools or another available miniapp runtime. Confirm the page root mounts, an intentional initial UI branch is visible, loading settles, and the console has no uncaught exception or `_createData` free identifier. If this runtime check cannot be performed, keep `runtime_no_white_screen` pending and do not claim the conversion complete.

## 2. 新问题记录模板

## 2. Taro 2 slot/children 被错误编译进 WXML 属性

- 现象：微信开发者工具报 `[ WXML 文件编译错误] Bad attr class with message: unexpected token <`。
- 报错/日志关键词：`class="{{<slot />}}"`、`unexpected token <`、`./package-common/components/*/index.wxml`。
- 触发条件：Taro 自定义组件在 `render*` helper 的 JSX 属性里直接或间接使用 `this.props.children` / `children` / slot，例如把它作为 `className={classNames(..., children && 'xxx')}` 的条件。
- 根因：Taro 2 会把组件 `children` 转成小程序 `<slot />`；当 slot 表达式参与 WXML 属性计算时，编译器可能把 `<slot />` 字面量写入属性值，生成非法 WXML，例如 `class="{{<slot />}}"`。
- 错误写法：

```jsx
renderContent = () => {
    const { children } = this.props;
    return (
        <View className={classNames('content', children && 'content--with-slot')}>
            {children}
        </View>
    );
};
```

- 正确写法：slot/children 只作为子节点渲染；任何样式、显示条件、布局分支使用显式布尔 prop 或普通数据字段传入。

```jsx
renderContent = () => {
    const { children, customAreaVisible } = this.props;
    return (
        <View className={classNames('content', customAreaVisible && 'content--with-slot')}>
            {children}
        </View>
    );
};
```

- 迁移要求：当 Kuikly `cusArea` 映射为 Taro `children` 时，同时提供 `customAreaVisible`、`hasCustomArea` 或业务等价布尔值；不要在 `className`、`style`、`wx:if` 对应 JSX 条件中直接判断 `children`。
- 可自动校验：构建后运行 `scripts/validate_taro2_wxml_bindings.py <compiled.wxml>`，必须拒绝任意属性值中出现 `<slot />`；源码侧人工搜索 `children &&`、`this.props.children &&`、`className={...children...}`。
- 人工验证：打开编译后的组件 WXML，确认 `<slot />` 只作为节点出现，不出现在 `class`、`style`、`wx:if`、`wx:elif` 等属性表达式中。
- 关联文件/脚本：`scripts/validate_taro2_wxml_bindings.py`、`references/validation/delivery-validation.md`、`references/mapping/conversion-pitfalls.md`。

## 3. Foundation 组件被凭经验重画导致明显视觉失真

- 现象：构建、WXML 和路由检查全部通过，但 Demo 中搜索框出现胶囊圆角、垂直基线错位、间距翻倍或图标形状明显不同；用户一眼即可看出与 Kuikly 不一致。
- 报错/日志关键词：通常没有运行报错；代码差异常表现为 `height 36 -> 32`、`borderRadius 6 -> 16`、`alignItems(CENTER) -> margin`、项目 Icon 被 Unicode 字符替代。
- 触发条件：只分析调用方 ComposeView，没有递归读取其 Foundation/WG 子组件；或将完整视觉实现压缩成一个宽泛 `style.*` mapping，并把所有差异推迟到截图验证。
- 根因：根据常见 Web/小程序样式“重画”组件，而不是从 Kuikly 常量、父级对齐责任和子组件样式建立视觉约束矩阵。构建工具不检查视觉语义，因此错误不会自动暴露。
- 错误写法：看到 `Search { flex(1f) }` 后自行实现 `height:32px; border-radius:16px; margin:6px 0`，却没有继续读取 `SearchConstants.SEARCH_HEIGHT`、`BORDER_RADIUS` 和 `applyContainerStyling`。
- 正确写法：递归展开被调用组件，逐项记录 `节点 + 属性 + 源值/表达式 + 条件 + 证据位置`；父级 `alignItems/justifyContent` 必须在对应目标父级实现。项目已有同名 iconfont/组件时优先复用，不得用 Unicode 临时代替后宣称视觉完成。
- 可自动校验：审计报告必须有独立 `layout.*`/`style.*` 项，明确数值不一致且无换算依据时判 `partial`/`contract-mismatch`；后续可由视觉约束矩阵校验器比较源常量与目标 SCSS。
- 人工验证：至少使用默认、左右区域不对称、搜索带操作按钮、长标题、44/64 高度五类 fixture；在相同视口并排查看 Kuikly 与 DevTools 截图，检查外框、基线、边距、圆角和图标。
- 关联文件/脚本：`references/kuikly/source-analysis-rules.md`、`references/mapping/mapping-rules.md`、`references/validation/conversion-audit.md`、`references/validation/delivery-validation.md`。

## 4. `register_route.py` 处理单行 pages 数组时漏逗号

- 现象：脚本提示路由注册成功，但 `app.jsx` 生成相邻 route 字符串之间没有逗号或重复 `pages:` 键，随后 Babel/构建报数组语法错误。
- 报错/日志关键词：`Registered`、`Unexpected string`、相邻两个 route 字符串之间没有逗号、重复 `pages:`。
- 触发条件：目标分包的 `pages` 使用单行数组，且脚本按多行列表插入新 route。
- 根因：插入逻辑假定已有最后一项独占一行，未正确识别单行数组的右方括号和对象中的 `pages` 边界。
- 错误写法：在 `['pages/empty/index']` 附近直接插入新的 `pages:` 片段。
- 正确写法：生成 `['pages/empty/index', 'pages/new/index']`，或先把数组规范化为每项带逗号的多行格式再插入。
- 可自动校验：注册后立即运行 `validate_pre_delivery.py --route ...`，并用项目 Babel parser 解析 `src/app.jsx`。
- 人工验证：打开目标 `subPackages` 条目，确认 route 位于正确 root、仅有一个 `pages` 键、字符串之间有逗号且数组括号配对。
- 关联文件/脚本：`scripts/register_route.py`、`scripts/validate_pre_delivery.py`、`src/app.jsx`。

## 5. Kuikly iconfont Unicode 被当成普通文本透传

- 现象：Kuikly 中正常显示的图标迁移到 Taro 后显示为 `\\ue65e` 等字母，或显示为空框，而不是预期的三点、返回、勾选等图标。
- 报错/日志关键词：通常无编译错误；页面出现 `\\ue...`、Unicode 私有区字符或方框；源端可见 `IconUnicodeManager.getIcon(...)`、`WGFont.iconFont(...)`。
- 触发条件：Kuikly 将图标名映射为私有区 Unicode 字符并指定自定义字体，而 Taro 直接把接口/JSON 中的 `"\\ue65e"` 当作普通字符串渲染，或只迁移字符却没有核对小程序项目的 iconfont 字体与 class 映射。
- 根因：Kotlin 源码字面量 `"\ue65e"` 会在编译期成为单个 Unicode 字符；但运行时 JSON/props 中的六字符文本 `"\\ue65e"` 不会被 JavaScript 二次解码。并且相同码位只有配合正确版本的 `wego-iconfont-s` 字体才具有源端图形语义。
- 错误写法：

```jsx
<Text className='icon-font'>{iconUri}</Text>
```

- 正确写法：先解析 Kuikly 的 `IconUnicodeManager` 图标名/码位，核对目标 `iconfont.scss`；静态图标优先在生成代码中直接映射为 `wego-iconfont-s icon-sandian`。需要保留动态 glyph 入参的通用组件仅实现 `\\uXXXX` 到单字符的通用归一化，并使用已核对的目标字体；不得把本次样例命中的少量图标对照表硬编码进组件。图片 URI 仍走 Image 分支。
- 转换要求：收集 `IconUnicodeManager.getIcon(key)`、直接 `"\\uXXXX"`、接口传入图标字段和 `WGFont.iconFont`；为每个可达图标记录 `源 key/码位 → 目标 class/资源`。不得因为字符已出现在 JSX 中就判定图标迁移完成。
- 可自动校验：搜索目标 JSX/fixture 中的 `\\\\u[eE][0-9a-fA-F]{4}` 字面文本，并检查对应组件是否有解码/映射层；对已知码位核对 `src/assets/styles/iconfont.scss` 的 `.icon-*:before content`。
- 人工验证：在微信开发者工具中逐个打开包含图标的状态，确认没有 `\\ue...` 文本、方框或错误图形，并与 Kuikly 同一图标对照。
- 关联文件/脚本：`IconUnicodeManager.kt`、`WGFont.kt`、目标工程 `iconfont.scss`、`references/kuikly/source-collection-rules.md`、`references/mapping/mapping-rules.md`。

## 6. 空 source-analysis 被 mapping 反向补造成“全量覆盖”

- 现象：报告显示“发现 N 项、映射 N 项、实现 N 项、缺失 0”，但源码中的公开字段、事件、调用方时序和视觉约束大量没有条目。
- 触发条件：`source-analysis.json` 的 params/state/events/UI 等集合为空或被过度合并，却被人工标为 `complete`；审计器又用 mapping entries 补充 source inventory。
- 根因：数据流方向错误。Mapping 应覆盖 Analyzer 已确认的源事实，不能反向创造源事实；否则遗漏项不会进入比较集合。
- 错误做法：为通过门禁另建空数组的 `source-analysis-final.json`，设置 `truncated=false`，再手写少量宽泛 mapping 并标记 `implemented`。
- 正确做法：审计器拒绝空能力清单；组件必须有逐字段 Attr/param、事件、UI/视觉约束和执行边。Source inventory 只来自 source analysis，mapping 不能补造源功能。
- 自动校验：`finalize_conversion_report.py --strict` 的内部审计要求 `analysis_status=complete`、显式 `coverage.truncated=false`、非空源对象；组件缺少 params/events/UI 或执行边时在 source-analysis 层失败。
- 人工验证：检查 discovered 数量来自 source-analysis，而不是 mapping 数量；抽查每个公开 Attr/Event 和每个可独立失败的视觉表达式都有独立 `source_id`。
- 关联文件/脚本：`scripts/finalize_conversion_report.py`、`references/kuikly/source-analysis-rules.md`、`references/validation/conversion-audit.md`。

## 7. Taro 2 含 slot 的多层三元分支被折叠

- 现象：构建成功，但组件 WXML 中 `iconFont` 和默认图片分支消失，非减号分支全部变成 `<slot />`。
- 触发条件：`render*` 中以 `number ? A : iconFont ? B : children ? slot : D` 组合 slot 与多层 JSX 三元表达式。
- 根因：Taro 2 对 children/slot 和嵌套 JSX 条件的模板提升不能保持完整分支顺序。
- 错误写法：在一个嵌套三元链中同时返回 Text、Image、children 和默认 Image。
- 正确写法：为每种互斥模式写带完整守卫的独立 `&&` JSX 块；slot 只作为子节点，样式和条件使用显式布尔 prop。
- 可自动校验：构建后核对每个源模式在 WXML 中都有对应 `wx:if` 和节点，不能只检查模板非空。
- 人工验证：逐一打开 number、minus、iconFont、custom slot、default 五种状态。
- 关联文件/脚本：`validate_taro2_wxml_bindings.py`、`references/validation/delivery-validation.md`。

## 8. render helper 的 JSX 参数被序列化为文本

- 现象：构建成功，helper template 内出现 `{{component}}`，调用方传入的自定义组件没有形成 WXML 节点。
- 触发条件：调用 `renderRow(label, <CustomComponent />)`，并在 helper 中输出 `{component}`。
- 根因：Taro 2 不能把运行时 JSX 参数当成可静态展开的小程序模板节点。
- 错误写法：用普通参数在 `render*` helper 间传递任意 JSX。
- 正确写法：内联静态 JSX、拆成真实子组件，或让 helper 根据普通数据用静态分支选择已知节点。
- 可自动校验：构建后拒绝 helper template 中用于承载 JSX 的裸 `{{component}}`/`{{content}}` 表达式。
- 人工验证：检查 `usingComponents` 对应节点实际出现在页面 WXML，而非仅存在 JSON 引用。
- 关联文件/脚本：`validate_taro2_wxml_bindings.py`、`references/validation/delivery-validation.md`。

## 8.1 Taro 2 JSX 临时变量被序列化进 WXML 条件属性

- 现象：Taro 构建退出码为 0，但微信开发者工具报 `Bad attr wx:if`、`unexpected {`；生成文件出现
  `wx:if="{{<block>...</block>}}"`，整个分包无法编译，相关页面白屏。
- 流水线断点：实现兜底 | 编译 WXML 属性语法校验。
- 报错/日志关键词：`Bad attr wx:if`、`unexpected {`、`wx:if="{{<block`、`wx:if="{{<view`。
- 共性根因：`render*` helper 先把 JSX 赋给临时变量，再以该变量参与三元、逻辑与或或存在性条件；
  Taro 2 把 JSX 临时值展开成 WXML 节点后，又错误地把节点文本写进 `wx:if/wx:elif` 属性。
- 错误写法：`let content = null; if (kind === A) content = <A />; return content ? <View>{content}</View> : null;`。
- 正确写法：每个互斥条件直接 `return <View><A /></View>`，其他分支继续顺序判断，未知分支返回
  稳定空 JSX；不要让 JSX 值本身参与条件判断。
- 可自动校验：构建后 `validate_taro2_wxml_bindings.py` 拒绝任意属性值中的 WXML/HTML 标签，
  不能只检查 `<slot />`；隔离构建和全工程构建后都检查实际生成文件。
- 人工验证：微信开发者工具重新编译，确认相关分包无 WXML 编译错误并能进入页面。
- 关联文件/脚本：`validate_taro2_wxml_bindings.py`、本文件 §1、§19、§21、
  `references/validation/delivery-validation.md`。

## 9. 脏源/空映射仍继续生成业务代码

- 现象：`source-analysis` 仍是 `incomplete-source`/`truncated=true`，或 `mapping_inventory` 只是空分类桶，却已写出页面 JSX/Store；最终没有 `conversion-report.md`，或审计时才发现无法评分。
- 报错/日志关键词：`truncated=true`、`analysis_status=incomplete-source`、`mapping_inventory missing source_id`、`No mapping entries`、缺少 `conversion-report.md`。
- 触发条件：把脚手架生成或大模型直写代码当成完整转换；跳过 `enforce_generation_gates.py`；会话结束未跑 `finalize_conversion_report.py`。
- 根因：没有把“源事实是否干净、映射是否覆盖、验收文档是否落盘”做成可执行硬门禁，只靠模型自觉。
- 错误写法：`prepare_conversion` 后直接 `generate_miniapp_page` / 手写业务代码；或只跑 build 不跑审计落盘。
- 正确写法：
  1. 大页先 `refine_source_analysis.py`，再 `enforce_generation_gates.py --stage analyze --use-refined`；
  2. `draft_mapping_from_analysis.py` 后填完 **required + supporting** `source_id` 的 mapping；
  3. `enforce_generation_gates.py --stage generate --use-refined` 通过后再迁移；
  4. 实现后 `sync_mapping_evidence.py`；Gate C 前 `adversarial_gap_check.py`；
  5. 会话结束强制 `finalize_conversion_report.py`（失败也要有中文 md）。
- 可自动校验：`refine_source_analysis.py`、`enforce_generation_gates.py`、`adversarial_gap_check.py`、`finalize_conversion_report.py`；目标目录必须存在 `conversion-report.md`。
- 人工验证：打开 `generation-gates.json`、`adversarial-gap.md` 与 `conversion-report.md`，确认通过/阻塞层与下一步明确。
- 关联文件/脚本：`references/workflow/generation-gates.md`、`references/kuikly/source-analysis-rules.md` Delivery Tiers、`references/workflow/staged-reading.md`、`SKILL.md` Competitive advantage、`references/workflow/toolchain-workflow.md` 3.6。

## 10. 把上千噪声 source_id 当成交付必映射集

- 现象：Friends 一类大页 Gate B 报缺失上千 `source_id`；或把 `effective_*` / Foundation Attr 全部手填 mapping。
- 报错/日志关键词：`mapping_inventory missing 1384`、`delivery_tier`、`noise`。
- 触发条件：未跑 `refine_source_analysis.py`，仍按未分级全集做 Gate B。
- 根因：Analyzer 展开了框架/样式噪声；交付门禁需要 required vs noise 分级。
- 错误写法：要求 mapping 覆盖全部 computed/framework body。
- 正确写法：按 `references/kuikly/source-analysis-rules.md` Delivery Tiers refine；Gate B 默认 `--tiers required,supporting`；noise 自动 disposition。
- 可自动校验：`refine_source_analysis.py`、`enforce_generation_gates.py --use-refined`。
- 人工验证：检查 `delivery.summary.feature_counts` 中 required 远小于全集。
- 关联文件/脚本：`references/kuikly/source-analysis-rules.md`、`references/kuikly/framework-symbol-allowlist.json`。

## 11. pageAssets / 本地图被改成文字或 shortLabel

- 现象：粉丝入口显示「粉」、供应商「供」、微信支付角标变成绿色「微信支付」文字；同页 CDN 的帮卖/推广员/VIP 图标却正常。
- 报错/日志关键词：`pageAssets`、`ImageUri`、`shortLabel`、`openPayment`、`icon_new_fans`、`wechat_pay`。
- 触发条件：源端混用 CDN 常量与 `ImageUri.pageAssets(...).toUrl(PAGE)`；转换只抄了字面量 HTTPS。
- 根因：未建 `asset_inventory`；把 Image 静默降级为 Text。
- 错误写法：`{item.image ? <Image /> : <Text>{shortLabel}</Text>}`；`{openPayment && <Text>微信支付</Text>}`。
- 正确写法：按 `references/mapping/mapping-rules.md` §7.4 规则 A——**仅本地** `pageAssets`/`commonAssets` 检索 `commonMain/assets/<pageId>/` 并 `copy-local` 或 `require`；**CDN 保持 URL** 用 `<Image src>`；找不到本地源则 `degraded` 书面说明，不得标 done。
- 可自动校验：审计拒绝 `Image/ImageSpan → Text` 且无 disposition；asset inventory 缺 page_assets 条目即失败。
- 人工验证：入口区与好友行角标截图对比源端。
- 关联文件/脚本：`references/mapping/mapping-rules.md` §7.4/§12、`references/kuikly/source-analysis-rules.md` §7.2。

## 11.1 CDN / HTTPS 图被错误拷进分包 assets

- 现象：`pages/<slug>/assets/` 出现 VIP/帮卖/推广员等本已是 `https://static.szwego.com/...` 的图标副本；或把头像/店铺图下载进包。
- 报错/日志关键词：`asset_kind=cdn`、`copy-local`、`static.szwego.com`、`require('./assets/`。
- 触发条件：为“资源齐全”对所有 `Image` 统一走拷贝；把 CDN 与 `pageAssets` 同一套落盘逻辑。
- 根因：违反 §7.4「CDN 不落盘、仅本地资源可新增本地文件」。
- 错误写法：下载 CDN 写入 `assets/icon_vip.png` 再 `require`；把接口返回的 `user_icon` 另存本地。
- 正确写法：`asset_kind=cdn` → `<Image src={原 URL 或工程 CDN 常量}>`；只有 `page_assets`/`common_assets`（如 `wechat_pay@2x.png`、`icon_new_fans.png`）在目标无路径时才 `copy-local`。
- 可自动校验：`asset_kind=cdn` 的 mapping `target` 若落在页面 `assets/` 相对路径则 Gate C 视觉项失败；目标 `assets/` 文件名不得与仅 CDN 源条目一一对应拷贝。
- 人工验证：分包 `assets/` 仅含源 `commonMain/assets/<pageId>/`（或 common）能定位的文件。
- 关联文件/脚本：`references/mapping/mapping-rules.md` §7.4 规则 A 本地落盘边界、§12。

## 12. 共性：漏源码条件 → 丢掉默认/分支可见文案（规则 B）

- **共性**：源有多分支文案，转换只做主路径/`count>0`，吞掉 `else` / `n<=0` / 空数据默认支。
- 现象举例：某页引导句在人数为 0 时应显示，目标完全没有；或其它页 `resolveStatus`/`when` 缺默认态。
- 报错/日志关键词：`copy_matrix`、`default branch`、`n <= 0`、`else`、`ReString`、`规则 B`。
- 触发条件：按「有数据才渲染」臆造；未建全分支 `copy_matrix`；未读 `wgRes` 默认值。
- 根因：**漏了源码条件**（分析未产矩阵或映射未覆盖默认支）。
- 错误写法：`count > 0 ? <Tip/> : null` 而源在 `n<=0` 仍显示默认句。
- 正确写法：按 `references/mapping/mapping-rules.md` §7.4 **规则 B**——`copy_matrix` 每一支（含默认）实现或 accepted-difference。
- 可自动校验：`copy_matrix` 分支数与源 when 链不一致 → Gate C 失败。
- 人工验证：用会命中默认支的数据态对照源端截图。
- 关联：`references/mapping/mapping-rules.md` §7.4 B、`references/kuikly/source-analysis-rules.md` §7.2。

## 13. 共性：自创源端没有的可见 UI（规则 C）

- **共性**：把别的列表页/组件习惯文案或控件塞进目标，源 UI 树与字面量中并不存在。
- 现象举例：源 Footer 非刷新态为空占位，目标却出现「没有更多了」；或源无某口号目标自行加了一句。
- 报错/日志关键词：`extra-ui`、`无源不渲染`、`规则 C`、`Text("")`。
- 触发条件：套用「项目列表通用底栏/空态」；把 `finished` 状态机误当成必须展示的文案。
- 根因：**加了原本没有的东西**（无源渲染）。
- 错误写法：`{finished && <Text>没有更多了</Text>}`（而源对应位置为空/透明）。
- 正确写法：按 `references/mapping/mapping-rules.md` §7.4 **规则 C**——对照本页源实际 `Text`；源空则目标空。
- 可自动校验：目标可见中文 − 源 copy_matrix/literals → `extra-ui`。
- 人工验证：与源端同状态截图对比，无多余可见文案。
- 关联：`references/mapping/mapping-rules.md` §7.4 C、`references/validation/conversion-audit.md`。

## 14. 共性：业务交互在分析/分级阶段被降档，Gate B 漏检

表面症状可以是跳转失败、弹层形态错、二次加载空白等，**共同根因在流水线前半段**；回写时写共性断点，不要写成某页产品细则。

### 14.1 领域路由未进 `routes`，却以 `actions→method` 落成 supporting

- 现象：Header / 菜单点击乱跳或「不支持」；实现里出现臆造 hash（如 `#customer/...`）。
- 流水线断点：
  1. `analyze_source_semantics.ROUTE_RE` 过去只认 `openPage/toH5Page/wg.*`，**不认** `FriendsRouterUtil.toNewFans()` / `toH5CommonPage`。
  2. 这些 API 进了 `actions`/`public_methods`，refine 里 `method ∈ SUPPORTING_CATEGORIES` → **整批 `supporting`**。
  3. 旧版 Gate B 只卡 `required` → mapping 清单里没有「必须填完的导航合同」；现默认覆盖 `required,supporting`。
  4. 实现阶段用 `callStore` 兜底 + 凭印象写 WebView → 症状爆发。
- 正确过程（禁止用症状当 Skill 规则）：
  1. Analyzer 必须把 `*RouterUtil.to*|open*`、`toH5CommonPage`、`ROUTE_H5_*` 常量抽成 **route** 或至少 **required method**。
  2. refine：领域 RouterUtil / `showInvite*` / `handleFans|Agent|Promoter|Invite` 等用户入口 **强制 required**（见 `refine_source_analysis.classify_tier`）。
  3. mapping：`target_contract` 必须含 `destination`（源端原样 hash/原生 route）+ `open_helper` + `reuse_evidence`（同业务已有小程序实现优先）；`pending` 不得标 done。
  4. 实现禁止在 contract 为空时发明 path；应回分析/映射补合同。
- 校验：refined 中 `toNewFans`/`toDistribution*` 等为 `required`；mapping 对应项非 pending；运行时点入口与源 hash 一致。
- 关联：`analyze_source_semantics.py`、`refine_source_analysis.py`、`references/kuikly/source-analysis-rules.md` Delivery Tiers、`references/mapping/mapping-rules.md` §10。

### 14.2 页面交互壳被当成框架 noise，形态合同未进 mapping

- 现象：锚定 PopView/Menu 被做成底部 ActionSheet；菜单项同样无正确跳转。
- 流水线断点：`PopViewSelectController` 在 `kuikly_core` → refine 标 **noise**；真正要交付的是 **feature 层** `showInviteActionSheet` 的「锚点 + 选项 + 每项导航」。若只降噪框架、不把 feature 入口升为 required，实现会套默认 ActionSheet。
- 正确过程：framework 组件可 noise；**调用方 action** 必须 required，且 `target_contract.ui_form` 从源读出（anchored-popover / action-sheet / modal），并优先 reuse 同业务小程序组件。禁止把「Feedback 表里写了 Popup」当成已映射。
- 校验：`showInviteActionSheet`（或等价）required + contract.ui_form 非空 + 有 reuse 或 composed 证据。

### 14.3 状态/请求已映射，但「写入 → UI 消费者」合同不完整

- 现象：搜索/排序后列表空白，像无响应；`loading`/`showLoading` 在 Store 里都有。
- 流水线断点：state 被标 required，但 mapping 只绑了首屏 `showLoading`，没要求每个会 `loading=true` 且清空列表的 action（`search`/`changeSortType`/`changeTag`）声明 **UI 过渡面**。这是 **target_contract / execution_links 不完整**，不是「搜索页必须显示 Header」这种产品细则。
- 正确过程：对每个写 `loading`/`list=[]` 的 action，mapping 写明：触发 → 清哪些集合 → 列表区/遮罩用哪套 loading → settle 后渲染哪套 list。实现不得只服务 `init`。
- 页面特有门控（如 Header 是否跟 `filterText`）只能写回 **该页 mapping 的源门控**，不要提升为 Skill 全局规则。
- 校验：Gate C / adversarial 抽查「二次加载」链路；runtime 在清空列表后短时内应有 loading 或数据，禁止长时间空 content。

## 15. MobX `enforceActions: observed` 下 await 后直接写 observable

- 现象：页面永久「加载中」；控制台 `[mobx] An invariant failed` / `checkIfStateModificationsAreAllowed`，栈落在 `showLoading` setter、`initPage`/`_callee$`。
- 流水线断点：**实现兜底**。知识库（`references/miniapp/miniapp-framework.md` / `references/mapping/mapping-rules.md`）已写明项目 `configure({ enforceActions: 'observed' })`，但生成 Store 仍在 `async` 方法 `await` 之后直接 `this.showLoading = false`。
- 报错/日志关键词：`checkIfStateModificationsAreAllowed`、`prepareNewValue`、`showLoading`、`An invariant failed`。
- 共性根因：observer 已订阅字段后，非 action 上下文写入被拒绝；`finally` 里 settle 失败 → 首屏 loading 永不落下。
- 错误写法：`initPage = async () => { await fetch(); this.showLoading = false; }`。
- 正确写法：与同仓 `pdf_detail/store` 一致，用已有 `@action setState({...})`，或 `runInAction(() => { ... })`；页面侧禁止 `this.pageStore.showLoading = ...`。
- 可自动校验：暂无；可搜目标 Store 中 `async` 方法体内裸 `this.<observable> =`（`await` 之后）。
- 人工验证：DevTools 打开页，首屏必须离开 loading；控制台无 mobx invariant。
- 关联：`src/app.jsx` `configure({ enforceActions: 'observed' })`、`references/miniapp/miniapp-framework.md` Store 节。

## 16. 跨分包自定义组件缺 `componentPlaceholder`

- 现象：`Component is not found in path "package-components/components/vip-popup/index" (using by "package-list/pages/...")`。
- 流水线断点：**实现兜底 / 平台适配**。复用 `package-components` 时只写了 import，未抄同分包现网页（如 `follow_detail`）的 `componentPlaceholder`。
- 报错/日志关键词：`Component is not found in path`、`package-components`、`using by`。
- 共性根因：微信小程序跨分包异步组件必须在引用方 `config.componentPlaceholder` 声明占位（如 `'vip-popup': 'view'`），否则运行期找不到组件。
- 错误写法：页面 `import VipPopup from '@/package-components/...'` 且 `config` 无 `componentPlaceholder`。
- 正确写法：对齐 `follow_detail`：`config.componentPlaceholder['vip-popup'] = 'view'`；构建后 `index.json` 含该字段。
- 可自动校验：若编译 `usingComponents` 指向其他 `package-*` 根，检查同页 json 是否有对应 placeholder。
- 人工验证：冷启动进页无 Component is not found；VIP 弹层可按需再测。
- 关联：`follow_detail/index.jsx` config、`references/validation/delivery-validation.md`。

## 17. Taro 2：`render*` 里用 `this._xxx` 挂循环数组导致白屏

- 现象：MobX `Reaction[...] ReferenceError: _faqList is not defined` / `_letterGroups is not defined`（例：好友页列表刷新后白屏）。
- 流水线断点：**实现兜底**。为绕开「局部变量进 map」误用 `this._faqList = list; this._faqList.map(...)`。
- 报错/日志关键词：`_faqList is not defined`、`_letterGroups is not defined`、`Reaction[`、`_createData`、`Encountered an uncaught exception`。
- 共性根因：Taro 2 把 `render*` 改写成 `_createData` 时，**会丢掉 `this.`**，把 `this._faqList` 编成自由变量 `_faqList`。合法 JS ≠ 可运行的小程序数据函数。
- 错误写法：

```jsx
renderFaq() {
  this._faqList = faq || [];
  return <View>{this._faqList.map(...)}</View>;
}
```

- 正确写法：在 Store 用 `@computed` 预计算列表，或在 `render*` 内 **解构** 后用局部变量：

```jsx
renderFaq() {
  const { faq, noMore, finished } = this.pageStore;
  if (!faq.length || (!noMore && !finished)) return <View />;
  return <View>{faq.map(...)}</View>;
}
```

- 可自动校验：`validate_taro2_render_scope.py` 拒绝 `render*` 内 `this._*`。
- 人工验证：DevTools 进页 + 列表刷新后控制台无 `_xxx is not defined`。
- 关联：`references/mapping/mapping-rules.md` §13、`references/miniapp/miniapp-framework.md` §7、本节 §1。

## 18. Taro 2：嵌套循环源写成复合表达式导致编译失败

- 现象：`Module Error ... 多层循环中循环的数组只能是一个变量或成员表达式`（例：`(group.items || []).map`）。
- 流水线断点：**实现兜底**。外层 `groups.map` 内直接对 `(group.items || [])` / `[].concat(tags)` 再 `.map`。
- 报错/日志关键词：`多层循环中循环的数组只能是一个变量或成员表达式`、`wxTransformerLoader`、`handleJSXInIfStatement`。
- 共性根因：微信转换器要求**每一层** `wx:for` 源可静态追踪；复合表达式（`|| []`、`.concat`）不能做内层循环源。
- 错误写法：

```jsx
{groups.map((group) => (
  <View>{(group.items || []).map((item) => ...)}</View>
))}
```

- 正确写法：拆 `renderGroup(group)`，内层先赋局部变量；或模块顶常量数组：

```jsx
renderGroup(group) {
  const items = group.items || [];
  return <View>{items.map((item) => ...)}</View>;
}
```

- 可自动校验：`validate_taro2_render_scope.py` 拒绝 `render*` 内 `(...|| []).map` / `.concat(...).map`。
- 人工验证：目标隔离构建通过；仅在发布/全应用回归要求下运行 `npm run build:weapp`。
- 关联：`references/mapping/mapping-rules.md` §13、`references/miniapp/miniapp-framework.md` §7。

## 19. Taro 2：含 JSX 的变量未先赋 `null` 再条件赋值

- 现象：`请将 JSX 赋值表达式初始化为 null，然后再进行 if 条件表达式赋值`。
- 流水线断点：**实现兜底**。`let node = <Text/>; if (cond) node = <Text/>;`。
- 报错/日志关键词：`请将 JSX 赋值表达式初始化为 null`、`handleJSXInIfStatement`。
- 共性根因：转换器要求「先 null、再 if 赋 JSX」；禁止用 JSX 作初始值后再覆盖。
- 错误写法：`let nameNode = <Text>{name}</Text>; if (hit) nameNode = <Text>...</Text>;`
- 正确写法：

```jsx
let nameNode = null;
if (hit) {
  nameNode = <Text>...</Text>;
} else {
  nameNode = <Text>{name}</Text>;
}
```

- 可自动校验：`validate_taro2_render_scope.py` 拒绝 `let x = <`（JSX 初始值）。
- 人工验证：目标隔离 weapp build 通过。
- 关联：`references/mapping/mapping-rules.md` §13。

## 20. Taro 2：`.map(([a, b]) =>` 数组解构参数

- 现象：编译异常或运行期参数错乱；菜单项 key/title 丢失。
- 流水线断点：**实现兜底**。`[['k','t']].map(([key, title]) => ...)`。
- 报错/日志关键词：`.map(([`、菜单项空白、运行期 undefined。
- 共性根因：Taro 2 对 map 回调参数解构支持不完整；元组应改成对象数组 + `item.key`。
- 错误写法：`.map(([key, title]) => ...)`
- 正确写法：模块顶 `ITEMS = [{ key, title }]`，`.map((item) => ... item.key)`。
- 可自动校验：`validate_taro2_render_scope.py` 拒绝 `.map(([`。
- 人工验证：build + 菜单点击。
- 关联：`references/mapping/mapping-rules.md` §13。

## 21. 编译/白屏共性：自愈闭环（AI 必做）

当出现 **Taro 编译失败** 或 **MobX `_createData` / `is not defined` 白屏** 时，禁止只改表象后继续交付。必须：

1. 用报错关键词检索 `references/mapping/conversion-pitfalls.md`（§1、§15、§17–20、§23）与 `references/mapping/mapping-rules.md` §13。
2. 按「错误写法 → 正确写法」改目标页/组件。
3. 重跑：

```bash
python3 scripts/validate_taro2_render_scope.py <target-dir>
# 再对转换目标执行隔离构建；全量 build:weapp 仅用于明确的发布回归
bash scripts/validate_output.sh <miniapp-root> <package> <slug>
```

4. DevTools 进页：无 `_createData` 自由变量、无白屏；点 Header 多入口确认 **各自跳不同 destination**。
5. 若是**新**共性：按 §26 模板回写 pitfalls，并尽量把规则加进 `validate_taro2_render_scope.py` / `validate_source_target_contracts.py` / 相关脚本。
6. 语义三步（UI / 交互 / 组件）见 `references/validation/delivery-validation.md`；缺口写入 `parity_validation.self_heal_log` 后再 `--strict`。

流水线断点标签统一记：**实现兜底**（文档已有、生成未遵守、校验未覆盖或未跑）。

## 23. Taro 2：`render*(item)` 内 `onClick={() => foo(item.x)}` 闭包串台

- 现象：粉丝与客户 / 帮卖代理 / 推广员点击后 **都跳到同一个 H5**；或列表每行打开同一好友。
- 流水线断点：**实现兜底**。在 `renderEntranceRow(item)` / `renderFriend(friend)` 里写 `onClick={() => this.handleX(item.key)}`。
- 报错/日志关键词：通常无编译错误；运行期「多个入口同一 URL」、`dataset` 缺失。
- 共性根因：Taro 2 把 `render*` 编成模板时，**回调闭包捕获的 helper 参数 `item` 可能被提升/复用**，最终都读到最后一次渲染的值。与「合法 JS 闭包」语义不一致。
- 错误写法：

```jsx
renderEntranceRow(item) {
  return <View onClick={() => this.handleHeaderEntrance(item.key)} />;
}
```

- 正确写法：用 `data-*` + 页面级 handler 读 `event.currentTarget.dataset`；或在调用方写死字面量 `() => this.handleHeaderEntrance('fans')`。

```jsx
<View data-entrance={item.key} onClick={this.handleHeaderEntranceTap} />
handleHeaderEntranceTap = (e) => {
  this.handleHeaderEntrance(e.currentTarget.dataset.entrance);
};
```

- 可自动校验：`validate_taro2_render_scope.py` 拒绝 `render*` 内 `onClick={() => ...}` **同一箭头体**里引用 `item|friend|group|tag|row|letter` 变量（不含 `'tag'`/`'letter'` 字面量；勿用跨 JSX 的 `[^;]*` 以免误伤已改用 `data-*` 的后续属性）。邀请菜单/标签轨/FAQ/粉丝方式/字母轨同样适用 `data-*` + dataset handler。
- 人工验证：分别点三个 Header 入口，webview URL hash 分别为 `#/new_fans`、`#/distribution_managemant?from=6`、`#/biz/share_earn/promoter_management`。
- 关联：Kuikly `FriendsRouterUtil.toNewFans|toDistributionManagement|toPromoterManagement`、`references/mapping/mapping-rules.md` §13。

## 24. 源码已收齐但仍把页面压成空壳（UI 树扁平 + 证据误报 + 无截图也可“通过”）

- 现象：Collector 文件很多、Gate A/B 看似通过，但小程序首屏只剩暗色顶栏 + 一两块白卡；经营数据六宫格、销售单、常用应用、RemoveLimit、数据卡片等源端常驻模块缺失或只剩标题。工作台页曾出现此回归。
- 流水线断点：分析（`view_tree`）| refine 视觉分级 | `sync_mapping_evidence` 假阳性 | parity UI 无截图仍 `accepted-difference` | audit `visual.no-inventory` 软失败
- 报错/日志关键词：`candidate-tree`、`nested_child_count=0`、`visual.no-inventory`、`parity_validation.ui`、`target_evidence` 命中缓存 key 子串
- 共性根因：
  1. UI 抽取按每个 `}` 弹栈，Kotlin `attr{}`/`event{}` 把 ComposeView 树打成兄弟根节点，`visual_constraints` 为空 → mapping/audit 没有视觉 required 项；
  2. `sync_mapping_evidence` 用短子串（如 `business`）和目录级 target 把 pending 标成 implemented；
  3. Gate/audit 只盯符号与构建，不要求嵌套 UI 树、截图对比；代理可用“静态 review”把 `parity.ui` 写成 accepted-difference。
- 错误过程：收齐源码 → 扁平 candidate-tree → 目录级假证据 → 空壳 JSX 也能过 adversarial → 宣称完成。
- 正确过程：`analyze_source_semantics` 按 brace depth 出 `complete-tree` + `visual_constraints` → Gate A 硬失败扁平树/空视觉 → refine 把 visual 当 required → sync 只认符号边界命中与文件级 target → 逐节点源码矩阵必过、截图可用时追加 → audit 对 `visual.no-inventory` 硬失败。
- 可自动校验：`enforce_generation_gates.py`（`ui_tree_blockers`）、`validate_ui_source_target_matrix.py`、`parity_three_step_check.py`、`finalize_conversion_report.py --strict` 的内部审计（visual inventory blocker）、`sync_mapping_evidence.py`（symbol-boundary-v2）。
- 人工验证：同账号同数据对比源端与小程序首屏模块清单（Header / 六宫格 / 金刚区 / RemoveLimit / 销售单 / 常用应用 / 数据卡片 / Footer）。
- 关联专章/脚本：`references/workflow/generation-gates.md` Gate A visual、`references/validation/delivery-validation.md`、`references/mapping/mapping-rules.md` §7.4。

## 25. 源端 DTO/滑动组件有契约，目标却用近义词或静态行（模块空白 / 不能左右滑）

- 现象：构建与 mapping 通过，但常用应用/数据卡片/销售单空白或只剩壳；源端 `PageList` 多页金刚区在小程序变成不可滑动的一行。工作台曾出现：`vos`/`currentPeriod`/`cardList` 被写成 `list`/`mainData`/`cards`，`PageList` 未映射为 `Swiper`。
- 流水线断点：实现兜底（字段臆造）| mapping 只标模块名 implemented | 自检只跑 build/render-scope，不比源 model 字段与滑动组件
- 报错/日志关键词：`PageList`、`SliderPage`、`currentPeriod`、`cardList`、`result.vos`、空模块、无左右滑
- 共性根因：
  1. Skill 旧自检偏工程正确性（语法/WXML/路由），**不强制核对源端 response/DTO 字段名**；代理按习惯写 `list`/`data` 也会被 `sync_mapping_evidence` 标成 implemented；
  2. `mapping-rules` 已写 `PageList → Swiper`，但交付脚本未扫描源是否含 `PageList`、目标是否含 `Swiper`；
  3. 「自愈」旧闭环主要覆盖 Taro2/MobX 编译崩溃，**不覆盖“能编译但业务 UI 空/手势丢”**。
- 错误过程：读 ComposeView 结构 → 猜字段渲染 → build 绿 → 口头说 UI 完成。
- 正确过程：打开源 `*Model.kt` / `@Serializable` 字段与 `put("cardList")` 原样落 Store → `PageList`/`SliderPage` 必出 `Swiper` → 跑 `validate_source_target_contracts.py` → 截图进 `parity_validation.ui`。
- 可自动校验：`scripts/validate_source_target_contracts.py`（PageList⇒Swiper；源 DTO 字段必须出现在目标）。
- 人工验证：同数据下模块非空；金刚区/多页入口可左右滑且指示器变化。
- 关联专章/脚本：`mapping-rules.md` PageList 行、`generation-gates.md`、本文件 §24。

## 26. Kuikly 单位机械复制或统一走 rpx，页面整体缩小/字体语义错误

- 现象：结构和数据都存在，但导航、搜索框、入口行、头像、字体和列表行整体约为源页面一半；375px 设备上，源端 `56dp` 行高被渲染成约 28px。
- 流水线断点：mapping 视觉合同 | 实现兜底 | UI 截图校验未执行。
- 报错/日志关键词：通常无编译错误；`designWidth: 750`、`56dp -> 56px`、整体缩小、字体过小、列表密度翻倍。
- 共性根因：Kuikly 数值被错误套用 750 设计稿倍率，而 JSX inline style 不经过 SCSS PostCSS；源端 `40` 被写成 `80rpx` 后会产生错误尺寸。SCSS 和 JSX 是不同渲染通道，不能共享同一个倍率 helper。
- 错误过程：所有 Float 都走 `toRpx`，或 JSX 几何先乘 2 → build/WXML 通过 → 未检查最终实际像素 → 把工程绿色误当视觉通过。
- 正确过程：转换目标源码的显式固定长度统一写大写 `PX`，禁止小写 `px` 以及 `rpx/rem/em/vw/vh/vmin/vmax/pt/pc/cm/mm/in/ex/ch`；SCSS 与 JSX inline 的字体、iconfont、宽高、间距和圆角全部保持 Kuikly 源数值，不乘 2。大写 `PX` 绕过 Taro 2 pxtransform，`%` 仅用于有源码依据的比例布局。
- 可自动校验：`ui-source-target-matrix` 为每条视觉值记录源语义和目标渲染通道；SCSS 与 JSX inline 必须满足“源数值不变 + 大写 PX”，`validate_pre_delivery.py` 对本次全部目标根目录拒绝任意 `rpx`、小写 `px` token 和非 `PX` 长度字面量。Gate C 继续强制 `ui-static-matrix.json` 和 `parity_three_step_check.py --strict`。
- 人工验证：同账号、同数据、同视口并排截图，至少量取导航高、搜索高、入口行高、列表行高、头像直径和主字号。
- 关联专章/脚本：`references/kuikly/kuikly-framework.md`、`references/miniapp/miniapp-framework.md`、`scripts/enforce_delivery_gates.py`、`scripts/parity_three_step_check.py`。

## 27. Taro 2 自定义组件注册时空 props 导致 `_createData` 崩溃

- 现象：页面 WXML 和循环都存在，但自定义列表行完全不显示；DevTools 完整“编译”后出现 `TypeError: Cannot read property 'x' of undefined at Component._createData`，普通热刷新可能暂时隐藏错误。
- 流水线断点：实现兜底 | runtime no-white-screen/组件渲染检查。
- 报错/日志关键词：`_createData`、`Cannot read property 'isDel' of undefined`、`$taroCompReady`、自定义组件空白。
- 共性根因：Taro 2 注册自定义组件时可能先以空 props 执行 `_createData`；`const { item } = this.props; item.isDel` 在业务 props 注入前已经崩溃，组件不会进入 ready。
- 错误过程：只做页面热刷新或检查父页面 WXML → 看见 `<friend-row>` 就判定组件正常。
- 正确过程：对象型 prop 解构必须提供安全默认值（如 `const { item = {} } = this.props`），或提供完整 `defaultProps`；完整执行 DevTools“编译”并确认每个自定义组件真实渲染。
- 可自动校验：`validate_taro2_render_scope.py` 拒绝 `render*` 中无默认值解构后直接读取 `prop.member`。
- 人工验证：清空/重编译项目，不仅刷新页面；控制台无该组件 `_createData` 异常，列表行实际出现。
- 关联专章/脚本：`references/miniapp/miniapp-framework.md` 组件 props、`scripts/validate_taro2_render_scope.py`、`scripts/validate_output.sh`。

## 28. 截图被当成唯一 UI 证据，DevTools 不可用时只能跳过或卡死

- 现象：有截图时只凭“看起来接近”通过；无截图/DevTools 不可用时，要么永久 `pending-runtime`，要么用“静态 review 通过”一句话绕过。节点遗漏、条件漏支和 `56dp -> 56PX` 仍无法确定性发现。
- 流水线断点：UI analysis | mapping 证据结构 | Gate C。
- 报错/日志关键词：`screenshot required`、`prose-only static review`、`ui-static-matrix passed` 但没有 selector/property/value。
- 共性根因：旧矩阵只检查 mapping 状态和任意 evidence，不读取目标 JSX/SCSS；旧 parity 又把截图 marker 当唯一可信 UI 证据。两边都没有建立源节点/属性到目标源码声明的可执行合同。
- 错误过程：build 通过 → evidence 写“SCSS reviewed”或等待截图 → 没有逐节点反查 → 宣称完成或无法继续。
- 正确过程：Analyzer 为每个 UI 节点记录父子、调用点 attr、条件、内容输入，并将每个视觉属性拆成独立约束；`validate_ui_source_target_matrix.py --draft` 自动生成矩阵草稿；代理补目标定位后，同一脚本在默认模式从真实 JSX/SCSS 反查，并按 `designWidth/referenceViewport` 校验固定尺寸，同时反向检查目标每个可见 class 是否有源 UI 行。截图可用时作为平台渲染增量证据，不可用时由通过的静态矩阵替代 UI runtime 证据。
- 可自动校验：Gate C 无条件独立运行 `validate_ui_source_target_matrix.py --strict`；源→目标缺节点和目标→源多节点都会失败；`parity_three_step_check.py` 只接受截图或 `evidence_mode=source-target-static` 且通过的验证产物，拒绝文字自评。
- 人工验证：抽查矩阵任一行，必须能从源文件位置追到目标文件、节点/选择器、属性和值；修改 `56PX` 为 `112PX` 后门禁必须失败。
- 关联专章/脚本：`source-analysis-rules.md` §7.1、`mapping-rules.md` §7.2.1、`validate_ui_source_target_matrix.py`、`enforce_delivery_gates.py`。

## 29. Taro 2 render helper 条件返回使 wx:for 数据源变成 null

- 现象：默认态正常，输入搜索词并按 Enter、切换筛选或切换状态后报 `Cannot read property 'hasOwnProperty' of null`，堆栈包含 `wfor` 和某个 `render*` helper。
- 流水线断点：Taro 2 目标实现 | runtime 状态迁移验证。
- 报错/日志关键词：`hasOwnProperty of null`、`wfor`、`renderHeader`、`renderList`。
- 共性根因：同一个 `render*` helper 在一个条件分支提前返回空 JSX，后续分支又执行 `.map()`；Taro 2 会为 helper 生成共享模板，状态切换时可能把未激活循环的数据源绑定为 `null`，`wfor` 随后对它调用 `hasOwnProperty`。
- 错误过程：只验证默认态和编译结果，未执行“输入 → Enter → 请求完成 → 条件树重渲染”；WXML 中存在 `wx:for` 就误判循环安全。
- 正确过程：把是否显示 helper 的条件提升到调用方，确保含 `.map()` 的 helper 每次调用都返回稳定循环树；或拆成互不切换的独立 `render*` helpers。禁止在同一 helper 内使用“条件提前返回 JSX + 后续 map”。
- 可自动校验：`validate_taro2_render_scope.py` 拒绝上述组合；回归测试覆盖 `wfor/hasOwnProperty` 签名。
- 人工验证：至少执行输入普通关键词并按 Enter、清空、手机号命中/失败、切换排序，确认请求完成后的二次渲染无控制台异常。
- 关联专章/脚本：`conversion-pitfalls.md` §17–23、`validate_taro2_render_scope.py`、`interaction_contracts.py runtime`。

## 30. 文档要求 Lint 但预交付脚本未执行 ESLint

- 现象：Babel、build 和自定义 validator 全绿，但 IDE/提交阶段仍出现 `react/no-multi-comp`、`react/no-array-index-key`、`react/react-in-jsx-scope`、`jsx-quotes`、`no-empty` 等大量问题。
- 流水线断点：预交付工程门禁。
- 报错/日志关键词：`ESLint`、`react/no-multi-comp`、`no-array-index-key`、`Taro must be in scope`。
- 共性根因：知识库只写“应运行 lint”，`validate_pre_delivery.py` 实际没有调用项目本地 ESLint；目标 `package.json` 又没有独立 lint script，导致执行者只跑 Babel 和 build。
- 错误过程：生成源码 → Babel 可解析 → build 成功 → 未跑 `.eslintrc` → 把风格/结构错误留到 IDE 或 pre-commit。
- 正确过程：代码稳定后，`validate_pre_delivery.py` 对所有目标 JS/JSX 使用 `<miniapp-root>/node_modules/.bin/eslint` 和项目配置，error/warning 均为零后才能构建交付；禁止使用漂移版本的 `npx eslint`。
- 可自动校验：`validate_pre_delivery.py` 默认执行本地 ESLint；配置存在但 binary 缺失时阻塞。
- 修复闭环：先执行项目锁定 ESLint 的安全 `--fix` 并重检；剩余问题交给 Codex 修改当前源码，最多 3 轮后才允许阻断，禁止关闭规则或忽略文件。
- 人工验证：检查输出明确包含 `ESLint passed (0 error(s), 0 warning(s))`。
- 关联专章/脚本：`references/validation/delivery-validation.md`、`scripts/validate_pre_delivery.py`。

## 31. MobX `@observable` 深观察把 config 嵌套数组包成 ObservableArray，`Array.isArray` 误判导致模块整片空白

- 现象：页面 build 成功、`workbenchConfig` 也加载了（`mergedDisplayItems` 能渲染），但金刚区、常用应用、数据卡片等依赖 config 各模块 `dataList` 的模块整片不渲染，或只剩兜底静态项（如只剩"全部应用"）。
- 流水线断点：实现兜底（解析层）。
- 报错/日志关键词：`dataList not array, got object`、`ObservableArray`、`configCodes= []`、`kingkongList.length === 0`、`Array.isArray(...) === false`。
- 共性根因：Store 里 `@observable config = null` 在 MobX 4 下默认深观察，赋值后其嵌套数组（`config.modules[].dataList`）被包成 `ObservableArray`。转换时照搬 Kuikly「`dataList` 是 `JsonElement`/字符串，用 `fromJsonListString` 解析」的语义，直接用 `Array.isArray(arr)` 判数组——在该 MobX 版本下 `Array.isArray(ObservableArray)` 返回 `false`，于是所有 `dataList` 解析走到"非数组"分支返回 `[]`，依赖它的模块条件不满足而 `return null`。这是「DTO 字段臆造 / 解析契约错配」的变体：源端解析器是 `fromJsonListString`，目标却用 `Array.isArray`，未承接 MobX 深观察的副作用。
- 错误过程：拉到 config → `extractKingkongList`/`parseCardCodesFromConfig`/`parseCommonApps` 用 `Array.isArray(dataList)` 判数组 → ObservableArray 不通过 → 返回 `[]` → 对应模块 `length===0` 条件不满足 → 整片空白，且无报错，极易误判为"接口没数据"。
- 正确过程：任何读 `@observable` 对象嵌套数组的地方，统一用兼容 observable 数组的工具转换，不要裸用 `Array.isArray`。推荐 `asArray(v)`：字符串先 `JSON.parse`、真数组直接返回、array-like（`typeof v.length === 'number' && typeof v.slice === 'function'`）用 `Array.prototype.slice.call(v)` 转普通数组，其余返回 `null`。或在 Store 只需观察引用、不需深观察嵌套字段时，把该字段声明为 `@observable.ref`，让 config 嵌套结构保持 API 原样普通数组。
- 可自动校验：扩展 `validate_pre_delivery.py`：扫描 Store 文件里 `@observable` 字段被赋值对象后，对其嵌套数组用 `Array.isArray` 判定的解析函数告警；或对 `parse*FromConfig`/`parse*DataList` 类函数静态检查是否裸用 `Array.isArray` 读取 config 来源数组。
- 人工验证：Console 打印各模块解析结果长度（`kingkongList.length`、`dataCardList.length`、`commonFunctionRows.length`），非 0 且与源端 config 下发条数一致；对应模块在页面上可见。
- 关联专章/脚本：§15（MobX `enforceActions`）、`references/mapping/mapping-rules.md` §7.4 DTO 字段映射、`scripts/validate_pre_delivery.py`。

## 32. ViewModel 有数据字段但 View 层已注释/不渲染，目标却凭空画出（规则 B 反向）

- 现象：转换页比源端多出一段文字/模块（如工作台「我的销售单」下方多两行技巧公告），或入口文案/颜色与源端不符（如把灰色「查看收益 ›」画成红色「利润 ›」）。源端对应 View 的 `body()` 里这段 UI 根本没画，或整段被 `//` 注释。
- 流水线断点：mapping 合同（View 渲染存在性核对）。
- 报错/日志关键词：无编译/运行报错；表现为「转换页多了源端没有的可见 UI」或「文案/样式与源不符」。
- 共性根因：mapping 阶段按 **ViewModel 数据字段反推 UI**，而不是按 **View 层 `body()` 实际渲染树映射**——看到 VM 里有 `tipMarqueeViewModel.tips` / `onTimeChanged` 回调 / 某字段，就默认要渲染，没核对 View 层到底画没画、是否被注释、入口文案取的是哪个 `wgRes` 常量。这是规则 B（漏源码条件 / 自创无源 UI）的反向变体：源端「有数据无渲染」，目标却「凭数据造渲染」。
- 错误过程：读 ViewModel 发现某字段/回调 → 默认对应一段 UI → 生成渲染 → 编译/lint 全过 → 页面比源端多出一段或文案错配。
- 正确过程：mapping 必须以 **View 的 `body()` 渲染树**为唯一 UI 来源；对每个生成的 UI 节点回溯源端 View 是否真渲染（含被 `//` 注释、`vif(false)`、`vif(条件)` 永不成立的分支）。文案/颜色/图标必须取自源 View `body()` 里引用的 `wgRes.*` / `ColorManager.*` / `IconUnicodeManager.*` 常量，不得按字段名臆造文案或自选颜色。当 VM 有字段但 View 不渲染时，目标也不渲染（最多保留数据不画 UI）。
- 可自动校验：扩展 mapping 校验——对目标每个 UI 节点，要求标注源 View 文件 + 行号；analyzer 检测「目标渲染了某字段但源 View `body()` 内无对应节点或节点被注释」时告警。
- 人工验证：把转换页模块逐个与源 View `body()` 对照，确认无「源端无、目标有」的可见节点；入口文案/颜色与源 `wgRes`/`ColorManager` 一致。
- 关联专章/脚本：§12（漏源码条件 → 丢默认/分支文案）、`references/mapping/mapping-rules.md` 规则 B、`references/mapping/interaction-parity.md`。

## 33. 源端弹框/下拉交互被降级为静态平铺（交互契约降档，Gate B 漏检）

- 现象：源端是「单触发器 + 点击弹层选择」的交互（如数据卡片时间切换「今日 ▼」点击弹 `Modal + PopView` 下拉选项），目标却把所有选项平铺成一行静态 tab/按钮，始终可见、无弹层。
- 流水线断点：refine 分级 + mapping 合同（交互契约）。
- 报错/日志关键词：无报错；表现为「选项直接展示，无弹框」。
- 共性根因：mapping 只看到回调（`onTimeChanged(index)`）和选项数据（今日/7天/30天），没分析它前面的**交互状态机**（`showTimeModal` 布尔状态 + `Modal`/`PopView` 弹层 + 触发器 `onClick` 切换状态），把「弹框选择」降级成「静态平铺」。属 §14（业务交互在分级阶段被降档，Gate B 漏检）+ §25（源端有交互/滑动契约，目标用静态行替代）的典型。
- 错误过程：读源发现 `onTimeChanged` + 三个选项 → 直接生成三个静态 tab + 点击切换 → 编译/lint 全过 → 交互形态从弹框变平铺。
- 正确过程：mapping 必须把交互当成**契约**映射，不只映射数据/回调：识别源端交互形态（弹框/下拉/抽屉/轮播/长按/拖拽），在目标用等价交互承接——小程序里 `Modal+PopViewSelect` 下拉 → 单触发器 + 透明遮罩 + 绝对定位锚定菜单。只有源端本身是 ActionSheet 时才允许 `Taro.showActionSheet`；不得把 anchored-popover 以“平台适配”为名静默改成底部 sheet。
- 可自动校验：analyzer 检测源 View 含 `Modal`/`PopView`/`showXxxModal`/`Dialog` 等弹层状态时，要求目标对应节点标注弹层实现；目标若把同组选项平铺为静态行且无弹层状态，告警。
- 人工验证：逐个交互点对照源端形态，确认弹框/下拉/轮播等契约未被静默降级为静态平铺。
- 关联专章/脚本：§14（交互降档 Gate B 漏检）、§25（滑动/契约近义词）、`references/mapping/interaction-parity.md`。

## 34. 共用「module-card / module-title」泛化样式覆盖源端逐组件几何（字体/间距/行高失真）

- 现象：workbench 多个模块（我的销售单、常用功能、数据卡片）目标页共用一套 `.workbench-module-card`（margin 0 16px 8px、padding 16px 12px）+ `.workbench-module-title`（font-size 32px、font-weight 600、margin-bottom 24px），但源端每个组件 `body()` 自带独立几何：标题 `fontSize 14f fontWeightBold lineHeight 21f`、标题行 `height 44f justifyContentCenter`、计数项 `flex(1f)` 数字 `20f`/标签 `12f`。结果目标标题比源大 2pt、字重错（600 vs 700）、多出 24px 下边距，整体行高与留白明显偏离源截图。
- 流水线断点：mapping 合同 | 实现兜底
- 报错/日志关键词：无编译报错；表现为视觉对比失真（标题偏大/字重偏轻/留白偏多）
- 共性根因：mapping 阶段只抄了「模块名 + 子节点树」，未把每个组件 `body()` 顶部根 `View` 的 `padding/height/justifyContent` 与标题 `Text` 的 `fontSize/fontWeight/color/lineHeight` 写进该组件的几何合同；实现阶段为省事抽了一组泛化 card/title 类直接套用，导致源端逐组件几何被一套共用样式抹平。属 §7.2.1 几何约束映射未按组件粒度落地 + §13 自创源端没有的可见 UI（多出的 margin/字号）。
- 错误过程：所有模块根节点套 `.workbench-module-card` + 标题套 `.workbench-module-title`（32px/600/24px margin）。
- 正确过程：每个组件按源 `body()` 自带几何独立落 SCSS，所有固定像素字面量写大写 `PX`；标题、标题行、padding、计数与标签分别保留自己的源端责任，不引入跨模块共用 card/title 类。
- 可自动校验：扩展 `validate_ui_source_target_matrix.py` 的草稿/反查两种模式，对每个组件断言「目标根节点不引用泛化 module-card/module-title 类，且标题 fontSize/fontWeight 与源 `body()` 一致」。
- 人工验证：源截图与目标截图逐模块对比标题字号、字重、上下留白。
- 关联专章/脚本：`references/mapping/mapping-rules.md` §7.2.1（几何约束）、§7.4 规则 C（不自创源端没有的可见 UI）、§13；`references/validation/conversion-audit.md`。

## 35. `navigateToPage` 误传完整路径而非 `pagesRoute` key，全部导航点击静默失败

- 现象：workbench 全部可点入口（金刚区/销售单/常用功能/收款码/交易设置/数据卡片/待办/底部操作）点击均「无反应」，实际每次弹一闪而过的 `未找到对应page！` toast，不发生跳转。
- 流水线断点：mapping 合同 | 实现兜底
- 报错/日志关键词：`未找到对应page！`；`pagesRoute.hasOwnProperty(url)` 为 false；无编译/白屏报错。
- 共性根因：知识库路由章（`mapping-rules.md` §10.2、`miniapp-framework.md` §11、本文件 §14）只写了路由「该用谁」（reuse helper > adapter > 裸 Taro）和「合同收集」（destination/open_helper/reuse_evidence），**没有写 `navigateToPage` 自身的调用契约**——它按 `pagesRoute` 的 **key** 查表（`hasOwnProperty(url)`），query 走第 2 个 `params` 参数。转换时遵循「用 helper」却把完整路径 `pagesRoute.webview + '?url=...'` 当 `option.url` 传入，`hasOwnProperty` 判否，落进 `else` 的 toast 分支，所有导航静默失败。属「项目 adapter 调用契约缺失」类。
- 错误过程：`navigateToPage({ url: pagesRoute.webview + '?url=' + encodeURIComponent(target) })` —— `url` 是完整路径而非 key。
- 正确过程：普通第三方 H5 可用 `Taro.navigateTo({ url: pagesRoute.webview + '?url=' + encodeURIComponent(target) })`；内部相册 H5 另须遵守 §40.2 的登录态 WebView 合同。若用 `navigateToPage`，则 `option.url` 必须是 `pagesRoute` 的 key（如 `'webview'`），query 走第 2 个 `params` 参数。详见 `miniapp-framework.md` §11。
- 可自动校验：扩展 `validate_pre_delivery.py` / 新增 `validate_route_calls.py`，扫描 store/页面中对 `navigateToPage(/redirectToPage)(` 的调用，断言 `option.url` 是 `pagesRoute` 的已知 key（非 `/` 开头、非含 `?`、`pagesRoute.hasOwnProperty(url)` 为真）；命中完整路径则报错。
- 人工验证：对每个 required 导航入口各抽测一条真实跳转，确认进入目标页而非弹 toast。
- 关联专章/脚本：`references/miniapp/miniapp-framework.md` §11（`navigateToPage` 调用契约）、`references/mapping/mapping-rules.md` §10.2（导航操作）、§14（领域路由未进 routes）、`scripts/validate_pre_delivery.py`。

## 36. 组件经公开 wrapper 调用时 Demo 未进入事实源

- 现象：组件本体、直接调用方和 build 全部通过，但目标 Demo 缺少源 Demo 的大部分场景，甚至出现源端没有的示例；报告仍显示 required/supporting 全覆盖。
- 流水线断点：组件调用点收集 → Gate A 事实范围 → Gate B/C 差集。
- 报错/日志关键词：通常无编译错误；`call_site_candidate_count=1`、只选中 `BaseVisuals.kt`、缺少 `*DemoPage.kt`、Demo 场景数不一致。
- 共性根因：Collector 只反向搜索组件类/builder 的直接调用；真实页面通过 `BaseVisuals.showXxx()` 等公开 wrapper 二次调用，Demo 只 import wrapper，不直接 import 组件，因此没有形成 `called-by` 事实边。后续门禁只能证明错误的窄范围完整。
- 正确过程：直接调用点若包含公开 helper/wrapper，继续做一次有界反向搜索，记录 `caller → wrapper → component` 链；Demo 信号参与代表调用点排序。若用户要求 Demo 页面，Demo Page 必须作为独立页面事实源逐场景、逐几何映射，不能根据组件 Attr/Event 自行合成近似 Demo。`mounting_paths` 中出现 Demo 只证明发现了调用关系，不证明 Demo 的 UI 树和视觉约束已进入事实源。
- 可自动校验：`analyze_kuikly_page.py` 输出 `call_depth=2` 与 `wrapper_chain`；回归测试要求 wrapper 间接调用的 `*DemoPage.kt` 进入候选并被选中。用户要求 Demo 时，还必须有独立 Demo analysis/UI matrix，且其中包含 Demo 自身的动态尺寸、flex、对齐、文字行高与截断约束。
- 人工验证：比较源/目标 Demo 的分区、按钮数量、按钮文案、每个调用配置和依赖组件，差集必须为空。
- 关联脚本：`scripts/analyze_kuikly_page.py`、`tests/test_conversion_pipeline.py`、Gate A/B/C。

## 37. render helper 传事件函数后编译为空 anonymousFunc

- 现象：按钮和文案正常显示，WXML 也有 `bindtap="anonymousFuncN"`，但点击无反应；编译 JS 中对应 `anonymousFuncN` 函数体为空。
- 流水线断点：Taro 2 目标实现 → 编译产物门禁。
- 报错/日志关键词：通常无运行异常；`bindtap="anonymousFunc0"`、`value:function anonymousFunc0(t){}`、点击无反应。
- 共性根因：把稳定类 handler 当成普通参数传入 `renderXxx(..., handler)`；Taro 2 虽生成 render template 和事件名，却没有把参数函数正确落到生成方法体。源码、ESLint、build 和仅看 WXML 的检查都可能通过。
- 正确过程：交互节点直接放在主 JSX 树并绑定稳定类方法；需要复用时只复用数据/样式，不通过 render helper 参数转发事件函数。
- 可自动校验：`validate_taro2_wxml_bindings.py` 联合读取同名 `.js`，若 WXML 绑定的 `anonymousFuncN` 在编译 JS 中为空则失败；同时拒绝 `anonymousState__tempN` 自引用。
- 人工验证：完整编译后逐个点击核心入口，确认 handler 改变 state/打开弹层；不能只检查按钮可见。
- 关联脚本：`scripts/validate_taro2_wxml_bindings.py`、`tests/test_conversion_pipeline.py`。

## 38. 锚定浮层读取错 rect 字段，方向失位/侧向完全不可见，视觉近似被误判通过

- 现象：Top/Bottom 气泡出现在页面左上或翻转异常；Left 气泡完全不出现；箭头尖端、描边、背景和源端明显不同；build 与静态矩阵仍显示通过。
- 流水线断点：平台坐标适配 | 首帧测量时序 | 资产映射 | 递归编译产物 | runtime/视觉验收。
- 根因：微信 `boundingClientRect` 返回 `left/top`，目标只读取 Kuikly `Frame.x/y`，归一化后锚点成为 `(0,0)`；fixed/rect 坐标已排除原生导航栏却再次扣减；内容宽高还是 0 就开始淡入；源 PNG 箭头被 CSS 三角形替代；页面顶层 WXML 通过但 Host/Content 子组件模板未递归核实；视图 Host 又经控制 API barrel 具名重导出，完整 Taro 2 图把同一模块同时当普通 JS 与组件消费，可能只产 JS/JSON 而漏 WXML。
- 错误过程：检查定位函数和 build 退出码 → 用通用 locator 覆盖四个方向 → 把所有视觉属性写成 `accepted-difference` → runtime unavailable 仍宣称完成。
- 正确过程：rect 归一化显式兼容 `x/y` 与 `left/top`（保留合法 0）→ fixed 与 rect 使用同一视口坐标 → 测量完成后淡入 → 固定 anchor/content/viewport 验证四方向与上下边界 → 复用源箭头资产 → 视图入口直接 import、API barrel 只导出数据/Controller → 从入口 JSON 递归验证每个 `usingComponents` 的 JS/JSON/WXML 和父 WXML 标签。
- 可自动校验：`targeted_taro_build.py` 的递归组件图验证；`validate_ui_source_target_matrix.py` 拒绝无 `accepted_by/acceptance_evidence/impact/target_expression` 的 accepted-difference；目标仓库方向几何单测必须覆盖 `left/top` rect 和四方向。
- 人工验证：在同一锚点依次点击 Top/Bottom/Left/Right，逐一确认箭头指向、内容可见、关闭后可重开；再把锚点移动到边缘并滚动验证。
- 关联专章/脚本：`mapping-rules.md` overlay family、`delivery-validation.md`、`scripts/targeted_taro_build.py`、`scripts/validate_ui_source_target_matrix.py`。

## 39. 自定义组件宿主未承接源根节点布局，内容偏移或整页缩顶

- 现象：源码父容器已经 `allCenter()` / `alignItemsCenter()`，目标 SCSS 也有同名居中规则，但叶子图标与下方文字不在同一中轴；或只有某个 Result 规格整体贴顶、flex 比例失效。编译、WXML 和 class 检查均可通过。
- 流水线断点：视觉约束收集 → 跨组件 mapping → 编译产物几何门禁。
- 报错/日志关键词：通常无错误；编译 WXML 中出现 `<kuikly-icon>`、`<result-60>` 等额外自定义组件标签，而宽高/flex/居中只存在于组件内部第一个 `view`。
- 共性根因：Kuikly `ComposeView` 的根节点直接参加父级 Flex；Taro/微信在父级与内部根节点之间增加组件宿主。父级实际布局的是宿主，内部根节点的 `width/height/flex` 不会反向给宿主建立同等几何合同。分析器若又漏掉 `width(cellSize)`、`flex(6f)`、`allCenter()` 等表达式/组合方法，Gate A 会在事实清单不完整时误报 complete。
- 错误过程：只验证 Demo cell 有 `align-items:center`，或只给组件内部 `.root` 写 `flex:1` / 固定尺寸；看到 build 成功就认为父子布局等价。
- 正确过程：为 preserve 组件声明 `host_layout_contract`。固定/内容型叶子组件用组件本地 `:host` 承接收口、`flex:none` 和必要的居中；填充型组件由 `:host` 承接 `display:flex; flex:1; min-height:0` 等源根责任；绝对浮层承接定位和层级。只有经过目标版本验证时才使用 virtual host。Demo 仍要作为独立页面核对 cell 尺寸、文字宽度/行高和组件宿主。
- 可自动校验：源码分析必须收集表达式宽高、`size/flex/flexDirection/flexWrap/allCenter/alignItemsXxx/justifyContentXxx/textAlignXxx`；编译组件图对每个 preserve 边界核对 `host_layout_contract` 与 `:host`/virtualHost/父组件标签规则证据，缺一即失败。
- 人工验证：DevTools 选中自定义组件标签与内部根节点，分别查看 computed width/height/flex；同视口叠图比较中心轴、上下留白和文字基线。
- 关联专章/脚本：`references/mapping/mapping-rules.md` §7.2.1、`references/miniapp/miniapp-framework.md` §9.1、`scripts/analyze_source_semantics.py`、`scripts/targeted_taro_build.py`。

源端居中列中的 `child.width(parentWidth - 8f)` 不得无条件机械翻译为微信 `Text` 的
`width: calc(100% - 8PX)`。Kuikly 这里通常表达的是父盒两侧各 4f 的可用文本区；目标若已有
动态百分比 cell、自定义组件宿主或多行 Text，`calc` 会让叶子 flex item 重新参与测量，出现
中心轴偏移、断行差异或无效宽度。优先把常量差值拆成父盒对称 padding，并让 Text stretch +
`text-align:center`；只有编译 WXSS 和 DevTools computed geometry 都证明等价时才保留 `calc`。

另一个同类断点是忽略 Kuikly attr setter 的覆盖顺序：若源码先执行
`justifyContent(calculated)`、后执行 `allCenter()`，最终布局值是 center。只读取前一个动态
表达式并生成 `--start` modifier，会让图标+文字等少数分支偏左，而纯文字/纯图标正常。分析与
mapping 必须展开组合方法并按调用顺序保留最后一次属性写入，最终 WXSS 不得残留被覆盖的分支。

同一问题还会与 app 级 iconfont 样式叠加：若全局 `.wego-iconfont-s` 用小写 `rpx` 且带
`!important`，组件 JSX 的动态 `fontSize: "22PX"` 即使通过单位扫描也不会成为最终计算值。
动态 Icon 应把字号/行高放在本地宿主或根盒，并由组件自己的 glyph 规则用
`font-size/line-height: inherit !important` 承接；Demo 还要用页面内真实 flex item 固定图标盒，
不能只检查 inline style 字符串存在。DevTools 验收必须读取组件宿主、内部根和 glyph 的 computed
width/height/font-size/line-height，而不是只看源码与编译 WXSS token。

## 40. 共性：存在性检查误当语义与运行时可见性证明

- 现象：mapping、JSX、class、图片节点都“存在”，构建也成功，但静态资源未显示、远程图片
  替换了源本地文件、子组件尺寸归零，或筛选/分组/排序后的内容和顺序改变。
- 流水线断点：资源符号解析 → 边界 mapping → pre-delivery 语义合同 → 编译组件样式域。
- 共性根因：检查只证明 token/节点存在，没有继续证明终端资源身份、组件宿主/样式作用域和
  数据变换语义；宽泛 `covered_by_boundary=implemented` 又吞掉了原子差异。
- 正确过程：常量/getter 解析到 URL/icon/file → inherited asset 保留原子策略 → 本地资源做
  字节核对/等价 URL 明示证据 → 复杂集合函数按谓词/分组键/排序字段见证核对 → 编译图同时检查
  静态 class 与父 JS 传入、子 WXML 动态消费的 `className`。
- 效率边界：全部检查复用已加载源码或已有编译产物，线性扫描并按输入 hash 缓存；只有命中
  复杂集合变换才启用语义见证，不增加构建次数或普通页面 runtime 场景。
- 关联脚本：`analyze_kuikly_page.py`、`analyze_source_semantics.py`、
  `resolve_conversion_plan.py`、`validate_source_target_contracts.py`、`targeted_taro_build.py`。

## 40.1 中文业务文案被拼进 CSS class，Taro 成功但微信 WXSS 编译失败

- 现象：Taro 输出“编译成功”，微信开发者工具随后报 `[ WXSS 文件编译错误]`、
  `unexpected �`；错误字节正好位于 `.tag-任务`、`.status-待处理` 等选择器的首个中文字符。
- 流水线断点：目标实现 → 源样式预检 → 编译 WXSS 递归门禁。
- 报错/日志关键词：`WXSS 文件编译错误`、`unexpected �`、`U+FFFD`、非 ASCII class/id。
- 共性根因：把接口或资源中的可见中文直接拼成 `className`，并在 SCSS 中声明对应中文选择器。
  Sass/Taro 可以原样输出 UTF-8 WXSS，但当前微信 WXSS 编译器不可靠地处理此类标识符，常把首字节
  报成替换字符。Taro 构建绿色只证明生成成功，不证明 DevTools 已接受 WXSS。
- 错误过程：`className={`tag-${categoryName}`}` 配合 `.tag-任务`；只检查文件存在、样式作用域和
  Taro 退出码，没有检查实际 WXSS 的编码与选择器字节。
- 正确过程：显示文案保持中文，样式标识通过显式业务映射转为稳定 ASCII，例如
  `任务 → is-task`、`库存 → is-inventory`、`客户 → is-customer`；未知值走源端默认样式。
- 可自动校验：`validate_pre_delivery.py` 严格解码 SCSS/CSS 并拒绝非 ASCII class/id、U+FFFD；
  `targeted_taro_build.py` 对递归组件图中的每个 WXSS 重复检查 UTF-8、U+FFFD 和选择器标识。
- 人工验证：在微信开发者工具中清缓存重编译，确认分包无 WXSS 编译错误；业务中文仍作为节点文本显示。
- 关联专章/脚本：`validate_pre_delivery.py`、`targeted_taro_build.py`、
  `references/validation/delivery-validation.md`。

## 40.2 内部相册 H5 误走普通 WebView，所有点击触发公众号 OAuth 身份弹框

- 现象：工作台页面能显示，但销售单、数据卡、常用应用、收款码、交易设置等入口点击后都出现
  “无法获取用户身份；当前微信号未绑定为公众号网页开发者”的弹框。
- 流水线断点：路由证据收集 → 项目 adapter 选择 → 真实登录态运行验证。
- 共性根因：`${getNetBaseUrl()}/static/index.html#...` 是相册内部 H5，需要小程序 WebView 等待登录并
  注入 token。转换器只按“这是 H5”选择了普通 `/package-album/pages/webview/index`，该页面只解码 URL，
  不建立相册登录态；H5 随后回退微信公众号 OAuth。于是每个共用该 router 的点击都出现同一身份弹框，
  与按钮自身业务无关。
- 正确过程：内部 H5 复用 `/package-increase/pages/webview/index?encodeToken=0&url=...` 或等价已验证
  adapter；普通第三方网页才走 `pagesRoute.webview`。目标位于独立分包时禁止 import 另一个分包的 JS，
  应复用主包 adapter，或导航到对方公开 page 合同。已有原生小程序页（如“全部应用”）优先直接复用。
- 可自动校验：`validate_taro2_source.py` 同文件命中 `getNetBaseUrl + static/index.html + pagesRoute.webview`
  即失败，并拒绝 `kuikly-page` 直接 import `@/package-*` 分包 JS。
- 人工验证：以真实登录账号分别点击一条原生 page 路由和一条内部 H5 路由，确认不进入公众号 OAuth。
- 关联专章/脚本：`miniapp-framework.md` §11、`mapping-rules.md` §10.2、
  `scripts/validate_taro2_source.py`。

## 40.3 页面 SCSS 试图给子自定义组件提层，选择器隔离导致 Header 被背景盖住

- 现象：Header 的 JSX、WXML、WXSS 都存在，构建无错误，但页面顶部标题和操作入口整块不可见；其后内容
  正常显示。
- 流水线断点：组件边界 mapping → 样式作用域 → 真实层叠/视觉验收。
- 共性根因：页面写 `.page > .child-inner { position:relative; z-index:1 }`，但微信 WXML 中页面直接子节点是
  自定义组件标签，`.child-inner` 位于组件隔离的内部 WXML，页面选择器不会命中。若同级又有
  `position:absolute; z-index:0` 的大背景图，未定位的组件内容会被背景所在层叠上下文盖住。
- 正确过程：定位、层级、尺寸等组件边界责任写在组件本地 `:host` 或内部根节点；不要把父页选择器当作
  子组件内部 class 的证据。针对绝对背景 + 自定义 Header，递归检查 Header 根的 `position/z-index`。
- 可自动校验：组件图记录跨边界 `host_layout_contract`；页面选择器若引用只存在于子组件 WXML 的 class，
  不计入覆盖证据并告警。
- 人工验证：DevTools 同时检查自定义组件宿主、内部根节点和背景图的 computed position/z-index。
- 关联专章/脚本：§39、`miniapp-framework.md` §9.1、`targeted_taro_build.py`。

## 40.4 UI 矩阵把多个源节点绑到同一个根 class，产生虚假的 100% 覆盖

同类假阳性还包括把全部 `target_file` 指向 `ui-evidence.js`/`ui_evidence.ts`：证据文件中的
字符串能够骗过普通 locator 搜索，却不会参与实际渲染。严格验证必须直接反查 JSX/TSX/SCSS/CSS，
并拒绝证据索引充当实现文件。

- 现象：`ui-source-target-validation.json` 显示节点和视觉约束 100% 覆盖，实际页面仍像未布局；多个
  Header、Text、Image、卡片节点的 `target_locator` 都是同一个 `.page-root` 或容器 class。
- 流水线断点：UI tree 收集正确 → source-target 矩阵证据归属错误 → 静态 Gate 假通过。
- 共性根因：旧校验只验证 locator 字符串“存在于目标文件”，没有验证该 locator 是否真正代表对应
  源节点，也没有限制 many-to-one。于是一个泛化根 class 可以冒充整棵 UI 树的执行证据。
- 正确过程：每个源 UI 节点绑定实际目标节点的唯一 locator；同一循环模板确需复用 locator 时，所有
  相关行必须声明相同、人工复核过的 `shared_render_group`。父页面 class 不能证明子自定义组件内部样式。
- 可自动校验：`validate_ui_source_target_matrix.py` 拒绝未声明 `shared_render_group` 的 many-to-one node
  locator；`targeted_taro_build.py` 拒绝内部有 class、却没有任何本地匹配 WXSS 的自定义组件。
- 人工验证：从矩阵随机抽源 Header/Text/Image/列表项，反向定位到编译 WXML 的实际节点，并检查组件
  宿主与内部根 computed geometry。
- 关联专章/脚本：`miniapp-framework.md` §9.1、`validate_ui_source_target_matrix.py`、
  `targeted_taro_build.py`。

## 41. Taro 2 props 重命名与 helper 回调被编译成白屏/空函数

- 现象：Taro build 和递归 WXML 均通过，DevTools 首屏却报
  `Cannot read property 'xxx' of undefined`；编译 `_createData` 出现源码不存在的
  `this.__props.store`，或业务回调变成空的 `anonymousFuncN`。MobX 空数组同时可能出现
  `Attempt to read an array index (0) that is out of bounds`。
- 流水线断点：实现兜底 → 编译 JS 语义校验 → 首屏 no-white-screen runtime。
- 共性根因：在 `render()` 中写 `const { pageStore: store } = this.props`，再把
  `store.fetchX` 传给子组件，Taro 2 可能把别名错误还原为不存在的 prop；render helper 参数中的
  回调也可能被替换为空函数。只检查源码合法、构建退出码、非空 WXML 和组件图无法发现这种语义漂移。
- 正确过程：prop 保持原名；跨组件业务回调统一用稳定的 `this.handle*` 类方法转发并对注册阶段空
  props 做保护；ObservableArray 转 plain array 后先判断 `length` 再读 `[0]`。
- 可自动校验：`validate_taro2_render_scope.py` 拒绝“重命名 prop → 子组件 callback”以及未 guard 的
  `[0]` 读取；`targeted_taro_build.py` 扫描最终编译 JS，拒绝源码合同中不存在的
  `this.__props.*` 和空 `anonymousFuncN`。两者都必须作为 Gate C 当前 hash 证据。
- 人工验证：清缓存打开真实 route，覆盖首次注册、空缓存、空接口、缓存恢复和异步 MobX 更新；要求
  根节点可见且 console 无 uncaught exception。
- 关联：§21、§27、§31、`delivery-validation.md` §3、`miniapp-framework.md` §17。

### 41.1 解构对象默认值不处理显式 `null`

- 现象：组件写了 `const { tip = {} } = this.props`，仍在 `_createData` 报
  `Cannot read property 'title' of null`。
- 共性根因：JavaScript 解构默认值只在属性为 `undefined` 时生效；接口状态或父组件显式传入
  `null` 时，变量仍为 `null`。若 `defaultProps` 本身声明 `tip: null`，这个写法尤其容易被误认为安全。
- 正确过程：先保留原始值，再用 `const safeTip = rawTip || {}` 归一化；是否存在该业务对象用
  `!!rawTip` 独立判断，避免空对象改变显隐语义。对象 helper 的默认参数同样不能单独承担 null 防护。
- 可自动校验：`validate_taro2_render_scope.py` 拒绝“`defaultProps.foo=null` +
  `const { foo = {} }` + `foo.*`”组合；empty/cache/request fixture 必须显式包含 null。
- 关联：§27、§31、§41。

### 41.2 Taro 2 自定义组件被当成普通函数调用

- 现象：源码写 `LoadingState()`、`FriendItem()`，Babel/Taro 编译后运行时报
  `Cannot call a class as a function`，对应区域或整页白屏。
- 流水线断点：实现兜底 → pre-delivery 源码预检；不得等到 DevTools 运行期才发现。
- 共性根因：Taro 2 会把自定义视图降级为微信组件/class。组件是 JSX 标签合同，不是可以直接
  调用的普通函数；把函数组件的 React 使用习惯直接套到 Taro 2 会破坏编译后的调用约束。
- 错误写法：`return <View>{LoadingState()}{FriendItem()}</View>`。
- 正确写法：`return <View><LoadingState /><FriendItem /></View>`；真正的非组件 helper 改用
  camelCase，并只返回数据而非组件边界。
- 可自动校验：`validate_taro2_source.py` 拒绝本地相对路径、`@/` 路径导入或同文件声明的
  PascalCase JSX 视图被直接调用；`validate_pre_delivery.py` 必须在 ESLint/Babel/build 前执行该检查。
- 修复闭环：命中后改为 JSX，重跑源码预检、隔离构建、编译组件图和首屏 smoke；禁止关闭规则放行。
- 关联：`delivery-validation.md` §2、`validate_taro2_source.py`、§21。

### 41.3 计算表达式泄漏到 WXML 指令

- 现象：JSX 条件写 `(sources || []).length`，编译结果出现
  `wx:if="{{(sources || []).length}}"`；微信模板不能按普通 JavaScript 执行该归一化和成员计算，
  页面可能构建后白屏或对应区域不渲染。另一真实形态是 JSX 写
  `if (typeof pageStore.hasModule !== 'function' || pageStore.loginExpired) return <LoginErrorPage />`，
  Taro 原样生成 `wx:if="{{typeof pageStore.hasModule ...}}"`，微信报 `unexpected token pageStore`。
- 流水线断点：实现兜底 → render-scope 源码预检 → 编译 WXML bindings；必须同时检查源码与产物。
- 共性根因：Taro 2 模板转换不会可靠地替业务代码完成 `typeof` 等 JavaScript 运行时运算、集合
  fallback、函数调用、可选链、空值合并或 Store 对象求值。简单字段/布尔绑定不是问题，但派生值
  必须在 JavaScript 层先归一化并计算完成；render helper 不能接收整个 Store 后在 JSX 内读成员。
- 错误写法：`{(sources || []).length ? <List /> : null}`；编译 WXML 中写
  `wx:if="{{hasSources(sources)}}"` 同样禁止。
- 正确写法：在 `render()` 中先得到 plain collection 和最终布尔值，例如
  `const sourceList = normalizeSources(sources)`、`const hasSources = sourceList.length > 0`；另把
  `typeof pageStore.hasModule === 'function'`、`!!pageStore.loginExpired` 分别预计算，再合成
  `showLoginError`。JSX 只用 `hasSources`/`showLoginError` 等最终标识，helper 只接收 plain 值。
- 可自动校验：`validate_taro2_render_scope.py` 拒绝 `(x || []).length` / `(x || {}).field`；
  Babel AST 源码检查拒绝直接控制 JSX 的 `typeof`、call/new、Store member、inline object/array、
  optional/nullish；`validate_taro2_render_scope.py` 另拒绝整个 Store helper 参数；
  `validate_taro2_wxml_bindings.py` 拒绝 `wx:if/wx:elif` 中的 JavaScript-only keyword/operator、
  fallback-member 与函数调用。三项均为 Gate C 当前源码/产物 hash 证据。
- 修复闭环：命中后回到 JS 预计算，重新构建并重验最终 WXML；不得因 Taro build 退出码为 0 放行。
  若目标或产物 hash 晚于 Gate C 证据，旧 pass/报告自动作废；状态不是 `complete` 时不得交付。
- 关联：§18、§21、`delivery-validation.md` §2–3。

## 42. 文件存在被误当成实现完成，流水线假完成后首屏白屏

- 现象：`index.jsx/index.scss` 已存在、pipeline 甚至显示 complete，但页面只有空壳、关键区域/事件未写入，或打开即白屏。
- 流水线断点：Gate B implementation queue → 目标实现 → Gate C → strict finalize。
- 报错/日志关键词：`manual: true`、`waiting-codex`、`implementation receipt`、`pending-runtime`。
- 共性根因：旧流程只检查实现阶段输出文件存在；复杂 queue 由 Codex 手写时没有逐 source ID 的落地回执，finalize 的严格退出码又可能被当成可等待状态吞掉。业务 interaction 为空时还会跳过首屏 runtime。
- 错误过程 / 正确过程：错误是预建两个空文件后恢复流水线；正确是逐 queue item 写实现，并在 `implementation-receipt.json` 记录目标文件和真实 locator，Gate C 再重验；每个目标都跑 `__first_screen__` smoke。
- 可自动校验：完整配置拒绝 `manual: true`；`validate_implementation_receipt.py` 校验 queue hash、source ID、状态和 locator；runtime runner 强制首屏的 `visible-root`、`no-console-error` 断言；strict finalize 非零不得转成 complete。
- 人工验证：清缓存打开真实 route，确认非空根节点/首屏主区域可见，控制台无 uncaught error；再覆盖业务交互场景。
- 关联专章/脚本：`pipeline-config.md`、`delivery-validation.md`、`validate_implementation_receipt.py`、`runtime_scenario_runner.py`、`assert_terminal_delivery.py`。

## 43. 新问题记录模板

## 42.1 数值指标用 truthy fallback，把合法的 0 变成缺失占位

- 现象：Kuikly 页面显示 `0`，转换后小程序显示 `--`；请求和 Store 中明明已有数据，视觉与业务验收仍不一致。
- 流水线断点：DTO 语义收集 → 数据归一化 → 源码预检 → 数据态运行验收。
- 报错/日志关键词：通常没有运行报错；目标常见 `currentPeriod || '--'`、`mainData || '--'`、`count || '--'`。
- 共性根因：JavaScript 把数字 `0` 当作 falsy；Kuikly DTO 的同一字段常为 String，`"0"` 不会进入空值分支。转换时用 truthy fallback 改变了数据类型与缺失值语义。
- 错误过程 / 正确过程：禁止对数值指标用 `value || '--'`。在请求/缓存边界统一把非空指标归一为字符串；展示层只把 `null`、`undefined`、空字符串判为缺失，必须保留数字 `0` 与字符串 `"0"`。接口成功返回空列表时，还要按源 Store 时序决定保留稳定数据还是清空，不能自动换成伪造占位数据。
- 可自动校验：`validate_taro2_source.py` 拒绝已知数值指标或 `*Count/*Amount/*Total/*Price/*Quantity/*Number/*Num` 字段直接 truthy 回退到 `--`；目标单测必须同时覆盖 numeric zero、string zero、null、undefined、empty string。
- 人工验证：用真实接口或脱敏 fixture 对照 Kuikly，逐项核对当前值、昨日值、百分比和成功空响应；`0` 必须保持为 `0`，真正缺失才显示 `--`。
- 关联专章/脚本：`references/mapping/mapping-rules.md`、`references/validation/delivery-validation.md`、`scripts/validate_taro2_source.py`。

## 43.1 Taro 2 整体 state 别名被回写为循环 page data

- 现象：Taro 构建通过，只有进入某个页面时立即白屏；微信控制台报
  `RangeError: Maximum call stack size exceeded`，栈中只有 `WASubContext.js` 重复的短函数。
- 流水线断点：Taro 2 源码实现 → render-scope 预检 → 编译 JS 语义检查 → 首屏 smoke。
- 报错/日志关键词：`Maximum call stack size exceeded`、`WASubContext.js`、
  `Object.assign(this.__state`、`state: state`、`data.state = data`。
- 共性根因：在 `render()` 或 `render*()` 中写 `const state = this.state`并在 JSX 使用
  `state.*`时，Taro 2 可把整个页面 `this.__state` 再作为字段回写给它自身，编译结果类似
  `Object.assign(this.__state, { state: state })`，且 `state === this.__state`。微信将循环对象同步到视图层时
  持续递归，最终栈溢出；与请求成功与否无关。
- 错误过程 / 正确过程：禁止给整个 `this.state` 起局部别名后在 JSX 中逐层取值；
  改为 `const { loading, items, selected } = this.state`逐字段解构，派生对象/布尔值先在 JS 中
  计算，JSX 只绑定独立字段。
- 可自动校验：`validate_taro2_render_scope.py` 拒绝 `render*` 内
  `const|let|var <name> = this.state`；隔离构建后检查页面 `_createData`，不得将根 `__state`
  以别名字段回写到自身。
- 人工验证：清理 DevTools 缓存后打开真实 route，确认首屏根节点可见、加载态能 settle，
  控制台无 `RangeError`；再覆盖首次请求返回后的二次渲染。
- 关联专章/脚本：§1、§21、§41、`validate_taro2_render_scope.py`、
  `targeted_taro_build.py`、`runtime_scenario_runner.py`。

后续新增问题按这个格式追加。**必须先抽象共性根因**（漏源码条件 / 自创无源 UI / VM 有数据但 View 不渲染却凭空捏造 / 合同空臆造 / 分级漏 required / 交互契约降档为静态平铺 / 共用泛化样式覆盖源端逐组件几何 / 项目 adapter 调用契约缺失（如 navigateToPage 误传完整路径） / Taro2 编译作用域 / UI 树扁平 / DTO 字段臆造 等），禁止把单页产品句写成 Skill 全局规则。页面特例只进该页 mapping/report。

```md
## N. 共性标题（不要用「某页缺某某文案」当标题）

- 现象：（可举例具体页与文案）
- 流水线断点：收集 | refine 分级 | mapping 合同 | 实现兜底
- 报错/日志关键词：
- 共性根因：（跨页可复现的过程缺陷；能归 §7.4 A/B/C 或交互/导航合同的写明）
- 错误过程 / 正确过程：
- 可自动校验：
- 人工验证：
- 关联专章/脚本：
```

写完后：能脚本化的改 analyzer/refine/gate/`validate_taro2_render_scope.py`；并视情况回写 `references/mapping/mapping-rules.md` / `references/mapping/interaction-parity.md` 等专章。

## Taro 2：祖先 SCSS 进不了子自定义组件（组件样式全丢）

- 现象：页面或父组件 `index.scss` 有完整布局/色值，真机却像「未处理 UI」——暗底消失、横排文字逐字竖排、内容盒收缩、卡片/圆角/内边距全部丢失。
- 报错/日志关键词：通常无编译错误；用户截图对比 Kuikly 一眼可见；子组件目录没有自己的 `index.wxss`，对应 class 只出现在页面或父组件 WXSS。
- 触发条件：把 UI 拆到 `components/*` 或嵌套自定义组件后，内部 class 的样式仍集中在页面/父组件 SCSS；尤其容易误以为子组件 `addGlobalClass` 能让父自定义组件 WXSS 穿透。
- 根因：**微信自定义组件默认样式隔离**（平台语法/运行时约束，见 `miniapp-framework.md` §9.1）。父自定义组件 WXSS 不进入子组件内部；`addGlobalClass` 主要解决 app/page 全局类，不是任意父组件样式继承。`@extend` 也救不了隔离。
- 错误写法：页面写 `.business-data-view { color:#fff }`，组件 JSX `className='business-data-view'`，组件类无 `options.addGlobalClass`。
- 正确写法：组件内部 class 优先由组件自带并 `import './index.scss'`；确需 page/app 全局类时再声明并验证 `addGlobalClass`。父自定义组件样式不得作为子内部 class 的交付证据。
- 可自动校验：`targeted_taro_build.py` 递归组件图比较子 WXML、子 WXSS 与父自定义组件 WXSS；
  同时识别父编译 JS 静态传入、子 WXML 通过 `className` 动态消费的 class。任一 class 只在父
  WXSS 定义、未进入子 WXSS 时立即失败。
- 人工验证：DevTools 抽查经营数据白字、销售单五列横排、金刚区白底卡片；与 Kuikly 同视口对比。
- 关联文件/脚本：`references/miniapp/miniapp-framework.md` §9.1 / §16.3、`references/mapping/conversion-pitfalls.md`、工程 `package-increase/pages/business-report/components/*`。
