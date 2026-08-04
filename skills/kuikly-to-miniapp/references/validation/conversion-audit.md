# 转换验收报告规范

每次生成并完善 Kuikly → Taro 页面或组件后，都必须执行构建、源码/WXML检查、运行场景验证和语义等价审计，然后在目标目录生成一份中文报告。转换审计回答的是：**Kuikly 侧已经实现的能力，在小程序侧是否实现、是否等价、差异是否可接受**。

```text
<work-dir>/mapping-inventory.resolved.json  # 机器映射与审计证据，不复制到目标目录
<target>/conversion-report.md               # 唯一交付报告，供开发、测试和业务查看
```

不再生成目标侧机器报告或 `conversion-audit/` 子目录。源清单、目标清单和差异结果写入
工作区 mapping 的 `audit` 字段，最终只渲染到目标侧 Markdown。

## 语义功能 ID

源端与目标端通过稳定 `source_id` 对齐，不通过 Kotlin/JSX 文本相似度对齐：

```text
param.user_id
state.loading
lifecycle.created
request.load_user
component.friend_item
style.avatar_radius
```

每个 mapping entry 必须包含 `source_id`、`source`、`category`、`mapping_level`、`target`、`decision`、`status`、源/目标证据和验证结果。

最小合法字段：

```json
{
  "source_id": "event.confirm_click",
  "source": "DialogEvent.onConfirm",
  "category": "event",
  "source_evidence": ["Dialog.kt: onClick { event.onConfirm() }"],
  "mapping_level": "direct",
  "target": "KuiklyDialog.props.onConfirm",
  "target_evidence": ["index.jsx: onClick={onConfirm}"],
  "decision": "保持确认回调语义",
  "status": "implemented",
  "differences": [],
  "verification": ["demo 点击确认按钮更新 lastAction"]
}
```

缺少 `source`、`category`、证据、目标或验证字段时，不能作为完整审计依据。

## 三层证据

- `declared`：目标源码存在字段、方法或节点。
- `implemented`：映射清单证明完整执行路径已落到目标代码。
- `verified`：开发者工具、真机或确定性运行测试已经通过。

构建、静态扫描或名称命中不能将能力直接升级为 `verified`。

## 状态和评分

| 状态 | 分值 | 含义 |
|---|---:|---|
| `equivalent` | 100 | 行为已实现并具有运行证据 |
| `accepted-difference` | 50 | 存在书面接受的差异 |
| `partial` | 50 | 目标实现不完整 |
| `contract-mismatch` | 50 | 源/目标契约不一致 |
| `missing` | 0 | 没有目标实现 |
| `unverified` | 不计最终分 | 已静态实现但缺少运行证据 |

- 功能准确度：非视觉能力的已验证平均分。
- 视觉准确度：先由逐节点/逐属性源码矩阵确定可静态证明的结构、内容与几何等价；同账号、同数据、同视口截图可用时再校验平台渲染差异。
- 综合准确度：功能 70% + 视觉 30%。
- 任一正式分数低于 80 分，不满足交付门禁。
- 缺少运行环境时，运行行为保持“待验证”；UI 若通过 `ui-source-target-validation.json`，可确认静态结构、内容和像素合同，但不得声称已验证字体引擎、图片解码、safe-area 或设备渲染。
- 缺少截图不允许跳过 UI，也不应把全部静态视觉事实降成待验证；源端和目标端代码中可直接证明的尺寸、对齐、间距、圆角、字体或资产差异必须立即判为 `partial` 或 `contract-mismatch`。不得把多个独立视觉约束合并成一个宽泛 `style.*` 项后全部标记为 `unverified`。

### 静态视觉契约门禁

在截图比较前，审计必须输出源/目标视觉约束矩阵，逐项列出节点、属性、源值/表达式、目标值/规则、单位换算依据、适用状态和证据位置。以下任一情况都阻止视觉交付：

