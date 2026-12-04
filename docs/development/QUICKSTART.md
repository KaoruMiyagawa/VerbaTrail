# VerbaTrail 本地快速启动

本指南适用于 Windows 本机开发，不是生产部署方案。需要 Python 3.11+、Node.js、npm 和 Git。命令从 `D:\Projects\VerbaTrail` 仓库根目录开始。

## 安装依赖

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -r backend/requirements.txt
cd frontend
npm ci
cd ..
```

## 启动后端

在第一个 PowerShell 终端运行：

```powershell
$env:DATABASE_URL = 'sqlite:///./verbatrail-local.db'
$env:APP_NAME = 'VerbaTrail'
$env:MODEL_PROVIDER = 'fake'
$env:ALLOW_REMOTE_MODEL_CALLS = 'false'
cd backend
..\.venv\Scripts\python -m uvicorn app.main:app --host 127.0.0.1 --port 18000
```

`DATABASE_URL` 相对于 `backend/` 目录。第一次启动会运行 Alembic 迁移并导入内容包。为现有数据库建立并验证可恢复备份后再启动使用；本示例选择全新 `backend/verbatrail-local.db`，不会使用归档的 `backend/unlearnloop.db`。API 文档：`http://127.0.0.1:18000/docs`。

## 启动前端

在第二个终端运行：

```powershell
cd D:\Projects\VerbaTrail\frontend
npm run dev
```

访问 `http://127.0.0.1:15173`。结束服务时在对应终端按 Ctrl+C。`./start-verbatrail.ps1` 可在 Windows 统一启动服务；脚本只管理它自己记录且命令行/路径均匹配的进程，不接管其他服务。

如端口被占用，不要结束未知进程；选择未占用端口并同步修改 Vite 配置、`VITE_API_BASE_URL` 与后端 `CORS_ORIGINS`。

## 启动 Windows 桌面开发版

先按本页安装依赖。Electron 需要 Node.js 22.12 或更新版本，首次启动会下载 Electron 运行时。

```powershell
cd D:\Projects\VerbaTrail\frontend
npm run desktop
```

命令和桌面快捷方式都启动同一个 **VerbaTrail** 开发版。每次启动检查前端源码指纹，缺少构建或源码变更时自动更新 `dist-desktop`。Electron 随后启动 FastAPI，静态前端和 API 共用 `http://127.0.0.1:18191`。关闭窗口会停止该本地服务。桌面数据默认存放在 `%APPDATA%\VerbaTrail\desktop.sqlite3`。需要隔离调试时，可在启动前将 `VERBATRAIL_DESKTOP_PROFILE_DIR` 设为已创建的独立绝对目录。

运行 `npm run desktop:shortcut` 可创建或刷新 **VerbaTrail** 快捷方式。修改源码后，完全关闭再从快捷方式打开桌面版即可。已经打开时再次点击快捷方式会聚焦当前窗口。需要单独构建桌面前端时运行 `npm run build:desktop`。

正式图标源文件为仓库根目录的 `极简白色方形应用图标.png`。应用图标位于 `frontend/public/brand/`，网站和桌面版共用这些资源。当前桌面开发版需要本仓库、Python 环境与 Electron 依赖。仓库尚未配置 Windows 安装包。

## 数据、模型与模式

- `FakeModelProvider` 为离线模拟，不会调用真实模型；远程模型调用默认关闭。
- 前端 Demo 是演示界面；Real 使用后端 API，并不代表使用了真实大模型。
- 服务端启动会迁移配置中的数据库。旧数据库已在整合备份中另存，开发默认使用独立数据库文件。
- 不提交 `.env`、API key、学习者答案、SQLite 数据库、日志或本地环境目录。
- 项目默认监听 loopback；`learner_id` 不构成认证，当前不可当作多用户生产服务。

更多测试命令见[中文 README](../../README.md#测试与工程检查)。
