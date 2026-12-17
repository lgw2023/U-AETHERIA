#!/usr/bin/env node
/*
 * W12 跨工程统一控制台与开发运行中心：本机显式前台启动入口。
 * 只绑定 127.0.0.1 临时端口；无守护进程、无外网、无第三方脚本/安装/常驻。
 * 会话 cookie 与 CSRF 令牌在内存中自动管理：无需手工找 token，且不打印/不落 URL。
 */
import fs from 'node:fs';
import path from 'node:path';
import { spawn } from 'node:child_process';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { validateArtifactParent } from './w11-handlers.mjs';
import { createW12Server } from './w12-server.mjs';

const WORKBENCH_ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const REPO_ROOT = path.resolve(WORKBENCH_ROOT, '..', '..');
const SSD1_VOLUME_ROOT = '/Volumes/SSD1';
const SSD1_DEFAULT_PARENT = '/Volumes/SSD1/U-Aetheria-W12-Evidence';

const USAGE = `W12 跨工程统一控制台与开发运行中心（本机回环、前台有界、离线、仅本地建议）
用法：
  node spikes/workbench/tools/w12-center.mjs [选项]
  Finder 一键入口：双击 spikes/workbench/w12-console.command（等同于 --auto-ssd1-parent --open，前台运行，关闭终端/Ctrl+C 即停止）

选项（均显式，拒绝未知/重复/越界）：
  --artifact-parent <目录>        W11 完整默认计划的安全外部父目录（仓库外真实 SSD1 目录，或既有平台临时父目录；必须已存在且可写；前端无权修改）
  --auto-ssd1-parent              Finder 本线入口：安全校验仓库位于真实 /Volumes/SSD1 卷内后，在仓库外使用/按需创建专用目录 /Volumes/SSD1/U-Aetheria-W12-Evidence（真实目录、0700、拒绝符号链接/仓库内/其他位置）；不可与 --artifact-parent 同用
  --open                          启动成功后请求系统默认浏览器打开本次 127.0.0.1 页面（仅显式指定；自动测试请用 --dry-run，不弹浏览器）
  --dry-run                       仅预检参数与安全外部父目录/位置（不监听端口、不创建目录、不打开浏览器、不执行任务）
  --port <0|1024..65535>          本机回环 127.0.0.1 监听端口，默认 0（由系统分配临时端口，避免端口冲突）
  --max-duration-minutes <1..720> 前台服务最长运行分钟数，默认 60；到期自动停止任务/清理并退出
  --max-concurrency <1..4>        小任务并发上限，默认 2；W09 巡检与 W11 完整/恢复默认独占
  --help, -h                      显示本说明

环境约定：
  W11_TEST_EXTERNAL_PARENT / W11_EXTERNAL_PARENT 可提供与 --artifact-parent 等价的安全外部父目录（测试/既有约定）；命令行参数优先。
  未配置安全外部父目录时服务仍可启动并使用单线/W09 任务，但 W11 完整默认计划与恢复保持不可用（前端无法绕过）。

启动后：
  - 只打印不含令牌的本机回环地址（形如 http://127.0.0.1:<临时端口>/w12.html），用浏览器打开即可操作；
  - W13 实时性能监控随本服务自动启用并集成于 w12.html（仅采样显式白名单任务自有子进程树，/api/w13/* 只读；与 W12/W07 任务后 rusage 严格区分，缺测保持 null 不补零；不联网、不安装、不采样整机/任意 PID）；
  - 会话 cookie（HttpOnly/SameSite=Strict）与 CSRF 令牌自动下发/注入，不打印、不写 URL 查询、不落回执/仓库/日志；
  - 默认不运行任何任务；点击才启动预定义动作；Ctrl+C（SIGINT/SIGTERM/SIGHUP）会取消任务、终止子进程树并仅清理可核验归属的本次资源；
  - 任务记录与历史为本次进程内存态，服务重启后旧会话失效；磁盘旧证据不被覆盖/删除。

退出码：
  0   正常停止或达到最大运行时长自动退出
  1   参数/配置/外部父目录/位置安全/端口监听错误（脱敏）
  130 SIGINT 取消停止；143 SIGTERM 停止；129 SIGHUP 停止
`;

function makeSafeError(message) { const error = new Error(message); error.safeCli = true; return error; }
function fail(message) { throw makeSafeError(message); }

