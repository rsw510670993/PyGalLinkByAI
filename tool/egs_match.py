"""sukebei.nyaa 候选评分与择优策略（Phase 2）。

输入：EGS_games 一行（已按 Phase 1 去重，一行一作品）+ nyaa 候选列表
输出：每个候选的得分与维度明细；择优回填阈值 THRESHOLD

评分维度（满分 65）：
- 游戏名匹配: 完整包含 +30 / 最长公共块≥85% +25 / ≥60% +12
- 公司名包含: +10
- 时间接近:   nyaa发布日距EGS发售日 ≤7天+15 / ≤30天+10 / ≤60天+5；
              无发布日时退化为标题[YYMMDD]月份匹配 +10
- 发布者:     girlcelly +10 / 2D.G.F. +8

护栏：名字高度相似但作品编号不一致（如「コンチェルト4」→「コンチェルト3」，
      或无编号原作→「睡眠姦シミュレーション9」）时，视为不同版本，禁止自动通过。
"""
import base64
import re
from datetime import datetime
from difflib import SequenceMatcher

THRESHOLD = 40.0
MAX_SCORE = 65.0
# 三档分流（2026-11-26）：取代「单阈值 40 一律交人工」的旧 gate。
# auto=可直接采用；review=进待复核队列（异常清单）；reject=不采用。
TIER_AUTO = "auto"
TIER_REVIEW = "review"
TIER_REJECT = "reject"
# 明确是别的作品的标记：命中即 reject，不占复核队列。
_REJECT_FLAGS = ("non_game_content", "series_volume", "edition_mismatch")
# 全名极短（如 HOME/LUNA）时，仅凭名字子串极易误配到其他作品，必须同时出现公司名
SHORT_NAME_MAX = 4


def _norm(s):
    if not s:
        return ""
    s = s.lower()
    s = re.sub(r"\s+", "", s)
    for a, b in (("〜", "~"), ("～", "~"), ("〰", "~"), ("＋", "+"), ("＆", "&"),
                 ("：", ":"), ("；", ";"), ("！", "!"), ("？", "?"),
                 ("＊", "*"), ("／", "/"), ("・", ""), ("　", ""),
                 ("＝", "="), ("’", "'"), ("‘", "'"), ("“", '"'), ("”", '"'),
                 ("（", ""), ("）", ""), ("、", ""), ("《", ""), ("》", "")):
        s = s.replace(a, b)
    # 连字符/破折号与规避审查的填充符（getchu用○、nyaa用●等）两侧统一去除
    s = re.sub(r"[-－−―‐﹣]", "", s)
    s = re.sub(r"[○●◎◯⭘]", "", s)
    # 波浪线（名字两侧装饰）与全半角数字/字母统一
    s = re.sub(r"[~〜～〰]", "", s)
    for a, b in (("０","0"),("１","1"),("２","2"),("３","3"),("４","4"),
                 ("５","5"),("６","6"),("７","7"),("８","8"),("９","9"),
                 ("Ａ","a"),("Ｂ","b"),("Ｃ","c"),("Ｄ","d"),("Ｅ","e"),
                 ("Ｆ","f"),("Ｇ","g"),("Ｈ","h"),("Ｉ","i"),("Ｊ","j"),
                 ("Ｋ","k"),("Ｌ","l"),("Ｍ","m"),("Ｎ","n"),("Ｏ","o"),
                 ("Ｐ","p"),("Ｑ","q"),("Ｒ","r"),("Ｓ","s"),("Ｔ","t"),
                 ("Ｕ","u"),("Ｖ","v"),("Ｗ","w"),("Ｘ","x"),("Ｙ","y"),("Ｚ","z"),
                 ("ａ","a"),("ｂ","b"),("ｃ","c"),("ｄ","d"),("ｅ","e"),
                 ("ｆ","f"),("ｇ","g"),("ｈ","h"),("ｉ","i"),("ｊ","j"),
                 ("ｋ","k"),("ｌ","l"),("ｍ","m"),("ｎ","n"),("ｏ","o"),
                 ("ｐ","p"),("ｑ","q"),("ｒ","r"),("ｓ","s"),("ｔ","t"),
                 ("ｕ","u"),("ｖ","v"),("ｗ","w"),("ｘ","x"),("ｙ","y"),("ｚ","z")):
        s = s.replace(a, b)
    return s


