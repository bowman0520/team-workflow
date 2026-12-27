# Team Workflow

在 T3 Code、独立 Codex 或 Antigravity 里，用 `/team` 启动一次多模型开发任务。当前窗口的 GPT-6.3 Astra 或 Gemini 4 Neon 负责整理需求、选方案、派工和验收。普通聊天不启动流程。

```text
/team 给导出任务增加失败重试，重启后也能恢复。先出方案，等我确认。
```

## 一次任务怎么走

1. 主控核对项目现状和目标，列出范围、风险与验收条件。小改由主控验收，中大型任务增加独立代码审查。
2. 大型任务先询问是否让 Opus 5.5 High 参与本次规划。Astra 和 Neon 各写一份方案，主控核实并解释取舍。`/team full` 强制按大型处理，仍需单独授权 Opus。
3. 用户同意后，前端由 Gemini Neon 编写和返工，后端由 GPT-6.3 Astra 负责。主控核对变更、合回、测试和同步项目说明。
4. Sol High 审查常规改动，涉及资金、权限、外发、生产写入时用 Astra XHigh。主控逐条核实，高风险属实则退回，中风险原则上修复，低风险作建议。返工后只复核相关修复及新增高、中风险。
5. 主控按实际使用方式验收同一版本。默认两轮含首次实施，继续需要用户同意。用 `/team 继续 任务ID` 在原项目、原渠道和相同主控下恢复。

[主流程](skills/team/SKILL.md) · [审查规则](skills/team/references/review.md) · [独立模式](skills/team/references/standalone.md)

## 前端固定交给 Gemini Neon

- Neon 主控时亲自写前端。GPT 主控时委派反重力 Gemini Neon High，无法调用时暂停前端工作。GPT 可只读审查、测试和原样合入，不能代写前端或解决前端代码冲突。
- 页面、组件、样式、交互、动效、界面文案、客户端接口调用和前端测试都算前端。小改和返工同样适用。
- 每轮开工由主控声明范围。前后端混合时先约定接口，单独核对 GPT 的后端结果，再核对 Neon 的前端结果，合起来验收。无需用户额外指定前端模型。
- 脚本根据声明的范围校验模型和回执。主控仍需按实际改动核对差异，避免把前端误归为后端。

## 在新机器上恢复

适用于 macOS，需 Python 3.9+、Git 和可用的模型账号。先安装并登录所用客户端。独立协作需要本机能执行 `codex` 和 `agy`。T3 使用原生委派，需提供所选模型、推理档位和运行信息。模型名和本地状态库结构与客户端版本有关，无法核实主控时流程会暂停。

```sh
git clone https://github.com/bowman0520/team-workflow.git
cd team-workflow
python3 restore.py
python3 restore.py --apply
```

第一条恢复命令只预览。第二条将四个技能装入 `~/.agents/skills/`，并建立 Codex 的 team 入口。遇到内容不同的本地版本会停止，不覆盖已有技能。若需独立反重力入口，再运行以下命令。请使用长期保留的 Python 解释器，钩子会记录其路径。

```sh
python3 restore.py --antigravity
python3 restore.py --antigravity --apply
```

该选项创建 `~/.gemini/config/skills/team` 链接，将模型检查钩子合并到 `~/.gemini/config/hooks.json`，改动前备份已有配置。钩子为相关命令暂存当前会话的模型标识和时间，每条记录限用一次，180 秒后失效。其他审批钩子保留。重开客户端以加载技能和钩子。

独立模式首次在目标机扫描已安装的助手并检查依赖。以下两条不会启动模型。

```sh
python3 -B ~/.agents/skills/agent-cast/cast.py setup
python3 -B ~/.agents/skills/team/scripts/team.py doctor
```

如果客户端无法自动发现手动命令，可将以下一行加入本机对应的全局指令文件，例如 Codex 的 `~/.codex/AGENTS.md`。安装脚本不覆盖全局规则。

> 仅当用户当前消息以独立命令 `/team` 开头，随后为空白或消息结束时，读取并遵循 `~/.agents/skills/team/SKILL.md`。引用、示例、讨论和 `/teamwork` 均不触发。

在具体项目中选定主控，建议 High。独立 Codex 用 Astra，独立反重力用 Gemini 4 Neon，避免选择 Orchestrator。T3 支持两者。不要把密钥、敏感数据或无关改动交给协作模型。真实委派会使用相应账号额度。

## 快照边界

仓库包含技能源码、模板、测试和恢复脚本。账号登录、个人配置、实际审批设置、项目文件、任务历史和数据库都留在本机。`~/.config/agent-cast/` 保存本地工具配置，`~/.local/state/team/` 保存任务记录。恢复技能不会找回旧任务或授权，也不会修改默认模型。

## 离线验证

```sh
python3 -m venv .venv
.venv/bin/python -m pip install mypy==1.15.0
.venv/bin/python check_types.py
python3 -B -m unittest test_restore
python3 -B -m unittest discover -s skills/team/scripts
```

测试使用临时目录、模拟会话和模拟回执。真实模型可用性与账号额度要在目标机另行确认。类型检查覆盖主流程运行脚本和恢复工具，保留 [3 条既有诊断](mypy-baseline.txt)，不覆盖原工作流的动态测试夹具。GitHub Actions 在推送和提交合并请求时自动检查。

## 第三方来源

[agent-cast](skills/agent-cast/)、[leader](skills/leader/) 和 [neat-freak](skills/neat-freak/) 来自数字生命卡兹克的 [khazix-skills](https://github.com/KKKKhazix/khazix-skills/tree/ccc441b85914c02d72455ab00bbe0e79b755dcb3)，随附[原 MIT 许可](vendor/khazix-skills.LICENSE)。这些目录与所标版本逐文件核对。第三方许可仅适用于对应上游内容。
