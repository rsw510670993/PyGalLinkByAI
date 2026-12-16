---
name: gshelf-workflow
description: 操作 gshelf（原 PyGal）的 EGS→Nyaa→115 资源流水线。做 gshelf 日常巡检、抓 EGS 清单、搜磁链、候选审核（review_queue/review_decide）、提交 115、校对下载、整理归档（organize）、清理任务记录（prune）、启动/停止/查询流水线任务（pipeline start/status/stop）时加载。提交后的 115 目录整理与历史对账改用 egs-115-organizer。
---

# gshelf Workflow

gshelf 日常流水线的操作契约：巡检 → sync（crawl + magnet）→ review → submit → 等 15 分钟 → check → organize → prune。
完整参数表见 [references/commands.md](references/commands.md)；口径细节、状态码与核实备注见 [references/guardrails.md](references/guardrails.md)。
提交后的 115 目录整理/历史对账、`/GAL.old`、合集归属审计，转用 `egs-115-organizer`。

## 运行环境与固定约定

- 工程根 `/var/www/html/gshelf`，下文命令默认先 `cd` 到这里。解释器 `.venv/bin/python`；`python -m tool.cli` 与 `python tool/cli.py` 等价，入口自己补 `sys.path`。
- Web 侧（`tool/api.php` 的 `run_cli`，php-fpm）以 **www-data** 运行，调用 `.venv/bin/python tool/cli.py ...`；交互 shell 通常是 **root**。
- 会写 `egs.db`、`status/`、`logs/`、`db_backups/` 或调用 115 的命令一律降权：`runuser -u www-data -- .venv/bin/python -m tool.cli ...`。root 直接写库会留下 root 属主的 `-wal`/`-shm`，让 www-data 侧报 readonly。
- 改 www-data 的文件后恢复权限：普通文件 `chmod 644 FILE`；需要另一用户读写时用 `setfacl -m u:www-data:rw FILE`（目录加 `X`）或 `chown www-data:www-data`。改 WAL 库用 `runuser -u www-data`。
- 115 Cookie：`tool/config.json` 的 `115_cookies_path`，未配置时 `tool/115-cookies.txt`；属敏感文件，不打印内容。
- Git 仅在用户明确要求时 commit/push：命令带 `-c safe.directory=/var/www/html/gshelf`；push 用 `GIT_SSH_COMMAND='ssh -i /var/www/.ssh/id_ed25519_github'`（只写路径，不回显密钥内容）。动手前先看 `git status` 并保留无关改动；工作区当前已有未提交改动。
- 不要与运行中的流水线任务并发写库：pipeline 有 `status/pipeline.lock`，直接 CLI 没有锁。先等任务结束（`status`）再操作。

## 网页与权限边界

- 网页两页只读：`index.php` 总控、`tool/egs.php` 数据。网页不启动任务；写/执行动作全部走 CLI / DSH 会话。
- `tool/api.php` 只暴露 6 个只读 GET：`overview`、`years`、`calendar`、`egs_games`、`pipeline_status`、`115_login_status`（后两个需站点 SSO，其余公开）。其它 action 返回 404 JSON；不要调用已删除的写接口（同步/启停/清理/登录入口都不存在）。
- 页面打不开先查 nginx（`/etc/nginx/sites-enabled/default`）：`location ~ ^/gshelf/` 只放行 `.php$` 与 `assets|thumbnails` 下的静态资源，其余 `return 404`；旧 `/pygal` 已停用；`/gshelf/` 会 rewrite 到 `/gshelf/index.php`。源码、`egs.db`、`status/`、`logs/`、`.venv/`、`tool/config.json` 本就不对外，不要为排障放开。

## 命令分组速查

只读查询可直接 `.venv/bin/python`；写库/动 115 的命令实际执行时加 `runuser -u www-data --` 前缀。完整参数见 [references/commands.md](references/commands.md)。

