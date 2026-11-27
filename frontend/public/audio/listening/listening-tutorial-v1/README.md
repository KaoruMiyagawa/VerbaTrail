# Listening L1 audio provenance

The twelve recordings use [original VerbaTrail scripts](../../../../../backend/app/content/listening_tutorial.py). Four recordings accompany targeted practice, and eight recordings provide two separate transfer scenarios per skill. The original workshop recording is referenced by time range and retains its [existing provenance](../README.md).

Piper 1.8.0 generated the speech offline using the pinned `en_US-joe-medium` voice. The model card identifies Joe's recordings and the `rdh` base recordings as CC0. The project ships the generated speech only. [Pinned model card](https://huggingface.co/rhasspy/piper-voices/blob/2f358b6a560e3a913ebf509b2f3344f20b367f94/en/en_US/joe/medium/MODEL_CARD) · [Piper reuse guidance](https://github.com/OHF-Voice/piper1-gpl/blob/main/docs/COMMERCIAL_USE.md) · [CC0 1.0](https://creativecommons.org/publicdomain/zero/1.0/)

The [generation script](../../../../../backend/scripts/generate_listening_tutorial_audio.py) checks both input hashes and runs Piper with FFmpeg/libmp3lame. The published mono MP3 files use 48 kbps. Durations are measured before MP3 encoding. Synthesis can vary between runs, so preserve these versioned files when reproducing the process.

| File | Duration | SHA-256 |
| --- | ---: | --- |
| practice-detail.mp3 | 6.07 s | `d91d4c17f8df9673495e01ed73f16386b3d8f60da2128708deff34cd9ddd3c07` |
| practice-paraphrase.mp3 | 6.27 s | `7216352b04620ea916ce267fd3c04d08cce75a05bdfcc454428f36c06c71990c` |
| practice-distractor.mp3 | 8.53 s | `7e18aaff675537b5382f1b2a80464f5f908662895fa71856d545355bb895e273` |
| practice-qualifier.mp3 | 7.70 s | `08042b481fb33b8590e81edce5ab92eee6b49644f8db915d1b661b839eaf7ec8` |
| transfer-detail-parcel.mp3 | 8.50 s | `dd71bbff054f9ebeb62e23da649b870192fe029a99a760aa5be2ca7a58702c61` |
| transfer-detail-canoe.mp3 | 6.85 s | `4747eb95cf16add6c339f28589036b2bcd569f28277618d39411d15e7cd8a378` |
| transfer-paraphrase-bike.mp3 | 7.65 s | `ce00c90f47d9dcb5f8c02cf3c5b1128d91b42953cce1bd67efb09aebaecd621a` |
| transfer-paraphrase-pantry.mp3 | 7.78 s | `cdb622da459d2ffc5f33f2de8b7fc3e8c0a90edc3cae55978557c41587471e57` |
| transfer-distractor-museum.mp3 | 9.37 s | `6a78371c45710190a3ef5b4d6ec73c63c38275f117682fc764f362ac3a47c368` |
| transfer-distractor-boat.mp3 | 8.31 s | `8d64109e7328c9b1c2a5e658b18251c7c6c55da3905d60f74a5b93fe28153420` |
| transfer-qualifier-pool.mp3 | 8.59 s | `2e73094a69307a0981c3d372cf0b824c02695dd49abe6100b9d20ab0e8f54835` |
| transfer-qualifier-cinema.mp3 | 8.78 s | `61bb930237df9769fef215bd7a1a8f6878c7fe128dead60f962946ed18b7051a` |
