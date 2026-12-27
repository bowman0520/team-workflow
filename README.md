# team-workflow

公司与家里共用的个人 `/team` 多模型协同工作流。每台电脑保留一份仓库，工具入口通过软链指向它。只有明确的 `/team` 请求才启动，例如 `/team 检查导入失败的原因并修复`。日常对话、引用和 `/teamwork` 不触发。

## 三个入口，共用一套流程

| 入口 | 可选主控（建议 High） | 委派方式 |
|---|---|---|
| T3 Code | GPT 6.3 Astra 或 Gemini 4 Neon | T3 原生委派 |
| 独立 Codex | GPT 6.3 Astra | 本机 agent-cast |
| 独立反重力 Antigravity | Gemini 4 Neon | 本机 agent-cast，team-model 钩子核对主会话 |

[team](skills/team/SKILL.md) 负责调度与验收，[leader](skills/leader/SKILL.md) 整理目标，[agent-cast](skills/agent-cast/SKILL.md) 提供独立委派和共用审查场景，[neat-freak](skills/neat-freak/SKILL.md) 盘点项目说明。三入口共用 `skills/team/scripts/team.py` 的阶段和本机 `~/.local/state/team/` 的 SCHEMA 2 记录。恢复用 `/team 继续 ID`，保持原主控、项目和渠道。模型无法确认时暂停。

- **实施**　Astra `gpt-6.3-astra` High 默认写后端，Neon `gemini-4-neon` High 负责所有前端和返工。GPT 主控可自行实施后端。GPT 主控按需用 Neon Medium 润色审批稿或汇报。
- **小块后端**　仅 Neon 主控、非高风险且 Git 项目已有提交时，可用 `start --scope backend|mixed --small-backend`。自写后端同时限 3 文件、50 行。按开工 HEAD 至当前工作区及暂存区的逐文件最大变更加未跟踪文本统计，拒绝软链、子模块和二进制。混合任务在 backend-done 检查，纯后端在 built 检查，超限记 changed 后交 GPT。
- **风险与审查**　资金、权限与登录、删除或迁移数据、对外发送、写入外部或生产数据、部署配置由主控在 facts 或 upgrade 标 `--risk high`。程序拒绝 small 和风险降级，至少 medium，高风险后端交 GPT，首审与复核自动 deep（Astra XHigh）。普通中大型默认 Sol `gpt-6.2-sol` High，可手动 `--deep`。小型由主控验收。
- **规划与审批**　大型任务先在聊天询问 A 或 B，等待用户明确选择。A 为 Astra 与 Neon 独立规划，B 单次加请 Claude Opus 5.5 `claude-opus-5-5` High。每次调用 Opus 都要明确许可，`/team full` 只指定大型。审批必须在聊天中展示[三方或双方案对比表](skills/team/references/playbook.md)，说明事实核实结果和取舍，另行确认实施授权。
- **核实边界**　T3 只校验回执字段及匹配关系，无法认证来源。独立只读依靠提示与事后文件指纹校验，不能保证阻止写入。只交付授权内的脱敏信息。详见[统一审查](skills/team/references/review.md)和[独立入口](skills/team/references/standalone.md)。

## 单副本安装（推荐，跨机同步）

适用于 macOS，需 Bash、Python 3.9+ 和 Git。在目标电脑执行。已有仓库时先核对本地改动和版本，跳过克隆。

```bash
mkdir -p ~/.agents/repos
git clone https://github.com/bowman0520/team-workflow.git ~/.agents/repos/team-workflow
cd ~/.agents/repos/team-workflow
./install.sh --dry-run
./install.sh --apply
```

- 无参等同 `--dry-run`，只展示计划。`--apply` 将四个技能从 `~/.agents/skills/` 链到本仓库 `skills/`，在 `~/.gemini/config/skills/`、`~/.codex/skills/` 和 `~/.claude/skills/` 建相对入口。Claude 的 skills 本身是软链时跳过该目录。正确链接保持不变。
- 旧目录、旧链接和原 hooks 按清单备份到 `~/.agents/backups/team-workflow-<时间戳>/`。安装器只合并 `~/.gemini/config/hooks.json` 顶层 team-model，保留原审批钩子及其他键。损坏的 JSON 会在修改前报错。不要把 hooks、用户配置、备份或任务记录提交进仓库。
- 安装后默认运行离线单测和 `team.py doctor`，可分别用 `--skip-tests` 或 `--skip-doctor` 跳过。doctor 核对技能、成员和命令，不调用模型。未配置独立委派时会提示迁移，已安装入口保留。
- 回滚用 `./install.sh --rollback "$HOME/.agents/backups/team-workflow-实际时间戳"`，将路径换成安装时打印的备份目录。保留 manifest.json，以便核对。安装后另行改动的入口或 hooks 需先核对，避免覆盖。
- 如需离线拷贝式恢复（不建立指向仓库的软链），也可继续使用仓库根部的 `python3 restore.py` / `python3 restore.py --apply [--antigravity]`。
- 更新时只维护仓库中的源文件。每台电脑各自运行安装器重建本机入口和钩子，勿复制其他电脑的绝对路径。

## 公司机迁移 agent-cast

1. 先备份 `~/.config/agent-cast/config.json`（设了 `AGENT_CAST_CONFIG` 时以它为准）。确认目标电脑的 Codex 与 Antigravity CLI 已安装并登录。
2. 运行下列只读检查。确认 codex 成员类型为 codex，antigravity 成员类型为 agy，两者的命令均指向本机可执行文件。若缺成员或路径失效，先用 `python3 -B ~/.agents/skills/agent-cast/cast.py setup` 扫描本机命令，再检查一次。
3. 对照备份，仅删除旧版专为本流程添加的 `members.opus`、相关 `tested.opus` 和场景中的失效引用，撤销旧版对 `scenes.work.order`、`scenes.review.order` 的全局覆盖。有原配置时恢复原值，原来没有就移除对应 order 键。保留个人自定义成员和其他安排。安装器不会自动修改这些配置。
4. 再运行检查并重开独立反重力会话。Opus 经 antigravity 按单次授权调用，工作流按角色指定模型，不依赖全局候选顺序。

```bash
python3 -B ~/.agents/skills/agent-cast/cast.py show --me codex
python3 -B ~/.agents/skills/agent-cast/cast.py show --me antigravity
python3 -B ~/.agents/skills/team/scripts/team.py doctor
```

## 离线验证

```bash
python3 -m venv .venv
.venv/bin/python -m pip install mypy==1.15.0
.venv/bin/python check_types.py
python3 -B -m unittest test_restore
python3 -B -m unittest discover -s skills/team/scripts -p 'test_*.py' -v
bash -n install.sh
```

测试使用临时 HOME、本地 Git 样例和模拟模型命令，不读取正式任务，不消耗模型额度。GitHub Actions 在推送和提交合并请求时自动检查。

## 第三方来源

[agent-cast](skills/agent-cast/)、[leader](skills/leader/) 和 [neat-freak](skills/neat-freak/) 来自数字生命卡兹克的 [khazix-skills](https://github.com/KKKKhazix/khazix-skills/tree/ccc441b85914c02d72455ab00bbe0e79b755dcb3)，随附[原 MIT 许可](vendor/khazix-skills.LICENSE)。第三方许可仅适用于对应上游内容。
