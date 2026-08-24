# 统一风险自适应流水线

## 不变骨架

Page、ComposeView、简单组件和复杂页面都运行同一条八阶段流水线：

```text
prepare -> gate-ab -> implementation -> pre-delivery -> build -> runtime -> gate-c -> finalize
```

Gate A/B/C、单写者、目标锁、构建证据和完成标准不因风险等级改变。风险只决定每一阶段首轮
读取多少、收集多深、是否需要独立规划任务；不存在另一套“快速交付标准”。

## Prepare Probe

`probe_conversion.py` 只读入口 Kotlin，输出 `conversion-probe.json`，包含：

- `capabilities`：入口可直接证明的 state/event/request/route/module/list/ref/timer 等能力；
- `risk.vector`：dependency、async、interaction、platform、ambiguity、visual、size；
- `initial_collection`：第一轮 Collector 深度、跨域深度、文件数和自动扩展策略；
- `reading_plan`：基础章节与当前能力章节；
- `promotion_triggers`：必须扩大收集或阅读的证据条件。

Probe 是调度提示，不是完整性证明。不得用“未命中关键字”证明能力不存在，也不得用低风险
跳过 Collector、Analyzer 或 Gate A。

Collector 永远采用两层范围：候选层尽量宽，用于发现和消歧；责任层必须有入口可达边，才允许
进入语义分析和原文 packet。两层不能取并集后交给 Agent。候选层防漏，责任层防污染；Analyzer
发现新业务边时把单条证据退回 Collector，循环到 dependency fixed point，防止初次归责过窄。
页面首次责任前沿止于 feature 可达实现直接使用的外部公开合同；这些合同的私有传递依赖仍在
候选图中。只有页面可见行为需要时才逐边提升，因此基础框架不会把整套 core 拖入上下文。

## 动态扩展

首轮只扩展入口、公开合同和 UI tree。发现下列任一事实后，把相应能力加入收集队列和阅读计划：

- request/route/storage/module/event bus/platform：扩展到适配器、注册表、调用和 settle/cleanup；
- ref/controller/timer/async：扩展到所有状态写入、销毁和时序边；
- list/assets：扩展到数据源、stable key、资源和可见分支；
- dynamic/ambiguous symbol：扩展精确候选并保留 unresolved/ambiguous 记录。

Collector 截断、触达任一限制、未解析依赖/资产/符号、Probe 后新发现能力、Gate A blocker、
目标合同歧义、源码预检/build/runtime/parity 失败，都是提升信号。提升只增加相关能力切片；禁止
把整个 feature/core 或完整 canonical JSON 注入 Agent 上下文。

每个能力源码包最多 64 KiB；大文件按连续源码区间无损拆包，不减少源码覆盖。每处理完一个包，
先把结构化结论和新发现边写回 canonical 产物，再读取下一包。这样总分析量可以覆盖完整责任图，
但任一时刻的活跃上下文保持有界；`stage-resume.json` 负责跨上下文压缩继续。

## 规划与 Agent

Supervisor 用 Probe 风险、实际收集覆盖和“未决策能力组”决定是否拆分。AST builtin、视觉原子、
touch phases 和已计入 delivery 的事件不能重复抬分。只有至少两个相互独立的未决策能力组才值得
并行；没有对应能力时不创建通用 planning task。

Worker 固定使用 `fork_turns=none`，先读不超过 64 KiB 的任务 brief，只按分配的 `source_id`
定点查询 canonical 产物。每个任务 30 秒应给出阶段 checkpoint，90 秒应产生首个实质结果；首次
超时中断并收窄成 implementation-only/source_id 任务，第二次无进展由主 agent 接管，不新增诊断
Agent 扩散上下文。

## 构建前预检

`validate_taro2_source.py` 在 ESLint/Babel/隔离构建之前拦截高频晚失败：本地组件名与 Taro builtin
冲突、`this.props` rest 展开、文件级 ESLint 禁用、JSX-returning render/slot prop、本地导入的
PascalCase 视图被直接函数调用、observable 集合被 `Array.isArray` 误判，以及内部业务 H5 误走普通 WebView。预检失败只修复命中源码，
不启动构建或额外规划 Agent。Probe 仅为实际命中的 data-shape、overlay-presentation、
authenticated-h5 增加对应阅读/合同切片，不改变八阶段，也不让无关页面承担场景成本。

## 终止与成功

简单任务之所以快，是因为所有能力已闭合且没有提升信号，而不是因为走了低标准流程。复杂任务
在出现证据时逐项扩展。最终成功仍只由 Gate A/B/C、目标隔离构建、runtime/static-only 声明、
严格 audit 和终态断言共同决定。

Gate 优化只改变重复工作的执行方式：`gate-ab` 内部复用新鲜 checkpoint，Gate B 只派发
`unresolved-decisions.json`，Gate C 先读 `validation-manifest.json`。没有业务交互合同时，业务
interaction 维度可记 `not-applicable`，但仍必须执行首屏 no-white-screen runtime；不得跳过
Gate A/B/C 或 UI/交互/组件 strict parity。