def is_abnormally_short_name(name):
    """Whether a title is too short to safely discard zero-score search hits.

    Count semantic characters rather than punctuation so names such as ``Re:BF``
    receive the same protection as other four-character titles.
    """
    signal = re.sub(r"[\W_]+", "", _norm(name or ""), flags=re.UNICODE)
    return 0 < len(signal) <= SHORT_NAME_MAX


def contains_english_marker(text):
    """Detect an explicit English language word or code."""
    value = str(text or "")
    lowered = value.lower()
    return ("english" in lowered or "英語" in value
            or bool(re.search(r"(?<![a-z])(?:eng|en)(?![a-z])", lowered)))


def contains_supported_language_marker(text):
    """Whether a release explicitly advertises Chinese or Japanese content.

    Japanese text in a release title is commonly just the original work name,
    so only explicit language words/codes count here.
    """
    value = str(text or "")
    lowered = value.lower()
    if ("chinese" in lowered or "japanese" in lowered
            or any(marker in value for marker in (
                "中文", "汉化", "漢化", "简体", "簡體", "繁体", "繁體",
                "日語", "日本語",
            ))):
        return True
    return bool(re.search(
        r"(?<![a-z])(?:chs|cht|zh|cn|jpn|jp)(?![a-z])",
        lowered,
    ))


def allows_english_candidate(game_name, candidate_title):
    """Reject English-only candidates unless the game explicitly asks for English.

    Multilingual releases that explicitly include Chinese or Japanese remain
    eligible even when their title also contains an English marker.
    """
    return (not contains_english_marker(candidate_title)
            or contains_supported_language_marker(candidate_title)
            or contains_english_marker(game_name))


def extract_infohash(magnet):
    if not magnet:
        return None
    m = re.search(r"urn:btih:([A-Za-z0-9]+)", magnet)
    if not m:
        return None
    btih = m.group(1)
    if re.fullmatch(r"[A-Fa-f0-9]{40}", btih):
        return btih.lower()
    # base32（32 字符）归一成 40 位 hex：下游（_exact_infohash / 共链索引）只认 hex，
    # 原样保留会让整理与去重整条链路失配。
    if re.fullmatch(r"[A-Za-z2-7]{32}", btih):
        try:
            raw = base64.b32decode(btih.upper(), casefold=True)
            if len(raw) == 20:
                return raw.hex()
        except (ValueError, TypeError):
            pass
    return btih  # 其它形态，原样保留


def _parse_dt(s):
    if not s:
        return None
    s = str(s).strip()
    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            continue
    return None


def _company_in_title(company, nt):
    """公司名命中标题：支持多语种名与别名（WorkNite Games/沃兔奈遊戲、ノアールソフト(NOIR)）。

    两字厂牌（戯画、Key 等）过去被 >=3 的长度门槛挡掉，导致标题逐字一致的候选
    也拿不到公司分、被 short_name_requires_company 封顶到阈值以下。这里降到 2 字，
    但对两字纯英文厂牌要求词边界，避免 key 命中 monkey 之类的误配。
    """
    raw = str(company or "")
    parts: list[str] = []
    for seg in re.split(r"[/／]", raw):
        seg = seg.strip()
        if not seg:
            continue
        parts.append(seg)
        alias = re.match(r"^(.+?)[（(](.+?)[)）]$", seg)
        if alias:
            parts.extend([alias.group(1), alias.group(2)])
    for part in parts:
        p = _norm(part)
        if len(p) < 2 or p not in nt:
            continue
        if len(p) == 2 and p.isascii() and not re.search(
            r"(?<![a-z0-9])" + re.escape(p) + r"(?![a-z0-9])", nt
        ):
            continue
        return True
    return False


