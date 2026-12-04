const assert = require('node:assert/strict');
const { EventEmitter } = require('node:events');
const fs = require('node:fs');
const { tmpdir } = require('node:os');
const { dirname, join, win32 } = require('node:path');
const { test } = require('node:test');
const vm = require('node:vm');

const source = fs.readFileSync(join(__dirname, '..', 'desktop', 'main.cjs'), 'utf8');
const daily = 'C:\\profiles\\VerbaTrail';
const isolated = 'C:\\profiles\\writing-test';
const defaultBuild = 'C:\\project\\frontend\\dist-desktop';

function launch({ profile, port, linkedFile, failStartup = false, filesystem, dailyProfile = daily, onBuild, modelEnv } = {}) {
  const app = new EventEmitter();
  const lines = new EventEmitter();
  const timers = new Map();
  const log = { quits: 0, ends: 0, errors: [], force: [], external: [] };
  let promptChoice = 0;
  const child = Object.assign(new EventEmitter(), { pid: 316, exitCode: null, signalCode: null });
  child.stdin = Object.assign(new EventEmitter(), { end: () => log.ends++ });
  child.stdout = new EventEmitter();
  child.stderr = Object.assign(new EventEmitter(), { setEncoding() {} });
  child.kill = signal => log.force.push(signal);
  Object.assign(app, {
    setName() {}, setAppUserModelId() {},
    getPath: () => dailyProfile, setPath: (name, path) => { assert.equal(name, 'userData'); log.profile = path; },
    whenReady: async () => {}, requestSingleInstanceLock: () => true,
    quit: () => log.quits++,
  });
  class Window extends EventEmitter {
    constructor() {
      super();
      log.window = this;
      this.webContents = Object.assign(new EventEmitter(), {
        getURL: () => log.pageUrl ?? log.url,
        setWindowOpenHandler: handler => { log.openWindow = handler; },
      });
    }
    setMenu() {}
    setAppDetails() {}
    async loadURL(url) { log.url = url; }
  }
  const mocked = {
    './speaking.cjs': { installSpeakingHandlers() {} },
    electron: { app, BrowserWindow: Window, shell: { openExternal: async url => log.external.push(url) },
      dialog: { showMessageBoxSync: () => promptChoice, showErrorBox: (_title, message) => log.errors.push(message) },
      screen: { getPrimaryDisplay: () => ({ workAreaSize: { width: 1000, height: 800 } }) } },
    './build.cjs': { output: defaultBuild, ensureDesktopBuild: async ({ outDir }) => {
      log.build = outDir;
      onBuild?.();
    } },
    'node:fs': filesystem ?? {
      existsSync: () => true,
      statSync: path => path.includes('missing') ? undefined : { isDirectory: () => true },
      realpathSync: { native: path => path.includes('alias') ? daily : win32.normalize(path) },
      lstatSync: path => path.endsWith(linkedFile ?? '\0') ? { isFile: () => false, isDirectory: () => false } : undefined,
    },
    'node:path': win32,
    'node:readline': { createInterface: () => lines },
    'node:child_process': {
      spawn: (_bin, args, options) => {
        log.spawn = { args, env: options.env };
        setImmediate(() => failStartup ? child.emit('error', new Error('synthetic spawn failure'))
          : lines.emit('line', 'VERBATRAIL_DESKTOP_READY'));
        return child;
      },
      execFile: (bin, args) => log.force.push([bin, ...args]),
    },
  };
  const env = { ...modelEnv };
  if (profile !== undefined) env.VERBATRAIL_DESKTOP_PROFILE_DIR = profile;
  if (port !== undefined) env.VERBATRAIL_DESKTOP_PORT = port;
  const context = {
    __dirname: 'C:\\project\\frontend\\desktop', require: name => mocked[name],
    process: { platform: 'win32', argv: ['electron'], env },
    console: { error() {}, log() {} }, URL,
    setTimeout: (fn, delay) => { timers.set(delay, fn); return delay; },
    clearTimeout: id => timers.delete(id),
  };
  const start = () => vm.runInNewContext(source, context, { filename: 'desktop/main.cjs' });
  return { start, app, child, timers, log, choose: choice => { promptChoice = choice; } };
}

async function tick() {
  for (let turn = 0; turn < 2; turn++) await new Promise(resolve => setImmediate(resolve));
}

