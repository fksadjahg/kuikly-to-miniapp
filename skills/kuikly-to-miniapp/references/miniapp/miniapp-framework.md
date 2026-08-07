# Miniapp Taro 2 Framework Model

本文说明 `/Users/tangli/Desktop/wgcode/miniapp/wsxc_miniapp_taro` 的实际运行模型、工程约定和可复用能力。它与 `references/kuikly/kuikly-framework.md` 分别描述映射两端；`references/mapping/mapping-rules.md` 只在理解两端语义后使用。

资料来源：

- Taro 2 官方文档：[开发规范](https://docs.taro.zone/docs/2.x/spec-for-taro)、[框架与生命周期](https://docs.taro.zone/en/docs/2.x/tutorial/)、[路由](https://docs.taro.zone/en/docs/2.x/router)、[设计稿与尺寸](https://docs.taro.zone/en/docs/2.x/size)；
- Taro 官方文档目录：[当前文档首页](https://docs.taro.zone/docs/)；只用于识别官方能力分类和跨版本概念，具体实现仍以 Taro 2.1.6 为准；
- 当前项目 `package.json`、`config/index.js`、`src/app.jsx`；
- 当前项目 Store、API、路由、公共组件和真实业务页面。

官方最新文档可能描述 Taro 3/4；本工程必须以 Taro 2.1.6 和本地编译结果为准。

## 项目快速模式摘要

以下快速索引用于目标选择和实现，不替代后续各章节的完整运行语义：

- 工程根目录固定为 `/Users/tangli/Desktop/wgcode/miniapp/wsxc_miniapp_taro`；先检查 `package.json`、`config/index.js`、`src/app.jsx` 和目标分包。
- 页面优先沿用项目的 `Taro.Component`、MobX 4、`src/service/api.js`、路由 helper 和现有业务组件，不生成平行基础设施。
- 生命周期只在所有权明确时转发给页面 Store；共享状态继续使用既有全局 Store；每个 `render*` 必须解构所需 state/props/Store 字段，禁止把整个 Store 绑定进 JSX。
- `ComposeAttr` 映射为 props，`ComposeEvent` 映射为 callbacks；组件自有 observable state 保持组件本地，除非源所有者确为页面 ViewModel。
- 请求必须核对 `res.data/errcode/result` 和分页字段，并在成功、业务失败、网络失败、认证、超时/取消分支收口初始 loading。
- 路由生成前搜索 `src/utils/route_utils.js`、领域 helper、`src/app.jsx` 和真实调用点；`this.$router.params` 按字符串输入显式规范化。
- UI 优先使用 `@tarojs/components` 和已有业务组件；Kuikly 默认列布局必须在 SCSS 明确表达；列表需验证 `response → normalize → computed/group → row → compiled WXML`。
- 路由追加到合适分包，写入 `app.jsx` 的路径相对 package root；存在同路线时不得重复追加。
- 页面至少包含 `index.jsx`、`index.scss` 和中文 `conversion-report.md`；只有状态规模足够时才新增 `store.js`。
- mapping、验证、差异、评分和交付门禁的机器证据保留在任务工作区，不复制到页面目录，也不创建 `conversion-audit/` 子树。
- 列表、搜索、结果和 feed 页面优先 `package-list`；相册详情/分享优先 `package-album`；通用工具页才使用 `package-common`。无法确定时先记录路由决策阻塞，不凭名称猜复用契约。

## 目录

1. 技术基线与运行模型
2. 目录、分包与模块归属
3. App、Page 与组件
4. 生命周期和页面事件
5. 参数、场景与页面配置
6. state、MobX 4 与所有权
7. JSX、Taro 2 编译与数据更新
8. 基础组件、公共组件与复用发现
9. 样式、尺寸、资源与导航栏
10. API、响应和异步控制流
11. 路由与页面通信
12. 列表、刷新、分页与滚动
13. 平台能力、权限、分享与媒体
14. 公共方法、事件与清理
15. 目标工程分析流程
16. 官方 Taro 规范在本项目中的落地
17. 验证门禁与常见陷阱

## 1. 技术基线与运行模型

| 项目 | 当前仓库事实 |
|---|---|
| Taro | `2.1.6` |
| UI runtime | NervJS `1.5.5` |
| state | MobX `4.8.0` + `@tarojs/mobx 2.1.6` |
| source | JavaScript/JSX，decorators，SCSS |
| design width | `750` |
| primary target | 微信小程序，同时保留其他 Taro target 配置 |
| page style | `Taro.Component` 类页面为主 |
| routing | `src/app.jsx` + `src/utils/route_utils.js` |
| network | `src/service/api.js` |

Taro 2 把 JSX 编译成小程序 WXML/JS/JSON/WXSS。页面状态并非浏览器 DOM 状态：逻辑层更新要被编译器识别并通过小程序数据通道传到模板。React/Nerv 语法可用不等于任意动态 JavaScript 都能安全编译。

项目使用 Babel legacy decorators 和 class properties。新迁移代码应遵循附近页面的类组件风格，不默认引入 Hooks、TypeScript 或 Taro 3 API。

本地工程扫描基线：`src/pages` 与 `src/package-*/pages` 下有数百个 `index.js/index.jsx` 页面入口，主包与分包混合；页面和组件大量使用 `import Taro, { Component } from '@tarojs/taro'`、`@observer/@inject`、`config = {}`、`this.$router.params`、`route_utils`、`api.get/post/postJson`、`Taro.showLoading/showToast`、`onShareAppMessage`、`onPullDownRefresh`、`onReachBottom`、`onPageScroll`、`Button openType='share'`、`ScrollView`、`Canvas`、`Video`。因此新迁移代码必须优先贴近这些项目内模式。

## 2. 目录、分包与模块归属

关键目录：

```text
src/
├── app.jsx
├── pages/                         # 主包页面
├── package-*/pages/               # 业务分包页面
├── components/                    # 主包/广泛复用组件
├── package-common/components/     # 跨业务公共组件
├── package-components/components/ # 公共业务组件
├── store/                         # 全局 Store
├── service/api.js                 # 网络封装
├── utils/route_utils.js           # 路由注册表和 helper
└── utils/url/                     # API URL 常量
```

页面通常包含：

```text
<package>/pages/<slug>/
├── index.jsx
├── index.scss
├── store/ 或 store.js             # 复杂页面
└── components/                    # 页面私有组件
```

归属规则：页面私有能力留在页面目录；同分包复用放分包公共目录；跨分包复用先搜索 `components`、`package-common/components`、`package-components/components`。不得因 Kuikly 组件独立成文件就机械创建一个全局小程序组件。

`config/index.js` 配置 splitChunks，多个分包有独立 common chunk。新增跨包 import 前要检查分包依赖和包体，不随意把大组件或大资源提升到主包。

## 3. App、Page 与组件

### 3.1 App

`src/app.jsx` 的 `config` 生成小程序全局配置，包含主包 `pages`、`subPackages`、`tabBar`、preload 和页面占位配置。新增页面必须注册到正确 root；分包内 page path 相对 root。

App 的 `componentDidMount/componentDidShow/componentDidHide` 对应应用级启动与前后台，不是普通页面生命周期。不要把 Kuikly Pager 生命周期放到 App。

### 3.2 Page

典型页面：

```jsx
import Taro, { Component } from '@tarojs/taro';
import { View } from '@tarojs/components';
import { observer } from '@tarojs/mobx';

@observer
class ExamplePage extends Component {
    config = { navigationBarTitleText: '标题' };

    constructor(props) {
        super(props);
        this.pageStore = new ExampleStore();
    }

    componentDidMount() {}
    componentDidShow() {}
    componentDidHide() {}
    componentWillUnmount() {}

    render() {
        const { loading } = this.pageStore;
        return <View>{loading ? '加载中' : '内容'}</View>;
    }
}
```

Page 是路由和页面事件的所有者。页面级 `componentDidShow/componentDidHide` 会随前后台、navigate 和 tab 切换重复触发。

### 3.3 Component

子组件通过 props 和 callbacks 建立公开契约。展示组件可用 `PureComponent`，但项目存在就地修改对象的旧代码；只有确认父侧替换引用时才依赖浅比较。需要 MobX 数据的组件使用 `@observer`，共享全局 Store 才使用 `@inject`。

页面专属生命周期不会自动下发给普通子组件。若子组件需要 show/hide，可由 Page 显式 props/ref 转发，或使用项目/Taro 事件机制并对称注销。

## 4. 生命周期和页面事件

| Taro 2 页面方法 | 运行语义 | 常见职责 |
|---|---|---|
| constructor/field initializer | 页面实例同步初始化 | Store、ref、timer handle、非响应字段 |
| `componentWillMount` | 页面加载、节点未准备 | 历史代码可能读参；新代码谨慎使用 |
| `componentDidMount` | 首次渲染完成，仅一次 | 初始化请求、订阅、节点相关准备 |
| `componentDidShow` | 页面显示/前台，可重复 | 返回刷新、恢复、曝光 |
| `componentDidHide` | 页面隐藏/后台，可重复 | 暂停前台任务 |
| `componentDidUpdate` | props/state 更新后 | 必要的受控副作用，避免循环 setState |
| `componentWillUnmount` | 页面卸载 | listener、timer、reaction、request、context 清理 |
| `onPullDownRefresh` | 页面下拉刷新 | 请求结束后 `stopPullDownRefresh` |
| `onReachBottom` | 页面触底 | 分页、防重、noMore |
| `onPageScroll` | 页面滚动，高频 | 轻量处理；避免频繁传大数据/setState |
| `onShareAppMessage` | 菜单或按钮分享 | 同步/项目支持的异步分享配置 |
| `onShareTimeline` | 朋友圈分享 | 独立的小程序能力 |

页面 `config.enablePullDownRefresh`、`onReachBottomDistance`、`navigationStyle` 等影响事件是否产生和布局方式。

## 5. 参数、场景与页面配置

项目页面普遍通过 `this.$router.params` 和 `this.$router.path` 读取路由。Taro 2 query 值按字符串处理：数字、布尔、JSON、URL 必须显式解析并提供 fallback。

入口不只有普通 query：

- 小程序码/分享 `scene`；
- `Taro.getLaunchOptionsSync` / `wx.getEnterOptionsSync`；
- 其他小程序 `referrerInfo/extraData`；
- 页面按钮分享与菜单分享；
- 历史 snake_case/camelCase 别名。

扫码与分享应复用项目已有 scene decoder 和 route helper，不自建不兼容协议。页面配置只使用当前 Taro 2/基础库支持的字段，并在 `app.jsx`、页面 `config` 与编译 JSON 中核对。

## 6. state、MobX 4 与所有权

项目在 `src/app.jsx` 执行：

```js
configure({ enforceActions: 'observed' });
```

因此已被观察的 MobX 数据应在 `@action`、action setter 或 `runInAction` 中修改。

选择规则：

- 少量页面私有 UI flag：`this.state`；
- 列表、分页、筛选、多请求、多消费者：页面实例 Store；
- 已有领域共享数据：复用 `src/store` 的全局 Store；
- 子组件私有交互：组件 state/局部 Store；
- 跨页临时通知：不要默认扩大全局 Store。

当前工程常见 `Store` 基类提供 `setData` action，只更新实例已有字段。使用前必须核对继承关系和字段声明，不能假定它等价于 React `setState`。

`@computed` 用于从 observable 派生的多消费者/较复杂值。数组排序先复制，避免在 computed/render 中原地修改 observable。await 后写 observable 必须回到 action；请求迟到还要有 requestId、abort 或 unmounted guard。

## 7. JSX、Taro 2 编译与数据更新

`render()` 和所有 `render*()` 必须是纯视图计算，不发请求、不注册 listener、不写 state、不创建重复 timer。

本项目 Taro 2 编译器的强约束：

- 每个 `render*` 内局部解构 `this.state`、`this.props` 和 Store 的每个模板字段；
- 不把整个 Store 对象绑定到 JSX/WXML；
- render helper 全分支返回 JSX，空分支返回稳定空 View；
- 嵌套循环使用编译器可追踪的局部变量/成员表达式；
- 列表 helper 内避免捕获 item/index 的动态 JSX ref；
- 条件 map 外包稳定 View，避免同节点生成 `wx:for` 与 `wx:else/wx:elif`；
- JSX `switch`、复杂闭包、动态组件和自由变量须检查编译 WXML/chunk。

`setState` 异步更新；MobX Reaction 执行也不证明 WXML 收到了嵌套字段。最终以编译 WXML 和运行 setData 行为为准。

## 8. 基础组件、公共组件与复用发现

基础组件从 `@tarojs/components` 引入，如 `View/Text/Image/Input/Textarea/Button/ScrollView/Swiper/SwiperItem/Picker/Canvas/Video`。事件数据通常位于 `event.detail`，不能套 Web DOM 的 `event.target.value`。

项目公共能力示例：

| 位置 | 已观察能力 |
|---|---|
| `src/components` | Page、Navbar、Tabs、Toast、Skeleton、LoadMore、Mask、FloatBtns |
| `package-common/components` | BottomPopup、ShareDialog、AddCartSheet、CompositeImage、Switch |
| `package-components/components` | GoodsWaterfall、WgLoadMore、WgActivityIndicator、Modal、SwipeAction、分享组件 |
| `wego-ui` | WgModal、WgActionSheet 等外部组件 |

名称相似只算候选。选择 `reuse` 前必须打开实现和代表性调用方，核对：

- props/default、callback payload/timing；
- controlled/uncontrolled ownership；
- loading/empty/error；
- ref/public methods；
- side effects、global Store、route/API；
- cleanup；
- 分包可引用性和包体；
- compiled behavior。

若契约完全满足，使用 `reuse`；若需新增 wrapper、数据转换、事件桥或行为补丁，使用 `project-adapter`。

## 9. 样式、尺寸、资源与导航栏

工程 `designWidth=750`，pxtransform 开启。转换产物的固定长度必须写大写 `PX`，借助 CSS
单位大小写不敏感但 Taro 2 pxtransform 只处理小写 `px` 的行为，避免源码被改写为 `rpx`。
SCSS 与 JSX 动态 helper 都保持 Kuikly 源数值并输出 `PX`，不得先乘 2；小写 `px`、`rpx`
及其他长度单位由 pre-delivery 门禁拒绝。仍需对照相邻页面和视觉证据核对字体度量与平台差异。

常见规则：

- flex 容器显式 `display:flex`；Kuikly column 默认必须补 `flex-direction:column`；
- 静态样式放 SCSS，有限动态值用 class/inline style；
- absolute 父容器通常需 relative；
- safe area、status bar、capsule、custom navbar 复用项目 Page/Navbar/systemInfo；
- `navigationStyle:'custom'` 页面自己负责顶部布局；
- 图片：CDN/HTTPS 直接 `src` 远程 URL（不落盘）；仅 `pageAssets`/`commonAssets` 类本地源在无现成路径时才拷入分包 `assets/`；控制分包体积并确认合法域名；
- 大 base64、PAG、视频、字体不直接塞进业务 JS。

### 9.1 硬性：页面 SCSS 与自定义组件样式作用域（Taro 2 / 微信）

这是**平台语法/运行时规则**，不是可选优化。微信自定义组件默认样式隔离：页面 `index.wxss` **不会**进入 `components/*` 内部节点。

当 Kuikly preserve 边界被拆成 `pages/<slug>/components/*`，且样式集中写在页面 `index.scss` 时，必须三选一（本工程常见取第 1 种）：

1. **每个**自定义组件入口声明：

```js
static options = { addGlobalClass: true };
```

2. 或组件自带 `index.scss` 并在组件入口 `import './index.scss'`（样式跟组件走，不依赖页面穿透）。
3. 或不拆自定义组件，UI 留在页面 JSX（仅当不违反 `react/no-multi-comp` / 嵌套 `renderXxx` 禁令时）。

禁止：只在页面写完整 BEM、组件 JSX 使用同名 class、却既不开 `addGlobalClass` 也不自带样式——真机表现为「像没做 UI」（暗底黑字、网格变竖排纯文本、卡片全丢），而静态矩阵仍可能因「文件里有 class 字符串」误判通过。

叶子组件 class（如 `my-sales-order-count-item`）必须有对应规则或 `@extend`；只给容器加别名不够。工程先例：`package-increase/pages/business-report/components/*` 普遍使用 `addGlobalClass: true`，新迁移必须对齐。

回归：编译后抽查组件 options；DevTools 确认经营数据白字、销售单横排、金刚区白卡片已生效。仅 `validate_ui_source_target_matrix` 通过 ≠ 样式已作用到组件。

样式作用域正确仍不等于跨组件几何正确。微信会把自定义组件宿主作为父 Flex 的直接子节点，
组件内部第一个 `View` 的宽高、flex、margin 或居中不会自动提升到宿主。每个 preserve 组件必须
声明并验证 `host_layout_contract`：内容/固定尺寸叶子通常由组件本地 `:host` 承接收口和
`flex:none`；填充组件由 `:host` 承接 `flex:1`、明确宽高及 `min-width/min-height:0`；浮层宿主
承接 position/z-index。禁止只检查内部 class。编译后需同时检查自定义组件标签和内部根节点的
computed geometry；virtual host 只有在当前 Taro 2/微信目标版本已构建与实测时才可采用。

## 10. API、响应和异步控制流

`src/service/api.js` 不是薄 `Taro.request`：它添加平台/版本参数、source-channel header、token/auth、请求频控、HTTP/业务错误处理、封禁/过期跳转，并把底层 abort 透传到 Promise。

公开调用包括 `api.get`、`api.post`、`api.postJson` 等；具体签名和返回契约必须从实现及真实调用点确认。URL 优先复用 `src/utils/url/*-url.js`。

请求实现必须覆盖：

```text
trigger → guard → before/loading
→ api method + url + params
→ network response
→ business success/failure/auth
→ normalize → Store writes
→ catch/timeout/cancel/stale
→ finally/settle
```

注意项目 interceptor 某些分支可能跳转或返回空值；调用方不能只假设 `res.data` 存在。初始请求应有有界 timeout/abort 兜底，所有分支结束 loading/refresh/footer/lock。

## 11. 路由与页面通信

`src/utils/route_utils.js` 包含：

- `pagesRoute` 业务 key 到 route；
- query 拼接/编码；
- 权限检查；
- 页面栈深度限制，必要时 redirect；
- 已存在页面时 navigateBack；
- 登录、WebView、商品、订单等领域 helper。

因此目标选择顺序是：已有领域 helper `reuse` → 通用 route adapter → Taro API direct。不要绕过 helper 复制一个裸 `Taro.navigateTo`，除非确认不需要其权限/栈/兼容逻辑。

#### `navigateToPage` / `redirectToPage` 调用契约（必读，否则全部导航静默失败）

`navigateToPage(option, params)` / `redirectToPage(option, params)` 内部走 `jumpToAppointPage`：

```js
const { url } = option;
if (pagesRoute.hasOwnProperty(url)) {        // ← 按 KEY 查表
    let route = pagesRoute[url];             // option.url 必须是 pagesRoute 的 key，如 'webview'
    if (Object.keys(params).length) route = getPagePath(route, params);  // query 走第 2 个 params 参数
    navigateTo({ ...option, url: route });
} else {
    Taro.showToast({ icon: 'none', title: '未找到对应page！' });   // ← 传完整路径会落到这里，静默不跳转
}
```

硬规则：

1. `option.url` **必须是 `pagesRoute` 的 key**（如 `'webview'`、`'home'`），**不是**完整路由字符串。传 `pagesRoute.webview + '?url=...'` 这类完整路径会被 `hasOwnProperty` 判否，弹「未找到对应page！」toast 且不跳转——表现就是「整个页面点击都无反应」。
2. query 参数走**第二个 `params` 参数**（对象），由 `getPagePath` 拼接编码；不要把 `?a=b` 手拼进 `option.url`。
3. 打开普通第三方 H5 URL 时，项目通用写法可直接使用 `pagesRoute.webview`；但打开 `${getNetBaseUrl()}/static/index.html#...` 这类**相册内部 H5** 时，必须复用 `/package-increase/pages/webview/index?encodeToken=0&url=...`（或其已验证 helper）。后者会等待小程序登录并注入 token；误用普通 `/package-album/pages/webview/index` 会让 H5 回退公众号 OAuth，出现“微信号未绑定为公众号网页开发者”的身份弹框。转换页若位于独立分包，不得 import 另一个 `package-*` 分包的 JS helper；应复用主包 adapter，或只导航到对方公开 page 合同。
4. 选用 `navigateToPage` 前，先打开 `route_utils.js` 核对：①`pagesRoute` 是否有该 key；②是否存在领域 `navigateToXxx` helper 已封装权限/栈/编码——有则优先 reuse。

Taro 官方导航语义：`navigateTo` 保留当前非 tabBar 页面，`redirectTo` 替换，`switchTab` 打开 tab，`reLaunch` 清栈，`navigateBack` 返回。页面栈有限，项目 helper 进一步封装了策略。

页面通信优先按业务语义选择：服务端已保存则返回后重请求；一次性父子页用 EventChannel（须验证 Taro 2/基础库与项目用法）；广播复用现有 eventBus；真正共享状态用 global Store；跨会话才用 Storage。

## 12. 列表、刷新、分页与滚动

普通长列表优先页面自然滚动；局部固定区域才用明确高度的 `ScrollView`。大型瀑布/商品列表先核对项目 `GoodsWaterfall` 等组件。

列表必须包含：

- response → normalize → state/computed → rows 的数据链；
- 稳定业务 key；
- loading/content/empty/error；
- refresh、pagination、noMore、dedup、防重；
- append/replace 和页码推进时机；
- row events、曝光、selection；
- scroll restore/sticky；
- 非空 fixture 运行验证。

`onReachBottom` 是 Page 事件；`ScrollView.onScrollToLower` 是容器事件。下拉刷新结束必须调用 `Taro.stopPullDownRefresh` 或对应 refresher finish。

## 13. 平台能力、权限、分享与媒体

先搜索当前项目 helper/组件，再考虑 Taro/微信 API。常见能力包括 storage、clipboard、media、upload/download、filesystem、location、scan、Bluetooth、Canvas、Video、Lottie、WebView、navigateToMiniProgram。

权限流程不是单次 API：需要能力检测、申请、拒绝、openSetting/替代路径、错误提示、隐私声明和真机验证。

小程序分享由 `onShareAppMessage`、合法 `openType='share'` 按钮、path/query/scene、imageUrl/海报和埋点共同构成。真实页面存在同步/异步分享分派和按钮/menu 差异，不能把 App share bridge 映射成普通点击函数。

Canvas、Video、Input/Textarea 等需关注原生层级、异步节点、DPR、临时文件、页面隐藏暂停和资源释放。PAG 与 Lottie 不等价。

## 14. 公共方法、事件与清理

公共方法分布在 `src/utils`、domain helper、Store 和组件 public methods。复用前分析参数、返回值、side effects、error/timeout、global state、平台 guard 和调用方，不能只按函数名匹配。

常见 listener 包括 `wx.onKeyboardHeightChange`、screen capture、network、IM、eventBus、IntersectionObserver、timer/reaction。注册时保存同一个 callback/handle，卸载时用匹配的 `off/clear/dispose/abort/disconnect`。用新匿名函数调用 `off` 通常无法移除原监听。

清理表至少覆盖：

| Resource | Created | Handle | Cleanup | Late-write guard |
|---|---|---|---|---|
| request | action | abort/requestId | abort/invalidate | yes |
| listener | didMount | function ref | off same ref | n/a |
| timer | action | timer id | clear | yes |
| reaction | didMount | disposer | dispose | n/a |

## 15. 目标工程分析流程

映射中间模型之前：

1. 读取 `references/miniapp/miniapp-framework.md` 和 `references/mapping/mapping-rules.md`。
2. 读取 `package.json`、`config/index.js`、`src/app.jsx` 的相关配置。
3. 按 IR 关键词搜索现有 route、Page、Store、API URL、component、helper、asset。
4. 打开所有可信候选实现和代表性调用方。
5. 建立 target capability inventory：路径、public contract、ownership、side effects、constraints、verification。
6. 只有契约验证通过才能标记 `reuse`；路径/名称匹配仍是 pending。

建议搜索：

```bash
rg -n 'businessKey|route|apiPath|ComponentName|helperName' src
rg -n 'import .*Candidate|<Candidate|Candidate\(' src --glob '*.js' --glob '*.jsx'
```

### 15.1 真实页面模式抽样结论

以下结论来自当前仓库页面和公共组件抽样，作为后续迁移的默认约束；若目标分包有更近的局部约定，以局部约定优先。

| 维度 | 项目内稳定模式 | 迁移要求 |
|---|---|---|
| 页面形态 | `Taro.Component` 类页面 + `config = {}` | 默认生成类页面，不主动引入 Hooks/TypeScript/函数式页面 |
| 状态 | 页面 `this.state` + 页面实例 Store + 全局 Store 注入 | 区分局部 UI、页面业务状态和跨页全局状态；不要把所有 Kuikly state 塞进 global Store |
| Store | MobX 4、decorator、`setData`/action 写入 | await 后写 observable 要通过 action/runInAction 或已有 setter |
| 路由 | `pagesRoute` + 领域 `navigateToXxx` helper | 先查 helper，再使用裸 Taro 导航；需要保留权限、栈深和编码策略 |
| 请求 | `@service/api` + `utils/url/*` | 默认不直接 `Taro.request`；保留 interceptor、token、source header、封禁/过期跳转和频控 |
| 生命周期 | didMount 初始加载，didShow 返回刷新/曝光，didHide 暂停，willUnmount 清理 | Kuikly appear/disappear/destroy 必须区分；show/hide 可重复 |
| 页面事件 | `onPullDownRefresh/onReachBottom/onPageScroll/onShareAppMessage` | 页面 `config` 与 handler 同步生成，并在请求结束收口 |
| 组件 props | `defaultProps`、`PropTypes`、callback props 并存 | 组件转换时写明默认值、受控字段和事件 payload |
| 事件 | `onClick` 为主，数据经闭包或 `data-*`/`event.currentTarget.dataset` | 输入类组件读取 `event.detail.value`；不要使用 Web DOM 的 `event.target.value` |
| 列表 | Page 自然滚动和局部 `ScrollView` 混用 | `ScrollView` 必须给高度/滚动方向；长列表必须有 key、防重和 noMore |
| 分享 | 页面 `onShareAppMessage` + `Button openType='share'` + dataset | 区分菜单分享、按钮分享和异步海报/图片生成 |
| 样式 | `index.scss`、全局 class、pxtransform、少量 inline style | 静态样式放 SCSS；动态尺寸用项目 `pxTransform`/Taro `pxTransform` |
| 原生能力 | Canvas、Video、WebView、上传、支付、隐私授权等都走项目封装或微信能力 | 需要 DevTools/真机验证，不能仅凭 build 通过 |

### 15.2 官方文档目录到本工程能力的对应

Taro 官方文档把能力大致分为框架、组件、API、配置、CLI/构建和多端差异。本项目只采用其中与 Taro 2.1.6、小程序目标、现有编译链兼容的子集：

- 框架/生命周期：对应 `Taro.Component`、App/Page 生命周期、页面配置和页面事件。
- 组件：必须从 `@tarojs/components` 引入基础组件；项目组件从当前目录、`components`、`package-common/components`、`package-components/components`、`wego-ui` 复用。
- API：优先项目封装；无封装时才使用 `Taro.*`，微信独占能力须标记平台差异并验证。
- 配置：全局在 `src/app.jsx`，构建在 `config/index.js`，页面局部在页面类 `config`；新增路由必须和分包 root/包体一致。
- 样式/尺寸：设计稿宽度 750；SCSS 使用 pxtransform；运行时动态尺寸不能假设浏览器 CSSOM。
- 多端能力：当前迁移目标是微信小程序；保留 Taro 多端写法不是优先目标，微信独占 API 需清晰隔离。

## 16. 官方 Taro 规范在本项目中的落地

官方 `spec-for-taro` 的核心约束是：写的是受 Taro 编译器和目标小程序运行环境约束的类 React 代码，不是浏览器 React，也不是原生小程序裸写法。映射到本项目时执行以下规则。

### 16.1 代码结构与编译限制

- 组件首字母大写，基础组件从 `@tarojs/components` 显式引入；不使用运行时动态组件名来决定 WXML 节点。
- Taro 2 对同文件多组件和函数式组件有限制；页面入口文件只定义并默认导出一个 Page/Component，内部抽象优先写成 render helper，复杂复用再拆独立文件。
- JSX 中的条件、循环和 render helper 必须能被 Taro 2 编译器静态追踪；复杂分支拆成稳定 helper 或子组件。
- 不在 render 中访问浏览器 DOM/BOM；节点测量使用 `Taro.createSelectorQuery`/微信 selector query，并处理异步结果。
- 不在 render 中执行副作用；请求、订阅、埋点、timer、observer 都放生命周期或事件中。
- 不把 Taro 3/4 的 Hook、React 18、Vue、CSS Modules 默认写法带入 Taro 2 项目。

### 16.2 事件、props 和数据流

- 事件名按 Taro/项目约定使用 `onClick/onInput/onChange/onScrollToLower` 等，事件值从 `event.detail` 或明确的 dataset/callback 参数读取。
- 组件入参必须有默认值和回调空函数兜底；迁移自 Kuikly `Attr/Event` 时区分父传 props、组件私有 state、Store 派生值。
- 受控表单使用 `value + onInput/onChange`，并处理小程序中文输入、focus、cursor、maxlength。
- 不依赖事件对象的 Web DOM 字段；需要 target/currentTarget 时只读取小程序事件支持字段。

### 16.3 样式、组件和平台差异

- 样式遵守小程序 CSS/WXSS 能力边界；复杂选择器、全局继承、DOM 层叠、z-index 与原生组件层级都要实测。
- **自定义组件样式隔离（强制）**：页面 `index.scss` 默认不作用于 `components/*` 内部。拆分 preserve 组件后必须 `addGlobalClass: true`，或组件自带 SCSS；详见 §9.1。把「SCSS 文件里有规则」当成「真机已生效」属于门禁盲区。
- 官方基础组件的属性以 Taro 2 文档为准；如新版文档新增属性但 Taro 2.1.6 或当前基础库不支持，不可直接使用。
- `Canvas/Video/Map/Input/Textarea/WebView` 属于高风险原生组件：关注层级、隐藏/销毁、上下文释放、临时文件、权限和真机差异。
- 分享、支付、隐私授权、打开小程序、订阅消息等不是普通按钮点击；必须满足小程序合法 `openType`、页面生命周期和平台审核限制。

### 16.4 官方规范合规检查清单

生成或修改代码后，除项目自身 validator 外，还要人工/脚本检查：

1. 没有引入 Taro 3/4 API、Hooks 或不兼容依赖。
2. 没有浏览器 DOM/BOM、`document/window/localStorage` 等直接访问。
3. 基础组件均从 `@tarojs/components` 引入，Taro API 从 `@tarojs/taro`/项目 helper 引入。
4. 页面/组件默认导出正确，页面 `config` 与 `app.jsx` 注册一致。
5. render helper 全分支返回可编译 JSX，列表 key 稳定，条件与循环不会生成冲突 WXML。
6. 事件 payload、dataset、表单值读取符合小程序事件模型。
7. 样式和动态尺寸符合 `designWidth=750` 与 pxtransform 约定；**凡页面私有自定义组件，已设 `addGlobalClass` 或组件自带 SCSS**（§9.1），抽查关键区块真机/DevTools 样式已生效。
8. 需要微信环境的能力已有 DevTools/真机验证项；未验证必须保留 pending。

## 17. 验证门禁与常见陷阱

必须验证：

- route 已注册且普通、share、scene 入口可达；
- lint 和相关 Taro weapp 实际 build；
- 编译页面 `index.js/index.wxml` 存在且非空；
- `render*` scope 检查；
- 编译 WXML 不绑定整个 Store，不冲突组合指令；
- JSX helper 有声明和调用；
- 非空列表至少渲染一行；
- 请求所有 settle 分支退出 loading；
- listeners/timers/reactions/requests 清理；
- 在 DevTools/可用运行环境打开真实 route，确认根节点挂载、首屏预期 UI 可见、控制台无未捕获异常和 `_createData` 自由变量；
- permission/share/media/Canvas/层级用 DevTools/真机验证。

“编译通过”和“不会白屏”是两个独立门禁。非空 WXML 只能证明生成了模板，不能证明运行时 Store、helper、请求和生命周期没有异常。若无法执行页面运行验证，必须保留 `runtime_no_white_screen: pending`，不得宣称转换完成。

常见错误：使用 Taro 3 API、Hooks 改写旧类页面、裸 `Taro.request` 绕过项目 interceptor、裸路由绕过权限/栈策略、Store 单例导致串页、await 后非法写 MobX、index key、无界 `.map`、ScrollView 无高度、匿名 `off` 无法注销、只看 build 不看编译 WXML、**页面 SCSS + 拆分自定义组件却未 `addGlobalClass` 导致样式全丢（像未做 UI）**。
