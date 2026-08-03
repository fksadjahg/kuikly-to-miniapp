# 页面转换任务编排

## 目标

在不放松 Gate A/B/C 的前提下，自动拆解单页转换任务，缩短只读分析、计划补全和独立校验的墙钟时间。主 agent 始终负责源码事实、共享产物合并、目标代码写入和最终交付声明。

## 启动规则

完成 `prepare_conversion.py` 并读完其全部产物后，主 agent 必须评估是否拆分。满足下列任一条件时默认拆分，不必等待用户再次确认：

- refined required + supporting 能力不少于 12 项；
- 源文件和递归依赖合计不少于 8 个；
- 存在至少 2 个独立的交互、组件或视觉区域；
- 同时需要目标复用搜索、mapping 补全和交互合同整理；
- 进入交付验证后，有至少 2 个互不修改代码的检查可独立运行。

小页面、仅审计一个明确问题、没有可用子 agent，或拆分成本高于收益时由主 agent 直接执行，并在进度说明中简述原因。

评估不得只靠主 agent 临时判断。监督器必须运行：

```bash
python3 scripts/conversion_supervisor.py plan \
  --work-dir /tmp/kuikly-to-miniapp/<slug> \
  --target <target-dir>
```

并以 `task-graph.json.should_split`、`recommended_workers` 和 `tasks` 为执行事实源。
无法启动子 agent 时按图串行消费，不能把任务图标为已完成或直接跳过。

## 串行骨架

以下顺序不可被并行任务跨越：

```text
准备工作区
  -> Gate A
  -> 并行规划窗口
  -> 主 agent 合并
  -> Gate B
  -> 单写者实现
  -> 并行只读验证窗口
  -> 主 agent 修复与证据合并
  -> Gate C / final report
```

Gate A 未通过不得派发 mapping 或实现任务。Gate B 未通过不得写业务代码。Gate C 和最终报告只能由主 agent 在全部结果合并后执行。

## 并行规划窗口

Gate A 通过后，按页面规模选择 2–4 个子任务；通常不超过 4 个并发 worker。优先按产物边界拆分：

| Worker | 输入 | 输出 | 权限 |
|---|---|---|---|
| target-reuse | refined analysis、target candidates、miniapp 搜索范围 | 候选路径、契约和副作用证据 | 只读 |
| mapping | refined analysis、mapping draft、mapping rules | 按 `source_id` 的补全建议和阻塞项 | 仅写 worker 私有文件 |
| interactions | required gestures/routes、interaction draft | 完整有序交互合同建议 | 仅写 worker 私有文件 |
| ui-components | `ui-outline.draft.json`、AST/UI tree、component inventory、assets | `parallel/ui-components/ui-outline.json` | 仅写 worker 私有文件 |

### 轻量 UI outline

当同一页面 owner 至少有 2 个 `boundary_policy=preserve` 的一级区域时，监督器必须生成
`ui-outline.draft.json`。静态组件 demo 不启用；需要启用时，即使只有 2 个 worker 名额，
也必须保留 `ui-components`。

该 worker 只审核一级区域，不展开每个 UI 节点。每个区域记录：顺序、显示条件、粗粒度
布局（行/列/列表/Swiper/弹层及主要尺寸或背景）、数据源、资产、可见文案、目标策略和
源码证据。候选若是嵌套区、技术 wrapper、纯状态 owner、重复插槽或平台不可见内容，
必须在 `candidate_dispositions` 中明确说明，不能静默丢弃。

主 agent 将审核结果合并为工作区根目录的 `ui-outline.json`，再运行
`scripts/ui_outline.py validate`。它只保证模块覆盖、顺序和条件不丢失，不替代 Gate C
逐节点、逐属性、截图或 runtime 校验。

给每个 worker 的任务说明必须包含：

- 明确输入路径和必须阅读的阶段 reference；
- 唯一任务 ID、负责的 `source_id` 或能力范围；
- 允许读取和写入的路径；
- 禁止修改的共享文件和目标业务目录；
- 固定返回格式：结论、逐项证据、阻塞项、建议 patch 或私有产物路径；
- 不得自行宣布 Gate 通过或页面完成。

不要让多个 worker 直接编辑 `mapping-inventory.draft.json`、`interaction-contracts.json`、`conversion-report.json` 或同一目标目录。worker 输出写入工作区的 `parallel/<task-id>/`；主 agent 校验来源位置、去重并合并到共享事实源。

每个 task 的状态必须由主 agent 更新为
`pending|running|completed|failed|merged`；只有 `merged` 才能作为 Gate B 输入。worker
口头返回不替代私有产物和逐项证据。

## 单写者实现

业务实现阶段默认由主 agent 单写。只有目标被明确切分为互不引用、互不共享状态、互不修改路由或报告的独立文件时，才可派发代码 worker；每个文件必须只有一个 owner。

以下文件和操作始终由主 agent 独占：

- 页面 `index.jsx`、页面 Store、路由注册及共享组件修改；
- `mapping-inventory.draft.json`、`interaction-contracts.json`、`conversion-report.json`；
- mapping evidence 同步、冲突解决、构建修复和最终报告；
- 对 shared component、API wrapper、全局配置的任何写入。

若 worker 发现必须修改 owner 外文件，只返回建议，不得扩大写入范围。

## 并行验证窗口

目标代码稳定后，可并行运行互不写源码的检查，例如：

- mapping/component/adversarial coverage；
- maintainability、import/export、route、render-scope 静态检查；
- UI 静态矩阵和资产核对；
- 已有 runtime/截图证据的独立复核。

完整 `build:weapp`、会写同一报告的命令、DevTools 同一会话操作和自动修复循环保持串行。并行检查失败后，先由主 agent 汇总根因，再进行一轮集中修复，避免多个 worker 竞争改码。

## 合并与失败处理

主 agent 合并前逐项验证：

1. 每条结论能定位到源码、目标源码或编译/runtime 证据。
2. 同一 `source_id` 的冲突结论按源码事实和更强证据裁决，不按多数票。
3. worker 未覆盖、低置信度或冲突项回到主 agent，不得默认为完成。
4. 多区域页面合并后运行 `scripts/ui_outline.py validate`，再把结果交给 Gate B。
5. 合并后重新运行对应 Gate；worker 的“通过”结论不能替代脚本门禁。
6. 任一 worker 失败、超时或不可用时，主 agent 接管该分片并继续，不得因此跳过产物。

在进度更新中简要说明拆成了哪些任务、哪些已合并以及当前门禁；最终 `conversion-report.md` 仍只报告可验证的页面转换事实，不记录 agent 数量作为质量证据。
