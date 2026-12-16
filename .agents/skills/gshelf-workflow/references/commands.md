# gshelf 命令参数手册（核实自 `tool/cli.py` 的 `build_parser()`、`tool/pipeline.py`、`scripts/*.py`）

通用约定：
- 在 `/var/www/html/gshelf` 下执行；只读命令用 `.venv/bin/python`，写库/动 115 的命令加 `runuser -u www-data -- ` 前缀。
- 所有 `tool.cli` 命令输出单行 JSON 到 stdout（`_print`），读取最后一行 JSON。
- 多数字命令都带可选 `--db PATH`（指向 EGS 库；`115 check` 没有 `--db`，`115 check --egs-id` 回写走默认库；顶层 getchu 类命令不带 `--db`）。
- 下列 `--help` 均可用 `.venv/bin/python -m tool.cli <...> --help` 核对。

## 顶层只读（展示口径）

| 命令 | 参数 | 说明 |
|---|---|---|
| `years` | `--source getchu|egs`（默认 getchu） | `egs` 时查 `egs_games` 的 DISTINCT 年份倒序；输出 `{"years":[...]}` |
| `calendar` | `--year INT` | 基准年默认当前年，展示 `基准年-2 .. 基准年` 各年月计数：`total/magnet_total/magnet_downloaded/magnet_submitted/all_magnet_*`；查 egs 库 |
| `latest_month` | 无 | 旧 getchu 数据的最近年月，输出 `{"year","month"}` |
| `games` | `--page 1 --year --month` | 旧 getchu 数据分页列表（每页读 config `per_page`） |

## 顶层旧库写命令（getchu.db，不要用来修 EGS 数据）

- `update_game --date 必填 --old-name 必填 [--new-date] [--new-name] [--new-company] [--new-link] [--new-downloaded 0|1] [--new-nyaa-name] [--new-submitted-115 0|1] [--new-submitted-pick-code]`
- `delete_game --date 必填 --name 必填`

## `egs` 子命令

### 查询 / 状态
- `egs overview [--db]`：输出 `status=success` 与 `total`、`linked`、`downloaded`、`submitted`、`no_link`、`pending_submit`（有链未提交未下载）、`pending_review`、`pending_years`、`issues`（未关闭待办数）、`cover_missing_downloaded`（封面缺失统计，失败时 -1）。
- `egs status [--db]`：输出 `exists`、`db`、`total`、`by_year`（year,count）、`by_month`（month `YYYY-MM`,count）、`has_link`。
- `egs games [--page 1] [--per-page 50] [--year] [--month] [--q] [--brand-kind CIRCLE|CORPORATION] [--review pending|review] [--stage downloaded|linked|none|failed] [--db]`：输出 `data`（每行含 egs_id/date/name/company/release_ts/egs_date/actual_release_ts/brand_kind/外部 ID 列/link/nyaa_name/comment/downloaded/submitted_115/submitted_pick_code/submitted_at/checked_at/download_failed/download_failed_at/magnet_duplicate/duplicate_of_egs_id/duplicate_reason/submission_excluded/.../resource_kind/duplicate_of_name/duplicate_of_date、候选计数 candidate_count、best_score、review_status、review_blacklisted）、`current_page`、`per_page`、`total`、`year`、`month`、`review`、`q`。`--month` 单独用按 `substr(date,6,2)` 匹配；`--stage linked` = 有链未下载（不含已下载）；`--stage none` = 无链；`--stage failed` = `download_failed=1`；`--review` 筛无链且 review_status 为 review（或缺失）且存在候选、不在公司黑名单的记录。

### 复核
- `egs review_queue [--limit 50] [--db]`：输出 `{"status":"success","count":N,"items":[{egs_id,date,name,company,candidate_id,score,nyaa_title,nyaa_date,infohash_hex,detail}]}`；SQL 条件 `c.tier='review' AND COALESCE(c.selected,0)=0 AND (g.link IS NULL OR g.link='')`（未过滤公司黑名单/黑名单统计时过滤）。
- `egs review_detail --egs-id 必填 [--db]`：返回单条记录信息、候选列表（含 magnet、score_detail、selected）、`cross_year_suspect` 等；供人工/DSH 判断。
- `egs review_decide --egs-id 必填 --decision approve|reject|reopen [--candidate-id N] [--manual-magnet URL] [--manual-nyaa-name TEXT] [--resource-kind ''|collection_dlc] [--note TEXT] [--db]`
  - `approve`：必须有 `--candidate-id`（属于该 egs_id 的候选）或 `--manual-magnet`（须为 `magnet:?xt=urn:btih:` 形式且能提取 infohash）；设置 `link/nyaa_name/size/infohash_hex/resource_kind`，清 `download_failed`，候选只保留被采用的那条并置 `selected=1`（手动磁链则删除全部候选），重算磁链重复关系，同步 artifact link，`review_status=approved`，写 `review_note`。输出 `{"success":true,"message":"审核已更新","egs_id":...,"decision":"approve"}`。
  - `reject`：清空该记录候选并删除，`review_status=rejected`、`review_note`；不删除 `link`。
  - `reopen`：`review_status=review`，清 reviewed_at/note（候选与 link 不动）。
