---
name: team
description: 仅响应用户显式 /team。T3 走原生委派，独立 Codex 和反重力走 agent-cast，leader 整理目标，neat-freak 核对文档。GPT-6.3 Astra 或 Gemini Neon 主控，另一方独立规划，Gemini Neon 写前端，GPT 写后端，Sol 审查，Opus 每次需用户许可。日常对话不触发。
---

# /team

## 触发

- 仅当消息以独立命令 `/team` 开头（T3 可能转为 `$team`、`/skill:team` 或技能附件），或明确续办同一任务时启用。引用、示例、/teamwork 和普通聊天不触发。
- 只有命令没有需求时先问需求，不派工。
- 用户叫停时取消本次未完成的委派，保留记录，不自动重启。不改窗口模型和全局默认值。

## 角色

- **主控 = 入口**：T3 选择 GPT-6.3 Astra 或 Gemini Neon，独立 Codex 只允许 Astra，独立反重力只允许 Gemini Neon。均建议 High。以 T check 返回的 lead 为准，gpt 或 neon 负责核查、分级、规划、派工、验收和最终汇报。每个新任务按当前窗口确定一位主控，恢复时保持原主控与调度方式。模型不匹配或无法核实时暂停并提醒用户，不代行，不切换。
- **实施和返工**：前端固定由 Gemini Neon（反重力，委派用 High）编写。包括页面、组件、样式、动效、交互、界面文案、客户端接口调用及前端测试，哪怕只改一行。Neon 主控亲自写，GPT 主控只派 Neon。后端及其他非前端实现交 GPT 6.3 Astra High，GPT 主控可自己做小改。GPT 可以只读审查、验证、原样合入 Neon 的产物，不得代写前端、改写补丁或处理前端冲突。前端问题一律交回 Neon。Neon 不可用就暂停前端，不回退到 GPT。
- **审查（sol / deep）**：GPT-6.2 Sol high 新会话。改动涉及钱、权限与登录、对外发消息、写生产数据时，改用 Astra xhigh（deep）。
- **Neon**：GPT 主控时负责大型任务第二份独立方案、前端开发、文案与视觉检查（neon），审批稿和最终汇报润色（polish，medium）。Neon 主控时亲自完成上述前端、观感和润色工作，咨询改记 note。所有模型提供的事实均要核实。
- **Opus**：每次调用都要用户明确许可，适合新的整体视觉方向，或重大且无法核实的分歧。

## 记账

- `T` = `python3 ~/.agents/skills/team/scripts/team.py`，在具体项目根目录运行，正文一律从标准输入传入，不执行正文。先运行 `T check`。T3 内必须返回 t3，独立客户端必须返回 agent-cast。与实际入口不符时暂停，不能换渠道继续。
- `T new`：传入脱敏后的需求，保留用户原话；`/team full 需求` 用 `T new --full`，固定按大型处理。
- 用 `T status ID` 的 next 推进，用 `T add ID 阶段 [参数]` 记录；任务引用、异议、证据、阻塞随时记 note。各阶段的顺序、轮数、版本是否一致、回执和 Opus 许可都由 T 校验。
- **T3 Code（t3）** 只用下方 T3 原生委派，禁止调用 `T cast`。独立 Codex 和独立反重力（agent-cast）只用[独立委派说明](references/standalone.md)，首次使用先读该文件。两者都不允许子会话再次派工、自动换渠道、改模型、开启额外付费接口或绕过系统权限。
- 私有记录放 `~/.local/state/team/`，不存密钥、Cookie、私密媒体和思维过程。

### 仅限 T3 Code

- `T targets` 返回 gpt、deep、sol、neon、polish 五个目标，原样传给 T3 `delegate_task`（含 options）。每个线程先用 `orchestrator_capabilities` 核对一次。模型缺失、额度不足或回执不符时记录并停下，不换模型，不用付费 API。
- 委派回执作为标准输入：只摘 taskId、status、providerInstanceId、model、executedModel、options、summary、hasPendingChildRuns，不补造字段。需要回执的阶段：peerPlan 所指的独立方案、backend-done、built（委派时）、review-pass/reject、advice、plan-opus、opinion。审查时把回执放入主控核实 JSON 的 receipt 字段，详见[统一审查说明](references/review.md)。其余阶段写文字。
- 异步委派，等 T3 通知后再读结果，不轮询，不通过 shell 启动模型。子会话不再派工，也不启动本技能。

