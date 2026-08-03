# KuiklyUI Framework Model for Page Conversion

This reference gives the conversion skill enough Kuikly knowledge to understand a page before translating it. It condenses the project sources `kuikly_doc/basic_reference.md` and `kuikly_doc/extended_reference.md` around the semantics that affect Taro output.

## Contents

1. Architecture and execution model
2. Pages and lifecycle
3. ComposeView and custom components
4. Reactivity
5. ViewBuilder DSL and directives
6. FlexBox and style semantics
7. Events, refs, animation, and timers
8. Lists and built-in components
9. Networking, routing, events, caches, and Modules
10. Assets, threading, and multi-module code
11. Analysis model: ownership, reads, writes, and execution
12. Request and asynchronous control-flow semantics
13. UI tree and list analysis semantics
14. Required page-understanding procedure
15. Conversion-sensitive pitfalls

## 1. Architecture and execution model

KuiklyUI is a Kotlin Multiplatform declarative UI framework. Business Kotlin code builds a virtual view tree in KuiklyCore; KuiklyRender maps that tree to Android, iOS, HarmonyOS, H5, or Mini Program render objects.

Three source-level constructs matter:

| Construct | Meaning |
|---|---|
| `Pager` / project `BasePager` | A route-level page instance registered with `@Page` |
| `ComposeView<Attr, Event>` | A reusable component composed from child Kuikly views |
| `DeclarativeBaseView<Attr, Event>` | A view backed by a platform render implementation |

All Kuikly UI state, virtual-tree operations, layout, events, timers, and animations belong to the Kuikly thread. A native callback that changes an observable must marshal back to that thread. Taro does not copy this thread model, but the conversion must preserve ordering, cancellation, and lifecycle ownership.

`body(): ViewBuilder` is a description of a view tree. For a mounted Pager or ComposeView, `body()` is normally evaluated once. Reactive closures inside it rerun when the observables they read change. Never interpret code at the top of `body()` as React-style work that runs on every render.

## 2. Pages and lifecycle

Page registration:

```kotlin
@Page("goods_list_page")
class GoodsListPage : BasePager() {
    override fun body(): ViewBuilder = { /* tree */ }
}
```

`@Page` may use a literal or a `PageConfig` constant. The annotation value is a public route contract; resolve constants before choosing a miniapp route.

Lifecycle order:

```text
constructor/property initialization
  -> created()
  -> body()
  -> pageDidAppear()
  -> pageDidDisappear() (may repeat with appear)
  -> pageWillDestroy()
```

Semantics:

| Kuikly | Typical responsibility | Taro 2 target |
|---|---|---|
| property initializer / `init` | synchronous object setup only | constructor / instance fields |
| `created()` | read params, create subscriptions, start initial async work | `componentDidMount()` |
| `pageDidAppear()` | foreground refresh, resume tracking/playback | `componentDidShow()` |
| `pageDidDisappear()` | pause foreground work | `componentDidHide()` |
| `pageWillDestroy()` | unregister callbacks and cancel owned work | `componentWillUnmount()` |
| `onReceivePagerEvent()` | host/native event delivered to this page | identify actual source, then Taro lifecycle/API/event bus |

`pagerData` is safe from `created()` onward, not from class initialization. Important fields include `params`, `pageViewWidth`, `pageViewHeight`, `deviceWidth`, `deviceHeight`, `statusBarHeight`, and `safeAreaInsets`.

Business route params are read from `pagerData.params.optString/optInt/optLong/optBoolean/optDouble`. Record every key across the Page, ComposeViews, ViewModel, and parameter extension properties.

## 3. ComposeView and custom components

A composed component commonly has three parts:

```kotlin
class CardAttr : ComposeAttr() {
    var item by observable<Item?>(null)
    var compact = false
}

class CardEvent : ComposeEvent() {
    var tap: ((Item) -> Unit)? = null
    fun onTap(handler: (Item) -> Unit) { tap = handler }
}

class CardView : ComposeView<CardAttr, CardEvent>() {
    override fun createAttr() = CardAttr()
    override fun createEvent() = CardEvent()
    override fun body(): ViewBuilder = { /* children */ }
}

fun ViewContainer<*, *>.Card(init: CardView.() -> Unit) {
    addChild(CardView(), init)
}
```

Conversion meaning:

