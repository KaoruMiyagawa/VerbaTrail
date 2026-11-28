# Speaking S2

The original VerbaTrail catalogue contains 15 Part 1 questions, six Part 2 cue cards and 18 linked Part 3 discussion questions. The three original S1 Part 1 prompts keep their identifiers and content version. Every other published prompt uses `speaking-s2-v1`. The original prompts endpoint remains available for existing callers. The Speaking workspace uses the full catalogue endpoint.

| Mode | Progression |
| --- | --- |
| Single question | Any catalogue question, with the long-turn timer for Part 2 |
| Part 1 sequential | All Part 1 questions in the chosen theme, starting with the selected question |
| Part 2 timed cue card | A 60-second preparation countdown and a recording capped at 120 seconds |
| Part 3 discussion | The three questions linked to the chosen cue card, starting with the selected question |
| Part 1–3 original mock | The theme's Part 1 questions, one timed cue card and its linked discussion questions |

The countdown starts on request and continues against its saved deadline after a restart. When preparation ends, the student starts the microphone explicitly. The student may finish recording before two minutes. The workspace stores each completed clip and its slot in one IndexedDB transaction. The current step, prompt versions and previously saved recordings reopen in the same profile. If the app closes during an unsaved recording, the current question can be recorded again.

## Evidence and teaching

Every saved answer has access to the local transcription, correction and tutoring workflow. Model setup and audio privacy use the [Speaking S1 local settings](SPEAKING_S1.md). When the model is unavailable, a student can replay the original and enter a checked transcript.

- **Part 1** looks for an opening that responds to the question and concrete support such as reasons or examples.
- **Part 2** finds wording associated with individual cue-card points and locates sequencing expressions. Keyword matches guide replay and review of coverage. Training works on developing cues or structuring a longer response. A Part 2 transfer has a new cue card and the same recording format.
- **Part 3** checks for the reasoning move requested by the question. The discussion prompts focus on comparison, causes or proposals. Training works on linking a position to a reason, identifying a trade-off, or describing conditions and consequences. A Part 3 transfer keeps the reasoning move and changes the topic.

Each stage preserves the original recording, the model transcript and the checked transcript. Comparative feedback uses observable excerpts and available acoustic evidence, with wording scoped to that particular attempt. The workflow does not score pronunciation, award an IELTS Band or infer long-term mastery.

The full catalogue and optional shared practice metadata use the existing local API. Audio and transcripts remain in the local profile and are not part of the metadata request. Mock runs are identified as original training.

## Reproduce Windows acceptance

Run `python -m scripts.verify_speaking_s2 --electron <electron.exe> --model <model-directory> --piper-voice <en_US-joe-medium.onnx> --evidence <output-directory>` from the backend directory with the S1 verification dependencies. The verifier generates original speech, supplies it through Chromium's test microphone, uses the real MediaRecorder and local transcription path, and uses an isolated Electron profile and database.
