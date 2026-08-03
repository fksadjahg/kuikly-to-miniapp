# 交付验证规范（工程门禁 / UI / 交互 / 组件）

在业务迁移代码完成、写入最终报告和交付结论之前，必须先执行预交付校验。这里的“校验”包含两层：

1. **工程正确性校验**：代码语法、import/export、路由、组件入口、完整 build、编译产物和 WXML 是否正确。
2. **Kuikly → 小程序语义等价校验**：Kuikly 侧已经实现的参数、状态、生命周期、请求、UI、列表、事件、路由、Module、资源和平台能力，在小程序侧是否均有实现、实现是否等价、差异是否被书面接受、是否已经运行验证。UI 必须先完成源码可证明的静态几何契约核对，再进入截图比较。

预交付校验失败时先进入修复闭环，不得把首次失败作为最终结论，也不得继续最终构建、审计或宣称页面/组件可运行。工程正确性通过只说明“小程序代码能编译/加载”，不能说明“和 Kuikly 等价”。

## 校验顺序

0. **生成前门禁（硬）**：业务代码生成/迁移前执行 `refine_source_analysis.py`（大页）+ `enforce_generation_gates.py --stage generate --use-refined`。未到 `delivery_ready`、mapping 未覆盖 required 与 supporting `source_id`，或 required 交互合同仍缺失/unresolved 时禁止继续。
1. 对本次新增或修改的页面、组件、Store、API adapter 和辅助模块执行 `validate_pre_delivery.py`。
   在脚本检查前先执行人工注释门禁：每个生成或实质重写的页面/组件必须有 Kuikly 来源说明；生命周期、业务 action、请求收口、事件时序、adapter/normalizer、imperative ref、复杂 render helper 和平台兼容方法必须有职责/约束注释。
2. 对每个新增 Taro 自定义组件显式传入 `--component-entry`；组件入口必须只有默认组件导出，常量、Controller、工具函数和类型应拆到独立模块。
3. `validate_pre_delivery.py` 默认对全部 `--target` JS/JSX 文件先执行项目本地 `./node_modules/.bin/eslint --fix`，只应用锁定规则声明为安全的自动修复，再无 `--fix` 重检，并将剩余 **error 和 warning 都作为待修复项**；除项目 `.eslintrc` 外，生成代码额外强制 `react/no-multi-comp:error`、`react/no-array-index-key:error`，并用 ESLint AST selector 拒绝旧版 React 插件识别不到的嵌套 `const renderXxx` JSX helper。剩余问题必须由 Codex 修改当前源码并重跑，不能因第一次校验失败直接结束。随后运行定向测试和 `validate_taro2_render_scope.py`。禁止 `npx eslint` 漂到不兼容大版本。目标工程存在 ESLint 配置但本地 binary 缺失时，在尝试恢复项目锁定依赖后仍不可用才阻塞，不得静默跳过。
4. 使用项目要求的 Node 版本执行完整 Taro weapp 构建。完整构建是回归门禁，用于证明原有页面和新增代码可以一起完成模块解析与编译；只编译单文件或只检查新增目录不够。
5. 构建后再次执行 `validate_pre_delivery.py --compiled-entry <route>`，并运行 `validate_output.sh`。两者必须递归检查页面 `usingComponents` 图，确保引用的本地组件至少存在非空 JS、JSON 和 WXML，不允许悬空组件路径。
6. **语义等价三步校验（硬，顺序固定）**：执行本文后半部分的 UI → 交互 → 组件三步校验。
   1. **UI 还原度**：静态几何/文案/资产 + 截图对比；遵守 `references/mapping/mapping-rules.md` §7.4 A/B/C。
   2. **页面交互**：按 `interaction-contracts.json` 实点；多入口 destination 不得串台。
   3. **组件使用**：源 ComposeView/业务组件须 reuse/composed，或书面 unsupported/degraded/accepted-difference。
   任一步失败：修代码 → 重跑 `validate_taro2_render_scope` / build / 实点 → 共性回写 `references/mapping/conversion-pitfalls.md` 并增强脚本。
   结果必须写入目标页 `conversion-report.json.parity_validation`，并用：

   ```bash
   python3 scripts/parity_three_step_check.py \
     --report <target>/conversion-report.json \
     --interaction-contracts <target>/interaction-contracts.json \
     --init
   # 填完 evidence 后
   python3 scripts/parity_three_step_check.py \
     --report <target>/conversion-report.json \
     --interaction-contracts <target>/interaction-contracts.json \
     --ui-static-validation <target>/ui-source-target-validation.json \
     --strict
   ```