export function parseArgs(argv) {
  const args = { artifactParent: null, autoSsd1Parent: false, open: false, dryRun: false, port: 0, maxDurationMinutes: 60, maxConcurrency: 2, help: false };
  const seen = new Set();
  const takeValue = (i, name) => {
    if (i + 1 >= argv.length || argv[i + 1].startsWith('--')) fail(`缺少 ${name} 的参数值`);
    return argv[i + 1];
  };
  for (let i = 0; i < argv.length; i += 1) {
    const arg = argv[i];
    if (arg === '--help' || arg === '-h') { args.help = true; continue; }
    if (arg === '--open') { if (seen.has('open')) fail('--open 只能提供一次'); seen.add('open'); args.open = true; continue; }
    if (arg === '--dry-run') { if (seen.has('dryRun')) fail('--dry-run 只能提供一次'); seen.add('dryRun'); args.dryRun = true; continue; }
    if (arg === '--auto-ssd1-parent') {
      if (seen.has('autoSsd1Parent')) fail('--auto-ssd1-parent 只能提供一次');
      seen.add('autoSsd1Parent'); args.autoSsd1Parent = true; continue;
    }
    if (arg === '--artifact-parent') {
      if (seen.has('artifactParent')) fail('--artifact-parent 只能提供一次');
      seen.add('artifactParent');
      args.artifactParent = takeValue(i, '--artifact-parent');
      i += 1;
      continue;
    }
    if (arg === '--port') {
      if (seen.has('port')) fail('--port 只能提供一次');
      seen.add('port');
      const raw = takeValue(i, '--port');
      if (!/^[0-9]{1,5}$/.test(raw)) fail('--port 必须是非负整数（0 或 1024..65535）');
      const value = Number(raw);
      if (!(value === 0 || (value >= 1024 && value <= 65535))) fail('--port 仅允许 0（临时端口）或 1024..65535');
      args.port = value;
      i += 1;
      continue;
    }
    if (arg === '--max-duration-minutes') {
      if (seen.has('maxDurationMinutes')) fail('--max-duration-minutes 只能提供一次');
      seen.add('maxDurationMinutes');
      const raw = takeValue(i, '--max-duration-minutes');
      if (!/^[0-9]{1,3}$/.test(raw)) fail('--max-duration-minutes 必须是 1..720 的整数');
      const value = Number(raw);
      if (value < 1 || value > 720) fail('--max-duration-minutes 必须在 1..720 之间');
      args.maxDurationMinutes = value;
      i += 1;
      continue;
    }
    if (arg === '--max-concurrency') {
      if (seen.has('maxConcurrency')) fail('--max-concurrency 只能提供一次');
      seen.add('maxConcurrency');
      const raw = takeValue(i, '--max-concurrency');
      if (!/^[0-9]{1,2}$/.test(raw)) fail('--max-concurrency 必须是 1..4 的整数');
      const value = Number(raw);
      if (value < 1 || value > 4) fail('--max-concurrency 必须在 1..4 之间');
      args.maxConcurrency = value;
      i += 1;
      continue;
    }
    fail('包含未知参数（仅接受 --artifact-parent/--auto-ssd1-parent/--open/--dry-run/--port/--max-duration-minutes/--max-concurrency/--help）');
  }
  if (args.autoSsd1Parent && args.artifactParent !== null) fail('--auto-ssd1-parent 与 --artifact-parent 不能同时使用');
  return args;
}

export function resolveArtifactParent(args) {
  let raw = null;
  let source = null;
  if (args.artifactParent !== null) { raw = args.artifactParent; source = 'cli'; }
  else if (typeof process.env.W11_TEST_EXTERNAL_PARENT === 'string' && process.env.W11_TEST_EXTERNAL_PARENT.length > 0) { raw = process.env.W11_TEST_EXTERNAL_PARENT; source = 'env-w11-test'; }
  else if (typeof process.env.W11_EXTERNAL_PARENT === 'string' && process.env.W11_EXTERNAL_PARENT.length > 0) { raw = process.env.W11_EXTERNAL_PARENT; source = 'env-w11'; }
  if (raw === null) return { real: null, source: null };
  let real;
  try { real = validateArtifactParent(raw); } catch (error) {
    const msg = error && (error.safeMessage || error.message) ? String(error.safeMessage || error.message) : '外部证据父目录无效';
    fail('安全外部父目录配置失败：' + msg);
  }
  return { real, source };
}

