/* gshelf 前端：总控（index.php）与数据（tool/egs.php）两页共用。
   页面仅展示：状态、当前任务进度、年历与只读清单；不提供启动、停止或清理入口，
   任务执行只在 CLI / DSH 侧进行。 */
(function () {
  'use strict';

  const $ = (id) => document.getElementById(id);
  const esc = (v) => String(v ?? '').replace(/[&<>"']/g, (c) => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
  }[c]));
  /* 封面图片加载失败时按 data-chain 逐级回退，全部失败则交给容器显示占位。
     必须放在顶层：window.gshelf 要导出它，数据页的事件委托也调用它。 */
  function nextCover(img) {
    let chain = [];
    try { chain = JSON.parse(img.dataset.chain || '[]'); } catch (e) { chain = []; }
    if (chain.length) {
      img.src = chain.shift();
      img.dataset.chain = JSON.stringify(chain);
      return;
    }
    const box = img.parentNode;
    img.remove();
    if (box) box.classList.add('noimg');
  }
  /* 结果状态码 → 中文标签（对应后端 egs_organize 的 detail.status） */
  const STATUS_LABEL = {
    already_ok: '已就位', renamed: '已整理', moved: '已整理', renamed_moved: '已整理',
    would_rename: '待整理', would_move: '待整理', would_rename_moved: '待整理',
    would_set_downloaded: '待补记', found_set_downloaded: '已补记',
    cross_year_confirm: '跨年待确认', month_shift_confirm: '搬月待确认',
    month_shift_rejected: '已拒绝搬动', cross_year_rejected: '已拒绝搬动',
    in_offline: '离线下载中', missing_in_115: '115 中找不到',
    not_downloaded: '未下载', wrapped_file: '已包装', would_wrap_file: '待包装',
    repaired_double_wrap: '已修复双层包装', would_repair_double_wrap: '待修复双层包装',
    conflict: '冲突', ambiguous: '无法确定', no_dn_date: '缺日期', no_link: '无磁链',
    duplicate_magnet: '磁链重复', not_submittable: '不可提交', outside_scope: '不在范围',
    shared_cid: '目录映射冲突',
    adopted_exact_torrent_name: '已认领', adopted_same_infohash: '已认领',
    error: '出错',
  };
  const STATUS_TONE = {
    '出错': 'p-err', '冲突': 'p-err', '无法确定': 'p-err', '115 中找不到': 'p-err',
    '跨年待确认': 'p-warn', '搬月待确认': 'p-warn', '缺日期': 'p-warn', '目录映射冲突': 'p-warn',
    '已整理': 'p-ok', '已就位': 'p-ok', '已补记': 'p-ok', '已认领': 'p-ok',
  };
  const scriptEl = document.querySelector('script[src*="app.js"]');
  const basePath = scriptEl
    ? new URL(scriptEl.src).pathname.replace(/\/assets\/app\.js.*$/, '')
    : '';

  async function api(action) {
    const res = await fetch(`${basePath}/tool/api.php?action=${action}`, { cache: 'no-store' });
    let data = {};
    try { data = await res.json(); } catch (e) { /* ignore */ }
    if (!res.ok || data.status === 'error') {
      const err = new Error(data.message || `请求失败 (${res.status})`);
      err.payload = data;
      throw err;
    }
    return data;
  }

  async function loadTop() {
    try {
      const ov = await api('overview');
      $('total-count').textContent = Number(ov.total).toLocaleString('zh-CN') + ' 条';
      let ok = false;
      try {
        const login = await api('115_login_status');
        ok = !!login.logged_in;
      } catch (e) {
        // 401 是「站点 SSO 未登录」，不是 115 失效，必须单独显示
        if (e.payload && String(e.payload.message || '').includes('登录')) {
          $('login-state').innerHTML = '<span class="dot bad"></span><span>站点未登录</span>';
          return ov;
        }
        ok = false;
      }
      $('login-state').innerHTML = `<span class="dot ${ok ? 'ok' : 'bad'}"></span><span>115 ${ok ? '已登录' : '未登录'}</span>`;
      return ov;
    } catch (e) {
      $('login-state').innerHTML = '<span class="dot bad"></span><span>115 状态未知</span>';
      throw e;
    }
  }

  /* ==================== 总控 ==================== */
  function initDashboard() {
    const now = new Date();
    const initialYear = Number(new URLSearchParams(location.search).get('year')) || now.getFullYear();
    $('cal-year').value = initialYear;

    let ov = null;
    let task = null;

    function renderTodo() {
      if (!ov) return;
      const setNum = (id, value) => {
        const el = $(id);
        if (el) el.textContent = Number(value || 0).toLocaleString('zh-CN');
      };
      setNum('t-review', ov.pending_review);
      setNum('t-submit', ov.pending_submit);
      setNum('t-cover', ov.cover_missing_downloaded);
      setNum('t-issues', ov.issues);
      const stamp = $('todo-updated');
      if (stamp) stamp.textContent = task && task.updated_at ? `${task.updated_at} 更新` : '';
    }

    function renderTaskResults(results) {
      const groups = new Map();
      (results || []).forEach((row, i) => {
        const type = (row.detail && row.detail.status) || row.outcome || 'other';
        if (!groups.has(type)) groups.set(type, { type, outcome: row.outcome || 'other', rows: [], i });
        groups.get(type).rows.push(row);
      });
      if (!groups.size) return '';
      const priority = { failed: 0, skipped: 1, success: 2, other: 3 };
      const badge = { failed: 'p-err', success: 'p-ok', skipped: 'p-mute' };
      return [...groups.values()]
        .sort((a, b) => (priority[a.outcome] ?? 3) - (priority[b.outcome] ?? 3) || a.i - b.i)
        .map((g) => {
          const label = STATUS_LABEL[g.type] || g.type;
          const tone = STATUS_TONE[label] || badge[g.outcome] || 'p-mute';
          return `<details class="result-group"><summary><span>${esc(label)}</span>`
            + `<span class="pill ${tone}">${g.rows.length}</span></summary>`
            + `<div class="rg-b">${g.rows.map((r) => `<div class="result-row"><strong>${esc(r.name)}</strong>：${esc(r.message)}`
              + (r.detail && r.detail.target_path ? `<div class="rr-t">${esc(r.detail.old_path || '')} → ${esc(r.detail.target_path)}</div>` : '')
              + `</div>`).join('')}</div></details>`;
        })
        .join('');
    }

    function renderTask() {
      const running = !!(task && task.running);

      const state = $('task-state');
      state.title = '';
      if (running) { state.className = 'pill p-info'; state.textContent = '运行中'; }
      else if (task && task.job_id) {
        const ok = task.outcome === 'complete' || task.outcome === 'partial' || task.outcome === 'stopped';
        state.className = `pill ${ok ? 'p-ok' : 'p-err'}`;
        state.textContent = task.message || task.outcome || '空闲';
      } else { state.className = 'pill p-mute'; state.textContent = '空闲'; }

      if (task && task.job_id) {
        const total = Number(task.total || 0), done = Number(task.done || 0);
        $('bar').style.width = total ? Math.round(done / total * 100) + '%' : '0%';
        $('k-done').textContent = done;
        $('k-total').textContent = total;
        $('k-success').textContent = Number(task.success || 0);
        $('k-failed').textContent = Number(task.failed || 0);
        $('k-skipped').textContent = Number(task.skipped || 0);
        $('k-current').textContent = task.current || '—';
        $('task-results').innerHTML = renderTaskResults(task.results);
      } else {
        $('bar').style.width = '0%';
        $('k-done').textContent = '0';
        $('k-total').textContent = '0';
        $('k-success').textContent = '0';
        $('k-failed').textContent = '0';
        $('k-skipped').textContent = '0';
        $('k-current').textContent = '—';
        $('task-results').innerHTML = '';
      }
      renderTodo();
    }

    async function poll() {
      try {
        task = await api('pipeline_status');
        renderTask();
      } catch (e) {
        const needLogin = e.payload && String(e.payload.message || '').includes('登录');
        const state = $('task-state');
        state.className = 'pill p-err';
        state.textContent = needLogin ? '站点登录已过期' : '状态读取失败';
        state.title = e.message || '';
      }
    }

    async function loadCalendar() {
      const year = Number($('cal-year').value) || new Date().getFullYear();
      try {
        const res = await api(`calendar&year=${year}`);
        const years = Array.isArray(res.years) ? res.years : [];
        const cell = (y, m) => {
          const cls = !m.has_data ? 'none' : (m.all_magnet_downloaded ? 'good' : 'warn');
          return `<td><a class="m ${cls}" href="${basePath}/tool/egs.php?year=${y}&month=${m.month}">`
            + `<span class="mn">${m.month}月</span>`
            + `<span class="mc"><span>作品 <b>${m.total}</b></span><span>磁链 <b>${m.magnet_total}</b></span><span>已下 <b>${m.magnet_downloaded}</b></span></span></a></td>`;
        };
        $('cal-body').innerHTML = years.map((y) => {
          const first = y.months.slice(0, 6).map((m) => cell(y.year, m)).join('');
          const second = y.months.slice(6).map((m) => cell(y.year, m)).join('');
          return `<tr><td class="y" rowspan="2">${y.year}</td>${first}</tr><tr>${second}</tr>`;
        }).join('') || '<tr><td colspan="7" class="empty">没有数据</td></tr>';
      } catch (e) {
        $('cal-body').innerHTML = `<tr><td colspan="7" class="empty">年历加载失败：${esc(e.message)}</td></tr>`;
      }
    }

    $('cal-year').addEventListener('change', loadCalendar);

    loadTop().then((data) => { ov = data; renderTask(); }).catch(() => {});
    loadCalendar();
    poll();
    setInterval(poll, 3000);
    setInterval(() => {
      loadTop().then((data) => { ov = data; renderTask(); }).catch(() => {});
    }, 30000);
  }

  /* ==================== 数据 ==================== */
  function initData() {
    const PAGE_SIZE = 24;
    let page = 1;
    let total = 0;
    let searchTimer = null;
    let reqSeq = 0;

    const STAGE_TEXT = { downloaded: '已下载', linked: '有磁链', none: '无资源', failed: '下载失败' };
    const BRAND_TEXT = { CIRCLE: '社团', CORPORATION: '企业' };

    function stageOf(r) {
      if (Number(r.download_failed)) return { key: 'failed', label: '下载失败' };
      if (Number(r.magnet_duplicate)) return { key: 'dup', label: '重复' };
      if (Number(r.downloaded)) return { key: 'downloaded', label: '已下载' };
      if (Number(r.submitted_115)) return { key: 'submitted', label: '已提交' };
      if (r.link) return { key: 'linked', label: '有磁链' };
      return { key: 'none', label: '无资源' };
    }

    /* 封面地址链：getchu → dlsite → dmm → 官网，按序回退（与后端 has_cover 同口径） */
    function coverChain(r) {
      const list = [];
      if (r.getchu_id) {
        const gid = String(r.getchu_id);
        list.push(`${basePath}/thumbnails/web/${gid}.webp`, `${basePath}/thumbnails/${gid}.jpg`);
      }
      if (r.dlsite_id) {
        const did = String(r.dlsite_id);
        list.push(`${basePath}/thumbnails/web/dlsite/${did}.webp`, `${basePath}/thumbnails/dlsite/${did}.jpg`);
      }
      if (r.dmm) list.push(`${basePath}/thumbnails/web/dmm/${String(r.dmm)}.webp`);
      if (r.egs_id) list.push(`${basePath}/thumbnails/web/official/${String(r.egs_id)}.webp`);
      return list;
    }

    function cardHtml(r) {
      const st = stageOf(r);
      const chain = coverChain(r);
      const sub = [];
      if (r.company) sub.push(`<span class="co">${esc(r.company)}</span>`);
      if (r.company && r.date) sub.push('<span class="sep">·</span>');
      if (r.date) sub.push(`<span class="dt">${esc(r.date)}</span>`);
      const img = chain.length
        ? `<img loading="lazy" alt="" src="${esc(chain[0])}" data-chain="${esc(JSON.stringify(chain.slice(1)))}">`
        : '';
      return `<article class="game" data-stage="${st.key}">`
        + `<div class="art${chain.length ? '' : ' noimg'}">${img}<span class="st">${st.label}</span></div>`
        + `<div class="meta"><h3 class="tt">${esc(r.name)}</h3><div class="sub">${sub.join('')}</div></div>`
        + `</article>`;
    }

    function summaryText() {
      const parts = [];
      const year = $('f-year').value, month = $('f-month').value;
      const stage = $('f-stage').value, brand = $('f-brand').value, q = $('f-q').value.trim();
      if (year) parts.push(year + ' 年');
      if (month) parts.push(month + ' 月');
      if (stage) parts.push(STAGE_TEXT[stage] || stage);
      if (brand) parts.push(BRAND_TEXT[brand] || brand);
      if (q) parts.push('“' + q + '”');
      return parts.length ? parts.join(' · ') : '全部作品';
    }

    function render(data) {
      total = Number(data.total || 0);
      const rows = data.data || [];
      const pages = Math.max(1, Math.ceil(total / PAGE_SIZE));
      $('count').textContent = `共 ${total.toLocaleString('zh-CN')} 条`;
      $('pageinfo').textContent = `第 ${page} / ${pages} 页`;
      $('prev').disabled = page <= 1;
      $('next').disabled = page >= pages;
      $('cards').innerHTML = rows.length
        ? rows.map(cardHtml).join('')
        : '<div class="empty">没有符合条件的记录</div>';
    }

    function query() {
      const params = new URLSearchParams({ page: String(page), per_page: String(PAGE_SIZE) });
      const year = $('f-year').value, month = $('f-month').value;
      const q = $('f-q').value.trim(), stage = $('f-stage').value, brand = $('f-brand').value;
      if (year) params.set('year', year);
      if (month) params.set('month', month);
      if (q) params.set('q', q);
      if (stage) params.set('stage', stage);
      if (brand) params.set('brand_kind', brand);
      return params.toString();
    }

    async function load() {
      const seq = ++reqSeq;
      if (!$('cards').querySelector('.game')) $('cards').innerHTML = '<div class="empty">加载中…</div>';
      $('summary').textContent = summaryText();
      try {
        const data = await api(`egs_games&${query()}`);
        if (seq !== reqSeq) return;
        render(data);
      } catch (e) {
        if (seq !== reqSeq) return;
        $('cards').innerHTML = `<div class="empty">加载失败：${esc(e.message)}</div>`;
        $('pageinfo').textContent = '—';
        $('prev').disabled = true;
        $('next').disabled = true;
      }
    }

    async function loadYears() {
      try {
        const res = await api('years&source=egs');
        const years = Array.isArray(res.years) ? res.years : [];
        $('f-year').innerHTML = '<option value="">全部</option>'
          + years.slice().reverse().map((y) => `<option value="${esc(y)}">${esc(y)}</option>`).join('');
      } catch (e) { /* 年份下拉不是关键路径 */ }
    }

    function setSelect(id, value) {
      const el = $(id);
      if (!value) return;
      if ([...el.options].some((o) => o.value === value)) el.value = value;
    }

    function reload() {
      clearTimeout(searchTimer);
      page = 1;
      load();
    }

    /* 封面加载失败时用捕获阶段的事件委托逐级回退，不用卡片内联事件。 */
    $('cards').addEventListener('error', (e) => {
      const img = e.target;
      if (!img || img.tagName !== 'IMG') return;
      nextCover(img);
    }, true);

    /* 点击封面或卡片打开大图；没有可用封面时不打开。 */
    $('cards').addEventListener('click', (e) => {
      const game = e.target.closest('.game');
      if (!game) return;
      const img = game.querySelector('.art img');
      if (!img) return;
      const src = img.currentSrc || img.getAttribute('src');
      if (!src) return;
      $('lb-img').src = src;
      $('lb').classList.add('on');
    });
    $('lb').addEventListener('click', (e) => {
      if (e.target === $('lb') || e.target.id === 'lb-close') $('lb').classList.remove('on');
    });
    document.addEventListener('keydown', (e) => {
      if (e.key === 'Escape') $('lb').classList.remove('on');
    });

    $('f-q').addEventListener('input', (e) => {
      if (e.isComposing) return;
      clearTimeout(searchTimer);
      searchTimer = setTimeout(() => { page = 1; load(); }, 400);
    });
    $('f-q').addEventListener('keydown', (e) => {
      if (e.key !== 'Enter' || e.isComposing) return;
      reload();
    });
    ['f-year', 'f-month', 'f-stage', 'f-brand'].forEach((id) => {
      $(id).addEventListener('change', reload);
    });
    $('f-reset').addEventListener('click', () => {
      $('f-year').value = '';
      $('f-month').value = '';
      $('f-stage').value = '';
      $('f-brand').value = '';
      $('f-q').value = '';
      reload();
    });
    $('prev').addEventListener('click', () => {
      if (page > 1) { page--; load(); window.scrollTo({ top: 0, behavior: 'smooth' }); }
    });
    $('next').addEventListener('click', () => {
      const pages = Math.max(1, Math.ceil(total / PAGE_SIZE));
      if (page < pages) { page++; load(); window.scrollTo({ top: 0, behavior: 'smooth' }); }
    });
    document.addEventListener('click', (e) => {
      const more = $('f-more');
      if (more && more.open && !more.contains(e.target)) more.open = false;
    });

    // 支持从总控年历带筛选条件跳进来（egs.php?year=2026&month=3&stage=downloaded）
    const urlParams = new URLSearchParams(location.search);
    const presetYear = urlParams.get('year') || '';
    const presetMonth = urlParams.get('month') || '';
    const presetStage = urlParams.get('stage') || '';
    setSelect('f-month', presetMonth);
    setSelect('f-stage', presetStage);
    // 年份下拉的选项由 loadYears 异步填充，必须等它渲染完再赋值。
    // 没有显式 year 参数时默认落在今年；今年没有数据时退回「全部」。
    const defaultYear = presetYear || String(new Date().getFullYear());
    loadYears().then(() => {
      const yearSel = $('f-year');
      if (defaultYear && [...yearSel.options].some((o) => o.value === defaultYear)) yearSel.value = defaultYear;
      else yearSel.value = '';
      load();
    }).catch(() => load());
    loadTop().catch(() => {});
  }

  window.gshelf = { initDashboard, initData, api, nextCover };
})();