- `egs review_blacklist list|add --company 必填 [--note] [--db]|remove --company 必填 [--db]`：公司黑名单。提交、校对、整理、待复核统计都会排除黑名单公司（按 `g.company` 或 `g.egs_company` 匹配）。

### 抓取 / 磁链 / 封面 / 元数据 / 记录
- `egs crawl --start-year 必填 [--end-year 同起始年] [--month] [--db] [--include-non-eroge]`：抓 EGS 月度清单 upsert。默认只抓 erogame，`--include-non-eroge` 抓全年龄并标 `is_eroge=0`（不进磁链队列）。
- `egs magnet --year 必填 [--month] [--rescan] [--rescan-limit N（0=不限，流水线按 config magnet_rescan_limit，默认50）] [--force] [--limit N（0=不限）] [--db]`：搜磁链并选链。无结果记录按作品年龄 30/90/180/365 天分层重扫；`--force` 忽略搜索历史强制重搜。队列过滤 `is_eroge=1`。输出 stats：`total/selected/no_result/low_score/error/skip_*` 等。
- `egs torrent_meta_backfill [--year] [--limit N] [--force] [--db]`：为已有磁链且 `infohash_hex` 非空的行下载 `.torrent` 解析 `info.name/files/size`，回填 `torrent_name/torrent_files/torrent_size`；需要候选有 `view_url`，否则 skip。输出 `total/ok/skip_no_view/fail/updated`。
- `egs retry_magnet --egs-id 必填 [--db]`：对单条强制重搜（`force=True`），无更优磁链时保留 `download_failed` 标记；输出 `{"success":bool,"status":...,...}`。
- `egs cover [--year] [--month] [--limit 0] [--only getchu|dlsite|dmm|official|vndb] [--interval 1.0] [--dir-limit 0] [--coverage] [--optimize] [--delete-originals] [--force] [--execute] [--db]`：默认按置信度取图、**dry-run 只列预览**；`--execute` 真下载并写库；`--only` 只跑单来源（调试，不跨档兜底）；`--coverage` 只看覆盖统计；`--optimize` 直接把已有原图转 webp（会执行转换，不是 dry-run；`--delete-originals` 删原图，需确认）。首个 `--year` 用于 `pending_cover_rows(conn, year, year, month, limit)`，即传年份不传月份时 year 起止相同。
- `egs update --egs-id 必填 [--new-date] [--new-name] [--new-company] [--new-link] [--new-nyaa-name] [--new-downloaded 0|1] [--new-submitted-115 0|1] [--new-submitted-pick-code] [--new-resource-kind] [--db]`：改记录字段，建议先备份。
- `egs delete --egs-id 必填 [--db]`：删 EGS 记录（破坏性，先备份并核对）。
- `egs external-ids [--action audit|backfill|get|resolve（默认 audit）] [--limit 0] [--execute] [--egs-id] [--source] [--external-id] [--db]`：`backfill` 默认 dry-run，`--execute` 写入；`get` 需 `--egs-id`（缺则退出码 2）；`resolve` 需 `--source` 与 `--external-id`（缺则退出码 2）；`audit` 输出差异（有差异退出码不归 0 只在 `scripts/external_id_check.py`；本命令打印结果）。
- `egs artifact_audit [--strict] [--db]`：只读巡检 `egs_artifact_links` 残留四类+孤儿；`--strict` 且 `ok=false` 时退出码 1。

