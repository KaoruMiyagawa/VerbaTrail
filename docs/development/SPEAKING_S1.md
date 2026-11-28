# Speaking S1

Speaking S1 records an original answer, a rehearsal on the same question, and a separate answer on an unfamiliar transfer topic. The speaking workspace keeps recordings, original model output, reviewed transcripts and the teaching state in its local IndexedDB profile. The shared Practice API still accepts only the existing formal recording metadata.

## Configure the local transcriber

Desktop configuration uses `VERBATRAIL_SPEAKING_MODEL_DIR` for an absolute CTranslate2 model directory. The directory must contain `config.json`, `model.bin` and `tokenizer.json`. Optionally set `VERBATRAIL_SPEAKING_PYTHON` to the absolute path of a Python executable with the optional Speaking dependency installed. The default is the project's Windows Python environment. Restart the desktop app after changing these settings.

For example, from the project root in PowerShell, download the model files during setup and launch the app in the same shell.

```powershell
& .\.venv\Scripts\python.exe -m pip install faster-whisper==1.2.1 av==16.0.1
$modelDir = Join-Path $env:LOCALAPPDATA 'VerbaTrailModels\faster-whisper-tiny.en'
& .\.venv\Scripts\python.exe -c "import sys; from faster_whisper.utils import download_model; download_model('tiny.en', output_dir=sys.argv[1])" $modelDir
$env:VERBATRAIL_SPEAKING_MODEL_DIR = $modelDir
npm --prefix frontend run desktop
```

The service runs faster-whisper 1.2.1 in CPU INT8 mode. Transcription starts when the student chooses **本机转写**. The desktop preload sends the recording to the trusted main process using Electron IPC. The Python worker decodes in memory and loads the installed model in offline mode. No HTTP upload endpoint is involved. In browsers and in unconfigured desktop profiles, students can replay the recording and supply a manual transcript. [faster-whisper](https://github.com/SYSTRAN/faster-whisper) · [Tiny English model](https://huggingface.co/Systran/faster-whisper-tiny.en)

## Evidence and history

Each model segment includes start and end times and a confidence label. Low-confidence labels come from decoder scores and low-probability words. Detected speech gaps longer than the recognition coverage threshold are listed as unrecognized intervals. Acoustic pause evidence uses the silence between two detected spans of speech, with a reporting threshold of 0.65 seconds. These estimates support replay and review.

Students review wording before it feeds the coaching rules. Recognition-related probe responses reopen the transcript for correction. The original audio and raw model text stay available alongside the corrected text. The rules display quotes and observations for response openings, reasons and examples, connective language, a limited set of language patterns, checked repetition, and detectable pauses. Findings are scoped to the available evidence. The workflow does not assign pronunciation quality, an IELTS Band, or long-term mastery.

The independent question uses a new topic and the selected training focus. The application saves that question before recording and compares the same observable cues across the original answer, rehearsal, and transfer answer. Topics already present in the profile's teaching history are excluded from subsequent assignments. Deleting an original local recording removes its associated local teaching and recordings. The existing shared-history action manages the separate metadata record.

## Reproduce desktop verification

Run `python -m scripts.verify_speaking_s1 --electron <electron.exe> --model <model-directory> --piper-voice <en_US-joe-medium.onnx>` from the backend directory with Playwright, Piper 1.8.0, and FFmpeg installed. The verifier checks the pinned Piper model and configuration hashes, makes three original speech fixtures, and feeds them through Chromium's test microphone to the normal MediaRecorder path. It uses a temporary profile, SQLite database and loopback port for the full practice and the model-unavailable check.
