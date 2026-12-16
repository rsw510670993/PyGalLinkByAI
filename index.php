<?php
require_once dirname(__DIR__) . '/auth/config.php';
if (!is_array(sso_read_cookie(isset($_COOKIE[SSO_COOKIE]) ? (string) $_COOKIE[SSO_COOKIE] : null))) {
    header('Location: /login?next=' . rawurlencode((string) ($_SERVER['REQUEST_URI'] ?? '/gshelf/')), true, 302);
    exit;
}
?>
<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<title>总控 · gshelf</title>
<link rel="stylesheet" href="assets/app.css?v=<?= rawurlencode((string) filemtime(__DIR__ . '/assets/app.css')) ?>">
</head>
<body>
<?php require __DIR__ . '/includes/header.php'; ?>
<main>
  <div class="grid">

    <section class="card" aria-label="待办">
      <div class="card-h">待办 <span class="muted small" id="todo-updated" style="font-weight:400"></span></div>
      <div class="card-b">
        <div class="todo-grid">
          <div class="todo-item"><b id="t-review">0</b><span>待审候选</span></div>
          <div class="todo-item"><b id="t-submit">0</b><span>待提交</span></div>
          <div class="todo-item"><b id="t-cover">0</b><span>缺封面</span></div>
          <div class="todo-item"><b id="t-issues">0</b><span>整理待办</span></div>
        </div>
      </div>
    </section>

    <section class="card" aria-label="当前任务">
      <div class="card-h">当前任务 <span class="pill p-mute" id="task-state">空闲</span></div>
      <div class="card-b">
        <div class="bar"><i id="bar" style="width:0%"></i></div>
        <div class="task-hero" style="margin-top:14px">
          <div class="task-num"><b id="k-done">0</b><span>/ <span id="k-total">0</span></span></div>
          <div class="task-metrics">
            <div><span>成功</span><b class="num" id="k-success">0</b></div>
            <div><span>失败</span><b class="num" id="k-failed">0</b></div>
            <div><span>跳过</span><b class="num" id="k-skipped">0</b></div>
          </div>
        </div>
        <div class="task-cur"><span>当前</span> <b id="k-current">—</b></div>
        <div id="task-results" style="margin-top:14px"></div>
      </div>
    </section>

    <section class="card" aria-label="年历">
      <div class="card-h">年历
        <input id="cal-year" class="inp num" type="number" min="1980" max="3000" aria-label="年份" style="width:96px;margin-left:auto">
      </div>
      <div class="card-b" style="padding:0 18px 0">
        <div class="table-wrap">
        <table class="cal">
          <thead>
            <tr><th rowspan="2">年份</th><th>1月</th><th>2月</th><th>3月</th><th>4月</th><th>5月</th><th>6月</th></tr>
            <tr><th>7月</th><th>8月</th><th>9月</th><th>10月</th><th>11月</th><th>12月</th></tr>
          </thead>
          <tbody id="cal-body"><tr><td colspan="7" class="empty">加载中…</td></tr></tbody>
        </table>
        </div>
      </div>
      <div class="legend"><span><i style="background:var(--ok-soft)"></i>下载齐</span><span><i style="background:var(--warn-soft)"></i>有缺口</span><span><i style="background:var(--surface-2)"></i>无数据</span></div>
    </section>

  </div>
</main>
<script src="assets/app.js?v=<?= rawurlencode((string) filemtime(__DIR__ . '/assets/app.js')) ?>"></script>
<script>gshelf.initDashboard();</script>
</body>
</html>
