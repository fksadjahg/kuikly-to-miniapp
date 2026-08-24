# 页面转换任务编排

## 目标

在不放松 Gate A/B/C 的前提下，自动拆解单页转换任务，缩短只读分析、计划补全和独立校验的墙钟时间。主 agent 始终负责源码事实、共享产物合并、目标代码写入和最终交付声明。

## 启动规则

所有 Page/ComposeView 先运行同一 Probe 和 Gate A，不预先选择“简单/复杂/页面”分支。Gate A
通过后，监督器按 Probe 风险、实际覆盖和未决策能力组决定是否拆分。以下事实只用于证明存在
独立工作包，不能把 AST builtin、视觉原子、touch phase 或重复 delivery atom 当成复杂度：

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
若基础组件被判为 L3/L4，或 raw atom score 与 decision score 明显背离，主 agent 必须把它视为
classifier 异常，禁止机械派发。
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

### 低风险自然收敛

`source_kind=component` 且无 request/route/storage/module/event bus/platform effect，源码覆盖完整，
正向业务文件、公开合同、gesture family、入口 UI 节点和唯一 preserve 依赖均在监督器上限内时：

- `complexity=L1-component-fast-path`、`should_split=false`、`tasks=[]`；
- 页面级 UI outline 不启用，嵌套 Badge/Link 等仍保留 component boundary；
- mapping/interaction 保持逐 source ID，implementation queue 聚合为 contract、render、adapter
  工作包；
- source kind 不决定 target kind，显式 Demo page 继续按 page build/route 验证。

这是统一流水线在没有提升信号时的自然结果，只压缩人工决策单位，不删除审计事实，不跳过
Gate A/B/C、隔离构建或报告。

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

所有 worker 默认 `fork_turns=none`，先读监督器生成的 `planning-brief.json`。每个 worker 的共享
声明输入不得超过 64 KiB；canonical source-analysis/mapping 只能按分配 source ID 定点查询，
禁止整文件注入上下文。`conversion-plan.json` 尚未生成时不得列为 planning worker 输入。
`planning-brief.json` 超限时 Supervisor 自动把完整索引移到 `planning-feature-index.json`，brief
只保留分类计数和有限样本；这不授权 worker 整体读取索引，只能按分配类别/source ID 定点查询。

Worker 启动后 30 秒内应返回阶段 checkpoint，90 秒内应产生首个实质结果（私有产物、明确
source_id 结论或目标 diff）。首次无进展时中断并收窄为 implementation-only/source_id-scoped
任务；第二次无进展由主 agent 接管，不再新增规划或诊断 Agent。发现输入超限、重复读取 canonical
整文件或基础组件被异常判为 L3/L4 时，先停止派发并修正分类器/切片。

不要让多个 worker 直接编辑 `mapping-inventory.draft.json`、`interaction-contracts.json`、
工作区审计证据或同一目标目录。worker 输出写入工作区的 `parallel/<task-id>/`；主 agent
校验来源位置、去重并合并到共享事实源。

每个 task 的状态必须由主 agent 更新为
`pending|running|completed|failed|merged`；只有 `merged` 才能作为 Gate B 输入。worker
口头返回不替代私有产物和逐项证据。

## 单写者实现

业务实现阶段默认由主 agent 单写。只有目标被明确切分为互不引用、互不共享状态、互不修改路由或报告的独立文件时，才可派发代码 worker；每个文件必须只有一个 owner。

以下文件和操作始终由主 agent 独占：

- 页面 `index.jsx`、页面 Store、路由注册及共享组件修改；
- `mapping-inventory.draft.json`、`interaction-contracts.json` 和工作区审计证据；
- mapping evidence 同步、冲突解决、构建修复和最终报告；
- 对 shared component、API wrapper、全局配置的任何写入。

若 worker 发现必须修改 owner 外文件，只返回建议，不得扩大写入范围。

## 并行验证窗口

目标代码稳定后，可并行运行互不写源码的检查，例如：

- mapping/component/adversarial coverage；
- maintainability、import/export、route、render-scope 静态检查；
- UI 静态矩阵和资产核对；
- 已有 runtime/截图证据的独立复核。

目标隔离构建、会写同一报告的命令、DevTools 同一会话操作和自动修复循环保持串行。并行检查失败后，先由主 agent 汇总根因，再进行一轮集中修复，避免多个 worker 竞争改码。

## 独立组件批量轻量模式

用户已经把多个互不依赖的组件明确分片时，不再为每个组件重复页面级全链路：

1. 主 agent 一次性扫描目标工程组件约定、Demo 容器、路由和构建基线，形成批次摘要；固定
   每个 worker 的 source root、target root、demo route、公开合同和最多 2 个调用点。
2. 每个 worker 的源码范围限定为组件入口目录、明确 Demo、公开 Attr/Event/Controller/helper
   和直接可达合同依赖。首次采集统一使用
   `--max-depth 3 --max-external-depth 1 --max-files 40`。
   component 模式默认关闭自动扩容；只有主 agent 审核具体未展开边后才可显式开启。
   命中 40 文件发现上限时必须在 refine 前审核具体未展开边；candidate 明显多于
   entry-reachable 只触发归责复核，不触发候选原文读取。worker 输入只含紧凑 brief 和当前
   source ID 对应的 64 KiB 能力包；不得仅提高发现上限或吞入整个 core、foundation、demos。
3. worker 只写独占组件目录和独占 Demo 页，并运行定向静态检查；不得启动全量 watch、
   全量构建、Gate C 或最终报告。
4. 主 agent 合并共享 Demo 入口和路由，先跑语法/ESLint/render-scope/component-ui/路由
   定向检查；全部通过后集中执行目标隔离构建、编译图校验和一次批次审计。隔离产物写入
   批次工作区，不覆盖项目原有 `dist`。
5. mapping、parity、gate、audit JSON 留在 `/tmp/kuikly-to-miniapp/<batch>/`；目标目录只放
   `conversion-report.md`。
6. source hash、collector 参数和目标约定未变化时直接复用工作区产物，不重复 Collector/
   Analyzer；目标隔离构建、目标路由校验和 finalizer 均由主 agent 在合并后执行。

目标隔离构建日志与 manifest 只放批次工作区。多个目标必须串行写入各自 output root，
避免并发覆盖构建证据。

## 合并与失败处理

主 agent 合并前逐项验证：

1. 每条结论能定位到源码、目标源码或编译/runtime 证据。
2. 同一 `source_id` 的冲突结论按源码事实和更强证据裁决，不按多数票。
3. worker 未覆盖、低置信度或冲突项回到主 agent，不得默认为完成。
4. 多区域页面合并后运行 `scripts/ui_outline.py validate`，再把结果交给 Gate B。
5. 合并后重新运行对应 Gate；worker 的“通过”结论不能替代脚本门禁。
6. 任一 worker 失败、超时或不可用时，主 agent 接管该分片并继续，不得因此跳过产物。

在进度更新中简要说明拆成了哪些任务、哪些已合并以及当前门禁；最终 `conversion-report.md` 仍只报告可验证的页面转换事实，不记录 agent 数量作为质量证据。