def _trailing_number_mismatch(gnorm, nt, match=None):
    """Whether near-identical titles end with different edition numbers.

    Example: ``光翼戦姫エクスティアコンチェルト4`` must not be matched to a
    torrent titled ``...コンチェルト3``.  The longest common block covers all
    but the final digit, so detect that the next character in the candidate is
    a different digit.
    """
    if len(gnorm) < 2 or not gnorm[-1].isdigit():
        return False
    if match is None:
        match = SequenceMatcher(None, gnorm, nt).find_longest_match(
            0, len(gnorm), 0, len(nt)
        )
    if match.a != 0 or match.size < len(gnorm) - 1:
        return False
    next_char = nt[match.b + match.size:match.b + match.size + 1]
    return bool(next_char) and next_char.isdigit() and next_char != gnorm[-1]


def _unnumbered_sequel_mismatch(gnorm, nt):
    """Reject an unnumbered base title when the candidate immediately adds a sequel number."""
    if not gnorm or gnorm[-1].isdigit():
        return False
    start = 0
    while True:
        pos = nt.find(gnorm, start)
        if pos < 0:
            return False
        next_char = nt[pos + len(gnorm):pos + len(gnorm) + 1]
        if next_char and next_char.isdigit():
            return True
        start = pos + 1


_NON_GAME_PATTERN = re.compile(
    r"(hcg|cg集|cg\.rar|cg\.zip|増刊|今日のおかず|同人誌|画集|設定資料|"
    r"サウンドトラック|サントラ|\bost\b|ドラマcd|壁紙)",
    re.IGNORECASE,
)
_SERIES_VOLUME_PATTERN = re.compile(
    r"(第[0-9一二三四五六七八九十]+[話话巻卷編编]|vol\.?\s*\d+)", re.IGNORECASE)

# 关系图护栏（2026-11-27）：只有这几种关系表示「另一部作品」，
# transplant/free 常与本体同内容，不参与判定。
_SIBLING_KINDS = frozenset(
    {"sequel", "fandisk", "remake", "bundling", "apend", "spinoff"}
)
# 版本/形态词：剥离后再比，避免「同作另一个版本」被当成兄弟作。
_EDITION_NOISE = re.compile(
    r"(パッケージ版|パッケージ|dl版|ダウンロード版|初回限定版|初回版|通常版|限定版|豪華版|"
    r"完全版|コンプリート版|hd版|リメイク版|体験版|アペンド|append|ディスク|"
    r"特典|同梱|soundtrack|サウンドトラック|\bost\b|patch|パッチ|修正|update|"
    r"ver\.?\d[\d.]*|v\d[\d.]*)",
    re.IGNORECASE,
)
# 集合包关键词：出现时说明候选是「本体 + 追加盘/特典」的打包，本体只是其中一部分。
_COLLECTION_PATTERN = re.compile(
    r"(コンプリート|アペンド|append|追加|セット|パック|\bpack\b|完全版)", re.IGNORECASE)


def _strip_edition(text):
    """去掉版本/形态词，只留核心标题。"""
    return _EDITION_NOISE.sub("", text or "")


def _route_key(text):
    return _norm(_strip_edition(text))


def _main_title(name):
    """主标题：按 〜/～/~/- 拆出的第一段（getchu 名常为「主标题 -副标题-」）。"""
    return _norm(re.split(r"[〜～~\-－]", name or "", 1)[0])


