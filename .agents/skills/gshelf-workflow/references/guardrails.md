# gshelf 口径、默认值与核实备注

> 核实基准：`tool/cli.py`（argparse 约 1040–1327 行、各 `cmd_*`）、`tool/pipeline.py`、`tool/api.php`、`tool/runtime.py`、`tool/egs_core.py`、`tool/egs_magnet.py`、`tool/egs_match.py`、`tool/egs_organize.py`、`tool/p115_client.py`、`tool/ops.py`、`scripts/*.py`、`/etc/nginx/sites-enabled/default`（2026-12-16 实测）。与 README/docs 有出入处以代码为准。

## 运行环境与权限

- 交互 shell 实测 `id` 为 `root`；仓库属主主要是 `www-data`，`docs/`、`scripts/` 等属 `coding` 或 `root`；目录带 ACL（`tool/` 有 coding ACL，`.agents/skills/` 属 root 带 coding ACL）。(本 skill 文件权限要求 `644`。)
- Web 调用链：`tool/api.php` 的 `run_cli()` 用 `proc_open` 在仓库根执行 python（优先 `PYTHON_BIN` 环境变量，否则 `.venv/bin/python`，再否则 `python3`），命令为 `python tool/cli.py <args>` 或对 `pipeline_status` 用 `tool/pipeline_entry.py`；php-fpm（`/run/php/php8.3-fpm.sock`）以 **www-data** 身份运行。
- 写库建议 `runuser -u www-data -- .venv/bin/python ...`。脚本注释依据：`scripts/submit_batches.py` 头部“用法（写库，必须 www-data）”，运行时若 `id -un != www-data` 会警告“写库可能造成 -wal 属主异常”；`scripts/run_month.py` 用法同样写 `runuser -u www-data --`；`tool/runtime.py` 的 `share_sqlite_wal_files()` 注释说明 web(www-data) 与 CLI(开发账号) 轮流写同一库，WAL sidecar 默认只属主可写，另一用户写会报 `attempt to write a readonly database`。
- `open_egs_db()`（`tool/egs_core.py`）：`sqlite3.connect(timeout=30)`、`busy_timeout=30000`、`PRAGMA journal_mode = WAL`，随后 `share_sqlite_wal_files(path)` 尽力把 `-wal/-shm` chmod 666（失败忽略）。不手删 `-wal/-shm`。
- 115 Cookie 路径由 `tool/p115_client.py::cookies_path()` 决定：读 `tool/config.json` 的 `115_cookies_path`（绝对路径直接用，相对路径相对 `tool/` 解析），未配置则 `tool/115-cookies.txt`。`115 logout` 删除该文件。不打印 Cookie。
- Git：`git config --get-all safe.directory` 实测已含 `/var/www/html/draw` 与 `/var/www/html/gshelf`，技能约定命令仍带 `-c safe.directory=/var/www/html/gshelf` 作为兜底；origin 为 `git@github.com:rsw510670993/PyGalLinkByAI.git`；push 用 `GIT_SSH_COMMAND='ssh -i /var/www/.ssh/id_ed25519_github'`（密钥文件 `/var/www/.ssh/id_ed25519_github` 存在，属 www-data、`-rw-------`，只写路径）。仅用户明确要求才 commit/push；工作区当前已有未提交改动（`README.md`、`assets/app.css`、`assets/app.js`、`docs/EGS_115_ORGANIZATION_PLAYBOOK.md`、`index.php`，见 `git status`），操作前先看状态、保留无关改动。
- 修改 www-data 文件后：普通文件 `chmod 644 FILE`；跨用户读写用 `setfacl -m u:www-data:rw FILE`（目录加 `X`）或 `chown www-data:www-data`。

## 网页与只读边界

