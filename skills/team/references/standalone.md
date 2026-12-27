# 独立 Codex 和反重力中的 /team

只在 `T check` 返回 `agent-cast` 时使用。T 是 `python3 -B ~/.agents/skills/team/scripts/team.py` 的简写。任务正文用标准输入，工作目录始终是该任务的项目根目录。先核对项目范围，勿在整个主目录或多项目上级派工。工作区规则、模型授权和步骤以主技能为准。

- 独立 Codex 用 GPT 6.3 Astra，独立反重力用 Gemini Neon（推荐 High，勿选 Orchestrator）。反重力使用本机 team-model PreToolUse 钩子提供的当前顶层会话模型。只在 run_command 中直接使用完整脚本路径，每次只执行一条 T 命令。缺少会话 ID、钩子未加载、观测过期或切换主控时暂停，重新打开对应的客户端会话再查，不根据默认模型猜测。
- 反重力钩子入口为同技能 scripts/agy_session.py，配置在 ~/.gemini/config/hooks.json。迁移时在目标机生成绝对路径，保留原有审批规则。不要记录对话或改写命令。每条模型观测最多使用一次，有效期 180 秒。

1. 读 `~/.agents/skills/agent-cast/SKILL.md`，用 `python3 -B ~/.agents/skills/agent-cast/cast.py show --me codex`（反重力主控时改用 `--me antigravity`）和 `T doctor` 核对环境。这里使用专属角色，忽略通用场景的候选顺序。无需修改全局默认配置。缺少成员、权限不足或模型不可用时停下说明，不能切换到别的渠道。
2. 新建、核查、分级、许可、主控方案、整合、审批、开工、验收、返工和收尾都按主技能用 `T add`。GPT 主控可自己完成小型任务。Neon 主控每轮都委派 GPT 实施，亲自完成审批稿和汇报润色，不用额外请 Neon。**每次只发一次**，等待返回，先看 status，不直接调用 cast.py run/test，不拼 T3 回执。
3. 传给其他模型的任务书写清目标、必要背景、允许范围、禁止事项和验证标准。不要传密钥、登录信息、个人数据、未授权素材或无关改动。只用于可信项目。只读协作依赖提示和事后变化检查，不能保证阻止写入。只让模型读授权范围，避免并发编辑同一项目。

| 阶段 | 主控发起的命令 | 处理 |
|---|---|---|
| GPT 主控的第二方案 | `T cast ID plan-neon` | 反重力 Gemini 4 Neon High。与 GPT、已授权的 Opus 使用同一份需求和背景，互不提供草稿 |
| Neon 主控的第二方案 | `T cast ID plan-gpt` | Codex GPT 6.3 Astra High，给相同的需求背景，不发主控草稿 |
| 用户选择 B 的规划 | `T cast ID plan-opus --request-id R` | R 取自 reserve-opus 返回的 clientRequestId，固定反重力 Claude Opus 5.5 High，先完成这次委派再发 peerPlan |
| 另外邀请 Opus | `T cast ID opinion --request-id R` | 仅限用户另外明确批准并新预留的单次意见 |
| GPT 主控的顾问和润色 | `T cast ID advice --purpose P` | copy、visual 用 Neon High，brief、report 用 Neon Medium。只传脱敏材料，使用前核实 |
| 成块实施 | `T cast ID work --workdir DIR` | Codex Astra High 新会话。只在 start 后，DIR 为项目外基线一致的干净独立 Git 副本。尚无提交时准备内容一致的独立副本，不用链接，不复制私密数据。主控准备副本，核查差异、选取变更、合回原目录并在原目录测试，不覆盖原有工作 |
| 中大型审查 | `T cast ID review --revision V` | Codex Sol High 新会话，涉及资金、权限或登录、外发或生产数据写入时加 `--deep` 用 Astra XHigh。V 与 built 一致。提供相对于本轮基线的改动范围、原需求、验收项和上轮问题，包括未跟踪文件及已提交的变化。排除别人的改动 |

规划、顾问及意见成功后已自动入账，勿重复 add。实施和审查要等主控核实。读 receipt.text，确认 taskId 与 status.pendingResult 一致。以 R 表示该 taskId，实施正文写主控核实结果，审查正文用[统一审查说明](review.md)中的主控核实 JSON。

- 委派实施完成并合回后，执行 `T add ID built --revision V --result R`。只有 GPT 主控可独立完成并用 `T add ID built --self --revision V`。不要将部分完成或空结果写成成功。
- 审查后执行 `T add ID review-pass --revision V --result R` 或 `T add ID review-reject --revision V --result R`。提交 verification 和 findings，原回执从 pendingResult 读取，不另传 receipt。只有主控能决定是否退回。验收仍需独立证据。
- requestedModel 为请求值。工具未回报 executedModel 或 observedEffort 时，在汇报里说明实际模型或档位未独立确认，不能将请求值写成实测值。不同会话不能复用结果。
- `T status ID` 有 pendingResult 时用 `T show ID` 查看 result，先核对再入账，不重跑。项目已变更或实施结果不可用时用 `T add ID changed` 写清原因、保留副本并重新核验。对已有工作不清理、不回滚。
- 发生错误先查 status 和实际项目。自动记录 opus-failed 时不得复用 R，再次邀请必须重新获得明确许可。进程异常退出留下 inFlight 时，先确认原进程、子进程均已终止并检查已有成果和调用记录，确认无可恢复结果才用 `T interrupted ID --request-id <inFlight.id>` 从标准输入记录证据，禁止自动重派。无法核实时保留现场。
