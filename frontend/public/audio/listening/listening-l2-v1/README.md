# Listening L2 audio and scoring

All 13 recordings use [original VerbaTrail scripts](../../../../../backend/app/content/listening_l2.py). The five main recordings contain 24 scored questions. The eight short recordings are independent transfer tasks and appear only within wrong-answer tutoring.

| Main recording | Format | Piper voices |
| --- | --- | --- |
| `saturday-repair-market.mp3` | Neighbours planning a market visit | LJ Speech and Joe |
| `cycle-service-booking.mp3` | Telephone booking at a deliberate pace | Cori and Joe |
| `campus-rain-garden.mp3` | Two classmates allocating work at a faster pace | LJ Speech and Cori |
| `harbour-community-centre.mp3` | Deliberately paced public welcome tour | Joe |
| `urban-night-temperatures.mp3` | Academic mini-lecture | Cori |

## Provenance

Piper 1.8.0 synthesized the recordings offline at 22,050 Hz. FFmpeg 9.0.2 with libmp3lame encoded the files as mono 64 kbps MP3. VerbaTrail ships the audio files. The Piper engine and voice models are separate tools used to produce them. The pinned voice revision is `2f358b6a560e3a913ebf509b2f3344f20b367f94`.

- **Joe, US English.** The model card documents CC0 Joe recordings and the CC0 `rdh` base. [Pinned Joe model card](https://huggingface.co/rhasspy/piper-voices/blob/2f358b6a560e3a913ebf509b2f3344f20b367f94/en/en_US/joe/medium/MODEL_CARD) · [CC0 1.0](https://creativecommons.org/publicdomain/zero/1.0/)
- **LJ Speech, US English.** The model was trained from scratch on public-domain recordings by Linda Johnson, aligned and annotated by Keith Ito. [Pinned LJ Speech model card](https://huggingface.co/rhasspy/piper-voices/blob/2f358b6a560e3a913ebf509b2f3344f20b367f94/en/en_US/ljspeech/medium/MODEL_CARD) · [LJ Speech dataset](https://keithito.com/LJ-Speech-Dataset/)
- **Cori, UK English.** The Cori Samuel voice and its `hifi_tts_92` base use reader 92 recordings from the Hi-Fi TTS dataset, credited to NVIDIA Corporation under CC BY 4.0. VerbaTrail uses the voice to synthesize new scripts at adjusted speaking rates. [Pinned Cori model card](https://huggingface.co/rhasspy/piper-voices/blob/2f358b6a560e3a913ebf509b2f3344f20b367f94/en/en_GB/cori/medium/MODEL_CARD) · [Hi-Fi TTS dataset](https://www.openslr.org/109/) · [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)

The [audio generation script](../../../../../backend/scripts/generate_listening_l2_audio.py) verifies each voice model and configuration by SHA-256. The [published manifest](../../../../../backend/app/content/listening_l2_audio.py) records each MP3's SHA-256, duration and evidence timestamps. Synthesis can vary between runs. Keep the existing audio and content definitions when adding revised versions so old attempts and tutoring can still use their original recordings.

## Formal scoring

Each scored question is worth one point. Multiple-choice option labels and matching selections must correspond to listed options.

| Question format | Rule |
| --- | --- |
| Single choice | One listed option. Only the correct option earns the point. |
| Multiple choice | Select exactly the stated number of distinct options. The complete correct set earns the point regardless of selection order. |
| Table completion | One answer per blank. Apply the blank's word limit and accepted forms. |
| Sentence completion | One answer per blank, using the same normalization and word-limit rules as table completion. |
| Information matching | Select one listed option per person or place. Each match is scored separately. |

Fill answers ignore case, repeated whitespace and a terminal period. The evaluator normalizes Unicode width, common dash and apostrophe forms, and conventional punctuation in times such as `9:30 a.m.`. A hyphenated word, contraction, or numerical time such as `9:30` counts as one unit. The rubric lists allowable variants such as `blue tag`, `half past nine`, `sketch-map`, and `cafe`. Extra words beyond the stated limit make an answer incorrect.

For a supported wrong answer, tutoring uses the matching audio range and a question about the evidence, then reuses L1's targeted listening and records a separate transfer answer. Previously assigned transfer items remain reserved for that learner. Fill answers linked to a known competing detail can use this route. Over-limit answers and fill errors without a known competing detail show an explicit explanation and the original replay controls.
