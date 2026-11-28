const { execFile, spawn } = require('node:child_process');
const { existsSync, statSync } = require('node:fs');
const { isAbsolute, join } = require('node:path');
const { app, ipcMain } = require('electron');

const MAX_AUDIO_BYTES = 16 * 1024 * 1024;
const REQUIRED_MODEL_FILES = ['config.json', 'model.bin', 'tokenizer.json'];

function installSpeakingHandlers(getWindow, origin, project) {
  let active = null;

  function stop(child) {
    if (child.exitCode !== null || child.signalCode !== null) return;
    if (process.platform === 'win32' && child.pid) {
      execFile('taskkill.exe', ['/PID', String(child.pid), '/T', '/F'], { windowsHide: true, timeout: 2500 }, error => {
        if (error && active === child) child.kill();
      });
    } else child.kill();
  }

  function authorize(event) {
    const contents = getWindow()?.webContents;
    if (!contents || event.sender !== contents || !event.senderFrame ||
        event.senderFrame !== contents.mainFrame || new URL(event.senderFrame.url).origin !== origin) {
      throw new Error('Speaking is only available in the trusted desktop window.');
    }
  }

  function settings() {
    const modelDir = process.env.VERBATRAIL_SPEAKING_MODEL_DIR;
    const python = process.env.VERBATRAIL_SPEAKING_PYTHON ??
      [join(project, '.venv', 'Scripts', 'python.exe'), join(project, 'backend', '.venv', 'Scripts', 'python.exe')].find(existsSync);
    if (!modelDir || !isAbsolute(modelDir) ||
        !REQUIRED_MODEL_FILES.every(file => statSync(join(modelDir, file), { throwIfNoEntry: false })?.isFile())) {
      return { available: false, reason: '尚未配置完整的本机 Whisper 模型。可回听录音并填入逐字稿。' };
    }
    if (!python || !isAbsolute(python) || !statSync(python, { throwIfNoEntry: false })?.isFile()) {
      return { available: false, reason: '本机转写需要配置可用的 Python 环境。可手动核对逐字稿。' };
    }
    return { available: true, modelDir, python };
  }

  ipcMain.handle('speaking:status', event => {
    authorize(event);
    const config = settings();
    return config.available ? { available: true } : config;
  });

  ipcMain.handle('speaking:transcribe', async (event, audio) => {
    authorize(event);
    if (!(audio instanceof ArrayBuffer) || !audio.byteLength || audio.byteLength > MAX_AUDIO_BYTES) {
      return { error: '录音为空或超过本机转写的 16 MiB 限制。' };
    }
    if (active) return { error: '已有一段录音正在转写，请稍后重试。' };
    const config = settings();
    if (!config.available) return { error: config.reason };
    const child = spawn(config.python, ['-m', 'scripts.transcribe_speaking_local', config.modelDir], {
      cwd: join(project, 'backend'),
      env: { ...process.env, HF_HUB_OFFLINE: '1', HF_HUB_DISABLE_TELEMETRY: '1', PYTHONIOENCODING: 'utf-8' },
      windowsHide: true,
      stdio: ['pipe', 'pipe', 'ignore'],
    });
    active = child;
    return await new Promise(resolve => {
      const chunks = [];
      let bytes = 0;
      let timedOut = false;
      const timer = setTimeout(() => { timedOut = true; stop(child); }, 180000);
      child.stdout.on('data', chunk => {
        bytes += chunk.length;
        if (bytes > 2 * 1024 * 1024) {
          child.stdout.destroy();
          stop(child);
        }
        else chunks.push(chunk);
      });
      child.stdin.on('error', () => {});
      child.on('error', () => {});
      child.once('close', code => {
        clearTimeout(timer);
        if (active === child) active = null;
        if (timedOut) return resolve({ error: '本机模型转写超时。录音已保留，可以重试或手动核对。' });
        if (code === 0) {
          try { return resolve(JSON.parse(Buffer.concat(chunks).toString('utf8'))); } catch { /* Invalid worker output. */ }
        }
        resolve({ error: '本机转写进程不可用，请检查 faster-whisper、模型和录音格式。可以手动核对逐字稿。' });
      });
      child.stdin.end(Buffer.from(audio));
    });
  });

  app.on('before-quit', () => { if (active) stop(active); });
}

module.exports = { installSpeakingHandlers };
