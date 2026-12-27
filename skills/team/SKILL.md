---
name: team
description: 仅显式 /team 启动。T3 原生委派，独立 Codex 和反重力走 agent-cast。Astra 或 Neon 主控，Neon 写前端，可限量自写普通小后端，高风险后端交 Astra 并自动深审，Opus 每次须明确许可。
---

# /team

## 触发和入口

- 仅响应以独立命令 `/team` 开头的用户请求，包括 `/team 继续 ID`。T3 显式调用可能转为 `$team`、`/skill:team` 或技能附件。引用、示例、/teamwork 和日常聊天不触发。
- 只有命令时先问需求。用户叫停就取消本次未完成的委派，保留记录，不自动重启。
- 在具体项目根目录运行。下文 `T` 代表 `python3 -B ~/.agents/skills/team/scripts/team.py`。正文从标准输入传入，不执行正文。
- 启动和恢复先运行 `python3 -B ~/.agents/skills/team/scripts/team.py check`，核对 lead 和 backend。模型不符、无法确认或渠道不符，立即在聊天里转达警告首行并暂停，不派工、不切模型或改默认设置。
- T3 Code 只用 t3 原生委派。独立 Codex 和独立反重力只用 agent-cast，先读[独立委派说明](references/standalone.md)。
- 独立反重力每次用 run_command 直接写完整脚本路径，每次一条命令，不能用别名或串联。
- 所有入口都禁止子会话继续派工、跨渠道回退、开启额外付费接口或绕过系统权限。

## 角色

| 角色 | 模型与档位 | 职责 |
|---|---|---|
| gpt | GPT 6.3 Astra `gpt-6.3-astra` High | 规划、后端及其他非前端实现 |
| neon | Gemini 4 Neon `gemini-4-neon` High | 规划、前端及返工、文案和观感 |
| sol | GPT 6.2 Sol `gpt-6.2-sol` High | 常规独立审查 |
| deep | `gpt-6.3-astra` XHigh | 高风险强制深审，普通任务可选 |
| polish | `gemini-4-neon` Medium | 按需润色 |
| opus | Claude Opus 5.5 `claude-opus-5-5` High | 仅凭当次明确许可提供方案或意见 |

- T3 可由 Astra 或 Neon 主控，独立 Codex 仅 Astra，独立反重力仅 Neon，均建议 High。恢复保持原主控、原渠道。
- 前端包括页面、组件、样式、动效、交互、界面文案、客户端接口调用及前端测试，哪怕一行也由 Neon 写。Neon 主控亲自写，GPT 主控只能派 Neon、只读核查、验证和原样合入。冲突和返工交回 Neon，不可用时暂停。
- 后端默认由 Astra 实施，GPT 主控可直接 `--self`。Neon 主控的例外见第 5 步。各模型提供的事实都要核实。

## 记账与委派

- `T new` 传入脱敏用户原话。`/team full` 用 `T new --full`，固定大型。按 `T status ID` 的 next 推进，用 `T add ID 阶段 [参数]` 记录。异议、证据和阻塞记 note。
- 私有记录在 `~/.local/state/team/`。不存密钥、Cookie、私密媒体和思维过程。T 校验阶段、轮数、版本和许可引用，主控核对真实授权和执行证据。
- T3 每线程先用 `orchestrator_capabilities` 核对能力。用 `T targets` 的对应目标或阶段返回的 target 原样传给 `delegate_task`，包括 options。异步等待通知，不轮询、不用 shell 启动模型。
- T3 的 peerPlan、委派实施、审查、advice、plan-opus、opinion 需回执。只摘 taskId、status、providerInstanceId、model、executedModel、options、summary、hasPendingChildRuns，不补造字段。审查放入核实 JSON 的 receipt，其余委派直接传回执。
- T3 只校验回执字段格式和匹配关系，无法认证来源。独立只读依靠提示与事后文件指纹校验，不能保证阻止写入。模型缺失、额度不足或回执异常时保留现场，不私自换模型。
- 分派、审批、实施和交付按需查[实操手册](references/playbook.md)，含派活六项、方案对比模板、同类位置和额度处理。

