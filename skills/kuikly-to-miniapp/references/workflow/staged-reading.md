# 阶段化阅读与章节路由

本文件只决定“何时读取哪一段”。流程入口见 [`../../SKILL.md`](../../SKILL.md)，规则正文
仍在各 canonical reference。先用 `rg -n '^## |^### '` 查看标题，再读取本阶段列出的章节；
不要一次加载全部 reference。

流水线生成的 `skill-context/<phase>-request.json` 是本表在当前源码能力上的可执行投影。
必须逐项读取其 `required_reads` 后执行 `ack_command`；回执缺失或内容 hash 变化时，对应阶段阻断。

## 阶段路由

| 阶段 | 必读 | 按需读取 |
|---|---|---|
| 接单 / prepare | `risk-adaptive-pipeline.md`；`toolchain-workflow.md` §1–2；`generation-gates.md` §1 总览 | 只有执行/恢复流水线才读 `pipeline-config.md` |
| 收集 | `conversion-probe.json`、`capability-reading-plan.json`；`source-collection-rules.md` §1–4；`kuikly-framework.md` §1–3、§14–15 | 按能力计划读 framework §4–13；出现提升信号时读 collection 对应专题 |
| 分析 / refine | `source-analysis-rules.md` §1–2、§15–17 | 按 collector 发现的能力读 §3–14 |
| 映射 / Gate B | `mapping-rules.md` §1、§15；`generation-gates.md` Gate B；`interaction-parity.md` | 按能力分类读取 mapping §2–14；需要路由时读 `page-route-map.json` |
| 实现 | pitfalls 的“基础必读”路线；当前 mapping/interaction/UI outline | 按能力和错误签名读取 pitfalls 专题，不读无关条目 |
| 验证 / Gate C | `delivery-validation.md` §校验顺序、Build 与运行证据、三步校验；`generation-gates.md` Gate C；`devtools-inspection-request.json` | 只有评分/报告时读 `conversion-audit.md`；GUI 可用时读取 `computer-use` Skill 并操作已打开的微信开发者工具 |
| 恢复 / 自愈 | `pipeline-config.md` §状态与恢复、§自修复 | 按诊断关键词读取 pitfalls 对应条目 |

`source-context.md`、`source-analysis.*`、dependency graph、mapping 和目标源码属于当前任务
事实，不受 reference 延迟读取影响；进入对应阶段时必须完整审阅相关事实产物。

## 大文档能力路由

### Kuikly framework

- Page/lifecycle：§2、§11–12。
- ComposeView：§3–4。
- DSL/layout/style：§5–6、§13。
- event/ref/animation/timer：§7。
- list/built-in：§8、§13。
- request/route/module/cache/resource：§9–12。

### Source analysis

始终读取 §1–2、§15–17。再按 collector inventory 选择：

- identity/param/state/computed/lifecycle/action：§3–8。
- request/async：§9。
- UI、视觉、asset/copy、list：§10–11。
- event/route/module/storage/resource/cleanup：§12–14。

### Mapping

始终读取 §1 与 §15。再按 source-analysis categories 选择：

- architecture/lifecycle/state：§2–4。
- DSL、组件、UI、资产与视觉：§5–7。
- event/ref/timer：§8。
- request/model/helper：§9。
- route/event bus：§10。
- module/cache/platform/resource：§11–12。
- Taro 编译与官方约束：§13–14。

UI 任务无论简单或复杂都必须读取 §7.4 全局视觉三硬规则；这不是按需省略项。

### Conversion pitfalls

基础必读只包含“回写规范”、§6、§9、§10；它们防止空分析、脏源生成和 delivery tier
噪声。然后按实际能力读取：

| 命中能力/诊断 | 读取章节 |
|---|---|
| render helper、循环、条件 JSX、白屏 | §1、§7–8、§17–21、§23、§29 |
| 组件、slot、跨分包、样式作用域 | §2–3、§16、§27、末尾“页面 SCSS” |
| icon/图片/文案/几何/截图 | §5、§11–13、§24、§26、§28、§32、§34 |
| request/MobX/loading | §14.3、§15、§31 |
| route/navigation | §4、§14.1、§35 |
| DTO、PageList/Swiper | §25 |
| 弹层/交互形态 | §14.2、§33 |
| 编译产物合法性、存在但不可见、动态数据形态、鉴权 H5 | §21、§24、§31、§40–40.3 |

错误日志命中标题关键词时必须读取完整条目及其关联 validator；不得只读修复片段。

## 不可省略的门禁

- 收集前必须读 Probe 能力计划、collection §1–4 和当前入口涉及的 framework 章节；出现截断、
  未解析/动态依赖、平台能力或 Gate A blocker 时，再完整读取 collection 对应专题并扩大事实切片。
- 写代码前必须读取 pitfalls 基础路线及当前能力专题；不再要求全文读取无关问题。
- 宣称完成前必须执行 `delivery-validation.md` 定义的校验和 Gate C；文档按需读取不能替代
  `parity_three_step_check.py --strict`、严格 audit 或终态断言。
- 完整转换的 runtime 不得停在 `pending-runtime`：必须消费 `devtools-inspection-request.json`，
  使用 GUI 控制检查 IDE/WXML/WXSS/console、首屏和源/目标 UI/交互，生成当前 hash 回执后重检。
- 多任务拆解只按 `task-orchestration.md`，目标业务代码保持单写者。