## 流程

1. **接需求**：主控读取同级技能 `~/.agents/skills/leader/SKILL.md`，按它的方法提炼目标、不可改变项、验收条件和证据位置。结合只读核查，与事实一起存入 facts。小任务只写必要几句。缺少影响方向或授权的决定再问。无需另开 /goal，不因此派工。
2. **核查和分级**：主控只读核查现状、版本、限制、风险和未知项，记 `facts --tier small|medium|large`。
   - 小型：范围明确、低风险、可撤回。按前后端分工实施，主控验收，不强制独立审查。
   - 中型：功能明确，有开发或集成工作。涉及付费、权限、数据或对外发送的，至少按中型处理。
   - 大型：新系统、重大架构取舍、跨模块重构，或用户用了 full。工作量大、文件多、涉及视觉，都不足以算大型。
3. **大型规划**：先完成 opus-choice，按 status.ownPlan 记录主控方案正文。GPT 主控记 plan-gpt，委派 Neon 记 plan-neon。Neon 主控记 plan-neon，委派 GPT 6.3 High 记 plan-gpt。若选 B，主控方案之后先预留 Opus，再派独立方案。只有 peerPlan 以及获准的 Opus 方案需委派回执。T3 可异步；独立模式串行，两者均不共享草案。给独立规划者的只有用户原话、目标路径和必要背景，不给主控的草稿和倾向。合并后记 `decision`：逐条写明采纳了谁的、没采纳的为什么；有分歧以代码、实测和可靠资料为准，不按票数。只要方案时，交付后停止。
4. **审批**：展示方案、风险和验收清单；中型以上由 GPT 主控请 polish 润色并记 `advice --purpose brief`，Neon 主控亲自润色并记 note。等用户确认后，记 `approval`，写入用户原话。用户说直接执行算授权；一次授权不重复问；需求实质改变时，旧授权作废。
5. **实施**：每轮执行 `T add ID start --scope frontend|backend|mixed`，三选一。前端用 frontend，纯非前端用 backend，涉及两者用 mixed。写明本轮范围、基线和接口。按 status.implementation 返回的 part、role、target 和 record 派工，不能把前端归为 backend。混合任务先约定接口，GPT 只做后端，核实后记 backend-done，再由 Neon 完成前端，最后用合并后的版本记 built。两步算一轮。
   - 委派实施时：派活单写明用户原话、目标路径、接口、验收标准、要一起改的同类位置、可读写范围和禁止事项，并要求开工前先列出任务里自相矛盾的地方。T3 用 `isolation:"worktree"`；独立模式用项目外干净副本。装依赖、联网测试、提交推送由主控做。交回后主控读 diff、自己跑测试，再按 record 记 `backend-done` 或 `built --revision 产物标识`。
   - 仅当 implementation.selfAllowed 为真，主控才可亲自实施当前部分，按 record 使用 `T add ID backend-done --self` 或 `T add ID built --self --revision V`。T3 委派时使用 implementation.target 和独立回执，每份任务书写清可改文件，禁止 GPT 写前端。主控检查 diff，越界改动不合入。
   - 产物标识要覆盖实际内容，包括未提交的文件。记录 built 前，读取同级技能 `~/.agents/skills/neat-freak/SKILL.md`，用 `T inventory ID` 做只读盘点（已有等价清单可复用），仅同步本次授权范围内确有变化且可核实的项目说明，让文档也经过审查。不改全局规则、记忆或其他项目，不清理用户文件，不把未部署写成已部署。清单限主控本地核查。
   - 界面文案和交互由 Neon 随前端任务一起实现和自检，写清用户和操作目标。GPT 主控可另请 Neon 核对观感，不能用 advice 代替实施回执。
   - 保护已有改动，测试用隔离数据，同类遗漏一起修，不顺手重构。
