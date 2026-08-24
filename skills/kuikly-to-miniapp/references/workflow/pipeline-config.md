# Pipeline 配置与恢复协议

本文件是 `run_conversion_pipeline.py`、`self_heal_loop.py` 和
`assert_terminal_delivery.py` 的唯一配置说明。`SKILL.md` 只保留阶段入口和硬门禁。

## 1. 范围

- `scope=complete`：必须运行完整八阶段、提供 `target_lock`，且最终状态为 `complete`。
- `scope=partial`：必须提供非空 `partial_reason`；不得描述为完整转换。
- 命令必须是 argv 数组，不经过 shell。
- 路径应使用绝对路径；相对路径以 `work_dir` 为基准。

## 2. 固定八阶段

完整转换按以下顺序运行：

1. `prepare`
2. `gate-ab`
3. `implementation`
4. `pre-delivery`
5. `build`
6. `runtime`
7. `gate-c`
8. `finalize`

`scope=complete` 的 `implementation` 必须有真实 command，且产出
`implementation-receipt.json`；完整配置中的 `manual: true` 会被拒绝。只有明确标成
`scope=partial` 的诊断流程可使用 `manual` 暂停点。实现未完成时命令以退出码 `2` 和
`waiting-codex` 暂停；补齐目标代码及逐 source ID 回执后以同一配置恢复。不得用空命令或
`index.jsx/index.scss` 存在性伪造完成阶段。

`gate-ab` 保持一个外部阶段，但内部使用四个 hash-bound checkpoint：`refine`、Gate A、
`resolve`、Gate B。规划任务或 mapping 草稿变化时只重跑失效 checkpoint；不得因为
`task-graph.json` 状态变化重新执行仍新鲜的 refine/Gate A。

默认完整转换不要求使用者手写本配置。执行：

```bash
python3 /Users/tangli/Desktop/wgcode/.codex/skills/kuikly-to-miniapp/scripts/create_pipeline_config.py \
  /absolute/ExamplePage.kt --run
```

脚本会生成 `pipeline-meta.json`、本文件定义的完整八阶段配置和 target lock，然后交给
`conversion_supervisor.py`；监督器再驱动 `run_conversion_pipeline.py`。只有需要覆盖
无法唯一推断的分包或目标时才传
`--package-root`、`--slug` 或 `--target`。

若有可执行的小程序 driver，同时传 `--runtime-driver-config` 与 `--runtime-scenarios`；场景文件
必须包含 `interaction_id=__first_screen__`，以及 `visible-root`、`no-console-error` 断言。

监督器额外维护：

- `task-graph.json`：复杂度指标、安全并行任务、私有输出和禁止写入边界；
- `supervisor-state.json`：循环、标准问题签名、修复次数和下一 Codex repair task；
- `pipeline-state.json`：仍是阶段恢复、指纹和终态事实源。
- `source-slices/manifest.json`：入口责任源码按能力/连续区间生成的有界 packet 索引。
- `context-budget.json` / `source-read-ledger.json`：上下文预算、源码 hash、包归属和实际读取账本。
- `stage-resume.json`：最多 16 KiB 的压缩恢复胶囊；只含当前阶段、下一动作、未决 source ID、
  能力包索引和 canonical 路径。上下文压缩后先读它，不重放整段对话或全量 JSON。
- `gate-ab-checkpoints.json`：Gate A/B 内部 checkpoint 本轮 executed/reused 状态。
- `unresolved-decisions.json`：Gate B 最小未决策增量，Agent 只消费其中 source IDs。
- `implementation-receipt.json`：绑定当前 implementation queue hash；每个 source ID 记录
  `implemented` 及可在目标源码反查的 `target_file + locator`。
- `validation-manifest.json`：Gate C 紧凑证据索引，详细证据仍在 `validation-evidence/`。

## 3. target_lock

完整转换至少锁定：

```json
{
  "miniapp_root": "/absolute/miniapp",
  "package_root": "package-name",
  "source_kind": "component",
  "target_kind": "page",
  "page_slug": "warehouse-manage",
  "source_dir": "/absolute/miniapp/src/package-name/pages/warehouse-manage",
  "route": "package-name/pages/warehouse-manage/index",
  "compiled_root": "/tmp/kuikly-to-miniapp/warehouse-manage/target-build/weapp",
  "compiled_dir": "/tmp/kuikly-to-miniapp/warehouse-manage/target-build/weapp/package-name/pages/warehouse-manage"
}
```

`source_kind` 描述 Kotlin 入口是 page 还是 component；`target_kind` 描述交付目标是 page harness
还是 component。两者不得互相覆盖：ComposeView 可以显式交付到 Demo page，也可以直接交付组件。
只有 `target_kind=page` 才要求 route 并校验编译 app.json；component build 只锁定递归组件产物。