test('ordinary launch retains the default database, port and build directory', async () => {
  const app = launch();
  app.start();
  await tick();
  assert.equal(app.log.profile, undefined);
  assert.equal(app.log.build, defaultBuild);
  assert.equal(app.log.spawn.env.DATABASE_URL, 'sqlite:///C:/profiles/VerbaTrail/desktop.sqlite3');
  assert.equal(app.log.url, 'http://127.0.0.1:18191');
});

test('Discover source links open in the system browser while other popup requests stay blocked', async () => {
  const { officialResourceGroups } = await import('../src/learn/discoverSources.ts');
  const app = launch();
  app.start();
  await tick();
  const doi = 'https://doi.org/10.1234/reading';
  assert.equal(app.log.openWindow({ url: doi }).action, 'deny');
  app.log.pageUrl = app.log.url + '/discover';
  assert.equal(app.log.openWindow({ url: doi }).action, 'deny');
  const resourceUrls = officialResourceGroups.flatMap(group => group.sites.flatMap(site => [site.url, site.home]));
  for (const url of resourceUrls) {
    assert.equal(app.log.openWindow({ url }).action, 'deny');
  }
  app.log.openWindow({ url: 'http://doi.org/10.1234/reading' });
  app.log.openWindow({ url: 'https://doi.org@example.invalid/10.1234/reading' });
  app.log.openWindow({ url: 'https://ielts.org.example.invalid/' });
  app.log.openWindow({ url: 'https://example.invalid/' });
  assert.deepEqual(app.log.external, [doi, ...resourceUrls]);
});

test('daily backend can read existing model settings and isolated launch always disables them', async () => {
  const modelEnv = { MODEL_PROVIDER: 'ollama', ALLOW_REMOTE_MODEL_CALLS: 'true' };
  const app = launch({ modelEnv });
  app.start();
  await tick();
  assert.equal(app.log.spawn.env.MODEL_PROVIDER, 'ollama');
  assert.equal(app.log.spawn.env.ALLOW_REMOTE_MODEL_CALLS, 'true');
  const isolatedApp = launch({ profile: isolated, port: '19244', modelEnv });
  isolatedApp.start();
  await tick();
  assert.equal(isolatedApp.log.spawn.env.MODEL_PROVIDER, 'fake');
  assert.equal(isolatedApp.log.spawn.env.ALLOW_REMOTE_MODEL_CALLS, 'false');
});

test('isolation accepts an independent canonical profile and loopback port', async () => {
  const app = launch({ profile: `${isolated}\\.`, port: '19244' });
  app.start();
  await tick();
  assert.equal(app.log.profile, isolated);
  assert.equal(app.log.build, `${isolated}\\dist-desktop`);
  assert.equal(app.log.spawn.env.DATABASE_URL, 'sqlite:///C:/profiles/writing-test/desktop.sqlite3');
  assert.equal(app.log.url, 'http://127.0.0.1:19244');
  assert.equal(app.log.spawn.env.ALLOW_REMOTE_MODEL_CALLS, 'false');
});

test('invalid and aliased profiles are rejected before build or backend launch', async t => {
  for (const [name, config] of [
    ['port without a profile', { port: '19244' }],
    ['profile without a port', { profile: isolated }],
    ['daily port', { profile: isolated, port: '18191' }],
    ['invalid port', { profile: isolated, port: '65536' }],
    ['daily path', { profile: daily, port: '19244' }],
    ['case variation', { profile: daily.toUpperCase(), port: '19244' }],
    ['dot alias', { profile: `${isolated}\\..\\VerbaTrail`, port: '19244' }],
    ['relative alias', { profile: '..\\VerbaTrail', port: '19244' }],
    ['junction or symlink', { profile: 'C:\\profiles\\alias', port: '19244' }],
    ['overlapping directory', { profile: `${daily}\\child`, port: '19244' }],
    ['ancestor directory', { profile: 'C:\\', port: '19244' }],
    ['nonexistent directory', { profile: 'C:\\missing', port: '19244' }],
    ['linked SQLite', { profile: isolated, port: '19244', linkedFile: 'desktop.sqlite3' }],
    ['linked output directory', { profile: isolated, port: '19244', linkedFile: 'dist-desktop' }],
  ]) {
    await t.test(name, () => {
      const app = launch(config);
      assert.throws(app.start, /隔离/);
      assert.equal(app.log.profile, undefined);
      assert.equal(app.log.build, undefined);
      assert.equal(app.log.spawn, undefined);
    });
  }
});