- `tool/api.php` 顶部注释与实现：仅只读展示，任务执行只在 DSH/CLI 侧。`action` 取 `$_GET['action']`，仅处理 `overview`（`egs overview`）、`years`（`years --source egs|getchu`）、`calendar`（`calendar [--year]`）、`egs_games`（`egs games ...` 受限参数：page、per_page 1–100、year、month、q、brand_kind 仅 CIRCLE/CORPORATION、stage 仅 downloaded|linked|none|failed）、`pipeline_status`（`pipeline_entry.py status`）、`115_login_status`（`115 login_status`）。其它 action 返回 404 JSON `未知接口`。
- 站点 SSO：`pipeline_status` 与 `115_login_status` 未携带有效站点 SSO cookie 时返回 401 `需要登录站点后才能查看该状态`；其余公开只读。注释说明 `pipeline_status` 内部 `status(persist=True)` 会在 worker 已死时自愈写回状态文件，属展示读取。
- 已删除的写接口（网页侧启停/同步/清理/登录按钮与后端 action）不存在，不要调用。
- nginx（`/etc/nginx/sites-enabled/default`）：有 http(80) 与 https(443) 两个 `server` 块都配置了 gshelf 规则：`location = /gshelf/ { rewrite ^ /gshelf/index.php last; }`；`location ~ ^/gshelf/` 内嵌 `location ~ \.php$` 走 php-fpm 并限流 `limit_req zone=gshelf_api burst=20 nodelay`，静态只放行 `location ~ ^/gshelf/(assets|thumbnails)/.*\.(css|js|webp|png|jpe?g|gif|svg|ico|woff2?|ttf|map)$`，该块末尾 `return 404`。另有两个 server 块也含 `location ~* ^/pygal(/|$) { return 404; }`（旧路径停用）及 `location ^~ /gshelf/.venv/`、`/gshelf/getchu.db`、`/gshelf/status/`、`/gshelf/logs/`、`/gshelf/tool/.*\.py`、`/gshelf/tool/config.json`、`/gshelf/tool/requirements.txt` 的 `deny all`。页面打不开先核对实际生效的 server 块与 URL 路径，不要为排障放开静态/源码/DB 访问。

## 候选三档与复核

- 评分阈值常量：`egs_match.THRESHOLD = 40.0`。
- `classify_candidate(cand)`（`tool/egs_match.py`）：`score_detail` 含 `_REJECT_FLAGS`（`non_game_content`、`series_volume`、`edition_mismatch`）任一 → `reject`；`score >= 40` → `auto`；`score < 20` → `reject`；含 `short_name_requires_company` → `review`；有 `company` 且（`date` 或 `date_code`）且 `score >= 25` → `auto`；其余 → `review`。**注**：`docs/FIELD_DEFINITIONS.md` 把 auto 写成“≥40 分，或 20–40 分且公司与发售日双命中”，实际代码要求双命中时 `score >= 25`，且 `short_name_requires_company` 会压回 `review`。
- 关系图兄弟作护栏：`sibling_conflict(name, nyaa_title, siblings)` 读取 `status/egs_relations.json`（`tool/egs_magnet.py::_relation_cache_path` 等）；命中就把 `detail["sibling_conflict"]` 留痕、压分并置 `tier="reject"`（`process_game` / 评分后处理）。缓存来自 `scripts/refresh_relations.py`，缓存缺失时护栏静默跳过，所以大规模 sync/magnet 前刷新。缓存由脚本写 `status/egs_relations.json`（www-data 可写 `status/`）。
- 候选采用与审核状态：`egs review_queue` 只列 `c.tier='review' AND COALESCE(c.selected,0)=0 AND (g.link IS NULL OR g.link='')` 的记录候选（`--limit` 默认 50）；**未过滤公司黑名单**。`pending_review_summary`（`egs overview`、pipeline gate 已废后的页面数字）口径：年份范围内、无 `link`、未选中候选、`c.tier='review'`、排除公司黑名单（`g.company`/`g.egs_company`），按年统计。审核 gate 已于 2026-11-26 移除，不再是提交通道门禁；复核由 DSH 会话完成。
- `review_decide approve`：通过候选或手动磁链写 `egs_games.link/nyaa_name/size/infohash_hex/resource_kind`、清 `download_failed`、重算重复关系、同步 artifact link、日志 `review_status='approved'`、记录 `review_note`；手动磁链清空该记录全部候选。`reject`：删除候选、日志 `review_status='rejected'`、**不清已有 link**（之后提交流水线会因 `review_status IN ('review','rejected')` 排除该记录，若要重新提交需 `reopen` 或重新 approve）。`reopen`：日志改回 `review`、清 reviewed_at/note，候选与 link 不动。
- 公司黑名单：`egs review_blacklist` 写 `egs_review_company_blacklist`；流水线 submit/check/organize 与 pending_review 统计按 `g.company`/`g.egs_company` 排除；`review_queue` 本身不排除。

