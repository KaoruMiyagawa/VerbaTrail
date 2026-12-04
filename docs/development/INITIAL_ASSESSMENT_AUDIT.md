# Initial assessment V1: implementation audit

Status: design audit only. No assessment flow or scoring is implemented by this document.

- Baseline `3342299c8422511aa71e0acc5cf69251c80c9458`; Alembic current revision `0009_speaking_practice`.
- The Learner Model projects existing `LearningSession`, `Attempt`, `WritingDraft`, `WritingRevision`, and `SpeakingPractice` records. Preserve these as evidence sources and check Reading validity through `evidence_status`.
- Listening session GET and submit currently locate sessions by ID without checking `learner_id`. A new assessment endpoint must scope all reads and writes to its learner. The current development learner ID convention is not authentication; it cannot establish user identity or guarantee access control in a multi-user deployment.
- Writing derives one session ID from task version and learner. A new independent sample and reassessment need distinct task snapshots and sessions while preserving the immutable revision mechanism; reusing the old session would mislabel prior practice.
- Speaking accepts a fixed prompt version and fixed prompt IDs. New assessment prompts need versioned support while retaining audio only in browser IndexedDB and linking the resulting metadata, not copying recordings.
- Assessment task completion must be derived from an owned, valid referenced record, not merely a client-submitted completion flag. Failed objective answers are observations, not positive capability evidence. A short assessment cannot establish an IELTS band or overall level.
- Retakes must record exposure to earlier task versions. Reusing a previously seen task is a repeat measurement, not fresh independent evidence.
- Before exposure in the API, objective questions must omit answer keys, explanations and answer-bearing snapshots. Pin content, audio and scoring versions to each attempt.
- Use isolated SQLite, separate browser profiles and separate ports for acceptance; do not use the formal database. Cover recovery, idempotent retry, skip, retake, cross-learner references, evidence invalidation and both themes/mobile.