/** 纯位置安全评估（供 Finder 自动 SSD1 专用外部目录与测试复用；只检查/不写盘）。 */
export function validateAutoSsd1Location(repoRoot, volumeRoot = SSD1_VOLUME_ROOT, target = SSD1_DEFAULT_PARENT) {
  if (typeof repoRoot !== 'string' || typeof volumeRoot !== 'string' || typeof target !== 'string') fail('自动 SSD1 外部目录位置参数无效');
  if (!path.isAbsolute(repoRoot) || !path.isAbsolute(volumeRoot) || !path.isAbsolute(target)) fail('自动 SSD1 外部目录位置必须为绝对路径');
  const volumeResolved = path.resolve(volumeRoot);
  const targetResolved = path.resolve(target);
  let volStat;
  try { volStat = fs.lstatSync(volumeResolved); } catch (error) { fail('自动 SSD1 位置不安全：未找到真实 SSD1 卷目录'); }
  if (volStat.isSymbolicLink() || !volStat.isDirectory()) fail('自动 SSD1 位置不安全：SSD1 卷必须是真实目录（拒绝符号链接）');
  let volumeReal;
  try { volumeReal = fs.realpathSync(volumeResolved); } catch (error) { fail('自动 SSD1 位置不安全：SSD1 卷路径无法解析'); }
  if (volumeReal !== volumeResolved) fail('自动 SSD1 位置不安全：SSD1 卷路径解析不一致（拒绝符号链接/非常规挂载）');
  let repoStat;
  try { repoStat = fs.lstatSync(path.resolve(repoRoot)); } catch (error) { fail('自动 SSD1 位置不安全：未找到仓库目录'); }
  if (repoStat.isSymbolicLink() || !repoStat.isDirectory()) fail('自动 SSD1 位置不安全：仓库根必须是真实目录（拒绝符号链接）');
  let repoReal;
  try { repoReal = fs.realpathSync(path.resolve(repoRoot)); } catch (error) { fail('自动 SSD1 位置不安全：仓库路径无法解析'); }
  if (repoReal !== path.resolve(repoRoot)) fail('自动 SSD1 位置不安全：仓库路径解析不一致（拒绝符号链接）');
  if (!repoReal.startsWith(volumeReal + path.sep)) fail('自动 SSD1 位置不安全：本线入口仅允许位于真实 /Volumes/SSD1 卷内的仓库；其他位置拒绝');
  if (path.dirname(targetResolved) !== volumeReal) fail('自动 SSD1 位置不安全：专用证据目录必须是 SSD1 卷根下的独立直接子目录');
  const baseName = path.basename(targetResolved);
  if (!/^U-Aetheria-W12-Evidence$/.test(baseName)) fail('自动 SSD1 位置不安全：专用证据目录名不在允许白名单内');
  if (targetResolved === repoReal || targetResolved.startsWith(repoReal + path.sep) || repoReal.startsWith(targetResolved + path.sep)) {
    fail('自动 SSD1 位置不安全：专用证据目录不得位于仓库内或与仓库重叠');
  }
  const workbench = path.join(repoReal, 'spikes', 'workbench');
  if (targetResolved === workbench || targetResolved.startsWith(workbench + path.sep)) fail('自动 SSD1 位置不安全：专用证据目录不得位于工作台内');
  let targetExists = false;
  try {
    const tst = fs.lstatSync(targetResolved);
    targetExists = true;
    if (tst.isSymbolicLink() || !tst.isDirectory()) fail('自动 SSD1 位置不安全：专用证据目录已存在但不是真实目录（拒绝符号链接）');
    const treal = fs.realpathSync(targetResolved);
    if (treal !== targetResolved) fail('自动 SSD1 位置不安全：专用证据目录解析不一致（拒绝链接跳转）');
  } catch (error) {
    if (error && error.safeCli) throw error;
    if (error && error.code !== 'ENOENT') fail('自动 SSD1 位置不安全：专用证据目录不可访问');
  }
  return { repoReal, volumeReal, targetResolved, targetExists };
}