- `ComposeAttr` fields supplied by a parent become Taro component props.
- `ComposeEvent` handlers become callback props such as `onTap` and `onChange`.
- ComposeView-owned observables become local component state, a local Store, or parent-owned state according to ownership.
- `created/viewDidLoad/viewDidLayout/viewDidUnload/viewDestroyed` must be inspected; the UI tree alone is not the whole component.
- `bindValueChange` represents a reactive side effect, not ordinary rendering. Rebuild it with lifecycle-controlled MobX reaction, component update logic, or a more direct Taro event flow.

Unknown PascalCase DSL calls may be project components, extension builders, or custom native views. Resolve their declaration and inspect their Attr, Event, lifecycle, and body before mapping them.

## 4. Reactivity

Kuikly observables are PageScope-bound property delegates:

```kotlin
var loading by scope.observable(false)
val items by scope.observableList<Item>()
val selectedIds by scope.observableSet<String>()
val itemMap by scope.observableMap<String, Item>()
```

Reads inside `attr {}`, `vif {}`, `vbind {}`, or a list-source closure register dependencies. Writes synchronously rerun dependent closures. `event {}` only registers handlers; reading state when an event fires does not make the event block reactive.

Conversion rules:

- A Pager-scoped ViewModel normally becomes a new Store per Taro page instance, not a global singleton.
- A single simple UI flag can use page/component `state`.
- Lists, pagination, filters, computed values, and multiple async actions normally belong in a MobX Store.
- Current miniapp code uses MobX 4 with `enforceActions: 'observed'`; observable writes must occur in actions or `runInAction`.
- Kotlin computed getters are not memoized by default. Decide whether the Taro target needs a MobX `@computed`, a plain getter, or explicit cached data.
- `observableList` item mutation is not proof that nested item fields are observable. Inspect how the source forces item updates.
- File-level or companion observables are unsafe page-global shortcuts. Determine the intended sharing and use miniapp event/store/storage semantics explicitly.

The common `val ctx = this` pattern only captures the Pager/ComposeView because the returned ViewBuilder has a different receiver. `ctx.foo` does not represent a separate state object.

## 5. ViewBuilder DSL and directives

Basic tree shape:

```kotlin
View {
    attr { /* layout/style */ }
    event { /* handlers */ }
    Text { attr { text(ctx.title) } }
}
```

`attr {}` changes properties on the current virtual view. `event {}` registers event handlers. Nested component calls append children. Top-level `attr {}` in a Pager body styles the page root.

Directives:

| Directive | Actual behavior | Taro implication |
|---|---|---|
| `vif/velseif/velse` | reactively mount/unmount a subtree | conditional JSX; state is lost on unmount |
| `visibility(false)` | keep subtree mounted but hidden | CSS/prop visibility preserving state |
| `vbind(value)` | replace the enclosing component's children for a mode | explicit mode render; preserve only intended state |
| `vfor/vforIndex` | reactive index-based iteration | `.map` with stable business key |
| `vforLazy` | lazily create virtual nodes; valid under List | no automatic Taro equivalent |
| project `renderList` | wrapper over eager/lazy Kuikly directives | inspect `isLazy`, item identity, count, and receiver |

Do not convert a lazy Kuikly list to an unlimited `.map` without deciding pagination/virtualization/performance behavior.

## 6. FlexBox and style semantics

Kuikly uses FlexBox on every target. Defaults that affect conversion:

| Property | Kuikly default |
|---|---|
| `flexDirection` | `COLUMN` |
| `alignItems` | `STRETCH` |
| `justifyContent` | `FLEX_START` |
| `flexWrap` | `NOWRAP` |
| `overflow` | children are not clipped unless enabled |

`flex(1f)` fills remaining space only on the parent's main axis. Absolute children leave flex flow and position relative to their parent. An empty unsized View is effectively invisible.

Important styles include size/min/max, margin, padding, flex, absolute offsets, background/gradient, border, radius, shadow, opacity, z-index, overflow, transform, touch enablement, visibility, and keepAlive.

Conversion cautions:

