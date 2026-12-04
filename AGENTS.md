# VerbaTrail Agent Guidelines

VerbaTrail is a **local-first, single-user** adaptive IELTS language learning app (FastAPI + SQLite + React/TypeScript/Electron). Prioritize real learning experience, clean product behavior, and simple, maintainable code over audit-style defensive engineering.

## Engineering Principles

1. **Keep implementations proportional to a local single-user app.**
   - Prefer direct, readable code and straightforward SQLite/API flows.
   - **Do NOT** add distributed-system defenses by default: no lease timeouts, extra audit tables, multi-layer state machines, idempotency 409 conflict flows, or `localStorage` write-then-readback verification for ordinary features.
   - Keep only practical safeguards: input validation (Pydantic), secret/API-key hygiene, and graceful error messages when an external model call fails.

2. **No evidence hoarding or one-off verification scripts in Git.**
   - **Do NOT** commit browser screenshot dumps, JSON evidence logs, `*_ACCEPTANCE.md` phase reports, or standalone `backend/scripts/verify_*.py` scripts.
   - Put reusable automated tests in `backend/tests/` and `frontend/tests/` (and shared test helpers under `backend/tests/helpers/`, not `backend/scripts/`).
   - `backend/scripts/` is reserved for runtime or content-generation tools (e.g., `desktop_server.py`, audio/transcription tools).

3. **Product-focused docs and UI copy.**
   - Write UI text, docs, and README for learners and developers—not compliance auditors.
   - Keep limitations concise and grouped in one place; avoid repeating disclaimers across every screen or section.

4. **Refactor incrementally, never defensively.**
   - Do not start repo-wide rewrites of large existing files (e.g., `backend/app/application/learning_service.py`). Split or simplify only the slice you are actively changing.
   - When finishing a task, run relevant tests and report a concise summary of what changed—do not stop at writing a plan.

## Standard Verification Commands

```powershell
# Backend
cd backend
..\.venv\Scripts\python -m pytest -q

# Frontend
cd frontend
node --test tests/*.test.mjs tests/*.test.cjs
npm run typecheck
npm run build
```
