# Provenance Guard

Provenance Guard is a lightweight backend service that classifies short text submissions as likely AI-generated, likely human-written, or uncertain using a multi-signal pipeline. It returns a confidence score and a human-facing transparency label, provides an appeals workflow, rate limiting, and a structured audit log.

Repository contents

- `app.py` - Flask app exposing `/submit`, `/appeal`, `/log`, and `/content/<id>` endpoints
- `detection.py` - detection signals and scoring pipeline (Groq semantic + stylometric heuristics)
- `storage.py` - SQLite storage + audit log helpers
- `planning.md` - project spec, architecture diagram, label text, and AI tool plan
- `requirements.txt` - Python dependencies

See the planning document for the initial spec: [planning.md](planning.md)

## Quick start

1. Create a virtualenv and activate it (example):

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

2. Set `GROQ_API_KEY` in a `.env` file if you want Groq-based semantic classification; otherwise the system uses a conservative fallback heuristic.

3. Run the server:

```bash
python app.py
```

The server listens on `http://127.0.0.1:5000` by default.

## API

- `POST /submit` — submit text to classify
	- body: `{ "creator_id": "<id>", "text": "..." }`
	- returns: `content_id`, `attribution`, `attribution_score`, `confidence`, `label`, `signal_scores`, `status`

- `POST /appeal` — submit an appeal
	- body: `{ "content_id": "<id>", "creator_reasoning": "..." }`
	- returns: confirmation and status `under_review`

- `GET /log` — view recent structured audit log entries

- `GET /content/<content_id>` — view stored record for a submission

## Transparency Label Variants (verbatim)

- High-confidence AI:

	"Likely AI-generated. Confidence: high. This text shows strong signals of machine-generated writing and should be treated as AI-assisted unless reviewed otherwise."

- High-confidence human:

	"Likely human-written. Confidence: high. This text does not show strong signs of AI generation and should be treated as human-authored unless challenged."

- Uncertain:

	"Uncertain attribution. Confidence: mixed. The system cannot reliably tell whether this text was human-written or AI-generated, so readers should treat the label as provisional."

## Architecture (submission & appeal flow)

Submission flow (simplified):

1. `POST /submit` receives `{creator_id, text}` and assigns a `content_id`.
2. The text is scored by two independent signals:
	 - Groq semantic classifier (LLM) — captures overall semantic/fluency/genericness patterns.
	 - Stylometric heuristics — measures sentence-length variance, type-token ratio, punctuation density, repetition.
3. Signals return scores in `[0.0, 1.0]` (higher == more AI-like). A weighted combination produces the attribution score:

	 `attribution_score = 0.65 * groq_score + 0.35 * stylometric_score`

4. `confidence = max(attribution_score, 1 - attribution_score)` and labels are chosen by thresholds (see planning.md).
5. Results are saved to SQLite and a structured audit log entry is appended.
6. Response is returned with `content_id`, `label`, and scores.

Appeal flow:

1. Creator calls `POST /appeal` with `content_id` and `creator_reasoning`.
2. The system updates the record's status to `under_review` and appends the appeal details to the audit log alongside the original decision.

## Detection signals — what they measure and limitations

- Groq semantic classification
	- Measures: semantic fluency, repetition, and other discourse-level patterns.
	- Output: `groq` score in `[0,1]` (1 → AI-like).
	- Blind spots: lightly edited AI drafts; formal human prose.

- Stylometric heuristics
	- Measures: sentence-length variance, type-token ratio, punctuation density, repetition.
	- Output: `stylometric` score in `[0,1]` (1 → AI-like).
	- Blind spots: poetry, dense academic writing, short-form content (tweets), and non-native author styles.

- Compression-based predictability (stretch)
	- Measures: compressed/original size ratio as a proxy for repetitiveness and predictability.
	- Output: `compression` score in `[0,1]` (1 → AI-like).
	- Blind spots: very short texts and binary-like inputs where compression is unstable.

## Confidence scoring & thresholds

- Attribution score (0–1) combines signals: `0.65*groq + 0.35*stylometric`.
- Confidence is `max(attribution, 1 - attribution)`, representing certainty about the chosen side.
- Threshold mapping (from `planning.md`):
	- `>= 0.80` and `confidence >= 0.80` → high-confidence AI (`likely_ai`)
	- `<= 0.30` and `confidence >= 0.80` → high-confidence human (`likely_human`)
	- otherwise → `uncertain`

