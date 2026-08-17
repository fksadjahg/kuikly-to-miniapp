# 交互一致性合同

本文规定如何把 Kuikly 中“用户做了什么，页面随后发生什么”转换成可审计合同。事件、方法、请求和路由各自有 mapping 仍不等于交互一致；必须证明它们按原顺序组成同一条行为链。

## 1. 适用范围

以下入口必须建立 `interaction-contracts.json` 条目：

- `click/doubleClick/longPress/pan/touch*`；
- 输入、选择、提交、搜索、排序、筛选、刷新、加载更多；
- 弹层打开、确认、取消、遮罩关闭；
- 页面跳转、返回、关闭、跨页回传和返回后刷新；
- 分享、授权、支付、订阅消息、打开其他小程序等平台手势；
- 组件 Event callback、imperative ref 和会产生用户可见结果的 pager event。

纯布局计算、无用户可见结果的内部 helper 不单独建合同，但必须作为所属交互的 action/effect 证据。

## 2. 一条合同必须回答的问题

每条 required 交互必须记录：

1. **触发**：哪个 UI/生命周期/回调，以何种事件和 payload 触发。
2. **前置条件**：登录、权限、数据完整性、loading lock、debounce/throttle、early return。
3. **有序动作**：埋点、状态写入、弹层、请求、事件、导航的先后顺序。
4. **分支**：成功、业务失败、网络失败、超时、取消、权限拒绝、重复点击和销毁后的迟到回调。
5. **可见结果**：UI、loading/disabled、Toast/Modal、列表、选中态、页面栈、目标页参数。
6. **返回语义**：返回值、EventChannel/eventBus、返回后重请求、状态恢复和滚动恢复。
7. **目标证据**：Taro handler、Store/action、API、route helper 和编译/运行证据。

不知道的源端事实必须标为 `source-review-required` 并继续查源码，禁止用合理猜测补齐。确认属于平台差异时才允许 `manual/degraded/unsupported/accepted-difference`，并写 disposition。

## 3. 合同结构

```json
{
  "schema_version": "1.0",
  "interactions": [
    {
      "interaction_id": "interaction.header.invite_click",
      "delivery_tier": "required",
      "source_ids": ["event.FriendsPage.120.click", "route.FriendsPage.168"],
      "source_trigger": {
        "owner": "FriendsHeader",
        "node": "InviteButton",
        "event": "click",
        "payload": {},
        "evidence": [{"path": "FriendsPage.kt", "line": 120}]
      },
      "guards": ["loggedIn", "notSubmitting"],
      "ordered_actions": ["trackClick", "setSubmitting", "loadInviteInfo"],
      "branches": {
        "success": ["openInvitePage"],
        "business_error": ["showBusinessMessage"],
        "network_error": ["showRetryMessage"],
        "timeout": ["releaseSubmitting"],
        "cancel": [],
        "permission_denied": [],
        "duplicate_trigger": ["ignore"],
        "late_result_after_destroy": ["ignore"],
        "finally": ["clearSubmitting"]
      },
      "observable_results": ["invite page opened once", "loading settled on every branch"],
      "navigation": {
        "destination": "resolved route or H5 URL",
        "mode": "navigateTo",
        "open_helper": "verified project route helper",
        "params": {"source": "header"},
        "param_encoding": "project helper",
        "permission_or_login": "loggedIn guard",
        "stack_policy": "project helper",
        "return_channel": "none",
        "return_behavior": "none",
        "failure_behavior": "source-equivalent feedback"
      },
      "presentation": null,
      "target_contract": {
        "handler": "handleInviteClick",
        "state_owner": "pageStore",
        "effect_order": ["trackClick", "setSubmitting", "loadInviteInfo", "openInvitePage"],
        "settle_owner": "handleInviteClick finally",
        "target_evidence": []
      },
      "verification": {
        "static": "pending",
        "runtime": "pending",
        "cases": []
      },
      "status": "source-review-required",
      "differences": [],
      "disposition": null
    }
  ]
}
```

字段允许增加，不允许删除 required 语义。无导航的交互使用 `"navigation": null`。空数组表示已确认该分支无动作；`"unresolved"`、缺字段或含糊自然语言表示尚未确认。

