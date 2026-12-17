<?php
// gshelf 接口层：仅只读展示。任务执行只在 DSH / CLI 侧进行，
// 接口不提供启动、停止或清理入口。

function json_response($data) {
    header('Content-Type: application/json; charset=utf-8');
    echo json_encode($data, JSON_UNESCAPED_UNICODE);
    exit;
}

function as_int($value, $default = null) {
    if ($value === null || $value === '') return $default;
    if (!is_numeric($value)) return $default;
    return intval($value);
}

function run_cli($args, $entry = 'cli.py') {
    $root = realpath(__DIR__ . '/..');
    $cli = __DIR__ . '/' . $entry;

    $python = getenv('PYTHON_BIN');
    if (!$python) {
        $venv_python = $root . '/.venv/bin/python';
        $python = is_file($venv_python) ? $venv_python : 'python3';
    }

    $cmd = escapeshellcmd($python) . ' ' . escapeshellarg($cli);
    foreach ($args as $a) {
        $cmd .= ' ' . escapeshellarg($a);
    }

    $spec = [1 => ['pipe', 'w'], 2 => ['pipe', 'w']];
    $env = [];
    foreach ($_SERVER as $key => $value) {
        if (is_string($key) && is_scalar($value)) $env[$key] = strval($value);
    }
    $env['HOME'] = $root;

    $proc = proc_open($cmd, $spec, $pipes, $root, $env);
    if (!is_resource($proc)) {
        return [1, ['status' => 'error', 'message' => '无法启动Python进程']];
    }
    $out = stream_get_contents($pipes[1]);
    $err = stream_get_contents($pipes[2]);
    fclose($pipes[1]);
    fclose($pipes[2]);
    $code = proc_close($proc);

    $decoded = json_decode($out, true);
    if (is_array($decoded)) return [$code, $decoded];
    return [$code, ['status' => 'error', 'message' => 'Python返回非JSON', 'stderr' => $err]];
}

$action = isset($_GET['action']) ? $_GET['action'] : '';

require_once dirname(__DIR__, 2) . '/auth/config.php';

// 站点 SSO 登录校验：pipeline_status 内部 status(persist=True) 会在 worker
// 已死时自愈写回状态文件（属于展示读取）；115_login_status 会代服务器向
// webapi.115.com 发请求并回显 115 账号名。其余 GET 保持公开只读。
$ssoSession = sso_read_cookie(isset($_COOKIE[SSO_COOKIE]) ? (string) $_COOKIE[SSO_COOKIE] : null);
if (!is_array($ssoSession)
    && in_array($action, ['pipeline_status', '115_login_status'], true)) {
    http_response_code(401);
    json_response(['status' => 'error', 'message' => '需要登录站点后才能查看该状态']);
}

if ($action === 'overview') {
    [$code, $data] = run_cli(['egs', 'overview']);
    json_response($data);
}

if ($action === 'years') {
    [$code, $data] = run_cli(['years', '--source', ($_GET['source'] ?? '') === 'egs' ? 'egs' : 'getchu']);
    json_response($data);
}

if ($action === 'calendar') {
    $year = as_int($_GET['year'] ?? null, null);
    $args = ['calendar'];
    if ($year !== null) { $args[] = '--year'; $args[] = strval($year); }
    [$code, $data] = run_cli($args);
    json_response($data);
}

if ($action === 'egs_games') {
    $page = as_int($_GET['page'] ?? 1, 1);
    $perPage = as_int($_GET['per_page'] ?? 24, 24);
    $perPage = max(1, min(100, $perPage));
    $year = as_int($_GET['year'] ?? null, null);
    $month = as_int($_GET['month'] ?? null, null);
    $q = isset($_GET['q']) ? trim((string)$_GET['q']) : '';
    $brandKind = strtoupper(trim(strval($_GET['brand_kind'] ?? '')));
    if (!in_array($brandKind, ['CIRCLE', 'CORPORATION'], true)) $brandKind = '';
    $stage = trim(strval($_GET['stage'] ?? ''));
    if (!in_array($stage, ['downloaded', 'linked', 'none', 'failed'], true)) $stage = '';

    $args = ['egs', 'games', '--page', strval(max(1, $page)), '--per-page', strval(max(1, $perPage))];
    if ($year !== null) { $args[] = '--year'; $args[] = strval($year); }
    if ($month !== null) { $args[] = '--month'; $args[] = strval($month); }
    if ($q !== '') { $args[] = '--q'; $args[] = $q; }
    if ($brandKind !== '') { $args[] = '--brand-kind'; $args[] = $brandKind; }
    if ($stage !== '') { $args[] = '--stage'; $args[] = $stage; }

    [$code, $data] = run_cli($args);
    json_response($data);
}

if ($action === 'egs_game') {
    // 公开只读：单个作品详情（与 egs_games 一样不走 SSO）。
    $rawId = isset($_GET['egs_id']) ? trim(strval($_GET['egs_id'])) : '';
    if (!preg_match('/^[1-9][0-9]*$/', $rawId)) {
        http_response_code(404);
        json_response(['status' => 'error', 'code' => 404, 'message' => '缺少或无效的 egs_id']);
    }
    $id = intval($rawId);
    [$code, $data] = run_cli(['egs', 'detail', '--egs-id', strval($id)]);
    if (is_array($data) && ($data['status'] ?? '') === 'error') {
        http_response_code(404);
    }
    json_response($data);
}

if ($action === 'pipeline_status') {
    [$code, $data] = run_cli(['status'], 'pipeline_entry.py');
    json_response($data);
}

if ($action === '115_login_status') {
    [$code, $data] = run_cli(['115', 'login_status']);
    json_response($data);
}

http_response_code(404);
json_response(['status' => 'error', 'code' => 404, 'message' => '未知接口']);
