const { execFile, spawn } = require('node:child_process');
const { existsSync, lstatSync, realpathSync, statSync } = require('node:fs');
const { isAbsolute, join, normalize, relative, sep } = require('node:path');
const { createInterface } = require('node:readline');
const { app, BrowserWindow, dialog, screen, shell } = require('electron');
const { ensureDesktopBuild, output: build } = require('./build.cjs');
const { installSpeakingHandlers } = require('./speaking.cjs');

const NAME = 'VerbaTrail';
const APP_ID = 'VerbaTrail.Desktop';
const DISCOVER_SOURCE_HOSTS = new Set([
  'doi.org', 'gem-report-2023.unesco.org', 'www.oecd.org', 'www.ipcc.ch',
  'unhabitat.org', 'www.who.int', 'www.unep.org',
  'ielts.org', 'takeielts.britishcouncil.org', 'www.cambridgeenglish.org', 'www.unesco.org',
  'pmc.ncbi.nlm.nih.gov', 'arxiv.org', 'search.crossref.org', 'www.crossref.org',
]);
const frontend = join(__dirname, '..');
const project = join(frontend, '..');
const icon = join(frontend, 'public', 'brand', 'verbatrail.ico');
const launchArgs = `"${frontend}"`;

app.setName(NAME);
app.setAppUserModelId(APP_ID);

const DAILY_PORT = 18191;

function comparablePath(path) {
  const normalized = normalize(path);
  return process.platform === 'win32' ? normalized.toLowerCase() : normalized;
}

function containsPath(parent, child) {
  const path = relative(parent, child);
  return !isAbsolute(path) && path !== '..' && !path.startsWith(`..${sep}`);
}

function checkIsolatedPaths(profile, daily) {
  if (!profile || !isAbsolute(profile) || !statSync(profile, { throwIfNoEntry: false })?.isDirectory()) {
    throw new Error('隔离桌面数据目录必须是已存在的绝对路径。');
  }
  const isolated = realpathSync.native(profile);
  const actual = comparablePath(isolated);
  const usual = comparablePath(existsSync(daily) ? realpathSync.native(daily) : daily);
  if (containsPath(usual, actual) || containsPath(actual, usual)) {
    throw new Error('隔离桌面档案必须位于独立目录，不能使用日常档案或与其重叠。');
  }
  for (const suffix of ['', '-wal', '-shm', '-journal']) {
    const info = lstatSync(join(isolated, `desktop.sqlite3${suffix}`), { throwIfNoEntry: false });
    if (info && (!info.isFile() || info.nlink !== 1)) throw new Error('隔离档案的 SQLite 文件必须属于当前目录。');
  }
  const outDir = join(isolated, 'dist-desktop');
  const outputInfo = lstatSync(outDir, { throwIfNoEntry: false });
  if (outputInfo && !outputInfo.isDirectory()) throw new Error('隔离档案的构建目录不能使用链接。');
  const { dev, ino } = statSync(isolated, { bigint: true });
  return { profile: isolated, outDir, dev, ino };
}

function readDesktopConfig() {
  const requestedProfile = process.env.VERBATRAIL_DESKTOP_PROFILE_DIR;
  const port = process.env.VERBATRAIL_DESKTOP_PORT;
  const daily = app.getPath('userData');
  if (requestedProfile === undefined && port === undefined) return { port: DAILY_PORT, profile: daily, outDir: build };
  if (!port || !/^\d+$/.test(port) || Number(port) < 1024 || Number(port) > 65535 || Number(port) === DAILY_PORT) {
    throw new Error('隔离运行需要 1024–65535 范围内的独立端口。');
  }
  const paths = checkIsolatedPaths(requestedProfile, daily);
  app.setPath('userData', paths.profile);
  return { ...paths, port: Number(port), requestedProfile, daily };
}

const config = readDesktopConfig();
const origin = `http://127.0.0.1:${config.port}`;

let backend;
let window;
let quitting = false;
installSpeakingHandlers(() => window, origin, project);

function createShortcut() {
  const path = join(app.getPath('desktop'), `${NAME}.lnk`);
  const written = shell.writeShortcutLink(path, {
    target: process.execPath,
    args: launchArgs,
    cwd: frontend,
    description: NAME,
    icon,
    iconIndex: 0,
    appUserModelId: APP_ID,
  });
  if (!written) throw new Error(`无法创建快捷方式：${path}`);
  console.log(path);
}