## 全年龄 `is_eroge`

- `egs crawl` 默认只抓 erogame，`--include-non-eroge` 才把全年龄抓进清单并标 `is_eroge=0`（argparse help：不进磁链队列）。
- `egs magnet` 待搜队列 SQL 过滤 `COALESCE(is_eroge,1)=1`。
- 流水线 `submit` 队列过滤 `COALESCE(is_eroge,1)=1`；`check` 队列**不加**该过滤（针对已提交行）；`scripts/run_month.py` 的待选 SQL 过滤 `is_eroge=1`。
- 手动 `115 submit` 与 `115 check` 不检查 `is_eroge`——不要用它绕过队列口径。

## 提交（submit）

- 流水线 `start --action submit` 条件：范围内、`link` 非空、`NOT EXISTS (egs_artifact_links l WHERE l.egs_id=... AND l.relation != 'primary')`、`submission_excluded=0`、非公司黑名单、`COALESCE(search_log.review_status,'none') NOT IN ('review','rejected')`、`downloaded=0`、`submitted_115=0`、`COALESCE(is_eroge,1)=1`。
- 行为：先按 infohash 尝试复用目标年 `/GAL/GAL-{记录年}` 内已下载目录（`adopt_downloaded_folder_by_infohash(allowed_parent_paths=[目录])`），复用则记录 `submitted_115=1`、`submitted_pick_code`、`submitted_at` 等；否则目录 CID 不存在就 `mkdir_year_dir(year)`（`/GAL/GAL-{year}`，缺会在 `/GAL` 下 mkdir），再 `offline_submit(link, directory)`。同一轮内相同 infohash 只提交一次，后续记录沿用前一条的 pick_code 并落库。提交成功写 `submitted_115=1, submitted_pick_code, submitted_at, updated_at`；失败抛错记 failed。
- 手动 `115 submit --egs-id --magnet [--dir]` 校验：记录存在；`downloaded != 1`（否则 blocked“该游戏已下载，禁止重复提交115”）；`magnet == 记录 link`（否则 blocked“提交磁链与 EGS 记录不一致”）；`--dir` 默认 `/GAL/GAL-{date[:4]}`，规范化后必须等于期望 `/GAL/GAL-{记录年}`（否则 blocked“提交目录仅限 ...”）。成功后落库。手动 submit 不检查 `is_eroge`、不检查候选 tier/审核状态、不做 115 配额/在线查重（这些由 `offline_submit` 返回结果）。
- 提交后等待：`CHECK_DELAY_SECONDS = 15*60`（`tool/pipeline.py` 顶部注释“2026-11-27 用户要求，原为 10 分钟”）。`scripts/run_month.py` 的 `--wait` 默认 900 秒；`scripts/submit_batches.py` 的 `--check-delay` 默认 900 秒。**README.md 第 20 行仍写“等 10 分钟 / 提交满 10 分钟”，与代码不符，以 15 分钟为准。**

## 校对（check）与失败回滚