### 整理
- `egs organize_issues [--all] [--db]`：输出 `{"success":true,"counts":{"open","resolved"},"open":[...],"resolved":[...]}`；`--all` 才填 resolved（最多最近 100 条）。每条含 `id/egs_id/date/name/status/outcome/message/detail/job_id/run_at/resolved/resolved_at`。
- `egs organize_confirm --date 必填 --name 必填 [--db]`：按 `date+name` 定位记录，调用 `organize_single(..., dry_run=False, confirmed_cross_year=True, confirmed_month_shift=True)` 真实执行改名/移动/包装，并把结果写回整理待办联动；输出 `{"success":bool, **result}`。仅在人工核实后使用。
- `egs organize_issue_resolve --id 必填 [--note '关闭结论（写入 message）'] [--db]`：把待办置 `resolved=1`。
- `egs organize_issue_reject --id 必填 [--db]`：拒绝待办；`month_shift_confirm` 转 `organize_issue_reject_month` 逻辑；跨年候选等会持久化进 `egs_organize_rejections` 避免反复出现。
- `egs organize_issue_reject_month --id 必填 [--db]`：只拒绝搬月建议（要求待办未关闭且 `status='month_shift_confirm'`，detail 里有有效目标月份）。

整理状态码（`organize_single` 返回 `status`）：预览态 `would_rename`、`would_move`、`would_rename_moved`、`would_set_downloaded`、`would_wrap_file`；执行态 `already_ok`、`renamed`、`moved`、`renamed_moved`、`found_set_downloaded`、`wrapped_file`；需确认态 `cross_year_confirm`、`month_shift_confirm`；拒绝态 `cross_year_rejected`、`month_shift_rejected`；异常/其他 `error`、`conflict`、`ambiguous`、`no_dn_date`、`no_link`、`error`、`not_downloaded`、`in_offline`、`missing_in_115`、`not_dir`、`shared_cid`、`outside_scope`、`duplicate_magnet`、`not_submittable`。

## `115` 子命令

- `115 login_status`：输出 `get_login_status()` 结果（`logged_in`、`user`、未登录时 `reason`）。
- `115 login_qrcode`：输出 `{uid, time, sign, qrcode_base64}`（二维码 PNG base64）。
- `115 login_qrcode_status --uid 必填 --time 必填 --sign 必填`：轮询扫码状态，输出 `{status, message}`：`0` 等待扫码 / `1` 已扫描 / `2` 已登录 / `-1` 二维码已过期。
- `115 login_confirm --uid 必填 [--app alipaymini]`：`qr_login_step3(uid, app)` 取 Cookie 写入 Cookie 文件；成功 `{"success":true,"message":"登录成功"}`。
- `115 logout`：删除 Cookie 文件（`cookies_path()`），输出 `{"success":true,"message":"已退出登录"}`（失败 false+message）。
- `115 submit --egs-id 必填 --magnet 必填 [--dir] [--db]`：校验：记录存在、`downloaded!=1`、`magnet == 记录 link`、目录（默认 `/GAL/GAL-{date 前4位}`）与期望 `/GAL/GAL-{年}` 规范化后一致。通过后调用 `offline_submit(magnet, save_path)`；成功后落库 `submitted_115=1`、`submitted_pick_code`、`submitted_at`、`updated_at`。失败返回 `success=false` + `status=blocked/error` + `message`。
- `115 check --magnet 必填 [--egs-id N] [--dir /GAL/...] [--debug]`：`--dir` 默认 `/GAL`；目录不满足 `/GAL` 或 `/GAL/...` 返回 `status=blocked` 与“校验范围仅限 /GAL”。调用 `check_magnet_exists(magnet, save_path, debug=...)`；给了 `--egs-id` 且 `result.exists` 为真时，同库 `UPDATE egs_games SET downloaded=1, submitted_115=1, download_failed=0, infohash_hex=?, checked_at=now, updated_at=now WHERE egs_id=? AND link=?` 然后提交。本命令不检查提交时间与 `is_eroge`。

## 流水线（`tool/pipeline.py` / `tool/pipeline_entry.py`）

入口：`.venv/bin/python -m tool.pipeline [command] ...`；`.venv/bin/python tool/pipeline_entry.py [command] ...` 等价（`pipeline_entry.py` 只把仓库根插入 sys.path 后调用 `tool.pipeline.main()`）。`pipeline_entry.py` 的 `--help` 显示选项在子命令前/后由 argparse 解析，正常写 `entry start --action ...` 即可。