function startBackend() {
  const backendDir = join(project, 'backend');
  const python = [
    join(project, '.venv', 'Scripts', 'python.exe'),
    join(backendDir, '.venv', 'Scripts', 'python.exe'),
  ].find(existsSync);
  if (!python) throw new Error('找不到 Python 虚拟环境。请按 Windows 快速启动指南安装后端依赖。');

  if (config.requestedProfile) {
    const current = checkIsolatedPaths(config.requestedProfile, config.daily);
    if (comparablePath(current.profile) !== comparablePath(config.profile) ||
        current.dev !== config.dev || current.ino !== config.ino) {
      throw new Error('隔离档案在构建期间已变化，后端未启动。');
    }
  }
  const database = join(config.profile, 'desktop.sqlite3').replaceAll('\\', '/');
  backend = spawn(python, ['-m', 'scripts.desktop_server', config.outDir, String(config.port)], {
    cwd: backendDir,
    windowsHide: true,
    stdio: ['pipe', 'pipe', 'pipe'],
    env: {
      ...process.env,
      APP_NAME: NAME,
      APP_ENV: 'development',
      API_V1_PREFIX: '/api/v1',
      DATABASE_URL: `sqlite:///${database}`,
      CORS_ORIGINS: origin,
      // Daily launches rely on the backend's existing opt-in setting.
      ...(config.requestedProfile && { MODEL_PROVIDER: 'fake', MODEL_API_KEY: '', ALLOW_REMOTE_MODEL_CALLS: 'false' }),
      PYTHONIOENCODING: 'utf-8',
    },
  });
  backend.stdin.on('error', () => {});

  let stderr = '';
  backend.stderr.setEncoding('utf8');
  backend.stderr.on('data', chunk => { stderr = (stderr + chunk).slice(-4000); });

  return new Promise((resolve, reject) => {
    const lines = createInterface({ input: backend.stdout });
    const timeout = setTimeout(() => reject(new Error(`本地服务启动超时。\n${stderr}`)), 30000);
    lines.on('line', line => {
      if (line === 'VERBATRAIL_DESKTOP_READY') {
        clearTimeout(timeout);
        resolve();
      }
    });
    backend.once('error', error => {
      clearTimeout(timeout);
      reject(error);
    });
    backend.once('close', code => {
      backend = null;
      clearTimeout(timeout);
      reject(new Error(`本地服务已退出（${code}）。\n${stderr}`));
      if (window && !quitting) {
        dialog.showErrorBox(NAME, `本地服务已退出（${code}）。\n${stderr}`);
        app.quit();
      }
    });
  });
}

async function openWindow() {
  await ensureDesktopBuild({ electron: true, outDir: config.outDir });
  await startBackend();
  const { width, height } = screen.getPrimaryDisplay().workAreaSize;
  window = new BrowserWindow({
    title: NAME,
    icon,
    width: Math.min(1280, width),
    height: Math.min(880, height),
    minWidth: Math.min(640, width),
    minHeight: Math.min(480, height),
    show: false,
    webPreferences: { sandbox: true, contextIsolation: true, nodeIntegration: false, preload: join(__dirname, 'preload.cjs') },
  });
  window.setMenu(null);
  window.setAppDetails({
    appId: APP_ID,
    appIconPath: icon,
    appIconIndex: 0,
    relaunchCommand: `"${process.execPath}" ${launchArgs}`,
    relaunchDisplayName: NAME,
  });
  window.on('page-title-updated', event => event.preventDefault());
  window.once('closed', () => { window = null; });
  window.webContents.on('will-navigate', (event, url) => {
    if (new URL(url).origin !== origin) event.preventDefault();
  });
  window.webContents.on('will-prevent-unload', event => {
    const choice = dialog.showMessageBoxSync(window, {
      type: 'warning',
      message: '写作仍有未同步内容或待确认的提交',
      detail: '你可以留在编辑器中保存草稿或确认提交。关闭窗口可能丢失只保存在当前窗口的内容。',
      buttons: ['留在编辑器', '仍然离开'],
      defaultId: 0,
      cancelId: 0,
    });
    if (choice === 1) event.preventDefault();
  });
  const contents = window.webContents;
  contents.setWindowOpenHandler(({ url }) => {
    const page = URL.parse(contents.getURL());
    const target = URL.parse(url);
    if (page?.origin === origin && ['/discover', '/mobile-preview'].includes(page.pathname)
        && target?.protocol === 'https:' && !target.username && !target.password && !target.port
        && DISCOVER_SOURCE_HOSTS.has(target.hostname)) {
      void shell.openExternal(target.href).catch(error => console.error('Cannot open Discover source:', error.message));
    }
    return { action: 'deny' };
  });
  window.once('ready-to-show', () => window.show());
  await window.loadURL(origin);
}

app.on('will-quit', event => {
  const child = backend;
  if (!child) return;
  event.preventDefault();
  if (quitting) return;
  quitting = true;
  const force = setTimeout(() => {
    if (process.platform === 'win32' && child.pid && child.exitCode === null && child.signalCode === null) {
      execFile('taskkill.exe', ['/PID', String(child.pid), '/T', '/F'], { windowsHide: true, timeout: 2500 }, error => {
        if (error && backend === child) child.kill();
      });
    } else {
      child.kill('SIGKILL');
    }
  }, 5000);
  const deadline = setTimeout(() => {
    backend = null;
    app.quit();
  }, 8000);
  child.once('close', () => {
    clearTimeout(force);
    clearTimeout(deadline);
    app.quit();
  });
  child.stdin?.end();
});
app.on('window-all-closed', () => app.quit());

const shortcutOnly = process.argv.includes('--create-shortcut');
if (!shortcutOnly && !app.requestSingleInstanceLock()) {
  app.quit();
} else {
  app.on('second-instance', () => {
    if (!window) return;
    if (window.isMinimized()) window.restore();
    window.focus();
  });
  app.whenReady().then(async () => {
    if (shortcutOnly) {
      createShortcut();
      app.quit();
    } else {
      await openWindow();
    }
  }).catch(error => {
    console.error(error);
    dialog.showErrorBox(NAME, error.message);
    process.exitCode = 1;
    app.quit();
  });
}
