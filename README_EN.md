# VerbaTrail

**A Mobile-First Adaptive IELTS Learning App — Learn on Your Own Trail.**

[简体中文](README.md)

---

## Overview

VerbaTrail is a **mobile-first, local-first** adaptive language learning system focused on **IELTS (Academic & General Training)**.

Built around touch-friendly phone workflows with a bottom 5-tab bar and responsive layout—while also running in desktop browsers and Electron—it connects **Reading, Listening, Speaking, and Writing** in one evidence-driven loop:

> **Four-Skill Baseline Assessment → Evidence Diagnosis (Error DNA) → Targeted Drills → Unseen Transfer → Cross-Skill Spaced Review**

## Mobile-First UX & Dual Themes

- **5-Tab Bottom Navigation:** `Home` · `Discover` · `Agent Study` · `Review` · `Profile` designed for one-thumb mobile study.
- **390px Touch Adaptation:** Segmented controls, disclosure drawers, long-passage scrolling, timestamped audio replay, and local voice recording.
- **Dual Themes:** Instant toggle between **Premium Academic** (light) and **Noir & Champagne** (dark gold).

## Interface Preview

<table>
  <tr>
    <td><img src="docs/assets/home-premium.png" alt="Premium Academic theme" width="100%"><br><sub>Premium Academic · Home</sub></td>
    <td><img src="docs/assets/home-noir.png" alt="Noir & Champagne theme" width="100%"><br><sub>Noir & Champagne · Home</sub></td>
  </tr>
  <tr>
    <td colspan="2"><img src="docs/assets/academic-reading-premium.png" alt="Academic Reading workspace" width="100%"><br><sub>Academic Reading · Practice & Diagnosis Workspace</sub></td>
  </tr>
</table>

## Core Features

| Module | Capabilities |
| --- | --- |
| **Home & Study Check-In** | Dynamic daily study center, streak check-in calendar, Academic/GT exam goal settings, and one-tap resume. |
| **Reading** | Original Academic & GT passages covering **TFNG** and **Matching Headings**, with item-level explanations, Error DNA diagnosis, drills, and transfer. |
| **Listening** | Multi-scenario original audio across five question types, timestamped clip replay, follow-up drills, and transfer. |
| **Writing** | Covers **Academic Task 1 chart writing** and **Task 2 essays**, with live word count, autosave, span-grounded semantic diagnosis, version diffing, and transfer. |
| **Speaking** | Original Part 1–3 catalogue with timed cue cards, sequential follow-ups, local recording/playback, local transcription, and five-dimension tutoring. |
| **Agent Study Center** | Autonomous next-step selection (A1) and dynamic personalized plans (A2) tailored to recent performance and available time. |
| **Discover** | Bilingual topic search, authoritative prep sources, and deduplicated DOI literature browsing. |
| **Cross-Skill Memory & Review** | Unified error memory across all four skills with spaced retention scheduling (`[1, 3, 7, 14]` days). |

## Zero-Config Three-Tier AI

| Mode | How It Works | API Key Needed? |
| --- | --- | --- |
| **Managed Mode (Default)** | Proxies through `gateway/` (Cloudflare Workers) keeping the real API key server-side with anonymous device ID + IP daily quotas | **No** |
| **Offline Rules (Fallback)** | Automatically falls back to built-in local rules when offline, unconfigured, or quota-limited | **No** |
| **Advanced BYOK (Collapsed)** | Hidden in the Settings Advanced drawer; supports DeepSeek, OpenAI-compatible APIs, or local Ollama with Windows DPAPI encryption | Optional |

## Quick Start (Windows)

Requirements: **Python 3.11+**, **Node.js 20+**, and **Git**.

```powershell
# 1. Install dependencies
python -m venv .venv
.\.venv\Scripts\python -m pip install -r backend/requirements.txt
cd frontend && npm ci && cd ..

# 2. One-command Web launch (stop with -Stop)
.\start-verbatrail.ps1

# Or launch Electron Desktop app
cd frontend && npm run desktop
```

## Testing

```powershell
# Backend tests
cd backend && ..\.venv\Scripts\python -m pytest

# Frontend tests, typecheck & build
cd frontend && node --test tests/*.test.mjs tests/*.test.cjs && npm run typecheck && npm run build
```

## Scope & License

- **Deployment:** Local-first single-user application backed by SQLite (no multi-tenant auth or cloud sync).
- **Scope & License:** Focused on IELTS training workflows rather than official band prediction; All Rights Reserved.