- `start --action A --start-year Y --end-year Y [--month M=0] [--execute]`：
  - `A` 取 `crawl|magnet|check|submit|sync|organize|thumb`（代码常量 `ACTIONS`，validate 时校验，未知报错）。
  - 年份 1980–3000，`start_year<=end_year`，月份 0–12（`validate`）。
  - 无锁时创建 `job_id`、写状态、派生 `worker` 子进程（`start_new_session=True`），返回 `{"status":"success","message":"任务已启动","job_id":...}`；已有任务则 `{"status":"error","message":"已有任务运行，请等待完成或停止"}`。
  - 执行行为（`execute_job`）：`crawl/magnet/sync` 按年月逐项 upsert / `run_magnet(... rescan=True, rescan_limit=config.magnet_rescan_limit 默认50, should_stop, progress)`；`thumb` 逐条补封面；`check/submit/organize` 先检查 115 登录，未登录 `raise RuntimeError('115 未登录...')`。
  - `submit` 选取：范围内、`link` 非空、不存在 `relation != 'primary'` 的 artifact link、`submission_excluded=0`、非公司黑名单、`review_status`（缺省 'none'）不在 `('review','rejected')`、`downloaded=0`、`submitted_115=0`、`COALESCE(is_eroge,1)=1`。提交目录 `/GAL/GAL-{date[:4]}`；目标年目录不存在会 `mkdir_year_dir`；先尝试复用同 hash 已下载目录（`adopt_downloaded_folder_by_infohash(allowed_parent_paths=[目录])`），本轮同 infohash 只提交一次。成功后写 `submitted_115=1`、`submitted_pick_code`、`submitted_at`。
  - `check` 选取：同上公共条件 + `downloaded=0` + `submitted_115=1`（**不加** `is_eroge` 条件）。对每条：`submitted_at` 距现在 `< CHECK_DELAY_SECONDS(900)` 记 skipped“提交未满 15 分钟”；否则先按 torrent info.name 尝试 adopt 历史目录，再按同 infohash 复用（`allowed_parent_paths` 为 `/GAL/GAL-{记录年}`，`collection_dlc` 追加其资源年），再调用 `check_magnet_exists(strict_infohash=True, allowed_save_paths=..., offline_tasks=全体)`。明确失败 → `_mark_download_failed`（置 `download_failed=1`、`downloaded=0`、`submitted_115=0`、清 pick_code/link 等并保留 infohash，取消候选 selected，记 search_log rejected，刷新重复关系）；进度停滞判死规则见 guardrails；`exists` → 置 `downloaded=1/submitted_115=1/download_failed=0/infohash_hex/checked_at`；任务仍在跑 → skipped 等。
  - `organize` 选取：公共条件（范围内、link 非空、无 `relation != 'primary'` 的 artifact link、`submission_excluded=0`、非黑名单、`review_status` 不在 review/rejected）。逐条 `organize_single(row.date, name, dry_run=not state.execute, conn=conn, year_dirs=year_dirs)`，结果 `record_organize_issue(...)` 联动待办并 `organize_report_outcome` 分类（success/failed/skipped）。不加 `--execute` 是 dry-run。
- `status`：不读任何命令参数，直接 `json.dumps(status(persist=True))`；状态含 `running/job_id/action/label/start_year/end_year/month/execute/started_at/updated_at/done/total/success/failed/skipped/current/results/message/outcome/pid/phase/backup/backup_cleaned` 等（视运行阶段）。worker 已死（`pid_is_running` 为假）会自愈为 `running=false`、`outcome='error'`、`message='任务进程已退出，请查看日志'`。
- `stop --job-id 必填`：状态非运行或 job_id 不匹配返回 error“任务已结束或已切换，请刷新状态”；匹配则写 `status/pipeline.stop`（`{"job_id":...}`）。若进度 `updated_at` 已 ≥180 秒未更新且 pid 仍在，发 SIGTERM 当前 worker 并返回“任务已超过3分钟无进度，已终止卡住的请求”；否则返回“已请求停止，当前请求结束后停止”（各步循环检查该文件后协作退出）。
- 运行状态文件：`status/pipeline.json`、`status/pipeline.lock`、`status/pipeline.stop`、`status/offline_progress.json`；日志 `logs/pipeline_YYYYMMDD.log`（当天，chmod 666 便于跨用户追加）。worker 启动时备份库到 `db_backups/egs.before_pipeline_{job_id}.db`；`outcome=='complete'` 时删除该备份并置 `backup=null/backup_cleaned=true`，停止/部分完成/出错保留。
- `worker --job-id X`：内部使用（`start` 派生，格式 `python -m tool.pipeline worker --job-id JOB_ID`），不手动调用。