6. **审查**（中型、大型）：先读[统一审查说明](references/review.md)。T3 用 `T review-brief ID --revision V` 生成任务书，独立入口由 `T cast ID review --revision V` 自动生成并派工。首轮分高、中、低，返工后轻量复核。主控逐项核实后记录 review-pass 或 review-reject，同一轮不重复委派。
7. **验收**：主控按用户的使用方式实际用一遍：网页从入口点进去，接口直接调用，涉及视觉时，GPT 主控加 `advice --purpose visual`，Neon 主控自行检查并记 note。记 `pass` 或 `reject --revision --evidence`。产物版本有变化时重新验收，不能拿旧结果验收新内容。证据不足就保持未验收。若审查或验收前文件变化，说明原因并记 `T add ID changed`，按返工流程重新构建；不手改记录。
8. **返工**：一次列全问题、证据、预期和复测方法，按本轮实际修复范围重新选 --scope，前端仍只交 Neon，再走 start → 必要时 backend-done → built → 审查 → 验收，不扩大需求。默认共两轮（含首次实施），到上限交用户决定；用户同意再来一轮时记 `extend --consent 本次确认消息的引用`。
9. **收尾和汇报**：验收通过后按 neat-freak 复核项目说明和交付状态，记 `T add ID closeout`，正文列出已同步、无需调整、待确认或未验证项。此时只核对，不能悄悄再改已验收产物。事实稿先说做成了什么、使用者会看到什么变化，再说验证证据、轮数、上线状态和遗留项，不写命令和排查过程。中型以上由 GPT 主控请 polish 润色并记 `advice --purpose report`，Neon 主控亲自润色并记 note。核实事实后再发给用户。
10. **纠错**：被用户纠正一次或审查退回一条，就按工作区 AGENTS.md 里的“纠错变检查”，在同一次改动里把这一类拦住。

## 升级、Opus 与恢复

- **升级**：范围扩大时先暂停复核。在待审批、已批准未开工或被退回的阶段，记 `upgrade --tier medium|large`，沿用原 ID，重新确认范围。实施进行中时，先完成本轮的记录和验收。不靠新建任务绕开轮数限制。
- **Opus**：获得用户许可后，记 `reserve-opus --consent 许可消息的引用`，正文写许可原话和用途；T3 用返回的 target 和 clientRequestId 发起一次委派，不自己拼参数，不自动重试。完成后记 `plan-opus` 或 `opinion --request-id`；确认失败时记 `opus-failed --request-id`，写明原因。独立模式使用已预留的请求号且由 T cast 自动记结果。pendingOpus 不为空时，禁止重新预留或重发。
- **授权**：部署、停服、对外发送、付费生成、改生产数据，都按原始授权处理；没有授权就停下问用户。
- **恢复**：`/team 继续 ID` 时，先用 `T list`、`T show ID`、`T status ID` 核对目录、版本、产物、在途委派和外部回执，只补未完成的部分，不重复提交、扣费或外发。在待授权或阻塞状态停下时，附上任务 ID 和继续方式。


## 启动前的主窗口模型检查

独立反重力每次都用 run_command 直接写完整脚本路径，每个命令单独调用，不能用别名或把多个 T 命令拼接。新建或继续执行任务时，第一步运行 `python3 ~/.agents/skills/team/scripts/team.py check`，若任意步骤报告「/team 已暂停」，立即在聊天里向用户显示警告首行并停止，不派发子任务，不自行切换模型。

## 大型任务先询问是否邀请 Opus 5.5

以 `scripts/team.py` 的 `next` 为准。普通分级、`/team full` 和中途升级都适用。若出现 `opus-choice`，在任何规划或派发前，直接在聊天里展示返回的 `question.title` 和两个 `options`，等用户明确回复。保留任务 ID，不能代选、超时默认或把 full 当成同意。小型、中型任务不主动询问。

- 收到明确回复后沿用原任务，将用户原话从标准输入传给 `team.py add <任务ID> opus-choice --choice A --reply <本次用户回复标识>`，加强模式把 A 换成 B。含糊时先澄清。记录选择不代替实施批准。
- 选择 A 时由 GPT 6.3 和 Gemini 4 Neon 独立规划。选择 B 时加上 Claude Opus 5.5。先记录主控方案，若下一步是 `reserve-opus`，用返回的 `consentRef` 作为原有 `--consent`，只授权当次独立规划，无需重复询问。拿到预留回执后再委派，各方不看彼此方案。
- 如 Opus 规划失败，记录 `opus-failed` 并说明原因，保留已收到的 GPT 或 Neon 方案，重新询问 A 继续或 B 授权重试。恢复时先查 `status`，不重复派发已完成或在途的任务。