def sibling_conflict(game_name, candidate_title, siblings):
    """候选是否指向关系图里的兄弟作品（reject 护栏，2026-11-27）。

    siblings: [(kind, name), ...]，由 EGS `connection_between_lists_of_games` 预先拉好。
    返回 (是否冲突, 命中的兄弟名)。

    规则（盲测驱动）：
    1. 候选完整包含本体名 → 同作变体/整包，一律不判冲突；
    2. 剥掉「パッケージ版/DL版/特典/パッチ」等版本词后再比；
    3. 兄弟名是本体主标题的前缀或同主标题 → 同一系列主线，不判冲突
       （防「天冥のコンキスタ」把「-魔族制圧編-」的特典误杀）；
    4. 其余兄弟名（≥6 字符）出现在候选里 → 判冲突，交 reject。
    """
    body = _route_key(game_name)
    key = _route_key(candidate_title)
    if len(body) < 4 or not key:
        return False, None
    main = _main_title(game_name)
    # 本体名或本体主标题出现在候选里 → 同作变体（如 Lilitales 与 Lilitales -append disc-）。
    if body in key or (len(main) >= 4 and main in key):
        return False, None
    # 兼容旧 2 元素 [kind, name] 与新 4 元素 [kind, name, other_id, dir] 缓存项。
    for item in siblings or ():
        kind, name = item[0], item[1]
        if kind not in _SIBLING_KINDS:
            continue
        sibling = _route_key(name)
        if len(sibling) < 6 or sibling not in key:
            continue
        same_line = bool(main) and (main.startswith(sibling) or sibling.startswith(main))
        if same_line:
            rest = main[len(sibling):] if main.startswith(sibling) else sibling[len(main):]
            # 本体是兄弟的下一作（竜姫ぐーたらいふ2 vs 竜姫ぐーたらいふ）仍是不同作品，照拦。
            numbered_next = bool(rest) and rest[0].isdigit()
            if not numbered_next and not _COLLECTION_PATTERN.search(candidate_title):
                continue
        # 主标题相同但候选是「本体+追加盘」这类集合包时，本体只是其中一部分，仍判冲突。
        return True, name
    return False, None



def _risk_flags(gnorm, nt, title, cand_date, game_date):
    """标题相似但很可能不是同一作品的候选：返回风险标记，命中即压回阈值以下。"""
    flags = {}
    if _NON_GAME_PATTERN.search(title):
        flags["non_game_content"] = True
    if _SERIES_VOLUME_PATTERN.search(title) and not _SERIES_VOLUME_PATTERN.search(gnorm):
        flags["series_volume"] = True
    pub = _parse_dt(cand_date)
    rel = _parse_dt(game_date)
    if not rel and game_date and len(str(game_date)) == 7:
        rel = _parse_dt(str(game_date) + "-15")
    if pub and rel and abs((pub.date() - rel.date()).days) > 730:
        flags["date_far"] = True
    return flags