## 流程

0. **判断范围**。先看是否值得完整协作。跨模块超大任务先用 leader 拆成多份 `/goal` 任务书，列依赖后停下。
1. **接需求**。读同级 `leader/SKILL.md` 和项目规则，提炼目标、不可改变项、验收条件和证据位置。只问会改变方向或授权的缺口。
2. **核查和分级**。只读核对现状、基线、限制、风险和未知项，记 `T add ID facts --tier small|medium|large [--risk normal|high]`。
   - small 范围明确、低风险、可撤回，主控验收即可。medium 有明确开发或集成工作，须独立审查。
   - large 用于新系统、重大架构取舍、跨模块重构或 full。文件多或涉及视觉本身不足以判为大型。
   - 资金、权限与登录、删除或迁移数据、对外发送、写入外部或生产数据、部署配置必须标 `--risk high`。程序强制至少 medium，拒绝 small，full 最终为 large。首审和复核自动强制 deep，不接受 Sol 回执。
   - facts 省略风险为 normal。升级省略时保留风险，高风险不能降级。程序不自动识别任务内容。
3. **大型规划**。先按下节询问并记录 opus-choice，再按 status.ownPlan 保存主控独立方案正文。
   - GPT 主控记 plan-gpt，派 Neon 记 plan-neon。Neon 主控记 plan-neon，派 Astra 记 plan-gpt。选 B 时先预留 Opus，再发独立方案。
   - 各方只收相同的脱敏需求、路径、必要背景和边界，互不看草稿。T3 可异步，独立模式串行。
   - 对照代码和实测核实各方主张，按证据取舍并记 decision，不按票数决定。只要方案时展示对比后停止。
4. **审批**。大型任务提交审批时必须在聊天回复中直接向用户展示三方或双方案对比表，不得只记在后台 decision 账本里。按[完整模板](references/playbook.md)列各方案一句话、相同点、不同点逐项对照、采纳哪家及没采纳原因、核实中发现的错误说法、仅一方提到的风险或亮点。
   - 展示整合方案、风险和验收清单。GPT 主控中大型仅按需请 polish 润色审批稿，调用时记 `advice --purpose brief`。Neon 主控自行润色，记 note。
   - 等用户确认后记 approval，写入原话。已有明确的直接执行授权不重复问。需求实质改变时重新确认。
5. **实施**。每轮记 `T add ID start --scope frontend|backend|mixed`，写明本轮范围、基线和接口。按 status.implementation 的 part、role、target 和 record 执行，不能把前端归为 backend。
   - Neon 主控仅在已有提交的 Git 项目根目录，非高风险小块后端可用 `start --scope backend|mixed --small-backend`。开工保存 HEAD。自写须同时 ≤3 文件、≤50 行，按基线以来增删总和及未跟踪文本行数计算，含已有未提交改动。二进制或无法读取时拒绝。
   - 仅 selfAllowed 为真可自写。纯后端用 `T add ID built --self --revision V`，混合用 `T add ID backend-done --self` 检查上限。超限先保留现场，记 changed，下一轮不加此标志，交 GPT 实施。
   - mixed 先约定接口并完成后端，核实后记 backend-done，再由 Neon 完成前端，最后按合并版本记 built。两步算一轮，前端阶段不重算后端限额。
   - 派活单发出前核对事实，要求开工前列出矛盾。T3 用 `isolation:"worktree"`，独立用项目外干净副本。依赖、联网、提交由主控按授权处理。
   - 主控核对 diff、范围和测试，越界改动不合入。委派按 record 记 backend-done 或 `built --revision V`，主控亲自完成的部分加 `--self`。V 必须覆盖未提交内容。
   - built 前读同级 `neat-freak/SKILL.md`，用 `T inventory ID` 只读盘点或复用等价清单。只同步授权内确有变化的项目说明，一并审查。禁止顺手清理用户文件、改全局规则或记忆。
   - Neon 随前端实现自检文案和交互。GPT 主控可另请 Neon 核对观感，咨询不能代替实施回执。保护已有改动，测试用隔离数据。