- **查询/概览（只读）**：`egs overview`、`egs status`、`egs games --year 2026 --month 9 --stage linked --review pending --q 词`；展示口径 `years --source egs`、`calendar --year 2026`。顶层 `years --source getchu`、`latest_month`、`games`、`update_game`、`delete_game` 属于旧 getchu 库，不要拿来修 EGS 数据。
- **复核**：`egs review_queue --limit 50` 列灰区候选；`egs review_detail --egs-id 12345` 看明细；`egs review_decide --egs-id 12345 --decision approve --candidate-id 7`（或 `--manual-magnet ...`、`--decision reject/reopen`、`--note ...`）；`egs review_blacklist list|add --company X|remove --company X`。
- **EGS 抓取/磁链/封面/记录**：`egs crawl --start-year 2026 [--end-year 2026] [--month 9] [--include-non-eroge]`；`egs magnet --year 2026 [--month 9] [--rescan] [--force] [--limit N]`；`egs torrent_meta_backfill [--year 2026] [--limit N] [--force]`；`egs retry_magnet --egs-id 12345`；`egs cover [--year 2026|--month 9] [--only 来源] [--coverage] [--optimize] [--execute]`（默认 dry-run，`--execute` 才下载，`--delete-originals` 会删原图）；`egs update --egs-id 12345 [--new-* ...]`；`egs delete --egs-id 12345`；`egs external-ids [--action audit|backfill|get|resolve] ...`（backfill 默认 dry-run，`--execute` 写入）；`egs artifact_audit [--strict]`。
- **115**：`115 login_status`、`115 login_qrcode` → `login_qrcode_status --uid/--time/--sign` → `login_confirm --uid ... [--app alipaymini]`、`115 logout`；`115 submit --egs-id 12345 --magnet 'magnet:?xt=...' [--dir /GAL/GAL-2026]`（磁链须与记录 `link` 一致、未下载、目录只能是按年的 `/GAL/GAL-{年}`）；`115 check --magnet '...' [--egs-id 12345] [--dir /GAL/GAL-2026] [--debug]`（目录限 `/GAL`）。
- **整理**：`egs organize_issues [--all]`；`egs organize_confirm --date 2026-09-01 --name '游戏名'`（人工确认后真实执行改名/移动，含跨年、搬月确认）；`egs organize_issue_resolve --id 42 [--note '结论']`；`egs organize_issue_reject --id 42`；`egs organize_issue_reject_month --id 42`。批量/单条预览走流水线 `organize`（默认 dry-run，`--execute` 才动 115 目录）。
- **流水线任务**：入口 `.venv/bin/python -m tool.pipeline` 或等价的 `.venv/bin/python tool/pipeline_entry.py`。子命令只有 `start|status|stop`（`worker` 由内部派生）。`start --action A --start-year Y --end-year Y [--month M] [--execute]`；`status`；`stop --job-id JOB_ID`。动作白名单：`crawl`、`magnet`、`check`、`submit`、`sync`、`organize`、`thumb`。只有 `organize` 用 `--execute`（不加为 dry-run）；`submit`/`check` 启动即真实执行。状态 `status/pipeline.json`，日志 `logs/pipeline_YYYYMMDD.log`。
- **编排脚本（`scripts/`，写库加 `runuser -u www-data --`）**：`run_month.py [--execute] [--cap N]`（月度提交，dry-run 默认，选 tier=auto 且 score≥50 的未提交记录）；`submit_batches.py [--dry-run] [--resume] [--only N] [--auto-check]`（分 4 批提交）；`refresh_relations.py`（刷新 `status/egs_relations.json`，sync/magnet 前跑）；只读对账 `artifact_check.py [--json]`、`external_id_check.py [--json]`（有差异退出码 1）；`status/venv115/bin/python scripts/backfill_savedata.py --limit 100 [--execute]`（CG 存档，须用 venv115 的 p115client 0.0.9）。`_org_*_tmp.py` 是一次性临时脚本，`first_deploy_*` 是部署脚本，均不是日常工具。
- **清理**：`prune [--keep 50] [--days 14] [--db-keep 3] [--db-days 7] [--execute]`：清任务 spool 的 outbox 记录与 `db_backups/` 快照，默认只预览；保留最新 N 个 + 最近 N 天，inbox/working 与审计 JSON 不删。

## 当前口径与护栏