7. 对照 source analysis 的视觉约束矩阵，逐项核对目标 JSX/SCSS；修复所有无依据差异（并入 Step 1）。
8. 最后执行真实 route、非白屏、控制台、fixture/loading 闭环；运行 `interaction_contracts.py validate --stage deliver`（并入 Step 2）。required 合同缺目标证据、静态验证、运行 case 或仍为 `pending-runtime` 时失败（无 DevTools 时须在 `parity_validation` 标明并 `--allow-pending-runtime`）。
9. **强制落盘**：执行 `finalize_conversion_report.py --strict`。无论内部审计通过或阻塞，都必须留下同目录中文 `conversion-report.md`。没有 Markdown 报告视为会话未完成。

## 失败修复协议

每项自动检查统一遵循：`检查 → 安全自动修复 → 重检 → Codex 源码修复 → 重检`。首次失败只产生修复任务，不产生最终阻断结论。Codex 必须读取规则、文件、行列和上下文，修改当前页面；不能通过关闭规则、添加全局 disable、忽略目标文件或使用 `--no-eslint-fix` 绕过。默认最多 3 轮，归零后继续 build 和状态场景验证。只有相同残留连续 3 轮、工具/依赖无法恢复，或修复需要无法从 Kuikly 源码与既有产品合同确定的人工决策时，才记录证据并阻断。

`self_heal_loop.py` 使用 `repair-ledger.json` 跨进程记录错误签名、目标源码 hash 和 Codex 修复轮次。源码未变化时不计为新修复；第 3 轮仍允许修复，修复后同签名再次失败才进入 `blocked-codex-attempts`。

## Build 与运行证据

- 完整构建必须作为 pipeline 的 `build` 阶段真实执行，例如 `["npm", "run", "build:weapp"]`，不得手填 `verification.build_weapp=passed`。
- `build-evidence.json` 必须记录 cwd、argv、退出码、开始/结束时间、目标源码 hash 和 dist artifact hash。Gate C 对当前文件重新计算 hash；源码或编译产物变化即判证据过期并回到 build。
- 运行环境可用时，`runtime_scenario_runner.py` 要求每个 required interaction 至少一个场景，场景包含 `kind`、`steps`、`assertions`。通过 case 必须有 evidence 且 `console_errors=[]`。
- 支持的通用场景类型为 initial-loading、content、empty、error-retry、search、sort、modal、pagination、navigation 和 custom。
- driver 不可用时使用 `--runtime-unavailable` 生成 `pending-runtime`，Gate C 只能按静态交付处理，不得写成 runtime passed。

场景和 driver 使用 argv-only 协议：

```json
{
  "scenarios": [{
    "interaction_id": "interaction.search_confirm",
    "name": "输入关键词并回车",
    "kind": "search",
    "steps": [{"action": "input", "value": "张三"}, {"action": "pressEnter"}],
    "assertions": [{"type": "no-console-error"}, {"type": "visible", "target": "result-list"}]
  }]
}
```

```json
{
  "command": ["node", "/absolute/path/friends-driver.js", "{scenario}", "{output}"]
}
```

driver 输出的每个 passed case 至少包含 `status=passed`、非空 `evidence` 和 `console_errors=[]`。`runtime_scenario_runner.py` 汇总为 `runtime-results.json`，Gate C 再调用 `interaction_contracts.py runtime` 独立核对 required interaction 覆盖。

## 必须检查的内容

- JS/JSX 由目标项目自己的 Babel parser 成功解析。
- 本次新增或修改的 JS/JSX 使用目标项目 `.eslintrc` 和本地锁定版本检查，ESLint error/warning 均为零；`react/no-multi-comp`、`react/no-array-index-key`、JSX 引号、缺少 Taro JSX scope、空 block 和未使用变量不得留到 IDE 或提交阶段才发现。
- 所有相对路径和 `@/` 本地 import/re-export 均能解析到真实文件。
- 默认导入对应默认导出；具名导入对应具名导出。CommonJS 模块按其实际导出处理。
- 新页面路由同时存在于源码目录和 `src/app.jsx` 对应分包中。
- Taro 自定义组件入口存在默认导出，不混合业务常量、Controller 或其他具名导出。
- 构建后的页面 JS/WXML 非空；`usingComponents` 指向的每个本地组件 JS/JSON/WXML 非空，并继续递归校验子组件。
- 编译后的 WXML 继续通过 render helper、Store 绑定和指令校验。
- 完整 weapp 构建通过；如果工程本身存在与本次改动无关的失败，必须提供基线证据并将回归门禁标为阻塞，不能默认忽略。
- 维护性注释通过人工检查：注释足以解释关键方法做什么、何时触发、状态/副作用归谁所有以及为何需要平台适配；只复述语法或逐行翻译不算通过。
- `conversion-report.json.mapping_inventory` 覆盖 `source-analysis.json` 中发现的每个源能力；每个 entry 必须包含 `source_id`、`source`、`category`、`source_evidence`、`mapping_level`、`target`、`target_evidence`、`decision`、`status`、`differences`、`verification`。
- 每个可见区域都有独立视觉约束条目；不得用一个宽泛 `style.*` 同时代表尺寸、对齐、间距、圆角、字体和资产。
- Foundation/ComposeView 的内部样式已递归展开；明确的源常量/表达式与目标 CSS 逐项一致，或具有可审查的单位换算、平台差异、降级/人工接受依据。
- 父级 `alignItems/justifyContent/allCenter` 的责任没有被无依据地改成子节点 margin；动态测量和左右空间补偿没有被静默删除。
- `finalize_conversion_report.py --strict` 通过；不得存在缺失、部分实现、未接受契约差异、关键待验证项、低于 80 分或无法评分项。