6. **审查**。中大型先读[统一审查说明](references/review.md)。T3 用 `T review-brief ID --revision V`，独立用 `T cast ID review --revision V`。普通任务默认 sol，可手动 `--deep`，高风险自动 deep。
   - 每个版本只派一次新会话。首轮分高、中、低，返工后轻量复核。主控逐项核实后记录 review-pass 或 review-reject。
7. **验收**。主控按真实使用路径验证。涉及视觉时 GPT 主控加 `advice --purpose visual`，Neon 主控自行检查并记 note。
   - 记 `pass` 或 `reject`，附 `--revision V --evidence 证据`。证据不足保持未验收。审查或验收前产物变化，记 `T add ID changed` 后重建，不手改记录。
8. **返工**。一次列全问题、证据、预期和复测方法。按实际范围重新选 scope，重走实施、审查、验收。含首次共两轮，达到上限由用户决定。同意再来一轮记 `extend --consent 本次确认消息引用`。
9. **收尾和汇报**。验收后按 neat-freak 复核说明和交付状态，记 `T add ID closeout`，列已同步、无须调整、待确认和未验证项，不能再改已验收产物。
   - 按手册报告结果、证据、轮数、上线状态、模型调用次数和遗留项。GPT 主控中大型仅按需请 polish 润色，调用时记 `advice --purpose report`。Neon 主控自行润色并记 note。核实事实再发。
10. **纠错**。每次用户纠正或审查退回，按工作区“纠错变检查”在同一改动里防止同类问题复发。

## 大型任务先询问是否邀请 Opus 5.5

- 普通分级、full 和中途升级出现 opus-choice 时，在任何规划或派发前，直接在聊天里展示返回的 question.title 和两个 options，等待明确回复。不能代选、超时默认或把 full 当成许可。中小型不主动询问。
- 沿用原 ID，把用户原话作为标准输入传给 `T add ID opus-choice --choice A --reply 回复标识`。A 为 Astra 与 Neon 各出一份，B 再加一次 Opus High。含糊时先澄清。选择不代替实施批准。
- 先记主控方案。若下一步是 reserve-opus，用 consentRef 作为 `--consent`。另外征询意见必须另获许可，每次用新引用。
- `T add ID reserve-opus --consent 许可引用` 正文写许可原话和用途。T3 按返回的 target 和 clientRequestId 委派一次，用 `plan-opus`、`opinion` 或 `opus-failed` 附 `--request-id R` 记录。独立入口用预留号由 T cast 自动记结果。
- pendingOpus 非空时不得重新预留或重发。规划失败保留已收到的方案，重新询问 A 继续或 B 授权重试，不自动重试。

## 升级、授权与恢复

- 范围扩大时暂停复核。待审批或下一步允许 start 时可记 `upgrade --tier medium|large [--risk high]` 提升等级，沿用原 ID，重新确认范围。不新建任务绕过轮数限制。
- 待审批或已获批但尚未开工时，medium 和 large 任务也可用 `upgrade --tier 当前等级 --risk high` 同级补标一次高风险，沿用原 ID 重新走相应的规划和审批流程。
- 部署、停服、对外发送、付费生成、改生产数据按实际授权执行。缺授权先问，高风险标记不授予权限。
- `/team 继续 ID` 先用 `T list`、`T show ID`、`T status ID` 核对目录、版本、产物、在途委派和外部回执。只补未完成部分，不重复提交、扣费或外发。阻塞时附任务 ID 和继续方式。
