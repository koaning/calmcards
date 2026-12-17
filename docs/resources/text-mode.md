---
title: Text mode (typed answers)
blurb: Type or speak your answer and let a judge model check it. Optional, off by default.
---

# Text mode (typed answers)

In text mode you don't just flip the card: you type (or speak) what you think the answer is. A judge model then compares your answer with the back of the card and says **correct** or **incorrect**, with how confident it is. Recalling an answer from scratch is harder than self-grading, and the judge doesn't need an exact string match, so `paris` counts for "Paris, France".

Text mode is **optional and off by default**. It only appears once you configure a judge.

## Using it

1. On the practice page, tick **Type your answers** and start the session. The setting applies to that session and is remembered for next time, like the other practice options.
2. Each card shows an answer box (plus a microphone button if speech-to-text is enabled). Type your answer and press `Enter`, or tap the microphone to speak and tap stop to check.
3. The card flips: what you typed (or **You said**, when spoken) and the judge's verdict sit above the real answer. There are no grade buttons: the verdict grades the card.
   - **Correct** counts as **Good**. The answer shows for a moment, then the card moves on by itself.
   - **Incorrect** counts as **Again**. The card waits so the right answer can sink in; press `Enter` or `Space` (or tap **Continue**) to move on. The card comes back later in the session.
   - Think the judge got it wrong? Press `R` (or tap **I was right**) to count it as **Good** instead. That override is logged, so you can later see how often you disagree with the judge.

Leave the box empty and press `Enter` (or `Space` outside the box) to just see the answer; that skips the judge and counts as **Again**. Multiple-choice cards stay multiple choice. If the judge can't be reached, the card shows the answer with the usual four grade buttons and you grade it yourself.

## The judge: JEV

The judge is [JEV](https://arxiv.org/abs/2609.26550) from TypeSafe, a decision-only model: it returns a verdict and its probability, never a rationale. It is cheap (about $0.04 per million input tokens) and fast (around 0.15 s per verdict).

Set these in `.env` on the server (`~/calmcards/.env`), then restart the service:

| Variable | Default | Purpose |
| --- | --- | --- |
| `JUDGE_API_KEY` | unset | Your TypeSafe API key. Text mode stays hidden without it. |
| `JUDGE_MODEL` | `jev-1.14.0` | JEV version. Pin a version (not `jev-latest`) so logged verdicts stay comparable. |
| `JUDGE_BASE_URL` | `https://api.typesafe.ai` | Use `https://api.us.typesafe.ai` for US-only processing. |
| `JUDGE_TIMEOUT` | `5` | Seconds to wait for a verdict before falling back to self-grading. |
| `JUDGE_PROVIDER` | `jev` when a key is set | `fake` uses an offline string-matching judge, for demos and tests. |
| `JUDGE_LOG_PATH` | `instance/judge_log.jsonl` | Where judgements are logged. |

The judge sees the card's question side, its answer side and what you typed, as raw Markdown. Images and widgets on a card reach it as their Markdown source, so text mode works best on cards with text answers.

## Voice answers (speech-to-text)

You can pair text mode with speech-to-text so you can answer cards out loud on your phone or laptop without opening the on-screen keyboard. Configure it in `instance/config.toml` on the server (`make deploy` never overwrites `instance/`):

```toml
# instance/config.toml (API keys such as JUDGE_API_KEY still live in .env)

[judge]
provider = "jev"
model = "jev-1.14.0"

[stt]
provider = "onnx"                     # "onnx" (local CPU) | "browser" (Web Speech API)
model = "nemo-parakeet-tdt-0.6b-v3"   # covers English, Spanish and 23 other European languages
quantization = "int8"
language = "en-US"                    # default hint for "browser" and Whisper models
max_loaded_models = 2                 # bounded in-memory LRU cache per worker
threads = 2

# Optional per-tag overrides (matched in order against each card's tags):
[stt.tags.spanish]
language = "es-ES"
reverse_language = "en-US"            # when a reverse card asks in Spanish, expect English

# Swap in a different ONNX model only for tags outside Parakeet's 25 languages:
# [stt.tags.japanese]
# model = "onnx-community/whisper-small"
# language = "ja-JP"
# reverse_language = "en-US"
```

### Local private CPU models (`provider = "onnx"`)

With `provider = "onnx"`, recorded audio stays on your server: mobile `audio/webm` (Android and iOS 18.4+) and `audio/mp4` (older iOS Safari) clips are decoded in memory with PyAV and transcribed on CPU via [`onnx-asr`](https://github.com/istupakov/onnx-asr) (no GPU or PyTorch required).

Download the configured models into `instance/models/` once before restarting the service:

```bash
uv run calmcards stt pull
uv run calmcards stt status
sudo systemctl restart calmcards
```

Models are not loaded at boot or during CLI commands; instead, opening a text-mode practice session pre-warms only the models needed for the tags in that session while you read the first card. Until `calmcards stt pull` has downloaded the default model, the microphone button stays hidden.

### Browser speech recognition (`provider = "browser"`)

If you prefer zero server RAM and disk overhead, set `provider = "browser"` under `[stt]`. The browser uses its built-in `SpeechRecognition` API (which streams audio to Google on Chrome/Android or Apple on Safari) and switches `recognition.lang` per card using `[stt.tags.<tag>]`.

## The judgement log

Every verdict is appended to `instance/judge_log.jsonl` on your server, never to an external service. Each judgement is one line:

```json
{"event": "judgement", "timestamp": "2026-12-17T10:31:02+00:00", "judgement_id": "3f2a…",
 "card_id": 42, "deck": "capitals", "session_id": 7, "reverse": false,
 "front": "Capital of Australia?", "reference_answer": "Canberra", "typed_answer": "canbera",
 "model": "jev-1.14.0", "verdict": "correct", "confidence": 0.94, "latency_ms": 151.2,
 "suggested_rating": "Good", "details": {"choice": "correct", "probabilities": {…}, "usage": {…}}}
```

Once the card is graded (by the verdict, or by you with **I was right**), a second line records the grade that counted, linked by `judgement_id`:

```json
{"event": "grade", "timestamp": "…", "judgement_id": "3f2a…", "card_id": 42, "session_id": 7, "final_rating": "Good"}
```

`deck` is the session's tag filter (empty for all cards). The file is only ever appended to. To see how often you agree with the judge, join the two kinds of line, for example with `src.judge_log.read_judgements()`, which adds `final_rating`, `agrees` (did your grade point the same way as the verdict?) and `overridden` (did you press **I was right**, i.e. is the final grade different from the verdict's `suggested_rating`?) to each judgement.