`compiled_root` 是可选兼容字段；旧配置缺省时仍读取 `<miniapp_root>/dist/weapp`，新配置
必须把它指向工作区隔离产物。源码目录、路由和编译目录必须互相对应。Build 退出码为零但目标 JS/JSON/WXML
不存在或为空时，状态必须为 `needs-codex-repair`，错误签名为
`build-zero-without-target-artifacts`。

## 4. 阶段字段

每个阶段可包含：

- `id`：阶段名。
- `command`：argv 数组。
- `cwd`：执行目录。
- `input_groups`：按 `analysis`、`target`、`artifacts` 等责任分组的输入；分别计算 hash。
- `inputs`：旧配置兼容字段；未提供 `input_groups` 时归入 `default` 组。
- `outputs`：成功后必须存在的产物。
- `hash_paths`：纳入输入 hash 的文件或目录。
- `artifact_paths`：纳入产物 hash 的文件或目录。
- `evidence_out`：Build 证据文件。
- `manual`：仅限 `scope=partial` 的 Codex 手工诊断暂停点；完整转换禁止。

Build 证据必须绑定命令、cwd、源文件 hash、产物 hash、退出码、耗时和实际产物路径。
`pipeline-state.json` 为每阶段记录 `input_hashes`、`invalidated_groups`、`elapsed_seconds`、
`last_action_seconds`、执行/复用次数；源码分析、目标代码和编译产物可分别判断失效。

## 5. 状态与恢复

`pipeline-state.json` 是恢复事实源：

- `status=running`：仍在执行。
- `status=waiting-codex`：等待目标实现，不是交付终态。
- `status=needs-codex-repair`：已识别失败，需修复后重跑。
- `status=blocked`：有合规阻断证据。
- `status=complete`：所有必需阶段和终态断言通过。

恢复时只复用输入 hash、命令实现和产物均未变化的成功阶段；否则从最早失效阶段重跑。
恢复某个未完成阶段时，只读取该阶段的未决 source ID 和对应 capability packet；如果源码 hash
未变化，`source-read-ledger.json` 已记录的原文不得重复注入，直接复用已写入 canonical analysis
的结构化事实。发现事实缺口时按具体依赖边退回 Collector，不能把全 feature 当作恢复上下文。
上游阶段重新执行但 canonical 输出字节未变化时，不强制重跑输入仍相同的下游阶段。
成功 checkpoint 只有在命令实现、全部输入、全部输出 hash 均一致时复用；失败结果永不复用。
最终回复前必须运行 `assert_terminal_delivery.py`。只有 `complete`，或带完整阻断审计的
`blocked`，可以结束任务。页面 `gate-c.json` 为 `static-only` / `runtime_pending=true`，或
`runtime-results.json.status=pending-runtime` 时，即使阶段状态误写为 `complete`，终态断言也必须失败；
这类结果只能称静态校验通过，不能称完整转换或 no-white-screen 已验证。

即使业务 interaction 集为空，runtime 也不是 `not-applicable`：每个页面/组件必须执行一次
`__first_screen__` smoke。没有 driver 时 runtime stage 写 `pending-runtime`，Gate C 可输出
`static-only` 诊断结果，但 strict finalize/终态断言不得把它升级成 `complete`。

`waiting-codex` 是可恢复暂停，不强制运行 finalize。mapping 输入哈希忽略 finalize 生成的顶层
`audit` 投影，但仍包含 mapping entries、target evidence 和 parity 等语义字段，避免 audit 时间戳
造成 Gate C/finalize 自失效循环。

## 6. 自修复

`self_heal_loop.py` 的 `checks` 与 `fixers` 都使用 argv 数组。规则：

- 默认最多三轮。
- 修复器只处理明确匹配的诊断签名，默认不得重复执行。
- 每次修复后从第一项检查重跑。
- 写入 `self-heal-report.json` 和 `repair-ledger.json`。
- 未匹配问题写入 `self-heal-candidates.jsonl`，状态为 `codex-repair-required`。
- 未经稳定复现、validator/fixer 回归测试和评审，不得把候选自动晋升为公共规则。

主流水线优先通过 `conversion_supervisor.py supervise --config ...` 运行。监督器仅自动
执行 `pipeline-config.json.supervisor.diagnostics` 中正则匹配且具有 argv-only
`fixer` 的规则；单一问题最多三次。未匹配问题输出
`status=codex-repair-required`，Codex 必须读取原始日志、修复根因并使用同一配置继续。
不得把未知业务问题交给通用文本替换器。

Taro 2 的具体错误签名和修复方式只维护在
`../mapping/conversion-pitfalls.md`，本文件不复制。

## 7. 最小配置

```json
{
  "scope": "partial",
  "partial_reason": "仅验证分析与门禁",
  "work_dir": "/tmp/kuikly-to-miniapp/example",
  "stages": [
    {
      "id": "prepare",
      "command": ["python3", "/absolute/prepare_conversion.py", "/absolute/Page.kt"],
      "outputs": ["/tmp/kuikly-to-miniapp/example/analysis.json"]
    }
  ]
}
```

完整配置必须补齐固定八阶段和 `target_lock`。
