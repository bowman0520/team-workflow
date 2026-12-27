# 维护说明

此仓库是可跨电脑同步的个人 `/team` 技能仓库。单副本使用时克隆到 `~/.agents/repos/team-workflow` 并通过 `./install.sh --apply` 将 `skills/{team,agent-cast,leader,neat-freak}` 软链到 `~/.agents/skills/`；也可通过 `restore.py --apply` 做拷贝式快照恢复。更新时仅维护这四个技能目录、配套安装/检查工具、许可与 README。不要把本仓库当作用户的任务目录，勿在此执行真实委派。

- 安装入口为 `./install.sh`（默认预览，指定 `--apply` 安装，支持 `--rollback`）和 `restore.py`（默认预览，指定 `--apply` 写入）。已有不同版本必须备份或停止，禁止无条件删除。工具发现入口与本机 hooks 在目标机器重建。
- 模型与权限规则见 `skills/team/SKILL.md`，实操模板见 `skills/team/references/playbook.md`。仅用户明确发出独立的 `/team` 命令时启动。文档、引用及普通对话不触发。
- 不收集配置、账号、凭据、运行记录、聊天、原始 hooks.json、任务数据或业务代码。目标机本地配置与迁移边界见 README。
- 使用 Python 3.9 或以上版本和 Git。按 README 的离线检查命令验证（`check_types.py`、`test_restore`、`skills/team/scripts` 全部单元测试含 `test_guard.py` 及 `bash -n install.sh`）。测试只用临时 HOME 和模拟模型，不发起真实委派。已知类型问题只许减少，不能扩大基线。