- 流水线 `start --action check` 选取条件：公共条件 + `downloaded=0` + `submitted_115=1`（`check` 只校对已提交记录；不加 `is_eroge` 条件）。`submitted_at` 距现在 `< 900` 秒 → 记 skipped“提交未满 15 分钟，等待 115 离线下载”，不查 115。无 `submitted_at` 时回退用离线任务时间（`_submission_started_at`）。
- 每条先按 torrent `info.name` 尝试 adopt 历史目录（`adopt_downloaded_folder_by_torrent_name`，年度按记录年，`collection_dlc` 追加其资源年），再按同 infohash 复用（`allowed_parent_paths` 为 `/GAL/GAL-{记录年}`，`collection_dlc` 也追加资源年）；再调用 `check_magnet_exists(strict_infohash=True, allowed_save_paths=[...], offline_tasks=本轮离线任务列表)`（子进程超时 60 秒）。`exists` → 写 `downloaded=1, submitted_115=1, download_failed=0, infohash_hex, checked_at, updated_at`（WHERE egs_id 且 link 匹配）。`download_failed`（115 明确失败）→ `_mark_download_failed`：`download_failed=1, download_failed_at, downloaded=0, submitted_115=0, submitted_pick_code=NULL, link=NULL, nyaa_name=NULL, infohash_hex（保留排除键）, torrent_* 清空, resource_kind=''`，取消该候选 selected，搜索日志 `selected_infohash=NULL, review_status='none', review_note=原因`，刷新重复关系。`in_offline_tasks and not offline_finished` → 继续做死种/超时判断：
  - 卡住判死（`_offline_stall_decision`，`OFFLINE_STALL_SECONDS = 30*60`）：`percent <= 0` 视为排队中，**不判死**，只留 72h 兜底；`percent > 0` 且该 hash 的 percent 连续未增长、`in_queue >= 30 分钟` 且观察窗 `waited >= 30 分钟` 才判死种（`in_queue` 用 `offline_task_add_time`，无则用观察窗）。判死后走 `_mark_download_failed` 并清 `status/offline_progress.json` 对应项，记 failed“115离线任务30分钟无进度，已判死种并回滚为无磁链”。
  - 超时：`SUBMISSION_TIMEOUT_SECONDS = 72*60*60`，自提交开始满 72 小时未完成 → 标 `download_failed` 并回滚，报告“超过72小时未完成，已标记磁链不可用并回滚”。
  - 否则记 skipped，等下次校对；进度快照写 `status/offline_progress.json`。
- 手动 `115 check --magnet ... [--egs-id] [--dir ...]` **不检查** `submitted_115`/下载时间/15 分钟，只校验目录限 `/GAL`（`--dir` 默认 `/GAL`，不满足 `/GAL` 或 `/GAL/...` 返回 blocked“校验范围仅限 /GAL”），调用 `check_magnet_exists(magnet, save_path, debug=...)`；给了 `--egs-id` 且 `result.exists` 为真时同步落库 `downloaded=1, submitted_115=1, download_failed=0, infohash_hex, checked_at, updated_at WHERE egs_id=? AND link=?`。

## 整理（organize）