- **候选三档**：`tier` 为 `auto`（证据齐备可直接采用）、`review`（灰区进复核清单）、`reject`（指向别的作品、低于门槛或命中兄弟作冲突等）。`review` 档不会被自动选为 `link`；`review_queue` 是唯一人工入口（`tier='review'`、未选中、记录无 `link`）。审核 gate 自 2026-11-26 已废止，不再阻塞提交；不再逐条签 gate，由 DSH 会话拍板。
- **低分磁链需审核匹配**：低分候选要进入提交，必须先经 `review_decide approve`（或人工修链）落成 `link`，且 `review_status` 不为 `review/rejected`；提交流水线自身不再检查分数，也不存在整体门禁。
- **submit**：流水线 submit 只选 `link` 非空、`downloaded=0`、`submitted_115=0`、`is_eroge=1`、`submission_excluded=0`、非公司黑名单、`review_status` 非 `review/rejected`、无非 primary artifact link 的记录；目录固定 `/GAL/GAL-{记录年}`（缺则创建），同磁链本轮只提交一次，目标目录已有同 hash 目录则复用。
- **check**：流水线 check 只校对 `submitted_115=1` 且 `downloaded=0` 的合格记录，`submitted_at` 距现在 **不足 15 分钟**的记为 skipped（`CHECK_DELAY_SECONDS = 15*60`）。**README 第 20 行仍写“满 10 分钟”，以代码 15 分钟为准。** 失败回滚、30 分钟无增长判死种（`percent<=0` 排队中不判）、超 72 小时未完成会回滚为 `download_failed=1` 并清 `link` 供重搜。手动 `115 check` 不做这两项过滤。
- **organize**：`organize_single` 默认 `dry_run=True`；命名默认 `[YYYYMMDD][公司]游戏名`（配置 `organize_name_format`，开头 ISO 日期会强制规范成 `[YYYYMMDD]`，115 禁用字符转全角）。目标 `/GAL/GAL-{dn 年}`，只处理 `/GAL` 内的目录；定位到 `/GAL` 之外（含 `/GAL.old`）不自动整理，留人工合并。跨年移动需 `confirmed_cross_year`、dn 月份与 EGS 展示月份不同需 `confirmed_month_shift`（`collection_dlc` 除外），否则返回 `cross_year_confirm`/`month_shift_confirm` 记为待办，人工核实后用 `egs organize_confirm` 执行或拒绝。**代码中没有“搬进 GAL-{年} 前该年须有 egs 记录，否则放 todo”的检查**：`mkdir_year_dir` 缺目录直接创建，`/GAL/todo` 只是 `docs/EGS_115_ORGANIZATION_PLAYBOOK.md` 的人工临时收容区约定，不要当自动行为。
- **`/GAL` 与 `/GAL.old`**：EGS 自动校对、提交复用、整理都限定 `/GAL/` 内；`/GAL.old`（及 `/我的下载` 等）仅用于显式请求的历史审计/人工合并，不作为普通下载检查或自动整理的搜索范围。同内容判断只认 InfoHash、内容核验或已记录的人工关系，不靠相似标题。
- **全年龄 `is_eroge=0`**：crawl 默认不抓，`--include-non-eroge` 才抓入并标 0；magnet 队列、流水线 submit、`run_month.py` 都过滤 `is_eroge=1`。手动 `115 submit` 不检查该字段，不要用它绕过队列口径。
- **关系图兄弟作护栏**：`egs_match.sibling_conflict()` 用 `status/egs_relations.json` 判断候选是否指向 EGS 关系邻居（续作/FD/追加盘），命中则压分并置 `tier=reject`，在 `score_detail.sibling_conflict` 留痕。缓存缺失时护栏静默跳过，所以大规模 sync/magnet 前先 `scripts/refresh_relations.py`。
- **破坏性动作**：先备份（库副本进 `db_backups/`，或依赖流水线自动备份并核对）、先只读核验、先反证；不要用相似标题/目录名推断同一资源，不要用 `downloaded=1` 证明磁链正确；115 删除进回收站仍按破坏性操作；不修改 `getchu.db` 迁就 EGS，不把旧库记录导回 EGS；不编辑项目源码或夹带无关 git 改动。

## 建议工作流程