- Explicitly emit `flex-direction: column` when the Kuikly tree relies on its default.
- Do not mechanically treat a Kuikly dp/pt Float as a Taro 750-design-width pixel value.
- Kuikly leaf views have layout limitations such as padding behavior; inspect wrapper Views because they may exist only to provide padding or hit area.
- `overflow(true)` means clip children; it is not the boolean value expected by CSS.
- `Translate` can use percentages of the view's own size, while Taro CSS may need percentage or pixel transforms depending on the source constructor.
- Status bar and safe-area values must map to the existing miniapp navbar/system-info pattern, not constants copied from Kuikly.

## 7. Events, refs, animation, and timers

Common events:

- `click`, `doubleClick`, `longPress`
- `pan` with `start/move/end` and local/page coordinates
- raw `touchDown/touchMove/touchUp/touchCancel`
- `layoutFrameDidChange`
- component visibility events and `appearPercentage`
- component-specific events such as input change, scroll, refresh, page index, and video playback

Complex pan behavior includes anchors, accumulated offsets, direction locks, dead zones, scroll conflict, and snap animations. Translate the state machine, not just event names.

`ViewRef<T>` permits imperative methods after a render view exists: list scrolling, input focus/text, canvas drawing, view animation, or media control. Taro replacements vary between component refs, controlled props, selector query, page scrolling, ScrollView props, and context APIs.

Kuikly animation forms:

- declarative `animate(Animation.*, trigger)` applies to preceding writes in the same `attr` scope;
- imperative `viewRef.view?.animateToAttr(...)` performs a one-shot animation and may chain completions.

Map simple transform/opacity transitions to CSS. Rebuild chained, layout, gesture, and completion-dependent animation explicitly.

Kuikly `setTimeout` runs on the Kuikly thread and is page-context-aware. Taro timers need explicit handles and teardown. Kuikly built-in coroutine work is often lifecycle-cancelled; JavaScript Promises are not automatically cancelled when a page unloads.

## 8. Lists and built-in components

Key component semantics:

| Kuikly | Meaning / conversion concern |
|---|---|
| `View` | generic container |
| `Text` | text styles, lines, ellipsis, line height, decorations |
| `RichText` | styled spans and inline images/placeholders |
| `Image` | URL/base64/asset/file sources and cover/contain/stretch |
| `Input/TextArea` | value, placeholder, focus, keyboard, text events; source may use ref-based controlled workaround |
| `List` | scroll container plus native view recycling/lazy creation |
| `Scroller` | general fixed-region scroll container |
| `Refresh/FooterRefresh` | pull-to-refresh and load-more state machines |
| `Hover` | sticky element inside a scroller |
| `PageList/SliderPage/Tabs` | paged swipe, carousel, and tab indicator coordination |
| `WaterFallList` | masonry layout |
| `Modal/AlertDialog/ActionSheet` | overlays, sometimes wrapped by project BaseVisuals |
| `Switch/CheckBox/Slider/Picker` | form controls with component-specific value events |
| `Canvas` | imperative drawing; images may require MemoryCache first |
| `PAG/APNG` | animated assets with platform adapters |
| `Video` | play state, time, first-frame, cover, rate, muted behavior |
| `Blur/Mask` | platform-dependent visual effects |

For WG components, inspect `kuikly_doc/basic_components/` or their source. A component name alone is insufficient to reproduce styling, callbacks, validation, or imperative controller behavior.

## 9. Networking, routing, events, caches, and Modules

Business networking normally uses project `elegantNetWorkRequest`:

```kotlin
getRequest(url).urlParams(...).send<Response>()
postFormRequest(url).bodyParams(...).send<Response>()
postRequest(url).bodyParams(...).send<Response>()
```

Inspect URL constants, HTTP method, parameter names/types, headers, response beans, `response.success`, business `data.success/errcode`, loading/error cleanup, pagination cursor, deduplication, and perf tracking. Taro business requests must use the existing miniapp API wrapper unless a proven exception exists.

Routing passes initial params through `openPage`/project `wg` helpers. Cross-page live updates use NotifyModule or project `wgEvent`. Record:

- destination page id and module/domain;
- params and encoding;
- navigate vs close behavior;
- data returned after a child page closes;
- every subscription plus its teardown.

Modules bridge platform capabilities. Built-ins include router, notify, network, memory cache, shared preferences, codec, file-like capabilities, calendar, snapshot, and performance. Project wrappers add common bridges and App-era `appShare` operations.

For each Module/bridge call, identify its real user-visible purpose before choosing a Taro/WeChat API, existing miniapp helper, server-side alternative, WebView flow, explicit platform difference, or unsupported decision. Never generate a silent empty function.

