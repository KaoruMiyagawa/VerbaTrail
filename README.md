# VerbaTrail

**移动端优先的自适应雅思学习应用 —— 让语言学习真正因人而异。**

[English](README_EN.md)

---

## 项目简介

VerbaTrail 是一款**移动端优先（Mobile-First）、本地优先（Local-First）**的自适应语言学习系统，首个落地场景聚焦 **IELTS（Academic / General Training）** 备考。

围绕手机端高频碎片化学习设计了底部五栏触控导航与响应式界面，同时支持桌面浏览器与 Electron 桌面端，把 **听、说、读、写** 四科串联进同一套证据驱动的学习闭环：

> **四科基线评估 → 原文证据诊断（Error DNA）→ 专项训练 → 独立新题迁移 → 跨技能错题记忆与间隔复习**

## 移动端体验与双主题

- **底部五栏触控导航**：`首页` · `Discover` · `Agent 学习` · `复习` · `档案`，单手即可完成刷题、打卡、查错因与安排计划。
- **390px 手机端交互适配**：内置分段切换、折叠抽屉、长文阅读、听力锚点回听与本地录音回放。
- **双视觉主题**：内置 **深海蓝暖纸白（Premium Academic）** 与 **曜黑香槟金（Noir & Champagne）**，一键切换。

## 界面预览

<table>
  <tr>
    <td><img src="docs/assets/home-premium.png" alt="Premium Academic 暖纸白主题" width="100%"><br><sub>Premium Academic（暖纸白）· 首页</sub></td>
    <td><img src="docs/assets/home-noir.png" alt="Noir & Champagne 曜黑金主题" width="100%"><br><sub>Noir & Champagne（曜黑金）· 首页</sub></td>
  </tr>
  <tr>
    <td colspan="2"><img src="docs/assets/academic-reading-premium.png" alt="Academic Reading 练习工作台" width="100%"><br><sub>Academic Reading · 练习与诊断工作台</sub></td>
  </tr>
</table>

## 核心功能

| 模块 | 核心能力 |
| --- | --- |
| **首页与每日打卡** | 动态每日学习中心、连续学习打卡日历（跨月/跨年与本地日界线）、目标考试设置与一键续学。 |
| **Reading 阅读** | 原创 Academic / GT 文章，覆盖 **TFNG** 与 **Matching Headings**；支持逐题解析、Error DNA 错因定位、专项训练与新题迁移。 |
| **Listening 听力** | 多场景原创音频与五种题型，支持音频时间戳回听、错题追问、专项精听与独立迁移。 |
| **Writing 写作** | 覆盖 **Academic Task 1 图表写作** 与 **Task 2 议论文**；支持实时字数统计、草稿自动保存、基于原文片段证据的语义诊断、版本 Diff 对比与新题迁移。 |
| **Speaking 口语** | 原创 Part 1–3 题库，支持计时主题卡、连续追问、浏览器本地录音回放、本机语音转写与五维表达辅导。 |
| **Agent 学习中心** | 自适应学习决策（A1）与动态个性化计划（A2），结合四科表现与可用时长推荐下一步任务。 |
| **Discover 探索** | 支持中英文主题检索、权威备考来源聚合与真实 DOI 文献浏览。 |
| **跨技能记忆与复习** | 统一沉淀四科错题记忆，按 `[1, 3, 7, 14]` 天等间隔调度复习与留存验证。 |

## 三层无感 AI 接入（普通用户零配置）

| 模式 | 工作方式 | 是否需要配置 Key |
| --- | --- | --- |
| **内置智能模式（默认）** | 通过 `gateway/` 云端薄网关（Cloudflare Workers）中转，真实密钥仅存云端环境变量，按匿名设备 ID + IP 限额防刷 | **不需要** |
| **纯离线规则模式（兜底）** | 断网、未部署网关或当日额度用完时自动降级为本地规则引擎，刷题、打卡与复习照常运行 | **不需要** |
| **高级自定义模式（折叠）** | 隐藏在设置页底部高级抽屉中，支持自带 DeepSeek / OpenAI 兼容 Key 或本地 Ollama，Windows 下用 DPAPI 加密存储 | 按需填写 |

## 快速开始（Windows）

环境要求：**Python 3.11+**、**Node.js 20+**、**Git**。

```powershell
# 1. 安装依赖
python -m venv .venv
.\.venv\Scripts\python -m pip install -r backend/requirements.txt
cd frontend && npm ci && cd ..

# 2. 一键启动 Web 版（停止加 -Stop）
.\start-verbatrail.ps1

# 或启动 Electron 桌面端
cd frontend && npm run desktop
```

## 测试验证

```powershell
# 后端测试
cd backend && ..\.venv\Scripts\python -m pytest

# 前端测试、类型检查与构建
cd frontend && node --test tests/*.test.mjs tests/*.test.cjs && npm run typecheck && npm run build
```

## 当前边界

- **部署形态**：本地优先的单用户学习应用（SQLite 存储，不含多租户账号与云端同步）。
- **范围与许可**：聚焦 IELTS 备考训练闭环，不提供官方分数预测；暂未声明开源许可证（All Rights Reserved）。