1. **巡检（只读）**：`egs overview`、`egs status`、`egs organize_issues`、`egs artifact_audit`、`scripts/artifact_check.py [--json]`、`scripts/external_id_check.py [--json]`、`python -m tool.pipeline status`、`115 login_status`。有任务在跑先等结束；115 未登录先走二维码三步。
2. **sync**：先 `scripts/refresh_relations.py`，再 `pipeline start --action sync --start-year Y --end-year Y [--month M]`（单步可 `egs crawl` + `egs magnet --year Y --rescan`）。等 `status` 显示 `running=false` 再继续。
3. **review**：`egs review_queue --limit 50` → 逐条 `egs review_detail --egs-id ...` → 按标题/公司/发售日/版本/关系图判断 → `egs review_decide`（approve 选候选或给手动磁链，reject 说明理由，不确定先不决）。
4. **submit**：确认 115 登录与配额；日常 `pipeline start --action submit --start-year Y --end-year Y [--month M]`（真实执行，先确保上一任务结束），或 `scripts/run_month.py` 先 dry-run 看计划再 `--execute --cap N`，或 `scripts/submit_batches.py --dry-run` 分批；核对单条用 `115 submit`。提交后等 15 分钟。
5. **check**：`pipeline start --action check ...` 或 `run_month.py --execute`（自带等 900 秒后逐条 `115 check --egs-id`）；单条 `115 check --magnet ... --egs-id ... --dir /GAL/GAL-{年}`。关注 `download_failed` 回滚项，靠 `magnet --rescan` / `retry_magnet` 重搜。
6. **organize**：先 `pipeline start --action organize --start-year Y --end-year Y`（不加 `--execute` 只预览）或看 `egs organize_issues`；确认证据后再 `--execute`。`cross_year_confirm`/`month_shift_confirm` 须人工核实后用 `egs organize_confirm` 执行，或 `organize_issue_reject`/`organize_issue_reject_month` 拒绝；处理完用 `organize_issue_resolve --note` 留结论。涉及 115 目录整理、历史对账、合集归属、`/GAL.old` 时加载 `egs-115-organizer`。
7. **prune**：先 `prune` 看预览（将删任务记录数、db 快照数、释放字节），确认后再 `prune --execute --requested-by cli`。

## 排错要点

- **权限 / WAL 异常**：`sqlite readonly`、`egs.db-wal/-shm` 属主不对时，先 `ls -l egs.db* status/ logs/ db_backups/`；用 `runuser -u www-data --` 重跑，不要用 root 直接写 `egs.db`，不要手删 `-wal/-shm`（会丢未合并数据）。停任务走 pipeline `stop`，不要只杀 worker。
- **任务状态**：`status/pipeline.json` 与 `logs/pipeline_YYYYMMDD.log`；`status` 会自愈“worker 已退出”的残留 running；`stop` 需带当前 `--job-id`；`status/pipeline.lock` 是运行锁，不要手删。worker 启动时自动备份 `db_backups/egs.before_pipeline_{job_id}.db`，完整成功后删除，其余保留。
- **115 未登录**：pipeline 的 submit/check/organize 启动后检查登录，未登录直接报错；先 `115 login_status`，再走登录三步。`115 logout` 会删 Cookie 文件，谨慎。
- **页面打不开**：见上“网页与权限边界”的 nginx 规则；确认访问 URL 是 `/gshelf/index.php`、`/gshelf/tool/egs.php` 或 `/gshelf/`，不是旧 `/pygal` 或静态 `.py`/`.db`/`status/`/`logs/` 路径；再查 php-fpm/nginx 错误日志与 `tool/api.php` 所需站点 SSO。
- **对账退出码 1**：`scripts/artifact_check.py`、`scripts/external_id_check.py` 与 `egs artifact_audit --strict` 有差异时返回 1，是巡检信号；不要手改双表映射，走领域操作（`review_decide` 会同步 artifact link；`external-ids backfill --execute` 只补空）。

## 参考

- 完整参数与输出：[references/commands.md](references/commands.md)
- 口径、状态码、默认值与核实备注：[references/guardrails.md](references/guardrails.md)
- 提交后 115 整理/历史对账：`egs-115-organizer`（`.agents/skills/egs-115-organizer/SKILL.md`）
