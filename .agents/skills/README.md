# Skills 目录

本目录是 gshelf 工作流相关的 agent skills。每个 skill 是一个子目录，包含 `SKILL.md`（YAML frontmatter 的 `name` / `description` 与操作契约）；需要细节时读该 skill 的 `references/` 子文件。

| Skill | 用途 | 何时加载 |
|---|---|---|
| [egs-115-organizer](egs-115-organizer/SKILL.md) | gshelf（原 pyGal）提交到 115 之后的资源巡检、对账与整理：115 下载确认、目录命名/移动、重复与合集归属、`/GAL.old` 对账、AI organizer 任务 | 提交后的 115 整理/历史对账；不用来批准提交前的 EGS 磁链候选 |
| [gshelf-workflow](gshelf-workflow/SKILL.md) | gshelf 日常流水线全流程操作契约：巡检、抓 EGS 清单、搜磁链、候选审核、提交 115、校对下载、整理归档、清理任务记录、启动/停止/查询流水线任务 | 做 gshelf 日常巡检或任何 EGS→Nyaa→115 流水线动作时；提交后的 115 目录整理与历史对账再配合 `egs-115-organizer` |

## 使用约定

- 先读对应 skill 的 `SKILL.md`；参数、口径与核实备注在其 `references/commands.md`、`references/guardrails.md`。
- 技能里的命令默认在仓库根 `/var/www/html/gshelf` 执行、解释器 `.venv/bin/python`；会写库或调用 115 的命令按 skill 说明降权到 www-data（`runuser -u www-data -- ...`）。
- 网页仅只读展示，不提供任务开关；所有执行动作走 CLI / DSH 会话。
- 这些文件是文档，不改源码、不触发数据操作；新建/修改后权限设 `644`，不要提交 git 除非用户明确要求。
