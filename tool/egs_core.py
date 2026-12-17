"""EGS（ErogameScape）新情报源：爬取入库核心。

按用户确认范围：
- 只抓 PC + 18禁（erogame=true）
- 新建独立 DB（默认 egs.db），完全新爬，不复用/不迁移 getchu 数据
- 本阶段不做 EGS 磁链/下载链接获取；表结构预留下游字段
- 保留 egs_date/egs_name/egs_company 作为原始身份层，为后续“搬月”处理做准备
"""
from __future__ import annotations

import logging
import os
import re
import sqlite3
import time
from datetime import datetime

import requests
from bs4 import BeautifulSoup

from . import egs_extids
from .runtime import repo_root, share_sqlite_wal_files

# 旧域名 erogamescape.dyndns.org 会 301 到 erogamescape.org，requests.post 跟随
# 301 会变成 GET 并丢掉 sql 表单数据；直接 POST 新域名才真正执行 SQL。
EGS_SQL_URL = "https://erogamescape.org/~ap2/ero/toukei_kaiseki/sql_for_erogamer_form.php"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/120.0 Safari/537.36",
    "Accept-Language": "ja,en;q=0.8",
}
REQUEST_INTERVAL = 1.0  # 对 SQL 表单保持礼貌间隔

# 每列来自 SQL 查询的别名；新增列需同步改这里与 DDL
EGS_SELECT_COLUMNS = """
  g.id                                  AS egs_id,
  g.gamename                            AS egs_name,
  g.furigana                            AS name_kana,
  g.sellday                             AS egs_date,
  b.id                                  AS brand_id,
  b.brandname                           AS egs_company,
  b.kind                                AS brand_kind,
  g.model                               AS model,
  g.erogame                             AS erogame,
  g.comike                              AS getchu_id,
  g.dmm                                 AS dmm,
  g.dlsite_id                           AS dlsite_id,
  g.genre                               AS genre,
  g.shoukai                             AS official_url,
  g.tourokubi                           AS registered_at
"""


def default_egs_db_path() -> str:
    """默认独立 DB：仓库根目录/egs.db，与 getchu.db 分离。"""
    return os.path.join(repo_root(), "egs.db")


def open_egs_db(db_path: str | None = None, timeout_s: int = 30) -> sqlite3.Connection:
    path = db_path or default_egs_db_path()
    conn = sqlite3.connect(path, timeout=timeout_s)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout = 30000")
    conn.execute("PRAGMA journal_mode = WAL")
    # 读一次 sqlite_master 促使 -wal/-shm 落盘，再放开跨用户写权限；
    # 否则 web(www-data) 与 CLI(开发账号) 轮流写库时会互相报 readonly。
    try:
        conn.execute("SELECT count(*) FROM sqlite_master").fetchall()
    except sqlite3.Error:
        pass
    share_sqlite_wal_files(path)
    return conn