This asymmetric design reduces false positives (labeling humans as AI) by requiring stronger evidence to call something AI-generated.

## Audit log

All submissions and appeals are recorded in a structured SQLite-backed audit log. Each entry includes timestamp, event type, content_id, creator_id, and a JSON payload with attribution, scores, and status.

Sample `GET /log` output (truncated to 3 recent entries):

```json
{
	"entries": [
		{
			"id": 13,
			"event_type": "submission",
			"content_id": "e35aac82-...",
			"creator_id": "ratelimit-test",
			"attribution": "uncertain",
			"attribution_score": 0.2556,
			"confidence": 0.7444,
			"signal_scores": { "groq": 0.2228, "stylometric": 0.3164 },
			"status": "classified",
			"text": "Rate limit test submission"
		},
		{
			"id": 3,
			"event_type": "appeal",
			"content_id": "f37f0b1d-...",
			"creator_id": "test-user-1",
			"status": "under_review",
			"original_decision": { "attribution": "uncertain", "attribution_score": 0.4224 }
		},
		{
			"id": 1,
			"event_type": "submission",
			"content_id": "f37f0b1d-...",
			"creator_id": "test-user-1",
			"attribution": "uncertain",
			"attribution_score": 0.4224
		}
	]
}
```

## Rate limiting

The `POST /submit` endpoint is protected by Flask-Limiter with the following limits (chosen to reflect realistic writer behavior while discouraging abuse):

- `10 per minute; 100 per day` per IP address.

Rationale: typical content creators submit infrequently (minutes to hours between submissions). A rate limit of 10/min protects against automated flooding while still allowing reasonable manual testing and iterative edits.

Evidence: running 12 rapid submissions returned these HTTP status codes (first 10 succeeded, last 2 were rate-limited):

```
200
200
200
200
200
200
200
200
200
200
429
429
```

You can reproduce this locally with:

```bash
for i in $(seq 1 12); do
	curl -s -o /dev/null -w "%{http_code}\n" -X POST http://127.0.0.1:5000/submit \
		-H "Content-Type: application/json" \
		-d '{"text": "Rate limit test submission", "creator_id": "ratelimit-test"}'
done
```

## Known limitations

- Poetry and short-form dialogue: short, highly regular lines or repeated refrains can mimic AI-like stylometric patterns and may increase false positives.
- Lightly edited AI drafts: human edits that mainly change surface tokens (add slang, contractions) can flip the stylometric signal while leaving semantic signals ambiguous.

## Spec reflection & AI usage

- Spec helped: Writing `planning.md` forced explicit thresholds and a combination rule, which made the scoring implementation straightforward and testable.
- Divergence: The Groq call uses a conservative fallback when `GROQ_API_KEY` is not present; the spec allowed an LLM-first approach but implementation favors local resiliency.

AI usage (two examples):

1. I prompted an AI to generate the Flask skeleton and route stubs from the `planning.md` detection and API specs; I reviewed and adjusted the returned code, particularly error handling and storage calls.
2. I directed the AI to propose stylometric heuristics; the generated heuristics influenced the `stylometric_score` function, which I then tuned based on test inputs.

## What I implemented

- `POST /submit` — accepts submissions, runs both signals, returns `content_id`, `attribution`, `attribution_score`, `confidence`, `label`, `signal_scores`, and `status`.
- `POST /appeal` — accepts `content_id` and `creator_reasoning`, marks content `under_review`, and logs the appeal with original metadata.
- `GET /log` — returns recent structured audit log entries (JSON) for grading and review.
- Rate limiting with Flask-Limiter (10/minute; 100/day).

## Next steps and stretch ideas

- Ensemble detection: add additional signals (e.g., compression-based detectability, perplexity features) and a learned calibration step.
- Provenance certificate: implement a creator verification flow and a special label for verified creators.
- Analytics dashboard: a simple frontend that queries `/log` and shows appeal rates and detection distributions.

If you want, I can now:

- add unit tests and a small test harness, or
- implement a stretch feature (pick one), or
- help craft the short portfolio walkthrough script and commands you can use to record the video.

CI and tests

- A minimal `pytest` test suite lives in `tests/test_api.py`. Run it locally with:

```bash
PYTHONPATH=$(pwd) pytest -q
```

- A GitHub Actions workflow `/.github/workflows/ci.yml` runs these tests on push/PR.