def score_candidate(game, cand):
    """game: {name, company, date, release_date}; cand: {nyaa_title, nyaa_date, ...}

    返回 (total, detail_dict)。
    """
    title = cand.get("nyaa_title") or ""
    nt = _norm(title)
    detail = {}
    total = 0.0

    gnorm = _norm(game.get("name") or "")
    if len(gnorm) >= 4 and nt:
        if gnorm in nt:
            total += 30
            detail["name_exact"] = 30
            if _unnumbered_sequel_mismatch(gnorm, nt):
                detail["edition_mismatch"] = True
        else:
            m = SequenceMatcher(None, gnorm, nt).find_longest_match(
                0, len(gnorm), 0, len(nt)
            )
            frac = m.size / len(gnorm)
            if frac >= 0.85:
                if _trailing_number_mismatch(gnorm, nt, m):
                    detail["edition_mismatch"] = True
                else:
                    total += 25
                    detail["name_partial"] = round(frac, 2)
            else:
                # 主标题拆分匹配：getchu名常为「主标题 -副标题-」，
                # nyaa标题可能只含主标题+版次名（副标题与版次名不同属正常）
                main = _norm(re.split(r"[〜～~\-－]", game.get("name") or "", 1)[0])
                if len(main) >= 10 and main in nt:
                    total += 25
                    detail["name_main"] = 25
                elif frac >= 0.6:
                    total += 12
                    detail["name_partial"] = round(frac, 2)

    if _company_in_title(game.get("company"), nt):
        total += 10
        detail["company"] = 10

    pub = _parse_dt(cand.get("nyaa_date"))
    rel = _parse_dt(game.get("release_date"))
    if not rel and game.get("date"):
        rel = _parse_dt(game["date"] + "-15")  # 无发售日时用当月中旬兜底
    if pub and rel:
        d = abs((pub.date() - rel.date()).days)
        if d <= 7:
            total += 15
            detail["date"] = f"±{d}d"
        elif d <= 30:
            total += 10
            detail["date"] = f"±{d}d"
        elif d <= 60:
            total += 5
            detail["date"] = f"±{d}d"
    else:
        ym = (game.get("date") or "").replace("-", "")
        for c in re.findall(r"\[(\d{6})\]", title):
            if ("20" + c[:2] + c[2:4]) == ym:
                total += 10
                detail["date_code"] = 10
                break

    tl = title.lower()
    if "girlcelly" in tl:
        total += 10
        detail["publisher"] = "girlcelly"
    elif "2d.g.f." in tl or "2dgf" in nt:
        total += 8
        detail["publisher"] = "2D.G.F."

    # 尾号不同（如 4 误配到 3）不能靠公司/日期/发布者分数凑到阈值。
    if detail.get("edition_mismatch"):
        total = min(total, THRESHOLD - 1)

    # 极短名称强制公司名一致：无公司佐证的候选不允许自动达到阈值
    if is_abnormally_short_name(game.get("name")) and "company" not in detail:
        total = min(total, THRESHOLD - 1)
        detail["short_name_requires_company"] = True

    # 非游戏本体（CG 集/杂志增刊/画集/OST）与系列分卷：标题相似但不是同一作品，
    # 压回阈值以下交 DSH 复核。年代差只做标记（老作补种很常见），不降分。
    flags = _risk_flags(gnorm, nt, title,
                        cand.get("nyaa_date"), game.get("release_date") or game.get("date"))
    if flags:
        detail.update(flags)
        if flags.get("non_game_content") or flags.get("series_volume"):
            total = min(total, THRESHOLD - 1)

    return round(total, 1), detail


def classify_candidate(cand):
    """给已打分的候选分三档：auto / review / reject。

    依据 2026-11-26 回测：人工判定几乎全集中在 20-40 分挡，该挡人工通过率约 80%，
    因此把「公司名 + 发售日双证据齐备」的灰区候选升为 auto，其余灰区进 review；
    明确指向别的作品（CG 集/分卷/尾号不同）的候选直接 reject，不再占用复核队列。
    """
    score = float(cand.get("score") or 0)
    detail = cand.get("score_detail") or {}
    if any(flag in detail for flag in _REJECT_FLAGS):
        return TIER_REJECT
    if score >= THRESHOLD:
        return TIER_AUTO
    if score < 20:
        return TIER_REJECT
    has_company = "company" in detail
    has_date = "date" in detail or "date_code" in detail
    if "short_name_requires_company" in detail:
        return TIER_REVIEW
    if has_company and has_date and score >= 25:
        return TIER_AUTO
    return TIER_REVIEW


def annotate_tiers(candidates):
    """就地给候选补 tier 字段（调用前需已设置 score / score_detail）。"""
    for c in candidates:
        c["tier"] = classify_candidate(c)
    return candidates


def select_best(game, candidates, threshold=THRESHOLD):
    """返回 (best, best_score, best_detail) 或 (None, max_score, None)。"""
    best = None
    best_score = -1.0
    best_detail = None
    max_score = 0.0
    for c in candidates:
        s, d = score_candidate(game, c)
        c["score"] = s
        c["score_detail"] = d
        c["tier"] = classify_candidate(c)
        max_score = max(max_score, s)
        if s > best_score:
            best, best_score, best_detail = c, s, d
    if best is not None and best_score >= threshold:
        return best, best_score, best_detail
    return None, max_score, None