## 编排脚本（`scripts/`）

| 脚本 | 参数 | 行为摘要 |
|---|---|---|
| `scripts/run_month.py` | `--execute`、`--cap N（0=按配额）`、`--wait SECONDS（默认900）`、`--exclude-file JSON` | 默认 dry-run：读 115 离线剩余配额 `remaining_quota()`，从待选 SQL 选 `is_eroge=1`、有链、未下载、未提交、未失败、未排除、存在 `tier='auto' AND score>=50` 候选的记录，切片 `min(quota, cap)`。`--execute` 时逐条调用 `115 submit --egs-id --magnet --dir /GAL/GAL-{年}`（目录缺则创建），等 `--wait` 秒后逐条 `115 check --magnet --dir --egs-id`。`--exclude-file` 仅排除 JSON 中 `kind=="exact"` 的 egs_id。 |
| `scripts/submit_batches.py` | `--dry-run`、`--resume`、`--only N`、`--pause-seconds N（默认0）`、`--wait-queue N（默认0，最长60分钟）`、`--auto-check`、`--check-delay SECONDS（默认900）` | 4 批（2005-2007 / 2008-2009 / 2010-2011 / 2012-2026）串行启动 `pipeline start --action submit ... --execute` 并轮询完成；`--resume` 读 `status/submit_batches_state.json` 跳过已完成批；`--auto-check` 批后等延迟跑 check。状态与日志 `status/submit_batches_state.json`、`status/submit_batches.log`。写库要求 www-data（脚本会 `id -un` 警告）。 |
| `scripts/refresh_relations.py` | 无 | 拉取 EGS 关系图并写 `status/egs_relations.json`（tmp 原子替换）；失败保留已拉部分，0 边返回退出码 1。建议 sync/magnet 前执行。 |
| `scripts/artifact_check.py` | `--json` | 只读双表影子对账，比较 `audit_artifact_links` 口径；有残留退出码 1。 |
| `scripts/external_id_check.py` | `--json` | 只读比较 `egs_games` 旧 ID 列与 `egs_external_ids` 映射表；有差异退出码 1。 |
| `scripts/backfill_savedata.py` | `--limit 100`、`--execute`、`--year`、`--refresh`、`--delay 0.25` | 补全 CG 存档（seiya/sagaoz 索引→下载→直传 115 游戏目录→落库）。注释要求用 `status/venv115/bin/python`（p115client 0.0.9，项目 .venv 的 0.0.8 上传 405）；默认 dry-run（不 `--execute`），成功记录进 `egs_savedata` 表可断点跳过。 |
| `scripts/_org_dryrun_tmp.py`、`scripts/_org_execute_tmp.py` | — | 2026-12-01 一次性临时脚本，读固定 `status/organize_dryrun_20261201.json` 等；不是常规入口。 |
| `scripts/first_deploy_ubuntu24.sh`、`first_deploy_windows.ps1` | — | 首次部署脚本，不在日常流程。 |

## 清理 `prune`

`prune [--keep 50] [--days 14] [--db-keep 3] [--db-days 7] [--requested-by cli] [--execute]`
- 默认预览（`execute=false`）：不动文件，输出 `execute`、`params`、`spool`、`db_backups`、`inventory`（db 目录/字节数、audit 缓存数量、log 数量/字节）、`deleted=0`、`freed_bytes=0`、`errors=[]`、`highlights`。
- `--execute` 才删除 outbox 任务 JSON 与 `db_backups/` 的数据库快照（`DB_SNAPSHOT_GLOBS`）。保留规则为“最新 keep/db_keep 个 + 最近 days/db_days 天”；inbox/working 永不删，`gal_old_audit_*.json` 及其它清单 JSON 不删。输出 `deleted`、`freed_bytes`、`errors`。
- 删除 `status/agent_jobs/outbox` 与 `db_backups` 内 www-data 所有文件，用 www-data 执行。

## 与既有 skill 的关系

- `egs-115-organizer`：提交后的 115 下载确认、目录命名/移动、重复与合集归属、`/GAL.old` 对账、AI 整理任务。本 skill 负责候选审核（提交前）与流水线机械动作；提交后的历史整理/对账加载 `egs-115-organizer`。