## 10. Assets, threading, and multi-module code

Asset sources include common assets, page-id-scoped assets, remote URLs, base64 strings, and sandbox files. Locate every referenced asset and classify it: **remote/CDN/HTTPS URLs stay as URLs in the miniapp** (never download into the page `assets/` folder); **only local Kuikly assets** (`ImageUri.pageAssets` / `commonAssets` / files under `commonMain/assets/...`) may be copied into the miniapp package when no existing path or equivalent CDN URL already exists. Do not “convert CDN to local” for completeness.

Kuikly business code can span modules. A page can import components/services from core, common, album, customer, bcg, or another business module. Do not restrict dependency analysis to the Page's directory. Conversely, framework and standard-library imports are knowledge dependencies, not business source files to translate.

Kotlin `expect/actual`, native Module implementations, and platform source sets represent platform differences. For a miniapp conversion, inspect them only when the common page depends on their behavior.

## 11. Analysis model: ownership, reads, writes, and execution

Source analysis must distinguish declarations from runtime relationships. A useful analysis has two linked views:

1. **Object inventory**: params, state, computed state, lifecycle methods, actions, requests, UI nodes, lists, events, routes, Modules, capabilities, resources, and cleanup handles.
2. **Execution graph**: trigger → action → effect/request → state write → computed invalidation → UI/list consumer, plus teardown edges.

For every object, record its owner. Ownership may be the Pager, a ComposeView, a ViewModel, an Attr/Event object, a file/companion singleton, a service, or a platform Module. The same identifier in two owners is not one state.

For every state value, distinguish:

- observable scalar, list, set, or map;
- ordinary mutable field that still affects later behavior;
- immutable input or constant;
- computed getter or derived local value;
- cache/storage-backed value;
- imperative handle such as `ViewRef`, timer, job, subscription, controller, or request token.

Record type, nullability, initial value expression, owner, all write sites, and meaningful read sites. Initial value means the actual Kotlin expression and phase in which it becomes valid; `pagerData`-derived values initialized in `created()` must not be reported as constructor defaults.

A computed state is any value derived from other state and consumed by behavior or UI, even without a `computed` annotation. Common forms include Kotlin getters, functions such as `isEmpty()`/`isHiddenNavbar()`, transformed/grouped lists, locals inside reactive closures, and ViewModel properties forwarded through a Page. Record its dependency set and consumers. If dependencies change by branch, record branch-specific dependencies.

Do not assume the `@Page` owns the business lifecycle. Real pages may be thin hosts that forward `pageDidAppear`, `pageDidDisappear`, `pageWillDestroy`, pager events, or back handling through a `ViewRef` to a ComposeView. Conversely, the same ComposeView may be embedded through a service and never receive Pager callbacks. Analyze each mounting path and lifecycle source separately.

Method names are not execution evidence. A method enters the execution graph only when its caller or external trigger is identified. Valid triggers include lifecycle hooks, UI events, reactive bindings, request callbacks, timers, event-bus/Module callbacks, ref calls, router returns, and direct method calls.

## 12. Request and asynchronous control-flow semantics

A request is an execution subgraph, not merely a `getRequest`/`postRequest` token. Trace through Helper, Repository, Service, extension, coroutine, callback, and routing wrappers until these facts are known:

- trigger and guards (initial load, appear refresh, retry, pull refresh, pagination, event, route decision);
- URL expression and resolved constant, HTTP method, parameters, headers, body and encoding;
- loading/error state writes before dispatch;
- response type and normalization/transformation;
- transport success, business success, business failure, authentication/permission branch, network exception, timeout/cancellation and stale-response branch;
- every state/cache/event/navigation write in each branch;
- common settle/finally behavior and whether loading, refresh, pagination, or locks are released;
- lifecycle owner and whether late callbacks can write after destruction.

Kotlin `try/catch/finally`, `runCatching`, nullable returns, early `return`, callback APIs, coroutine launch, and chained helpers can hide failure or settle paths. Preserve control flow rather than summarizing only the happy path.

A route helper may itself perform requests, capability checks, AB decisions, encoding, or platform dispatch before navigation. Model those as action/request/decision/route nodes, not as a single route edge.