/** 解析/按需安全创建 SSD1 仓库外专用证据目录；dryRun 不创建、不写盘。 */
export function resolveAutoSsd1Parent(options = {}) {
  const dryRun = options.dryRun === true;
  const repoRoot = options.repoRoot === undefined ? REPO_ROOT : options.repoRoot;
  const volumeRoot = options.volumeRoot === undefined ? SSD1_VOLUME_ROOT : options.volumeRoot;
  const target = options.target === undefined ? SSD1_DEFAULT_PARENT : options.target;
  const loc = validateAutoSsd1Location(repoRoot, volumeRoot, target);
  if (!loc.targetExists) {
    if (dryRun) {
      // 预检只验证位置安全；不探测/不写盘、不创建目录，真正启动时再在真实目录下安全创建并校验可写。
      return { real: null, source: 'auto-ssd1', dryRun: true, planned: true, created: false, exists: false };
    }
    try { fs.mkdirSync(loc.targetResolved, { mode: 0o700 }); } catch (error) { fail('无法安全创建专用外部证据目录（已脱敏，未输出路径）'); }
    let st;
    try { st = fs.lstatSync(loc.targetResolved); } catch (error) { fail('专用外部证据目录创建后不可访问（已脱敏）'); }
    if (st.isSymbolicLink() || !st.isDirectory()) fail('专用外部证据目录创建结果不安全（拒绝符号链接/非目录）');
    try { fs.chmodSync(loc.targetResolved, 0o700); } catch (error) { /* 权限仍由后续校验 */ }
    let real;
    try { real = validateArtifactParent(loc.targetResolved); } catch (error) {
      const msg = error && (error.safeMessage || error.message) ? String(error.safeMessage || error.message) : '外部证据父目录校验失败';
      fail('自动 SSD1 专用外部证据目录校验失败：' + msg);
    }
    if (real !== loc.targetResolved) fail('自动 SSD1 专用外部证据目录解析不一致（拒绝链接跳转）');
    return { real, source: 'auto-ssd1', dryRun: false, planned: false, created: true, exists: true };
  }
  let real;
  try { real = validateArtifactParent(loc.targetResolved); } catch (error) {
    const msg = error && (error.safeMessage || error.message) ? String(error.safeMessage || error.message) : '外部证据父目录校验失败';
    fail('自动 SSD1 专用外部证据目录校验失败：' + msg);
  }
  if (real !== loc.targetResolved) fail('自动 SSD1 专用外部证据目录解析不一致（拒绝链接跳转）');
  return { real, source: 'auto-ssd1', dryRun, planned: false, created: false, exists: true };
}

export function buildBrowserOpenCommand(url) {
  if (typeof url !== 'string' || !/^http:\/\/127\.0\.0\.1:[0-9]{1,5}\/w12\.html$/.test(url)) return null;
  if (process.platform === 'darwin' && fs.existsSync('/usr/bin/open')) return { command: '/usr/bin/open', args: [url] };
  if (process.platform === 'linux' && fs.existsSync('/usr/bin/xdg-open')) return { command: '/usr/bin/xdg-open', args: [url] };
  return null;
}

function openDefaultBrowser(url) {
  const spec = buildBrowserOpenCommand(url);
  if (!spec) return false;
  try {
    const child = spawn(spec.command, spec.args, { stdio: 'ignore', detached: true });
    child.on('error', () => { /* 浏览器打开失败不影响前台服务，提示手动打开 */ });
    child.unref();
    return true;
  } catch (error) { return false; }
}