## 语义等价校验怎么做

1. 读取并确认源码收集层产物：`source-context.md`、`dependency_graph`、`source-analysis.json`。这些产物回答“Kuikly 侧到底实现了什么”。
   - `coverage.truncated=true` 必须先解决；
   - `unexpanded_dependencies` 必须逐项展开或给出非阻断处置；
   - 未确认源语义进入 `analysis_blockers`，最终交付前必须清空；
   - `unresolved` 只记录已确认的 Taro/小程序差异或人工决策项。
2. 建立最终 `mapping_inventory`：逐项覆盖源能力，记录目标实现位置、实现等级、差异和验证证据。不能只写“组件已转换”，必须拆成参数、状态、UI 节点、事件、请求分支、资源、平台能力等稳定 `source_id`。
3. 对每个 `source_id` 做三层判定：
   - `declared`：目标源码存在字段、方法、组件或节点；
   - `implemented`：小程序执行路径完整，能从生命周期/事件走到状态更新和 UI；
   - `verified`：DevTools、真机、确定性测试、fixture 或截图对比有证据。
4. 执行转换审计：生成 `conversion-report.json.audit` 和中文 `conversion-report.md`，列出缺失、部分实现、契约差异、已接受差异、待运行验证、功能/视觉准确度和交付结论。
5. 如果审计失败，根据 `conversion-report.md` 的低分原因回到对应层修复：源码收集不全则补依赖图，分析不全则补 source-analysis，映射不全则补 mapping，实现不全则改代码，证据不足则补运行或截图验证。若失败项是已确认的 Taro/小程序能力差异，记录为 `manual/degraded/unsupported/accepted-difference` 并交由人工决定是否接受；已接受差异不计为转换不准确，但仍必须在报告中显式展示。

## 标准命令

```bash
python3 .codex/skills/kuikly-to-miniapp/scripts/validate_pre_delivery.py \
  --miniapp-root /Users/tangli/Desktop/wgcode/miniapp/wsxc_miniapp_taro \
  --target src/package-common/pages/example \
  --target src/package-common/components/example-card \
  --component-entry src/package-common/components/example-card/index.jsx \
  --route package-common/pages/example/index
```

完整构建后：

```bash
python3 .codex/skills/kuikly-to-miniapp/scripts/validate_pre_delivery.py \
  --miniapp-root /Users/tangli/Desktop/wgcode/miniapp/wsxc_miniapp_taro \
  --target src/package-common/pages/example \
  --compiled-entry package-common/pages/example/index \
  --validate-wxml
```

校验结果必须写入 `conversion-report.json.verification`，至少记录语法、import/export、组件入口、路由、完整构建和编译组件图状态。

语义等价审计（强制落盘）：

```bash
python3 .codex/skills/kuikly-to-miniapp/scripts/finalize_conversion_report.py \
  --source-analysis /tmp/kuikly-to-miniapp/example/source-analysis.json \
  --mapping /Users/tangli/Desktop/wgcode/miniapp/wsxc_miniapp_taro/src/package-common/pages/example/conversion-report.json \
  --source /Users/tangli/Desktop/wgcode/kuikly/path/to/Example.kt \
  --miniapp-root /Users/tangli/Desktop/wgcode/miniapp/wsxc_miniapp_taro \
  --target /Users/tangli/Desktop/wgcode/miniapp/wsxc_miniapp_taro/src/package-common/pages/example \
  --compiled-target /Users/tangli/Desktop/wgcode/miniapp/wsxc_miniapp_taro/dist/weapp/package-common/pages/example \
  --strict
```

`--strict` 失败时，必须先修复差异并重新生成报告；不能把“编译通过”当成“语义等价”。但即使失败，`conversion-report.md` 也必须已经存在。

## 语义等价三步校验

工程门禁通过后必须严格执行：