Timers, async blocks, coroutines, subscriptions, and native callbacks are effects. Record scheduling phase, delay or concurrency guard, captured state, cancellation mechanism, possible re-entry, and cleanup owner. A delayed block created inside a reactive UI closure is both a UI-triggered effect and a repeated-scheduling risk.

## 13. UI tree and list analysis semantics

Reconstruct UI as an ordered parent-child tree. For each node record component identity, owner, source location, relevant Attr inputs, mount/visibility condition, repeated-list context, events, refs, and state/computed reads. A flat component-name list loses behavior and is insufficient.

Reactive UI conditions require semantic distinction:

- `vif/velseif/velse`: conditional mount/unmount chain;
- `visibility`: mounted but hidden;
- `vbind`: mode-based child replacement owned by the enclosing node;
- ordinary Kotlin `if/when`: may execute once during `body()` construction unless nested in a reactive closure;
- `attr`/component Attr reads: reactive presentation updates;
- `event`: callback registration; state reads occur only when the event fires.

Methods called from `attr`, `vif`, `vbind`, or list-source closures may represent computed dependencies. Inspect their bodies; do not record only the method name. Side effects inside reactive UI closures must be emitted as effects because they may run more than once.

For every list or repeated region, record:

- rendering primitive (`List`, `Scroller`, `PageList`, `vfor`, `vforIndex`, `vforLazy`, project `renderList`);
- source collection and full derivation chain from request/cache/state;
- item type, row component/tree, index use, empty state and section/group model;
- stable business identity/key, or `unresolved` when no stable key exists;
- eager/lazy/recycling behavior and estimated scale;
- refresh trigger/state/finish call;
- pagination cursor/page number, has-more rule, deduplication, append/replace behavior and footer state;
- scroll restoration, refs, sticky/hover behavior, selection and item mutation strategy.

An index is not automatically a stable key. If Kuikly recycling hides identity management, infer nothing: search the item Bean, request data and row actions, then mark the key unresolved if no business identity is proven.

## 14. Required page-understanding procedure

Before writing Taro code for a specified Page:

1. Read the complete `@Page` file.
2. Resolve its literal or `PageConfig` page id.
3. Read every page-local file under the same feature root unless demonstrably unrelated.
4. Resolve and read directly used project imports outside the feature root.
5. Recursively read referenced ViewModels, beans, helpers, routers, service wrappers, ComposeViews, Attr/Event classes, extension builders, and custom Modules.
6. Find every referenced asset.
7. Record all params, state, computed values, lifecycle hooks, side effects, requests, routes, events, bridges, storage, timers, refs, animations, components, and platform branches.
8. Search the miniapp for an existing route or component with the same business behavior.
9. Produce a source-context bundle and analysis report. If collection was truncated or a project symbol remains unresolved, do not claim that the whole page is understood.
10. Only then design and implement the Taro page.

The page is not fully understood when only its `body()` or only its top-level Page file has been read.

## 15. Conversion-sensitive pitfalls

1. `body()` runs once; its reactive child closures do the updates.
2. Event registration blocks are not reactive subscriptions.
3. `vif` removes stateful subtrees; `visibility(false)` preserves them.
4. `vbind` can replace more siblings than its syntax initially suggests.
5. Kuikly defaults to column layout; CSS flex defaults to row.
6. Lazy List behavior has no automatic JSX equivalent.
7. PageScope state does not imply global cross-page state.
8. Lifecycle-owned coroutines/timers/listeners require explicit Taro cleanup.
9. Input code may contain a Kuikly-specific ref workaround that should simplify to a Taro controlled input, while preserving IME and cursor behavior.
10. `PageConfig` constants and router helpers hide public route names.
11. Custom component extension functions can hide the actual ComposeView class.
12. Module names and bridge keys are contracts whose behavior may live outside common Kotlin.
13. PAG is not Lottie; file paths and asset schemes are not miniapp paths.
14. A scaffold with TODOs is not a complete conversion.
15. A thin `@Page` may delegate the actual lifecycle and behavior to a referenced ComposeView.
16. A ComposeView mounted through a service or another Page can have different lifecycle/event inputs from its standalone Page host.
17. Getter/functions and transformed lists are computed state even without a framework annotation.
18. A request or route wrapper can contain guards, AB checks, platform decisions and multiple settle branches.
19. A flat component inventory is not a UI tree, and a method inventory is not an execution graph.
