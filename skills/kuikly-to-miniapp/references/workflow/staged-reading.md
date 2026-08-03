# 阶段化阅读（降低上下文成本）

不要每次会话完整重读全部参考文档。按阶段只读当前门禁需要的子集；进入下一阶段前再补读。

流程总入口见 [`../../SKILL.md`](../../SKILL.md)。本文件只负责“何时读取哪份 reference”，不重复维护目录索引。

## 阶段 → 必读

| 阶段 | 必读 | 可延后 |
|---|---|---|
| 0. 接单 / prepare | `references/workflow/toolchain-workflow.md` §1–2、`references/workflow/generation-gates.md` 开头三道门 | pitfalls、audit |
| 1. 收集 | `references/kuikly/kuikly-framework.md`、`references/kuikly/source-collection-rules.md` | mapping / miniapp / pitfalls |
| 2. 分析 / refine | `references/kuikly/source-analysis-rules.md`（含 Delivery Tiers）、完整 `source-context.md` + `source-analysis.*` | pitfalls |
| 3. 映射草稿 | `references/miniapp/miniapp-framework.md`、`references/mapping/mapping-rules.md`（含 **§7.4 全局视觉硬规则 A/B/C**）、`references/mapping/interaction-parity.md`、`references/miniapp/page-route-map.json`；生成并复核交互合同 | pitfalls 全文（只查相关条目） |
| 4. 生成 / 迁移前 | **再读** `references/mapping/conversion-pitfalls.md`（文首「回写规范」+ §11–13 视觉共性、§14 交互共性、**§17–21 Taro2 编译/白屏自愈**）；确认 Gate A+B | 收集规则可不再重读 |
| 5. 实现中 | 只回查 pitfalls + 当前 mapping；`pending`/空 reuse 的导航与弹层不得手写臆造实现；每项 `sync_mapping_evidence.py`；**编译/白屏命中关键词则走 §21 自愈闭环** | 框架长文 |
| 6. 运行验证 | `references/validation/delivery-validation.md`（工程门禁 + UI→交互→组件）；DevTools driver + `interaction_contracts.py runtime`；`parity_three_step_check.py` | 收集/分析长文 |
| 7. Gate C / 对抗审 | `references/validation/conversion-audit.md`；`adversarial_gap_check.py` → `parity_three_step_check.py --strict` → `finalize_conversion_report.py` | 重新读 collection |
| 8. Pipeline 配置 / 恢复 | `references/workflow/pipeline-config.md`；核对 scope、八阶段、target lock、hash 与终态 | 业务 mapping 长文 |

## 硬约束（不能省）

- 收集脚本前：`references/kuikly/kuikly-framework.md` + `references/kuikly/source-collection-rules.md` 必须完整读过（可在本会话较早阶段完成，不必重复）。
- 写业务代码前：`references/mapping/conversion-pitfalls.md` 必须完整读过。
- 宣称完成前：`references/validation/delivery-validation.md` + `references/validation/conversion-audit.md` + Gate C 脚本必须执行；`parity_three_step_check.py --strict` 未过不得宣称与 Kuikly 等价。

## 单页提速：Gate A 后的并行窗口

先读取 `task-orchestration.md` 并按其中阈值自动判断是否拆分。完整转换仍是门禁串行；**只有 Gate A 通过后、写业务代码前**适合并行拆任务：

| 并行任务 | 产物 | 禁令 |
|---|---|---|
| 对照页搜索 | `parallel-counterpart-pages.md` | 不改 `miniapp/.../pages/<slug>/` |
| Mapping 草稿补全 | `mapping-inventory.draft.json` | 同上 |
| 交互合同草稿 | `interaction-contracts.json` | 同上 |
| UI 模块清单 / 未解析符号归类 | `parallel-ui-inventory.md` 等 | 同上 |

worker 必须写入 `parallel/<task-id>/` 私有产物，不能直接竞争共享 JSON 或目标页。主 agent 校验证据、合并后再跑 Gate B；**codegen / 改目标页只保留一个主线程**。单页预期墙钟节省约 1/4～1/3，不要对同一 `index.jsx` 开多写手。

## 推荐命令顺序（大页）

```bash
# 分析后立刻分级，避免 Gate B 被噪声堵死
python3 scripts/refine_source_analysis.py \
  --source-analysis /tmp/kuikly-to-miniapp/<slug>/source-analysis.json \
  --collector-analysis /tmp/kuikly-to-miniapp/<slug>/analysis.json

# 一键 mapping 草稿（required 档）+ reuse 检索建议
python3 scripts/draft_mapping_from_analysis.py \
  --source-analysis /tmp/kuikly-to-miniapp/<slug>/source-analysis.refined.json \
  --component-inventory /tmp/kuikly-to-miniapp/<slug>/component-inventory.json \
  --miniapp-root /Users/tangli/Desktop/wgcode/miniapp/wsxc_miniapp_taro \
  --tiers required,supporting

python3 scripts/interaction_contracts.py draft \
  --source-analysis /tmp/kuikly-to-miniapp/<slug>/source-analysis.refined.json \
  --output /tmp/kuikly-to-miniapp/<slug>/interaction-contracts.json

# 生成前门禁（tier 策略）
python3 scripts/enforce_generation_gates.py \
  --stage generate \
  --use-refined \
  --source-analysis /tmp/kuikly-to-miniapp/<slug>/source-analysis.refined.json \
  --mapping /tmp/kuikly-to-miniapp/<slug>/mapping-inventory.draft.json \
  --interaction-contracts /tmp/kuikly-to-miniapp/<slug>/interaction-contracts.json \
  --component-inventory /tmp/kuikly-to-miniapp/<slug>/component-inventory.json

# 实现后回填证据
python3 scripts/sync_mapping_evidence.py \
  --mapping <target>/conversion-report.json \
  --target <target-dir> \
  --only-pending

# Gate C 前对抗审 + 三步语义校验
python3 scripts/adversarial_gap_check.py \
  --source-analysis /tmp/kuikly-to-miniapp/<slug>/source-analysis.refined.json \
  --mapping <target>/conversion-report.json \
  --tiers required,supporting \
  --require-evidence

python3 scripts/parity_three_step_check.py \
  --report <target>/conversion-report.json \
  --interaction-contracts <target>/interaction-contracts.json \
  --ui-static-validation <target>/ui-source-target-validation.json \
  --strict
```
