# Kuikly → Taro 工具链分层协议

本文只定义输入、层级、产物归属和自动化边界。Gate 条件见
[`generation-gates.md`](generation-gates.md)，执行/恢复见
[`pipeline-config.md`](pipeline-config.md)，验证命令见
[`../validation/delivery-validation.md`](../validation/delivery-validation.md)。

## 1. 使用者输入

### 1.1 最小输入

要求一个 Kuikly Kotlin `@Page` 或 `ComposeView` 绝对路径，以及一个 Taro 目标页面/组件目录
绝对路径。Skill 自动识别 page/component、pageId、slug、两个项目根、目标分包、工作区和
create/sync 模式；任一路径缺失或不是绝对路径都不得进入流水线。

### 1.2 可选输入

- `create|compare|sync|audit`
- slug；异常工程布局下显式覆盖 Kuikly/Taro 根
- 是否允许修改共享组件
- 是否要求 DevTools、真机或发布级全应用回归

用户不需要提供 JSON、IR、mapping、AST 或依赖清单。

### 1.3 内部请求

`prepare_conversion.py` 将输入规范化为 `conversion-request.json`，至少记录 source、source
kind、mode、Kuikly/Miniapp 根、工作区、目标候选、collector 参数和写入约束。内部产物
只放 `/tmp/kuikly-to-miniapp/<slug>/`；目标目录只交付业务代码和
`conversion-report.md`。

## 2. 层级与唯一产物

| 层 | 输入 | 职责 | Canonical 产物 |
|---|---|---|---|
| Request Normalizer | 用户输入 | 路径、模式、边界和 collector 配置 | `conversion-request.json` |
| Source Collector | Kotlin 入口 | 候选、入口可达依赖、调用点、资源与 coverage | `analysis.json`、`source-context.md` |
| Structural Analyzer | 入口可达源码 | AST、UI tree、组件边界 | `kotlin-ast.json`、`component-inventory.json` |
| Semantic Analyzer | 源码 + AST | 参数、状态、请求、UI、事件、执行边 | `source-analysis.json` |
| Refiner | 源分析 + collector | delivery tier、framework/noise disposition | `source-analysis.refined.json` |
| Mapping/Interaction | refined facts + 目标工程 | 一对一 mapping、复用候选、交互和 UI outline | mapping、interaction、outline JSON |
| Plan Resolver | 已审核合同 | blocker、automation blocker、implementation queue | `conversion-plan.json` |
| Generator/Migrator | ready plan | Taro 代码、SCSS、路由和 UI 矩阵 | 目标源码 |
| Validator | 源/目标/编译/runtime | 工程、UI、交互、组件和差集证据 | `validation-evidence/`、Gate JSON |
| Audit/Finalizer | 全部最终证据 | 评分、差异和交付结论 | mapping `audit` + 目标 `conversion-report.md` |

每层只消费上一层 canonical 产物。不得从目标代码反向编造源能力，不得让候选文件自动
进入页面责任，也不得用报告中的手写 `status=pass` 代替 validator。

## 3. 层级完成责任

- Collector/Analyzer：证明“源端有什么”；完整条件由 Gate A 唯一定义。
- Mapping/Interaction/Plan：证明“准备怎么实现”；完整条件由 Gate B 唯一定义。
- Generator/Migrator：只写已知合同；未知业务语义进入 blocker 或 Codex queue。
- Validator：证明“真实实现与产物做到了什么”；每个成功证据绑定命令实现、输入/输出
  哈希和耗时。
- Audit：只汇总已存在证据，不把 declared 自动升级为 implemented/verified。

详细字段、阈值和失败条件不在本文复制。

## 4. IR、Mapping 与 Evidence

- IR/source analysis 描述源端对象、状态、执行关系、UI 和副作用，不包含目标决策。
- Mapping 用稳定 `source_id` 记录目标、等级、合同、差异和证据。
- Evidence 记录目标源码、编译产物、runtime 场景和 validator 结果。

正确顺序：

```text
source facts → refined delivery facts → reviewed mapping/interaction plan
→ implementation → target/build/runtime evidence → Gate C → audit
```

`boundary_policy=preserve`、owner contract 和 visual contract 可以减少规划重复，但不能删除
内部 source IDs；Gate C 仍按原始 UI、交互、组件和差集事实验证。

## 5. 自动化边界

脚本可确定性完成：

- 路径规范化、依赖/AST/语义草稿、source ID 和 delivery tier；
- mapping/interaction/UI outline 草稿与结构门禁；
- 已批准且生成器支持的 Taro 合同；
- 语法、ESLint、import/export、路由、UI 矩阵、组件图、WXML、差集、parity 和审计；
- 基于输入哈希的阶段/validator 复用、目标隔离构建和终态断言。

必须由 Codex 或人工判断：

- 歧义业务语义、真实 API/路由/复用合同；
- 动态交互、失败时序、视觉差异和 accepted difference；
- generator 未覆盖但合同明确的实现 queue；
- DevTools/真机结果和无法从源码/工程消除的外部 blocker。

自动 fixer 只处理诊断签名精确匹配、argv-only、可证明安全的变换。未知问题不得用通用
文本替换器猜测修复。

## 6. 标准入口

完整转换使用：

```bash
python3 scripts/create_pipeline_config.py <absolute-source.kt> \
  --target <absolute-target-dir> --run
```

它创建并监督八阶段流水线。手工诊断只在定位具体阶段时调用单脚本；命令、恢复、hash、
target lock 和耗时字段统一以 `pipeline-config.md` 为准。Gate A/B/C 命令统一以
`generation-gates.md` 为准，交付顺序统一以 `delivery-validation.md` 为准。

## 7. 不变量

- 完整转换默认覆盖 required + supporting。
- 目标业务代码、共享 mapping、路由和报告保持单写者。
- Build 只证明工程产物；UI、交互和组件 parity 分别验证。
- 完整转换必须自动打开 DevTools 并完成当前 hash 的 IDE/首屏/UI/交互回执；不可用时形成外部
  blocker。`pending-runtime` 只属于显式 partial/audit，不得冒充通过。
- 机器证据留工作区，目标目录必须存在中文 `conversion-report.md`。
- 最终必须通过终态断言，或生成具有真实外部 blocker 的阻断审计。
