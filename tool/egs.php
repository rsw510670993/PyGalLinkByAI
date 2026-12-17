<?php
require_once dirname(__DIR__, 2) . '/auth/config.php';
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
<title>数据 · gshelf</title>
<link rel="stylesheet" href="../assets/app.css?v=<?= rawurlencode((string) filemtime(__DIR__ . '/../assets/app.css')) ?>">
</head>
<body class="data-page">
<?php require dirname(__DIR__) . '/includes/header.php'; ?>
<main>
  <div class="filters">
    <label class="search">
      <span class="sr-only">搜索</span>
      <input id="f-q" type="search" placeholder="搜索游戏名 / 公司 / 假名" autocomplete="off" enterkeyhint="search">
    </label>
    <details class="more" id="f-more">
      <summary>筛选</summary>
      <div class="fp">
        <label><span>年份</span><select id="f-year"><option value="">全部</option></select></label>
        <label><span>月份</span>
          <select id="f-month">
            <option value="">全部</option>
            <?php for ($m = 1; $m <= 12; $m++): ?><option value="<?= $m ?>"><?= $m ?> 月</option><?php endfor; ?>
          </select>
        </label>
        <label><span>阶段</span>
          <select id="f-stage">
            <option value="">全部</option>
            <option value="downloaded">已下载</option>
            <option value="linked">有磁链</option>
            <option value="none">无资源</option>
            <option value="failed">下载失败</option>
          </select>
        </label>
        <label><span>公司类型</span>
          <select id="f-brand">
            <option value="">全部</option>
            <option value="CIRCLE">社团</option>
            <option value="CORPORATION">企业</option>
          </select>
        </label>
        <button type="button" class="reset" id="f-reset">重置筛选</button>
      </div>
    </details>
  </div>
  <div class="toolbar">
    <div class="tb-left">
      <div class="mnav" id="mnav" hidden>
        <button type="button" id="m-prev" aria-label="上一月" title="上一月（←）">‹</button>
        <span id="m-now"></span>
        <button type="button" id="m-next" aria-label="下一月" title="下一月（→）">›</button>
      </div>
      <span class="sum" id="summary">…</span>
    </div>
    <span class="num" id="count"></span>
  </div>
  <div class="cards" id="cards"><div class="empty">加载中…</div></div>
  <nav class="pager" aria-label="分页">
    <button id="prev" type="button" disabled>上一页</button>
    <span id="pageinfo">—</span>
    <button id="next" type="button" disabled>下一页</button>
  </nav>
</main>
<div class="gmodal" id="gmodal" role="dialog" aria-modal="true" aria-labelledby="gm-title" hidden></div>
<div class="lb" id="lb" role="dialog" aria-modal="true" aria-label="封面预览">
  <button class="lb-close" id="lb-close" type="button" aria-label="关闭">×</button>
  <img id="lb-img" alt="">
</div>
<script src="../assets/app.js?v=<?= rawurlencode((string) filemtime(__DIR__ . '/../assets/app.js')) ?>"></script>
<script>gshelf.initData();</script>
</body>
</html>