- `organize_single(date, name, dry_run=True, conn=None, year_dirs=None, confirmed_cross_year=False, confirmed_month_shift=False)`：默认 dry-run。
- 命名：`compute_target_name` 默认格式 `config.organize_name_format` 缺省 `"[{compact_date}][{company}]{name}"`，`compact_date = dn_date 去掉连字符（YYYYMMDD）`；有 `{company}` 且无公司名时去掉 `[公司]` 段；渲染后强制把开头 `[YYYY-MM-DD]` 规范成 `[YYYYMMDD]`；115 禁用字符 `<>:\"|?*/\\` 转全角（`sanitize_115_name`），去控制字符。
- 日期来源 `resolve_dn_timestamp(link, release_ts, torrent_name)`：torrent `info.name` 日期可信（dn 日期不歧义时）；磁链 dn 含多日期视为更新包，优先 EGS `release_ts`；再退 dn/info.name 单日期；都没有则无 `dn_date`。
- 目标目录 `target_year_dir(dn_date)` = `/GAL/GAL-{dn 年}`；范围检查 `_in_gal_scope` 仅 `/GAL` 及 `/GAL/...`；定位到 `/GAL` 之外（含 `/GAL.old`）不自动整理（返回 `outside_scope` 类与消息“定位到 /GAL 之外…留待人工合并”）。`docs/EGS_115_ORGANIZATION_PLAYBOOK.md` 明确“EGS 自动校对和整理必须限制在 `/GAL/` 内，不得搜索 `/GAL.old` 或其它 115 目录”。
- 需确认护栏：dn 日期月份与已批准月份（`actual_release_ts`/`release_ts`/`egs_date` 的 `YYYY-MM`）不同且非 `collection_dlc` 且未 `confirmed_month_shift` → `month_shift_confirm`（若该月已被拒绝则 `month_shift_rejected`）；需移动且来源目录年份与目标年份不同且非 `collection_dlc` 且未 `confirmed_cross_year` → `cross_year_confirm`（若已拒绝则 `cross_year_rejected`）。`egs organize_confirm` 以 `dry_run=False, confirmed_cross_year=True, confirmed_month_shift=True` 单条执行；确认/拒绝分别通过 `organize_confirm` / `organize_issue_reject*` 落库。
- 年份目录：`mkdir_year_dir(year)` 先 `resolve_cid("/GAL/GAL-{year}")`，不存在则在 `/GAL` 下 mkdir，失败返回 None。**代码里没有“搬进 GAL-{年} 前该年须有 egs 记录，否则 put todo”的检查**：`run_month.py`/`organize_single` 都不查 `egs_games` 是否有该年记录，也不自动把资源放进 `/GAL/todo`。`/GAL/todo` 仅是 `docs/EGS_115_ORGANIZATION_PLAYBOOK.md` 的“临时收容区：全年龄、无 EGS 记录、待整理资源暂放这里…不长期滞留”人工约定。新环境/新流程若要此规则需另写实现，不要在 skill/汇报里当作已有行为。
- 流水线 `start --action organize`：`dry_run=not state.execute`，即不加 `--execute` 只预览；逐条 `organize_single(..., conn=conn, year_dirs=year_dirs)`，并 `record_organize_issue(...)` 更新待办。
- 待办联动（`record_organize_issue` / `organize_report_outcome`）：`ORGANIZE_RESOLVED_STATUSES = {already_ok, renamed, moved, renamed_moved, found_set_downloaded, wrapped_file, repaired_double_wrap}`；`ORGANIZE_ATTENTION_STATUSES = {in_offline, cross_year_confirm, month_shift_confirm}`；`organize_report_outcome` 把 `error, conflict, ambiguous, shared_cid, not_dir, no_dn_date, missing_in_115` 记 failed，`no_link, not_downloaded, outside_scope, in_offline, duplicate_magnet, not_submittable, cross_year_confirm, month_shift_confirm, month_shift_rejected, cross_year_rejected` 记 skipped，其余 success。待办的 `status` 列存的就是返回的 code（所以实际可出现 `cross_year_confirm`、`month_shift_confirm`、`missing_in_115`、`shared_cid`、`in_offline`、`error`、`ambiguous`、`conflict`、`no_dn_date`、`outside_scope` 等；**`docs/FIELD_DEFINITIONS.md` 列出的 `egs_organize_issues.status` 枚举只是子集**）。`download_failed`/`magnet_duplicate`/`submission_excluded` 记录会自动关闭既有待办；`resolved` 列表只显示最近 100 条。
- `organize_issue_resolve --note` 把 note 写入 `message` 作为关闭结论留痕；`organize_issue_reject` 对 `month_shift_confirm` 转 month 拒绝逻辑，`cross_year_confirm` 会持久化拒绝项（`egs_organize_rejections`）避免重复提示。

## 兄弟作与旧数据安全原则（docs 摘要，仍与代码一致）