源调用方命中 PopViewSelect/PopOver/ActionSheet/Modal 时，`presentation` 不能为 null，必须记录
`kind/anchor/placement/mask/dismissal/target_adapter`。`kind=anchored-popover` 不得用底部 sheet
通过。`navigation.mode=webview` 时还必须记录 `destination_kind/identity_strategy/target_adapter`；
内部鉴权 H5 不得把普通 WebView 或公众号 OAuth 当作等价身份策略。未命中这两类风险的合同不增加字段。

## 4. 四道交互门禁

### Gate I1 — 入口覆盖

`events`、`routes` 中每个 required `source_id` 必须至少被一个合同的 `source_ids` 引用。一个交互可覆盖多个 source item，但禁止用一个“页面全部点击”合同聚合无关入口。

### Gate I2 — 源链完整

生成业务代码前运行：

```bash
python3 scripts/interaction_contracts.py validate \
  --source-analysis <source-analysis.refined.json> \
  --contracts <interaction-contracts.json> \
  --stage map
```

required 合同必须有 trigger、guards、ordered actions、完整 branches、observable results；导航合同还必须有 destination、mode、open helper、params、返回和失败语义。`source-review-required`、`unresolved` 会阻断生成。
弹层/WebView 风险命中时，presentation 或 adapter 分类的任一 unresolved 同样阻断生成。

I2 不接受“结构存在但语义为空”的合同：`ordered_actions` 与 `observable_results` 必须
非空；`TODO`、`TBD`、`placeholder`、`handle event` 等占位文本一律失败。源端确认无
guard 时必须显式写 `source_no_guards=true`；全部分支逐项对照后必须写
`branches_reviewed=true`。自动草稿默认不满足这两个审阅声明。

自动草稿允许把同一 `source_node` 上的 `touchDown/touchUp/click/longPress` 合并成一条
`gesture_family` 合同，并在 `source_ids` 保留所有原子事件。草稿应附有限源码窗口、
call/guard candidates 和审阅 checklist；这些仅用于减少定位成本，逐源码确认后必须写
`source_review.status=reviewed` 才能通过 I2。不同节点、不同可见结果、不同 route 或
不同弹层形态不得为了减少数量而聚合。

### Gate I3 — 目标链完整

实现后合同必须填写 handler、state owner、effect order、settle owner 和逐项 `target_evidence`。静态验证必须为 `passed`；accepted difference 必须有书面 disposition。

### Gate I4 — 运行验收

交付前运行：

```bash
python3 scripts/interaction_contracts.py validate \
  --source-analysis <source-analysis.refined.json> \
  --contracts <target>/interaction-contracts.json \
  --stage deliver
```

每个 required 合同的 `verification.runtime` 必须为 `passed`，并至少有一个 case。测试应覆盖主成功
路径，并按源码实际存在的失败、取消、权限、重复点击和返回刷新分支补充用例。完整转换由
`devtools_runtime_gate.py` 自动打开微信开发者工具，并要求 IDE/WXML/WXSS/console 零错误、首屏
可见、当前 hash 回执以及源/目标 interaction evidence；DevTools/GUI/源页基准不可用时形成外部
blocker，不得用 `pending-runtime` 宣称完成。`pending-runtime` 只允许显式 partial/audit。

## 5. 导航专项规则

导航合同逐项核对：

- destination 与 page/H5/mini program 身份；
- query key、类型、默认值、编码和大对象传递方式；
- `navigateTo/redirectTo/switchTab/reLaunch/navigateBack`；
- 项目 helper 的登录、权限、栈深和已存在页面策略；
- 跳转前保存、埋点和 loading/lock；
- EventChannel/eventBus/服务端保存后的返回重请求；
- 跳转失败、取消、重复点击和返回后页面可见状态。

只证明“调用了 `navigateTo`”不能通过。

## 6. 维护性注释

目标 handler 的中文注释应引用 `interaction_id`，说明触发时机、guard、状态/副作用所有权、关键顺序、失败收口、导航/返回语义及对应 Kuikly 合同。注释不能替代合同字段、实现或验证证据。
