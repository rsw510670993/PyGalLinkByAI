#!/usr/bin/env python3
"""刷新 EGS 作品关系缓存（status/egs_relations.json）。

匹配阶段的关系图护栏靠这份缓存判「候选是否指向兄弟作」；缓存缺失时护栏静默跳过，
所以每次 sync 前跑一次即可（9.7k 条边约 4-5 次请求）。游戏详情接口也从这里取
前作/续作等作品关系。

缓存格式（顶层 dict，键为 egs_id 字符串，值为该节点的关系列表）：
  { "egs_id": [[kind, 对方名, 对方 egs_id 字符串, dir], ...] }

来源是 EGS SQL 表 connection_between_lists_of_games 的一行
(game_subject, game_object, kind)：kind 描述的是 subject 相对于 object 的关系
（例如 subject 是 object 的续作）。写缓存时一条边双向各记一条：
  - subject 节点记 [kind, object 名, str(object), "in"]：
    本作是对方的 kind（in = 本作是对方的 kind，记录在 subject 节点的反向边）；
  - object 节点记 [kind, subject 名, str(subject), "out"]：
    对方是本作的 kind（out = 对方是本作的 kind，记录在 object 节点的正向边）。
  例：12156（续作）→ 10205（本篇）kind=sequel，则 10205 得到
  ["sequel", "暁の護衛 ～罪深き終末論～", "12156", "out"]（out sequel = 续作，更晚），
  12156 得到 ["sequel", "暁の護衛", "10205", "in"]（in sequel = 前作，更早）。
每个节点内按 (kind, 对方 egs_id, dir) 去重，保留首次出现的对方名。

任何一批请求失败会重试一次；仍失败则保留旧缓存不覆盖（退出码 1）。旧版
2 元素格式 [kind, 对方名] 仍由读取方兼容。

用法：
  .venv/bin/python scripts/refresh_relations.py
"""
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import requests  # noqa: E402

from tool.egs_core import EGS_SQL_URL, HEADERS, _parse_result_table  # noqa: E402
from tool.runtime import runtime_paths  # noqa: E402

PAGE = 3000
SLEEP = 1.3
RETRIES = 1
SQL = (
    "SELECT c.game_subject, c.game_object, c.kind, "
    "gs.gamename AS sub_name, go.gamename AS obj_name "
    "FROM connection_between_lists_of_games c "
    "LEFT JOIN gamelist gs ON gs.id=c.game_subject "
    "LEFT JOIN gamelist go ON go.id=c.game_object "
    "ORDER BY c.id LIMIT %d OFFSET %d"
)


def fetch_batch(sql: str) -> list[dict[str, str]]:
    """取一批边；失败重试一次，仍失败抛出最后一次异常。"""
    last_exc = None
    for attempt in range(RETRIES + 1):
        time.sleep(SLEEP)
        try:
            resp = requests.post(EGS_SQL_URL, data={"sql": sql}, headers=HEADERS, timeout=120)
            resp.raise_for_status()
            return _parse_result_table(resp.text)
        except Exception as exc:  # noqa: BLE001 - 交给上层决定是否保留旧缓存
            last_exc = exc
            print(f"SQL 批次失败（第 {attempt + 1} 次）：{exc}", file=sys.stderr)
    raise last_exc


def main() -> int:
    rel: dict[str, list] = {}
    seen: dict[str, set] = {}

    def add(node: str, kind: str, name: str, other_id: int, direction: str) -> bool:
        key = (kind, str(other_id), direction)
        node_seen = seen.setdefault(node, set())
        if key in node_seen:
            return False
        node_seen.add(key)
        rel.setdefault(node, []).append([kind, name, str(other_id), direction])
        return True

    total = 0
    written = 0
    duplicates = 0
    for off in range(0, 100000, PAGE):
        sql = SQL % (PAGE, off)
        try:
            rows = fetch_batch(sql)
        except Exception as exc:  # noqa: BLE001 - 重试后仍失败：保留旧文件
            print(f"offset {off} 重试后仍失败，保留旧缓存：{exc}", file=sys.stderr)
            return 1
        if not rows:
            break
        for x in rows:
            subject, obj = int(x["game_subject"]), int(x["game_object"])
            kind = str(x.get("kind") or "").strip()
            sub_name = str(x.get("sub_name") or "")
            obj_name = str(x.get("obj_name") or "")
            # subject 是 object 的 kind：object 节点记 out（对方是本作的 kind），
            # subject 节点记 in（本作是对方的 kind）。
            if add(str(obj), kind, sub_name, subject, "out"):
                written += 1
            else:
                duplicates += 1
            if add(str(subject), kind, obj_name, obj, "in"):
                written += 1
            else:
                duplicates += 1
        total += len(rows)
        print(f"offset {off}: +{len(rows)}，累计 {total}")
        if len(rows) < PAGE:
            break

    if not total:
        print("未拉到任何关系边，保留旧缓存", file=sys.stderr)
        return 1

    out_count = sum(1 for entries in rel.values() for e in entries if e[3] == "out")
    in_count = sum(1 for entries in rel.values() for e in entries if e[3] == "in")

    target = Path(runtime_paths()["status_dir"]) / "egs_relations.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(".tmp")
    tmp.write_text(json.dumps(rel, ensure_ascii=False), encoding="utf-8")
    tmp.replace(target)
    print(
        f"已写入 {target}：{total} 条边 -> {written} 条带方向记录 / {len(rel)} 个作品节点"
        f"（out {out_count} / in {in_count}，去重 {duplicates}）"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