- `egs.db` 是当前游戏记录/磁链状态/115 整理映射的唯一写入目标；`getchu.db` 仅历史对比，不修改 getchu 来迁就 EGS，不把旧记录导回 EGS。
- 先只读审计，再移动/删除；删除前确认名称、版本、InfoHash 与目录内容；名称相似不代表同一资源；同名不同 InfoHash 视为不同种子（DL/实体、豪华/通常、合集、特典、更新版等）；只有 InfoHash 完全相同或内容已安全合并后才清理旧目录；115 删除进回收站仍按破坏性操作。
- 修改 `egs.db` 前先复制到 `db_backups/`，文件名写明目的和日期。流水线 worker 也会自动备份到 `db_backups/egs.before_pipeline_{job_id}.db`（启动时），只有 `outcome == 'complete'` 才删除这份备份；stopped/partial/error 保留，路径在状态 `backup` 字段。
- 不批量猜测续作关系（尤其原作被匹配到“2”“3”、`SPIN!` 匹配 `SPIN!2`、英文短标题命中另一部）。

## 清理（prune）

- `tool.ops.prune(keep=50, days=14, db_keep=3, db_days=7, execute=False, requested_by='cli')`：只清 `status/agent_jobs/outbox` 下的任务 spool JSON 与 `db_backups/` 下的数据库快照（`DB_SNAPSHOT_GLOBS`）；保留“最新 keep/db_keep 个 + 最近 days/db_days 天”；inbox/working 永不删；`gal_old_audit_*.json` 和其它清单 JSON 默认不删。默认预览，`--execute` 才删除。输出含 `execute`、`params`、`spool`、`db_backups`、`inventory`、`deleted`、`freed_bytes`、`errors`、`highlights`。

## 与既有文档/脚本的不一致或过时备注

1. **README 校对等待时间**：README.md 第 20 行“等 10 分钟自动校对…提交满 10 分钟”，代码 `CHECK_DELAY_SECONDS = 15*60`（注释 2026-11-27 起），`run_month.py --wait` 与 `submit_batches.py --check-delay` 默认 900 秒。
2. **tier auto 阈值描述**：见上“候选三档”，`docs/FIELD_DEFINITIONS.md` 写“20–40 分且双命中”，实际要求 `>=25` 且 `short_name_requires_company` 压回 review，`_REJECT_FLAGS` 直接 reject。
3. **`egs_organize_issues.status` 枚举**：`docs/FIELD_DEFINITIONS.md` 列了 5 个（`month_shift_confirm/missing_in_115/error/shared_cid/in_offline`），代码还会写入 `cross_year_confirm`、`ambiguous`、`conflict`、`no_dn_date`、`outside_scope` 等 code；以 `organize_single`/`record_organize_issue` 为准。
4. **`docs/EGS_115_ORGANIZATION_PLAYBOOK.md`** 更新时间 2026-09-19、标明适用分支 `feature/egs-integration`，是较旧手册；其中的数据方针（/GAL 范围、备份、InfoHash 安全原则、`/GAL/todo` 约定）仍可参考，但涉及网页登录/旧接口的描述要以当前 `tool/api.php` 只读 6 GET 与 CLI 登录命令为准（网页不再提供登录入口）。该手册示例里的 `from tool.egs_organize import resolve_cid, list_dir_children` 在今天代码中仍存在。
5. **`scripts/backfill_savedata.py` 解释器**：脚本注释要求 `status/venv115/bin/python`（p115client 0.0.9；项目 `.venv` 的 0.0.8 上传会 405），不要用 `.venv/bin/python` 顶替。该脚本默认 dry-run，`--execute` 才上传 115 与落库。
6. **`tool/api.php` 中 `pipeline_status` 会写状态文件**：`status(persist=True)` 在 worker 已死时自愈回写 `status/pipeline.json`；这是展示读取，属既有行为，不是“网页可执行任务”。
7. **`egs review_blacklist` 与 `review_queue`**：`review_queue` 未过滤公司黑名单（`pending_review_summary` / 流水线队列会过滤），列条目时若见黑名单公司，不要当待复核处理。
8. **流水线 `start` 的参数必填性**：argparse 未把 `--action/--start-year/--end-year` 标 required，但 `start` 内 `validate` 会校验，缺失会异常被捕获并输出 `{"status":"error","message":"未知功能"}` 或类型错误；调用时三项都给。