- Foundation/ComposeView 依赖未展开，导致真实高度、圆角或内部对齐未知；
- 父级对齐语义被移动到子节点 margin 且没有等价证明；
- 明确尺寸、padding、margin、radius、字体或图标值不一致且无书面 disposition；
- 动态测量或左右空间补偿被删除，却未验证所有代表性左右内容组合；
- 只有构建/WXML 证据，没有静态几何矩阵和匹配截图；
- **视觉保真三硬规则失败**（见 `references/mapping/mapping-rules.md` §7.4，**全局共性，非单页特例**）：
  - 规则 A：`Image`/`ImageSpan` 被静默映射为语义 `Text`/`shortLabel`；或 CDN 被错误 `copy-local`；
  - 规则 B（漏源码条件）：`copy_matrix` 缺默认支，或目标用更严条件吞掉默认文案；
  - 规则 C（自创无源 UI）：目标出现源清单没有的可见文案/控件（`extra-ui`）；
  - `pageAssets` 未进入 `asset_inventory` 或未解析到可加载目标。

审计报告应单独列出 `asset_inventory` 覆盖率（并区分 cdn vs page_assets 落盘策略）、`copy_matrix` 分支覆盖率（须含默认支）和 `extra-ui` 差集。新发现的视觉差必须抽象进 §7.4 / pitfalls 共性条目，禁止只写「某页缺某句」。

## 中文 Markdown 必须说明

1. 原页面共发现多少能力。
2. 已映射、已实现、已验证多少项。
3. 哪些功能缺失、部分实现或契约不一致。
4. 哪些能力存在降级或已接受差异。
5. 哪些能力仍需人工、开发者工具或真机验证。
6. Taro构建、编译JS/WXML、render作用域和WXML绑定检查结果。
7. 功能准确度、视觉准确度和综合准确度。
8. 低于80分或无法评分的具体原因和证据。
9. 是否满足交付门禁。

## 生成命令

优先使用强制落盘包装器：

```bash
python3 scripts/finalize_conversion_report.py \
  --source-analysis /tmp/kuikly-to-miniapp/<slug>/source-analysis.json \
  --mapping /tmp/kuikly-to-miniapp/<slug>/mapping-inventory.resolved.json \
  --source /absolute/path/to/Source.kt \
  --miniapp-root <miniapp-root> \
  --target <target-source-directory> \
  --compiled-target <compiled-target-directory> \
  --output-md <target-source-directory>/conversion-report.md \
  --strict
```

统一调用 `finalize_conversion_report.py`。它读取工作区 mapping 证据，把内部审计结果写回
工作区并在目标目录生成 `conversion-report.md`；审计阻塞时仍覆盖旧 Markdown。`--strict`
在任一强制门禁未通过时返回非零状态。

即使 `--strict` 因源分析不干净、mapping 不完整、构建失败、运行证据缺失或分数不足而失败，也必须写出中文 `conversion-report.md`。失败报告要说明阻塞层、具体原因和下一步，不能因为未通过就没有报告。**没有 `conversion-report.md` 视为转换会话未完成。**

业务代码生成前还必须通过 `enforce_generation_gates.py --stage generate`（见 `references/workflow/generation-gates.md`）。

## 交付门禁

- 源码覆盖未截断，`unexpanded_dependencies`、未解析依赖、过收集调用点和 `analysis_blockers` 均已解决。
- `source-analysis.json` 必须是审阅后的最终源语义产物；如果未确认业务语义仍存在，不能进入语义等价审计。
- `unresolved` 仅表示已确认源能力在 Taro/小程序侧无法直接等价实现或需要人工决策；这类项必须同步在 mapping/report 中分类为 `manual`、`degraded`、`unsupported` 或 `accepted-difference`，写明差异、影响和人工处置。已书面接受的 unresolved 差异不计为转换不准确。
- `mapping_inventory` 对 `source-analysis.json` 中每个源能力都有唯一条目，且条目字段完整。
- `public_methods` 中每个公开/扩展方法均有独立 mapping，禁止按文件或 helper 族聚合；契约型条目的 `target_contract` 非空，并已逐项核对参数、默认值、回调、返回值、控件语义和副作用。
- `missing`、`partial`、未接受 `contract-mismatch` 均为 0。
- 核心能力没有 `unverified`。
- Taro构建、编译JS/WXML、render作用域和WXML绑定检查通过。
- 列表页通过非空数据验证，Loading所有结果分支可以结束。
- 功能、视觉和综合准确度均有有效证据且不低于80分。
- 需要开发者工具或真机的关键场景已经验证。

只要存在失败、关键待验证或无法评分项，就必须输出原因并标记“不满足交付门禁”。