test('Windows realpath resolves a real junction to a mock daily profile before any launch', { skip: process.platform !== 'win32' }, t => {
  const temp = fs.realpathSync.native(tmpdir());
  const root = fs.mkdtempSync(join(temp, 'verbatrail-profile-test-'));
  t.after(() => {
    assert.equal(dirname(fs.realpathSync.native(root)), temp);
    fs.rmSync(root, { recursive: true, force: true });
  });
  const dailyProfile = join(root, 'mock-daily');
  const alias = join(root, 'junction');
  fs.mkdirSync(dailyProfile);
  fs.symlinkSync(dailyProfile, alias, 'junction');
  const app = launch({ profile: alias, port: '19244', filesystem: fs, dailyProfile });
  assert.throws(app.start, /不能使用日常档案/);
  assert.equal(app.log.build, undefined);
  assert.equal(app.log.spawn, undefined);
});

function prevented(emitter, name) {
  let prevented = false;
  emitter.emit(name, { preventDefault: () => { prevented = true; } });
  return prevented;
}

test('desktop refuses to start backend when an isolated directory or SQLite path changes during build', async t => {
  for (const change of ['junction', 'replacement directory', 'linked SQLite']) {
    await t.test(change, async () => {
      let changed = false;
      const instance = launch({
        profile: isolated, port: '19244', onBuild: () => { changed = true; },
        filesystem: {
          existsSync: () => true,
          realpathSync: { native: path => changed && change === 'junction' && path === isolated ? daily : path },
          statSync: () => ({ isDirectory: () => true, dev: 1n, ino: changed && change === 'replacement directory' ? 3n : 2n }),
          lstatSync: path => changed && change === 'linked SQLite' && path.endsWith('desktop.sqlite3')
            ? { isFile: () => false } : undefined,
        },
      });
      instance.start();
      await tick();
      assert.equal(instance.log.build, `${isolated}\\dist-desktop`);
      assert.equal(instance.log.spawn, undefined);
      assert.match(instance.log.errors[0], /隔离(?:桌面)?档案/);
    });
  }
});

test('app quit only cleans up after the user allows the window to close', async () => {
  const { start, log, app, child, choose } = launch();
  start();
  await tick();
  assert.equal(prevented(app, 'before-quit'), false);
  assert.equal(prevented(log.window.webContents, 'will-prevent-unload'), false);
  assert.equal(log.ends, 0);
  choose(1);
  assert.equal(prevented(log.window.webContents, 'will-prevent-unload'), true);
  log.window.emit('closed');
  assert.equal(prevented(app, 'will-quit'), true);
  assert.equal(prevented(app, 'will-quit'), true);
  assert.equal(log.ends, 1);
  child.emit('close', 0);
  assert.equal(log.quits, 1);
  assert.equal(prevented(app, 'will-quit'), false);
  assert.deepEqual(log.errors, []);
});

test('last window close requests app quit and a hung backend gets a bounded process-tree fallback', async () => {
  const { start, log, app, timers } = launch();
  start();
  await tick();
  log.window.emit('closed');
  app.emit('window-all-closed');
  assert.equal(log.quits, 1);
  assert.equal(prevented(app, 'will-quit'), true);
  assert.equal(log.ends, 1);
  timers.get(5000)();
  assert.deepEqual(log.force, [['taskkill.exe', '/PID', '316', '/T', '/F']]);
  timers.get(8000)();
  assert.equal(log.quits, 2);
  assert.equal(prevented(app, 'will-quit'), false);
});

test('startup failure and unexpected backend exit can both quit without a second cleanup', async t => {
  for (const failStartup of [true, false]) {
    await t.test(failStartup ? 'startup failure' : 'backend exit', async () => {
      const { start, log, app, child } = launch({ failStartup });
      start();
      await tick();
      child.emit('close', 1);
      assert.equal(log.errors.length, 1);
      assert.equal(log.quits, 1);
      assert.equal(prevented(app, 'will-quit'), false);
      assert.equal(log.ends, 0);
    });
  }
});