def ensure_egs_schema(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS egs_games (
            egs_id          INTEGER PRIMARY KEY,
            source          TEXT    NOT NULL DEFAULT 'egs',
            model           TEXT    NOT NULL,
            -- 原始身份层（后续搬月/重标注不改）
            egs_date        TEXT    NOT NULL,             -- YYYY-MM-DD，EGS sellday
            egs_name        TEXT    NOT NULL,             -- EGS gamename
            egs_company     TEXT    NOT NULL,             -- brandlist.brandname
            -- 展示/日历层（后续可能按磁链 dn 搬月/改名）
            date            TEXT    NOT NULL,             -- YYYY-MM，初始取 egs_date 月
            name            TEXT    NOT NULL,             -- 初始=egs_name
            company         TEXT    NOT NULL,             -- 初始=egs_company
            release_ts      TEXT,                         -- YYYY-MM-DD，初始=egs_date
            actual_release_ts TEXT,                         -- 实际发售日（YYYY-MM-DD），批准搬月后取磁链 dn
            name_kana       TEXT,
            brand_id        INTEGER,
            brand_kind      TEXT,
            is_eroge        INTEGER NOT NULL DEFAULT 1,
            -- 外部/对照 ID
            getchu_id       TEXT,
            dmm             TEXT,
            dlsite_id       TEXT,
            genre           TEXT,
            official_url    TEXT,
            registered_at   TEXT,
            -- 磁链/115 后续阶段复用列（本阶段仅建列不抓取）
            size            TEXT,
            link            TEXT,
            nyaa_name       TEXT,
            comment         TEXT,
            downloaded      INTEGER NOT NULL DEFAULT 0,
            infohash_hex    TEXT,
            submitted_115   INTEGER NOT NULL DEFAULT 0,
            submitted_pick_code TEXT,
            submitted_at     TEXT,
            checked_at       TEXT,
            -- 种子真实 info 信息（来自 .torrent，与 115 产物目录精确对应）
            torrent_name    TEXT,
            torrent_files   TEXT,
            torrent_size    INTEGER,
            -- 115 下载失败标记：校对时识别失败任务，供手动重爬其他磁链
            download_failed INTEGER NOT NULL DEFAULT 0,
            download_failed_at TEXT,
            -- 多条游戏共用同一 infohash 时，仅最短标题作为主记录
            magnet_duplicate INTEGER NOT NULL DEFAULT 0,
            duplicate_of_egs_id INTEGER,
            duplicate_reason TEXT,
            submission_excluded INTEGER NOT NULL DEFAULT 0,
            submission_excluded_reason TEXT,
            -- 人工选择后发合集/DLC作为本篇替代资源；不改变原作发售年月
            resource_kind   TEXT    NOT NULL DEFAULT '',
            fetched_at      TEXT,
            updated_at      TEXT
        )
        """
    )
    # 注意：(date, name) 不设唯一索引——EGS 允许同月同名但不同 egs_id 的作品，
    # 唯一约束会让整月 upsert 失败（2026-11-11 2019-12 实测 UNIQUE constraint）。
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_egs_games_date_name "
        "ON egs_games(date, name)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_egs_games_release_ts ON egs_games(release_ts)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_egs_games_date_release_id "
        "ON egs_games(date, release_ts, egs_id)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_egs_games_month_date "
        "ON egs_games(substr(date,6,2), date, release_ts, egs_id)"
    )
    # 旧库迁移：实际发售日由搬月确认后写入，不参与 EGS 抓取 upsert 覆盖。
    cols = {r[1] for r in conn.execute("PRAGMA table_info(egs_games)")}
    if "actual_release_ts" not in cols:
        conn.execute("ALTER TABLE egs_games ADD COLUMN actual_release_ts TEXT")
    for column, decl in (
        ("torrent_name", "TEXT"),
        ("torrent_files", "TEXT"),
        ("torrent_size", "INTEGER"),
        ("download_failed", "INTEGER NOT NULL DEFAULT 0"),
        ("download_failed_at", "TEXT"),
        ("submitted_at", "TEXT"),
        ("magnet_duplicate", "INTEGER NOT NULL DEFAULT 0"),
        ("duplicate_of_egs_id", "INTEGER"),
        ("duplicate_reason", "TEXT"),
        ("submission_excluded", "INTEGER NOT NULL DEFAULT 0"),
        ("submission_excluded_reason", "TEXT"),
        ("resource_kind", "TEXT NOT NULL DEFAULT ''"),
        ("checked_at", "TEXT"),
    ):
        if column not in cols:
            conn.execute(f"ALTER TABLE egs_games ADD COLUMN {column} {decl}")
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_egs_games_infohash_norm "
        "ON egs_games(lower(trim(COALESCE(infohash_hex,'')))) "
        "WHERE trim(COALESCE(infohash_hex,'')) != ''"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_egs_games_pending_download "
        "ON egs_games(date, egs_id) "
        "WHERE link IS NOT NULL AND link != '' "
        "AND magnet_duplicate=0 AND submission_excluded=0 AND downloaded=0"
    )
    ensure_artifact_schema(conn)
    egs_extids.ensure_external_id_schema(conn)
    conn.commit()


# ---------------------------------------------------------------------------
# 新双表双写（egs_artifacts / egs_artifact_links）
#
# 两表由外部建好并已回填历史数据，读路径仍走 egs_games 旧字段。这里只负责在
# 写入点同步维护：取/建 artifact、按 egs 写 link。表不存在（旧库/测试临时库）时
# 整段跳过；任何异常都回滚到保存点并记 warning，不影响主写入流程。
# ---------------------------------------------------------------------------
_LOG = logging.getLogger(__name__)
_ARTIFACT_TABLES = ("egs_artifacts", "egs_artifact_links")
_HEX_INFOHASH_RE = re.compile(r"[0-9a-f]{40}")
_ARTIFACT_KIND_RANK = {"torrent": 1, "folder": 1, "both": 2}
_ARTIFACT_SAVEPOINT = "egs_artifact_dual_write"


def _artifact_tables_present(conn) -> bool:
    """双表是否都存在；不存在则整段双写跳过（不抛错）。"""
    try:
        names = {
            row[0] for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name IN (?,?)",
                _ARTIFACT_TABLES,
            ).fetchall()
        }
    except sqlite3.Error:
        return False
    return names >= set(_ARTIFACT_TABLES)


def _normalized_infohash(value) -> str:
    text = str(value or "").strip().lower()
    return text if _HEX_INFOHASH_RE.fullmatch(text) else ""


def _infohash_from_link(link) -> str:
    text = str(link or "").strip()
    if not text:
        return ""
    try:
        from .p115_client import _magnet_info_hash

        return _normalized_infohash(_magnet_info_hash(text))
    except Exception:
        return ""


def _artifact_kind_for(infohash_hex, folder_cid, requested=None) -> str:
    """按可定位信息推导 kind：hash+cid=both，单 hash=torrent，单 cid=folder。"""
    if infohash_hex and folder_cid:
        return "both"
    if infohash_hex:
        return requested or "torrent"
    if folder_cid:
        return "folder"
    return requested or "torrent"


def _merge_artifact_kind(current, desired) -> str:
    """kind 只升不降，避免已有 both 被单一路径写回 torrent/folder。"""
    current = str(current or "").strip()
    desired = str(desired or "").strip()
    if not current:
        return desired or "torrent"
    if not desired:
        return current
    if _ARTIFACT_KIND_RANK.get(desired, 0) > _ARTIFACT_KIND_RANK.get(current, 0):
        return desired
    return current


def _link_relation(duplicate_of_egs_id, duplicate_reason) -> str:
    """同链成员关系：无主记录归属=primary，共享目录人工标记=dlc，其余=member。"""
    if duplicate_of_egs_id:
        return "dlc" if str(duplicate_reason or "") == "shared_cid_manual" else "member"
    return "primary"


# 字段枚举（定义见 docs/FIELD_DEFINITIONS.md；新增取值先改文档与这里）
REVIEW_STATUS_VALUES = ('none', 'pending', 'approved', 'rejected')
ARTIFACT_KIND_VALUES = ('torrent', 'folder', 'both')
ARTIFACT_RELATION_VALUES = ('primary', 'member', 'dlc')
ARTIFACT_SOURCE_VALUES = ('auto', 'manual')
FOLDER_STATUS_VALUES = ('ok', 'renamed', 'moved', 'renamed_moved', 'needs_manual')
FOLDER_SOURCE_VALUES = ('auto', 'orphan_match', 'collection_match', 'magnet_match',
                        'manual_move', 'adopt')
_FOLDER_STATUS_MAP = {
    'renamed': ('renamed', 'auto'),
    'already_ok': ('ok', 'auto'),
    'renamed_moved': ('renamed_moved', 'auto'),
    'moved': ('moved', 'auto'),
    'ready': ('ok', 'auto'),
    'downloaded_unorganized': ('needs_manual', 'auto'),
    'manual_orphan_match': ('renamed', 'orphan_match'),
    'manual_collection_match': ('renamed', 'collection_match'),
    'manual_magnet_match': ('renamed', 'magnet_match'),
    'manually_moved_from_gal_old': ('moved', 'manual_move'),
    'found_set_downloaded': ('ok', 'adopt'),
}


def normalize_folder_status(status, source=None):
    """旧 status 归一为 (新 status, 来源 source)；已是新值或未知历史值则原样保留。"""
    st = str(status or '').strip()
    src = str(source or '').strip() if str(source or '').strip() in FOLDER_SOURCE_VALUES else 'auto'
    if not st:
        return ('ok', src)
    if st in FOLDER_STATUS_VALUES:
        return (st, src)
    mapped = _FOLDER_STATUS_MAP.get(st)
    if mapped:
        return mapped
    # adopted_exact_torrent_name / wrapped_file 等历史值先保留，后续再逐步收敛
    return (st, src)


_ARTIFACT_SCHEMA_SQL = (
    """CREATE TABLE IF NOT EXISTS egs_artifacts (
  artifact_id INTEGER PRIMARY KEY,
  infohash_hex TEXT UNIQUE,
  folder_cid TEXT,
  folder_path TEXT,
  kind TEXT NOT NULL DEFAULT 'torrent',
  display_name TEXT,
  created_at TEXT
)""",
    """CREATE TABLE IF NOT EXISTS egs_artifact_links (
  id INTEGER PRIMARY KEY,
  egs_id INTEGER NOT NULL,
  artifact_id INTEGER NOT NULL,
  relation TEXT NOT NULL,
  source TEXT NOT NULL,
  note TEXT,
  created_at TEXT,
  UNIQUE(egs_id, artifact_id)
)""",
    "CREATE INDEX IF NOT EXISTS idx_artifacts_cid ON egs_artifacts(folder_cid)",
    "CREATE INDEX IF NOT EXISTS idx_links_artifact ON egs_artifact_links(artifact_id)",
)


def ensure_artifact_schema(conn) -> None:
    """建双表（幂等）；旧库/新库都会自动补上，避免双写静默跳过。"""
    for sql in _ARTIFACT_SCHEMA_SQL:
        conn.execute(sql)


def get_or_create_artifact(conn, infohash_hex=None, folder_cid=None,
                           folder_path=None, display_name=None,
                           kind=None) -> int | None:
    """按 infohash（优先）或 folder_cid 取/建 artifact，返回 artifact_id。

    已有行只补空字段、kind 只升不降；两者都缺失时返回 None（无可定位信息）。
    """
    hash_ = _normalized_infohash(infohash_hex) or None
    cid = str(folder_cid or "").strip() or None
    path = str(folder_path or "").strip() or None
    name = str(display_name or "").strip() or None
    row = None
    if hash_:
        row = conn.execute(
            "SELECT artifact_id,infohash_hex,folder_cid,kind FROM egs_artifacts "
            "WHERE infohash_hex=?",
            (hash_,),
        ).fetchone()
    if row is None and cid:
        # 同一 115 目录优先复用已有 hash 记录（更具体），否则用最早创建的那条。
        row = conn.execute(
            "SELECT artifact_id,infohash_hex,folder_cid,kind FROM egs_artifacts "
            "WHERE folder_cid=? ORDER BY (infohash_hex IS NULL), artifact_id LIMIT 1",
            (cid,),
        ).fetchone()
    if row is not None:
        artifact_id = int(row[0])
        current_hash = _normalized_infohash(row[1]) or None
        current_cid = str(row[2] or "").strip() or None
        kind_now = _merge_artifact_kind(
            row[3],
            _artifact_kind_for(hash_ or current_hash, cid or current_cid, kind),
        )
        conn.execute(
            "UPDATE egs_artifacts SET kind=?, folder_cid=COALESCE(?, folder_cid),"
            " folder_path=COALESCE(?, folder_path), display_name=COALESCE(?, display_name)"
            " WHERE artifact_id=?",
            (kind_now, cid, path, name, artifact_id),
        )
        return artifact_id
    if not hash_ and not cid:
        return None
    cur = conn.execute(
        "INSERT INTO egs_artifacts"
        " (infohash_hex, folder_cid, folder_path, kind, display_name, created_at)"
        " VALUES (?,?,?,?,?,?)",
        (hash_, cid, path, _artifact_kind_for(hash_, cid, kind), name,
         time.strftime("%Y-%m-%d %H:%M:%S")),
    )
    return int(cur.lastrowid)


def upsert_artifact_link(conn, egs_id, artifact_id, relation,
                         source="auto", note=None) -> None:
    """写 egs↔artifact 关系，幂等；自动写入不覆盖人工 dlc 的 relation/note。"""
    conn.execute(
        """
        INSERT INTO egs_artifact_links
            (egs_id, artifact_id, relation, source, note, created_at)
        VALUES (?,?,?,?,?,?)
        ON CONFLICT(egs_id, artifact_id) DO UPDATE SET
            relation = CASE WHEN egs_artifact_links.relation='dlc' AND excluded.source='auto'
                            THEN egs_artifact_links.relation ELSE excluded.relation END,
            source   = CASE WHEN egs_artifact_links.relation='dlc' AND excluded.source='auto'
                            THEN egs_artifact_links.source ELSE excluded.source END,
            note     = CASE WHEN egs_artifact_links.relation='dlc' AND excluded.source='auto'
                            THEN egs_artifact_links.note ELSE excluded.note END
        """,
        (int(egs_id), int(artifact_id), relation, source, note,
         time.strftime("%Y-%m-%d %H:%M:%S")),
    )


def _artifact_dual_write(conn, label, apply_fn) -> bool:
    """在一个保存点里执行双写；失败回滚该段并 warning，不影响主流程。"""
    if not _artifact_tables_present(conn):
        _LOG.debug("EGS artifact tables absent, skip dual-write at %s", label)
        return False
    try:
        conn.execute(f"SAVEPOINT {_ARTIFACT_SAVEPOINT}")
    except sqlite3.Error as exc:
        _LOG.warning("EGS artifact dual-write skipped at %s: %s", label, exc)
        return False
    try:
        apply_fn()
        conn.execute(f"RELEASE {_ARTIFACT_SAVEPOINT}")
        return True
    except Exception as exc:  # noqa: BLE001 - 双写失败不得打断主流程
        try:
            conn.execute(f"ROLLBACK TO {_ARTIFACT_SAVEPOINT}")
            conn.execute(f"RELEASE {_ARTIFACT_SAVEPOINT}")
        except sqlite3.Error:
            pass
        _LOG.warning("EGS artifact dual-write failed at %s: %s", label, exc)
        return False


def sync_folder_artifact(conn, date, name, folder_cid=None, folder_path=None,
                         display_name=None) -> None:
    """save_folder_record 之后：按 (date,name) 定位 egs 行并同步 artifact+link。"""
    cid = str(folder_cid or "").strip()
    path = str(folder_path or "").strip()
    if not cid and not path:
        return

    def _apply():
        row = conn.execute(
            "SELECT egs_id,link,infohash_hex,duplicate_of_egs_id,duplicate_reason"
            "  FROM egs_games WHERE date=? AND name=? ORDER BY egs_id LIMIT 1",
            (date, name),
        ).fetchone()
        if row is None:
            return
        infohash = _normalized_infohash(row["infohash_hex"]) or _infohash_from_link(row["link"])
        artifact_id = get_or_create_artifact(
            conn,
            infohash_hex=infohash,
            folder_cid=cid,
            folder_path=path,
            display_name=display_name,
            kind="both" if infohash else "folder",
        )
        if not artifact_id:
            return
        upsert_artifact_link(
            conn, row["egs_id"], artifact_id,
            _link_relation(row["duplicate_of_egs_id"], row["duplicate_reason"]),
            source="auto", note="folder:save",
        )

    _artifact_dual_write(conn, "folder:save", _apply)


def sync_infohash_artifacts(conn, groups) -> None:
    """refresh_magnet_duplicates 之后：每个 infohash 组取/建 artifact 并写 link。"""

    def _apply():
        members_by_hash = {}
        wanted_ids = []
        for hash_, members in (groups or {}).items():
            hash_ = _normalized_infohash(hash_)
            if not hash_ or not members:
                continue
            members_by_hash[hash_] = members
            wanted_ids.extend(int(member["egs_id"]) for member in members)
        if not members_by_hash:
            return
        marks = ",".join("?" for _ in wanted_ids)
        owner_state = {
            int(row[0]): row[1]
            for row in conn.execute(
                f"SELECT egs_id,duplicate_of_egs_id FROM egs_games WHERE egs_id IN ({marks})",
                wanted_ids,
            ).fetchall()
        }
        for hash_, members in members_by_hash.items():
            artifact_id = get_or_create_artifact(conn, infohash_hex=hash_, kind="torrent")
            if not artifact_id:
                continue
            for member in members:
                egs_id = int(member["egs_id"])
                relation = "primary" if not owner_state.get(egs_id) else "member"
                upsert_artifact_link(conn, egs_id, artifact_id, relation,
                                     source="auto", note="refresh:duplicates")

    _artifact_dual_write(conn, "magnet:refresh", _apply)


def sync_magnet_artifact(conn, egs_id, note="magnet:selected") -> None:
    """选链/换链之后：按 egs 当前 hash 同步 link，并清理不再使用的自动旧链。"""

    def _apply():
        row = conn.execute(
            "SELECT infohash_hex,duplicate_of_egs_id FROM egs_games WHERE egs_id=?",
            (int(egs_id),),
        ).fetchone()
        if row is None:
            return
        infohash = _normalized_infohash(row["infohash_hex"])
        if not infohash:
            return
        artifact_id = get_or_create_artifact(conn, infohash_hex=infohash, kind="torrent")
        if not artifact_id:
            return
        relation = "member" if row["duplicate_of_egs_id"] else "primary"
        upsert_artifact_link(conn, int(egs_id), artifact_id, relation,
                             source="auto", note=note)
        # 换链后旧 hash 的自动 link 不再属于该 egs；人工 dlc 与 folder 链保留。
        conn.execute(
            """
            DELETE FROM egs_artifact_links
             WHERE egs_id=? AND source='auto' AND relation!='dlc'
               AND artifact_id IN (
                   SELECT artifact_id FROM egs_artifacts
                    WHERE infohash_hex IS NOT NULL
                      AND lower(trim(infohash_hex)) != ?
               )
            """,
            (int(egs_id), infohash),
        )

    _artifact_dual_write(conn, f"magnet:{note}", _apply)


_BUNDLE_OR_EXPANSION_RE = re.compile(
    r"(?:\bDLC\b|アペンド|追加(?:版|編|シナリオ|コンテンツ)|本編カラー化|"
    r"ファンディスク|同梱|セット|パック|コンプリート|合集|"
    r"\bappend\b|\bexpansion\b|\bcomplete\b|\bcollection\b)",
    re.IGNORECASE,
)


def _duplicate_owner(members):
    """Choose the row that best represents the shared torrent's complete content."""
    # A manually reviewed collection/DLC row is an explicit ownership decision.
    # Prefer the newest such row before fuzzy title scoring, which can otherwise
    # assign a multi-title bundle to the first/shortest installment.
    collection_rows = [
        row for row in members
        if "resource_kind" in row.keys() and row["resource_kind"] == "collection_dlc"
    ]
    if collection_rows:
        return max(
            collection_rows,
            key=lambda row: (str(row["release_ts"] or row["date"] or ""), int(row["egs_id"])),
        )

    # Legacy data may already contain a sequel's torrent on its unnumbered base
    # title. Prefer the EGS row that actually matches the shared torrent title.
    from .egs_match import THRESHOLD, score_candidate

    torrent_titles = {
        str(row[key] or "").strip()
        for row in members
        for key in ("torrent_name", "nyaa_name")
        if key in row.keys() and str(row[key] or "").strip()
    }
    if torrent_titles:
        scored = []
        for row in members:
            game = {
                "name": row["name"],
                "company": row["company"] if "company" in row.keys() else "",
                "date": row["date"],
                "release_date": row["release_ts"],
            }
            best = max(score_candidate(game, {"nyaa_title": title})[0] for title in torrent_titles)
            scored.append((best, row))
        top_score = max(item[0] for item in scored)
        winners = [row for score, row in scored if score == top_score]
        if top_score >= THRESHOLD and len(winners) == 1:
            return winners[0]

    expansions = [row for row in members if _BUNDLE_OR_EXPANSION_RE.search(row["name"] or "")]
    plain = [row for row in members if row not in expansions]
    if expansions and plain:
        latest_expansion = max(
            expansions,
            key=lambda row: (str(row["release_ts"] or row["date"] or ""), int(row["egs_id"])),
        )
        latest_plain_date = max(str(row["release_ts"] or row["date"] or "") for row in plain)
        if str(latest_expansion["release_ts"] or latest_expansion["date"] or "") > latest_plain_date:
            return latest_expansion
    return min(
        members,
        key=lambda row: (len((row["name"] or "").strip()), int(row["egs_id"])),
    )


def refresh_magnet_duplicates(conn: sqlite3.Connection, infohashes=None) -> None:
    """按 infohash 重建共链关系；更晚的 DLC/合集优先，否则以最短标题为主记录。"""
    # 非 infohash 原因的重复项由人工确认（例如两个不同种子实际落到同一份
    # 115 内容），重建自动共链关系时必须保留。
    manual_duplicates = conn.execute(
        """SELECT egs_id,duplicate_of_egs_id,duplicate_reason
             FROM egs_games
            WHERE COALESCE(magnet_duplicate,0)=1
              AND COALESCE(duplicate_reason,'') NOT IN ('','infohash')"""
    ).fetchall()
    hashes = {
        str(value or "").strip().lower()
        for value in (infohashes or []) if str(value or "").strip()
    }
    if hashes:
        marks = ",".join("?" for _ in hashes)
        values = tuple(sorted(hashes))
        rows = conn.execute(
            f"SELECT egs_id,date,release_ts,name,company,nyaa_name,torrent_name,resource_kind,"
            f"lower(trim(infohash_hex)) AS hash FROM egs_games "
            f"WHERE trim(COALESCE(infohash_hex,'')) != '' "
            f"AND lower(trim(COALESCE(infohash_hex,''))) IN ({marks})", values
        ).fetchall()
        conn.execute(
            f"UPDATE egs_games SET magnet_duplicate=0,duplicate_of_egs_id=NULL,duplicate_reason=NULL "
            f"WHERE trim(COALESCE(infohash_hex,'')) != '' "
            f"AND lower(trim(COALESCE(infohash_hex,''))) IN ({marks})", values
        )
    else:
        rows = conn.execute(
            "SELECT egs_id,date,release_ts,name,company,nyaa_name,torrent_name,resource_kind,"
            "lower(trim(infohash_hex)) AS hash FROM egs_games "
            "WHERE trim(COALESCE(infohash_hex,'')) != ''"
        ).fetchall()
        conn.execute("UPDATE egs_games SET magnet_duplicate=0,duplicate_of_egs_id=NULL,duplicate_reason=NULL")
    groups = {}
    for row in rows:
        groups.setdefault(row["hash"], []).append(row)
    for members in groups.values():
        if len(members) < 2:
            continue
        owner = _duplicate_owner(members)
        conn.executemany(
            "UPDATE egs_games SET magnet_duplicate=1,duplicate_of_egs_id=?,duplicate_reason='infohash' WHERE egs_id=?",
            ((int(owner["egs_id"]), int(row["egs_id"])) for row in members if row["egs_id"] != owner["egs_id"]),
        )
    conn.executemany(
        "UPDATE egs_games SET magnet_duplicate=1,duplicate_of_egs_id=?,duplicate_reason=? WHERE egs_id=?",
        ((row[1], row[2], row[0]) for row in manual_duplicates),
    )
    # 人工标记写完后同步新表：owner=primary、组内成员=member；不删除既有 dlc。
    sync_infohash_artifacts(conn, groups)


def audit_artifact_links(conn, sample_limit: int = 20) -> dict:
    """残留 link 巡检（只读）：四类不一致 + 孤儿 artifact。

    口径与 2026-11-25 清理裁定一致：
    - failed_hash_links：download_failed=1 且 egs.link 为空，仍挂可自动清理的
      hash link（source='auto' 且 relation!='dlc'）；人工/dlc link 受保护不计入。
    - hash_mismatch：记录 infohash_hex 与 link 指向 artifact 的 hash 不一致；
      排除 relation='dlc'（共享目录允许不同 hash 的产物挂同一目录）。
    - multi_link_egs：一个 egs 挂多条 link（同链/目录应归一为一条）。
    - hash_with_folder_only：记录有 hash，但所有 link 都指向无 hash 的 folder artifact。
    - orphan_artifacts：没有任何 link 的 artifact；清理失败态 link 后会自然出现，
      保留行供历史追溯，只报告不自动删，不计入 ok。
    """
    present = _artifact_tables_present(conn)
    counts = {
        "failed_hash_links": 0,
        "hash_mismatch": 0,
        "multi_link_egs": 0,
        "hash_with_folder_only": 0,
    }
    samples = {name: [] for name in counts}
    orphan_artifacts = 0
    if present:
        queries = {
            "failed_hash_links": """
                SELECT l.id FROM egs_games g
                  JOIN egs_artifact_links l ON l.egs_id=g.egs_id
                  JOIN egs_artifacts a ON a.artifact_id=l.artifact_id
                 WHERE COALESCE(g.download_failed,0)=1
                   AND trim(COALESCE(g.link,''))=''
                   AND trim(COALESCE(a.infohash_hex,''))!=''
                   AND l.source='auto' AND l.relation!='dlc'
                 ORDER BY l.id
            """,
            "hash_mismatch": """
                SELECT l.id FROM egs_games g
                  JOIN egs_artifact_links l ON l.egs_id=g.egs_id
                  JOIN egs_artifacts a ON a.artifact_id=l.artifact_id
                 WHERE trim(COALESCE(g.infohash_hex,''))!=''
                   AND trim(COALESCE(a.infohash_hex,''))!=''
                   AND l.relation!='dlc'
                   AND lower(trim(g.infohash_hex)) != lower(trim(a.infohash_hex))
                 ORDER BY l.id
            """,
            "multi_link_egs": """
                SELECT egs_id FROM egs_artifact_links
                 GROUP BY egs_id HAVING COUNT(*)>1
                 ORDER BY egs_id
            """,
            "hash_with_folder_only": """
                SELECT g.egs_id FROM egs_games g
                  JOIN egs_artifact_links l ON l.egs_id=g.egs_id
                  JOIN egs_artifacts a ON a.artifact_id=l.artifact_id
                 WHERE trim(COALESCE(g.infohash_hex,''))!=''
                 GROUP BY g.egs_id
                HAVING SUM(CASE WHEN trim(COALESCE(a.infohash_hex,''))!=''
                                THEN 1 ELSE 0 END)=0
                 ORDER BY g.egs_id
            """,
        }
        for name, sql in queries.items():
            rows = conn.execute(sql).fetchall()
            counts[name] = len(rows)
            samples[name] = [row[0] for row in rows[:max(0, int(sample_limit))]]
        orphan_artifacts = conn.execute(
            "SELECT COUNT(*) FROM egs_artifacts a"
            " WHERE NOT EXISTS (SELECT 1 FROM egs_artifact_links l"
            "                    WHERE l.artifact_id=a.artifact_id)"
        ).fetchone()[0]
    return {
        "tables_present": present,
        "ok": present and not any(counts.values()),
        "counts": counts,
        "samples": samples,
        "orphan_artifacts": orphan_artifacts,
    }


def ensure_review_blacklist_schema(conn: sqlite3.Connection) -> None:
    """公司级审核黑名单：低分候选只入库，不在列表显示审核入口。"""
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS egs_review_company_blacklist (
            company    TEXT COLLATE NOCASE PRIMARY KEY,
            note       TEXT,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    conn.execute(
        """
        INSERT OR IGNORE INTO egs_review_company_blacklist (company, note)
        VALUES (?, ?)
        """,
        ("kawaiinium", "移植老游戏到NS/PS平台，低分候选多为原版资源，不显示审核"),
    )
    conn.commit()


def list_review_company_blacklist(conn: sqlite3.Connection) -> list[dict]:
    ensure_review_blacklist_schema(conn)
    return [
        dict(r) for r in conn.execute(
            "SELECT company, note, created_at FROM egs_review_company_blacklist ORDER BY company"
        ).fetchall()
    ]


def add_review_company_blacklist(company: str, note: str | None = None,
                                 db_path: str | None = None) -> dict:
    company = (company or "").strip()
    if not company:
        return {"success": False, "message": "公司名不能为空"}
    conn = open_egs_db(db_path)
    try:
        ensure_review_blacklist_schema(conn)
        conn.execute(
            """
            INSERT INTO egs_review_company_blacklist (company, note)
            VALUES (?, ?)
            ON CONFLICT(company) DO UPDATE SET note=excluded.note
            """,
            (company, (note or "").strip() or None),
        )
        conn.commit()
        return {"success": True, "message": "已加入黑名单", "company": company}
    finally:
        conn.close()


def remove_review_company_blacklist(company: str,
                                    db_path: str | None = None) -> dict:
    company = (company or "").strip()
    if not company:
        return {"success": False, "message": "公司名不能为空"}
    conn = open_egs_db(db_path)
    try:
        ensure_review_blacklist_schema(conn)
        cur = conn.execute(
            "DELETE FROM egs_review_company_blacklist WHERE company=?",
            (company,),
        )
        conn.commit()
        if cur.rowcount:
            return {"success": True, "message": "已移除黑名单", "company": company}
        return {"success": False, "message": "黑名单中不存在该公司"}
    finally:
        conn.close()


def build_month_sql(year: int, month: int, include_non_eroge: bool = False) -> str:
    if not (1 <= month <= 12):
        raise ValueError("month must be 1..12")
    start = f"{year:04d}-{month:02d}-01"
    if month == 12:
        end = f"{year + 1:04d}-01-01"
    else:
        end = f"{year:04d}-{month + 1:02d}-01"
    # 默认只抓 R18（erogame=true，网页 sync/日常任务口径）；
    # 补全年龄清单时显式 include_non_eroge=True，入库标 is_eroge=0，不进磁链队列。
    erogame_clause = "" if include_non_eroge else "  AND g.erogame = true\n"
    return f"""
SELECT
{EGS_SELECT_COLUMNS}
FROM gamelist g
LEFT JOIN brandlist b ON g.brandname = b.id
WHERE g.sellday >= '{start}'
  AND g.sellday <  '{end}'
  AND g.model = 'PC'
{erogame_clause}ORDER BY g.sellday, g.id
"""


def _parse_result_table(html: str) -> list[dict[str, str]]:
    soup = BeautifulSoup(html, "html.parser")
    main = soup.find("div", id="query_result_main")
    if main is None:
        raise RuntimeError("响应中没有 query_result_main，可能 SQL 执行失败或页面结构变化")
    table = main.find("table")
    if table is None:
        raise RuntimeError("响应中没有结果表格")
    rows = table.find_all("tr")
    if not rows:
        return []
    header = [th.get_text(" ", strip=True) for th in rows[0].find_all(["th", "td"])]
    out = []
    for tr in rows[1:]:
        cells = [td.get_text(" ", strip=True) for td in tr.find_all(["td", "th"])]
        if len(cells) != len(header):
            # 偶尔空行/异常列；尽量按 header 长度截断或跳过
            if not cells:
                continue
            if len(cells) < len(header):
                cells += [""] * (len(header) - len(cells))
            else:
                cells = cells[:len(header)]
        out.append(dict(zip(header, cells)))
    return out


def fetch_egs_month(year: int, month: int, timeout: int = 30,
                    include_non_eroge: bool = False) -> list[dict[str, str]]:
    """拉取 EGS 某月 PC 清单（默认只要 R18），返回原始字典行。"""
    sql = build_month_sql(year, month, include_non_eroge)
    resp = requests.post(EGS_SQL_URL, data={"sql": sql}, headers=HEADERS, timeout=timeout)
    resp.raise_for_status()
    return _parse_result_table(resp.text)


def _normalize_row(raw: dict[str, str], fetched_at: str) -> dict:
    egs_id = int(raw.get("egs_id") or "0")
    egs_date = (raw.get("egs_date") or "").strip()
    egs_name = (raw.get("egs_name") or "").strip()
    egs_company = (raw.get("egs_company") or "").strip()
    if not egs_id or not egs_date or not egs_name:
        raise ValueError(f"EGS 行缺少关键字段: {raw}")

    release_ts = egs_date
    date = egs_date[:7] if len(egs_date) >= 7 else ""
    return {
        "egs_id": egs_id,
        "source": "egs",
        "model": (raw.get("model") or "PC").strip() or "PC",
        "egs_date": egs_date,
        "egs_name": egs_name,
        "egs_company": egs_company,
        "date": date,
        "name": egs_name,
        "company": egs_company,
        "release_ts": release_ts,
        "name_kana": (raw.get("name_kana") or "").strip() or None,
        "brand_id": _int_or_none(raw.get("brand_id")),
        "brand_kind": (raw.get("brand_kind") or "").strip() or None,
        "is_eroge": 1 if (raw.get("erogame") or "").strip() == "t" else 0,
        "getchu_id": (raw.get("getchu_id") or "").strip() or None,
        "dmm": (raw.get("dmm") or "").strip() or None,
        "dlsite_id": (raw.get("dlsite_id") or "").strip() or None,
        "genre": (raw.get("genre") or "").strip() or None,
        "official_url": (raw.get("official_url") or "").strip() or None,
        "registered_at": (raw.get("registered_at") or "").strip() or None,
        "fetched_at": fetched_at,
        "updated_at": fetched_at,
    }


def fetch_egs_same_name_history(name: str, timeout: int = 30) -> list[dict[str, str]]:
    """查 EGS 全库同名 PC+18禁 记录，用于跨年同名/复刻审核。"""
    safe_name = str(name).replace("'", "''")
    sql = f"""
SELECT
{EGS_SELECT_COLUMNS}
FROM gamelist g
LEFT JOIN brandlist b ON g.brandname = b.id
WHERE g.gamename = '{safe_name}'
  AND g.model = 'PC'
  AND g.erogame = true
ORDER BY g.sellday, g.id
"""
    resp = requests.post(EGS_SQL_URL, data={"sql": sql}, headers=HEADERS, timeout=timeout)
    resp.raise_for_status()
    return _parse_result_table(resp.text)


def _int_or_none(value):
    if value is None:
        return None
    s = str(value).strip()
    if not s:
        return None
    try:
        return int(s)
    except ValueError:
        return None


def upsert_egs_rows(conn: sqlite3.Connection, rows: list[dict]) -> dict:
    """按 egs_id upsert；date/name 唯一冲突时仍以 egs_id 为准并更新该行。"""
    now = time.strftime("%Y-%m-%d %H:%M:%S")
    cols = [
        "egs_id", "source", "model", "egs_date", "egs_name", "egs_company",
        "date", "name", "company", "release_ts", "name_kana", "brand_id",
        "brand_kind", "is_eroge", "getchu_id", "dmm", "dlsite_id", "genre",
        "official_url", "registered_at",
    ]
    # fetched_at/updated_at 只在真正发生变化时写入
    compare_cols = [c for c in cols if c != "egs_id"]
    select_cols = ", ".join(compare_cols)
    placeholders = ", ".join("?" for _ in cols)
    updates = ", ".join(f"{c} = excluded.{c}" for c in compare_cols)
    sql = f"""
        INSERT INTO egs_games ({', '.join(cols)}, fetched_at, updated_at)
        VALUES ({placeholders}, ?, ?)
        ON CONFLICT(egs_id) DO UPDATE SET {updates}, updated_at = excluded.updated_at
    """
    inserted = 0
    updated = 0
    unchanged = 0
    extid_synced = 0
    cursor = conn.cursor()
    for raw in rows:
        row = _normalize_row(raw, now)
        values = [row.get(c) for c in cols] + [now, now]
        old = cursor.execute(
            f"SELECT {select_cols} FROM egs_games WHERE egs_id = ?", (row["egs_id"],)
        ).fetchone()
        if old is None:
            cursor.execute(sql, values)
            inserted += 1
            extid_synced += egs_extids.sync_row(
                conn, row["egs_id"], row.get("getchu_id"),
                row.get("dlsite_id"), row.get("dmm"))
        else:
            old_map = dict(zip(compare_cols, old))
            if all(old_map.get(c) == row.get(c) for c in compare_cols):
                unchanged += 1
            else:
                cursor.execute(sql, values)
                updated += 1
                extid_synced += egs_extids.sync_row(
                    conn, row["egs_id"], row.get("getchu_id"),
                    row.get("dlsite_id"), row.get("dmm"))
    conn.commit()
    return {"inserted": inserted, "updated": updated, "unchanged": unchanged,
            "extid_synced": extid_synced}


def crawl_egs_range(start_year: int, end_year: int, month: int | None = None,
                    db_path: str | None = None,
                    include_non_eroge: bool = False) -> dict:
    """逐月抓取 PC 清单并写入 egs_games（默认只要 R18）。

    month 指定时只抓该月；否则抓 start_year..end_year 全部月份。
    include_non_eroge=True 时把全年龄也入库（is_eroge=0），供清单/封面/归位使用。
    """
    if end_year < start_year:
        raise ValueError("end_year must be >= start_year")
    conn = open_egs_db(db_path)
    try:
        ensure_egs_schema(conn)
        stats = {"start_year": start_year, "end_year": end_year, "month": month,
                 "months": 0, "fetched_rows": 0, "inserted": 0, "updated": 0,
                 "unchanged": 0, "errors": []}
        for year in range(start_year, end_year + 1):
            months = [month] if month else range(1, 13)
            for m in months:
                try:
                    rows = fetch_egs_month(year, m, include_non_eroge=include_non_eroge)
                    stats["months"] += 1
                    stats["fetched_rows"] += len(rows)
                    if rows:
                        res = upsert_egs_rows(conn, rows)
                        stats["inserted"] += res["inserted"]
                        stats["updated"] += res["updated"]
                        stats["unchanged"] += res["unchanged"]
                    print(f"{year:04d}-{m:02d}: {len(rows)} rows", flush=True)
                except Exception as exc:  # noqa: BLE001
                    msg = f"{year:04d}-{m:02d}: {exc}"
                    stats["errors"].append(msg)
                    print(f"ERROR {msg}", flush=True)
                time.sleep(REQUEST_INTERVAL)
        return stats
    finally:
        conn.close()



def update_egs_game_record(egs_id: int, new_date: str | None = None,
                           new_name: str | None = None,
                           new_company: str | None = None,
                           new_link: str | None = None,
                           new_nyaa_name: str | None = None,
                           new_downloaded: int | None = None,
                           new_submitted_115: int | None = None,
                           new_submitted_pick_code: str | None = None,
                           new_resource_kind: str | None = None,
                           db_path: str | None = None) -> dict:
    """按 egs_id 修改展示层字段；原始 EGS 身份层保持不变。"""
    if not egs_id:
        return {"success": False, "message": "缺少 egs_id"}

    if new_date is not None:
        new_date = str(new_date).strip()
        if new_date and not re.fullmatch(r"\d{4}-\d{2}", new_date):
            return {"success": False, "message": "年月格式应为 YYYY-MM"}

    updates = {}
    if new_date:
        updates["date"] = new_date
    if new_name is not None:
        new_name = str(new_name).strip()
        if new_name:
            updates["name"] = new_name
    if new_company is not None:
        new_company = str(new_company).strip()
        if new_company:
            updates["company"] = new_company
    if new_link is not None:
        updates["link"] = str(new_link).strip()
        from tool.egs_match import extract_infohash
        updates["infohash_hex"] = extract_infohash(updates["link"])
        updates["magnet_duplicate"] = 0
        updates["duplicate_of_egs_id"] = None
        updates["duplicate_reason"] = None
    if new_nyaa_name is not None:
        updates["nyaa_name"] = str(new_nyaa_name).strip()
    if new_downloaded is not None:
        updates["downloaded"] = 1 if int(new_downloaded) else 0
        if int(new_downloaded):
            # 确认已下载后清除之前的下载失败标记
            updates["download_failed"] = 0
            updates["download_failed_at"] = None
    if new_submitted_115 is not None:
        updates["submitted_115"] = 1 if int(new_submitted_115) else 0
    if new_submitted_pick_code is not None:
        updates["submitted_pick_code"] = str(new_submitted_pick_code).strip()
    if new_resource_kind is not None:
        resource_kind = str(new_resource_kind).strip()
        if resource_kind not in ("", "collection_dlc"):
            return {"success": False, "message": "未知的资源类型"}
        updates["resource_kind"] = resource_kind

    if not updates:
        return {"success": True, "message": "无变更", "egs_id": egs_id}

    conn = open_egs_db(db_path)
    try:
        ensure_egs_schema(conn)
        row = conn.execute(
            "SELECT date,name,infohash_hex FROM egs_games WHERE egs_id = ?", (egs_id,)
        ).fetchone()
        if row is None:
            return {"success": False, "message": "未找到记录"}

        if "date" in updates or "name" in updates:
            target_date = updates.get("date", row["date"])
            target_name = updates.get("name", row["name"])
            conflict = conn.execute(
                "SELECT 1 FROM egs_games WHERE date = ? AND name = ? AND egs_id <> ?",
                (target_date, target_name, egs_id),
            ).fetchone()
            if conflict:
                return {"success": False, "message": "目标年月/游戏名称已存在"}

        updates["updated_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
        cols = list(updates.keys())
        sets = ", ".join(f"{c} = ?" for c in cols)
        values = [updates[c] for c in cols] + [egs_id]
        conn.execute(f"UPDATE egs_games SET {sets} WHERE egs_id = ?", values)
        if "name" in updates or "infohash_hex" in updates:
            refresh_magnet_duplicates(conn, (row["infohash_hex"], updates.get("infohash_hex")))
        conn.commit()
        return {"success": True, "message": "更新成功", "egs_id": egs_id}
    finally:
        conn.close()


def delete_egs_game_record(egs_id: int, db_path: str | None = None) -> dict:
    """按 egs_id 删除展示行；候选/搜索历史可保留用于回溯。"""
    if not egs_id:
        return {"success": False, "message": "缺少 egs_id"}
    conn = open_egs_db(db_path)
    try:
        cur = conn.execute("DELETE FROM egs_games WHERE egs_id = ?", (egs_id,))
        conn.commit()
        if cur.rowcount <= 0:
            return {"success": False, "message": "未找到记录"}
        return {"success": True, "message": "删除成功", "egs_id": egs_id}
    finally:
        conn.close()