async function main() {
  const args = parseArgs(process.argv.slice(2));
  if (args.help) { process.stdout.write(USAGE); return 0; }
  let parent;
  if (args.autoSsd1Parent) {
    try { parent = resolveAutoSsd1Parent({ dryRun: args.dryRun }); } catch (error) {
      const msg = error && error.safeCli ? error.message : '自动 SSD1 位置安全校验失败（已脱敏）';
      fail('自动 SSD1 专用外部目录安全校验失败：' + msg);
    }
  } else {
    parent = resolveArtifactParent(args);
  }
  if (args.dryRun) {
    const parentText = args.autoSsd1Parent
      ? (parent.exists ? '自动 SSD1 仓库外专用目录已存在且安全（路径不打印，复用；dry-run 不写盘）' : '自动 SSD1 仓库外专用目录位置安全校验通过（dry-run 不创建目录、不写盘、路径不打印）')
      : (parent.real ? '安全外部父目录校验通过（' + (parent.source === 'cli' ? '命令行参数' : '环境约定') + '，路径不打印）' : '未配置安全外部父目录（W11 完整计划/恢复将保持不可用）');
    process.stdout.write('W12 dry-run（预检）：参数与安全外部父目录校验通过；未监听端口、未创建目录、未打开浏览器、未执行任务\n');
    process.stdout.write('  ' + parentText + '\n');
    process.stdout.write('  浏览器自动打开：' + (args.open ? '已指定 --open，但 dry-run 已跳过（自动测试/预检不弹窗）' : '未请求（默认不打开）') + '\n');
    return 0;
  }
  let server;
  try {
    server = await createW12Server({
      port: args.port,
      artifactParentReal: parent.real,
      maxConcurrency: args.maxConcurrency,
      maxDurationMs: args.maxDurationMinutes * 60 * 1000,
      onAutoShutdown: () => {
        process.stdout.write('W12 达到最大运行时长（' + args.maxDurationMinutes + ' 分钟），已取消任务、仅清理可核验归属资源并退出\n');
        process.exit(0);
      },
      onShutdown: () => { /* CLI 负责最终退出码与简短提示 */ }
    });
    const info = await server.start();
    const parentLabel = args.autoSsd1Parent
      ? '已配置（自动 SSD1 仓库外专用目录' + (parent.created ? '，本次安全创建 0700' : '，复用已有真实目录') + '；路径不打印；前端无权修改）'
      : (parent.real ? '已配置（' + (parent.source === 'cli' ? '命令行参数' : '环境约定') + '，路径不打印；前端无权修改）' : '未配置（W11 完整计划/恢复不可用；请用 --artifact-parent 或 W11_TEST_EXTERNAL_PARENT 重新启动）');
    process.stdout.write('W12 本机回环控制台已启动（前台有界，无守护进程/无外网）：\n');
    process.stdout.write('  打开地址：' + info.url + '\n');
    process.stdout.write('  回环范围：127.0.0.1 本机临时端口；仅本机可访问；会话自动管理（不打印令牌）\n');
    process.stdout.write('  运行限制：最大时长 ' + args.maxDurationMinutes + ' 分钟；小任务并发上限 ' + args.maxConcurrency + '；W09/W11 完整/恢复独占；默认不执行任务\n');
    process.stdout.write('  W11 完整计划安全外部父目录：' + parentLabel + '\n');
    if (args.open) {
      const opened = openDefaultBrowser(info.url);
      process.stdout.write('  默认浏览器：' + (opened ? '已请求打开本次 127.0.0.1 页面（如未弹出请手动复制上方地址；自动测试请使用 --dry-run）' : '未找到可用系统打开方式，请手动打开上方地址') + '\n');
    }
    process.stdout.write('  W13 实时监控：已随本服务启用（仅自有子进程树；实时序列与任务后 rusage 分开；V/T/D 未接入不伪造；/api/w13/* 只读）\n');
    process.stdout.write('  按 Ctrl+C 或关闭终端退出；任务记录为本次进程内存态，磁盘旧证据保留\n');
    let stopping = false;
    const onSignal = (signal) => {
      if (stopping) return;
      stopping = true;
      const reason = signal === 'SIGINT' ? 'sigint' : (signal === 'SIGTERM' ? 'sigterm' : 'sighup');
      process.stdout.write('W12 收到 ' + signal + '，正在取消任务并仅清理可核验归属资源（不扫描删除其他同前缀临时目录）...\n');
      server.shutdown(reason).then(() => {
        process.stdout.write('W12 已停止（会话失效；旧证据保留在磁盘）\n');
        process.exit(signal === 'SIGINT' ? 130 : (signal === 'SIGTERM' ? 143 : 129));
      }).catch(() => { process.exit(1); });
    };
    process.on('SIGINT', () => onSignal('SIGINT'));
    process.on('SIGTERM', () => onSignal('SIGTERM'));
    process.on('SIGHUP', () => onSignal('SIGHUP'));
    return null;
  } catch (error) {
    let msg;
    if (error && error.safeCli) msg = error.message;
    else if (error && typeof error.code === 'string' && /^[A-Z0-9_]{1,40}$/.test(error.code)) msg = '启动/监听失败（已脱敏，错误码 ' + error.code + '）';
    else msg = '启动失败（已脱敏，未输出路径/令牌）';
    process.stderr.write('W12 启动失败：' + msg + '\n');
    if (server) { try { await server.shutdown('startup-error'); } catch (e) { /* 已清理 */ } }
    return 1;
  }
}

const isDirectRun = process.argv[1] && pathToFileURL(path.resolve(process.argv[1])).href === import.meta.url;
if (isDirectRun) {
  main().then((code) => {
    if (typeof code === 'number') process.exitCode = code;
  }).catch((error) => {
    process.stderr.write('W12 启动失败：' + (error && error.safeCli ? error.message : '操作未完成（已脱敏）') + '\n');
    process.exitCode = 1;
  });
}