```text
Step 1 UI 还原度
  → Step 2 页面交互一致性
  → Step 3 组件使用程度
  → adversarial_gap_check
  → finalize_conversion_report
```

禁止只因 build 成功就宣称与 Kuikly 一致，也禁止跳过静态节点矩阵，仅凭截图“看着接近”。

### Step 1：UI 还原度

目标是让可见结构、条件、文案、资产、几何和样式与源端等价，或具有明确 accepted-difference。

1. 从 source analysis 和 mapping 提取 Header、搜索、入口、列表、标签、FAQ、弹层、loading/error/empty 等全部可见节点及状态分支。
2. 用 `validate_ui_static_matrix.py` 生成逐节点草稿，补齐目标文件、定位符、条件、内容、属性、值和换算依据。
3. 用 `validate_ui_source_target_matrix.py --strict` 从真实 JSX/SCSS 反查；固定 dp 按 `designWidth/referenceViewport` 换算，动态值记录表达式证据。
4. DevTools/真机可用时追加同账号、同数据、同视口截图；不可用时必须完成静态矩阵，交互仍标 `pending-runtime`。
5. 禁止 Image 用 Text 顶替、漏掉默认文案分支，或增加源端不存在的可见 UI。

通过标准：

- 每个源 UI 节点、条件、内容输入和视觉属性都有目标证据或明确接受差异。
- `ui-source-target-validation.json` 通过。
- `parity_validation.ui.status` 为 `pass` 或 `accepted-difference`。

失败后修改 JSX/SCSS，重新运行 render-scope、build 和矩阵检查；可复现共性写入 pitfalls 并增强 validator。

### Step 2：页面交互一致性

目标是用户入口与 Kuikly 保持相同触发、守卫、动作顺序、分支、可见反馈、目的地和返回行为。

1. 以 `interaction-contracts.json` 为准，逐个执行 required 入口的 trigger → guard → actions → branches → visible result → navigation/return → settle。
2. 对照源 RouterUtil、handler 和请求分支，不得用相似路由代替真实 destination。
3. DevTools/driver 可用时执行搜索 Enter/清空、排序、弹框、列表入口、成功/失败/超时等状态迁移，并检查控制台和请求完成后的二次渲染。
4. 多入口必须分别核对 destination，防止 Taro 2 循环闭包串台；同时检查 MobX、`_createData`、`wfor` 和白屏。

通过标准：

- `interaction_contracts.py validate --stage deliver` 通过。
- 有运行环境时 required case 具有 runtime 证据；无环境时只能标 `pending-runtime`，不得声称真机验证通过。
- `parity_validation.interaction.status` 为 `pass`、`accepted-difference`，或在静态交付模式下明确为 `pending-runtime`。

失败后按合同修 action、路由、状态或模板结构，再跑 render-scope、build 和实际场景；共性写入 pitfalls 和回归测试。

### Step 3：组件使用程度

目标是源 ComposeView 和业务组件在目标端有对等组件、明确 composed 实现或书面降级。

1. 从 source analysis 和 component inventory 列出所有组件型 `source_id`。
2. 每项只能判定为：
   - `reuse`：打开目标源码核对 props、callbacks、副作用后复用；
   - `composed`：页面 JSX 组合实现，并在 mapping 指向对应源组件；
   - `degraded/unsupported/accepted-difference`：说明平台原因、可见差异和接受状态。
3. 禁止源端独立组件被裸 View 替代后仍标记为 `reuse`。
4. 跨分包组件必须验证组件入口、递归 `usingComponents` 和必要的 placeholder。

通过标准：

- 每个组件 `source_id` 都有 `mapping_level`、target 或 disposition。
- `parity_validation.component.missing` 为空，或每项都有已接受说明。
- `parity_validation.component.status` 为 `pass` 或 `accepted-difference`。

失败后补复用、拆分组件或记录降级，再同步 mapping evidence 并重跑组件覆盖。

### 三步结果落盘

`conversion-report.json` 必须包含：

```json
{
  "parity_validation": {
    "ui": {"status": "pass|fail|pending-runtime|accepted-difference", "gaps": [], "evidence": []},
    "interaction": {"status": "pass|fail|pending-runtime|accepted-difference", "gaps": [], "evidence": []},
    "component": {"status": "pass|fail|pending-runtime|accepted-difference", "missing": [], "gaps": [], "evidence": []},
    "self_heal_log": []
  }
}
```

`self_heal_log` 记录发现的问题、当前页面修复、重检结果，以及是否增加 validator、回归测试和 pitfalls。严格检查命令：

```bash
python3 scripts/parity_three_step_check.py \
  --report <target>/conversion-report.json \
  --interaction-contracts <target>/interaction-contracts.json \
  --ui-static-validation <target>/ui-source-target-validation.json \
  --strict
```
