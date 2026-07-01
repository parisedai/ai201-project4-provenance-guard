# Provenance Guard Planning

## System Narrative

A piece of text enters the system through `POST /submit` with `creator_id` and `text`. The request is normalized, assigned a `content_id`, and passed through two detection signals: a Groq-based semantic classifier and a stylometric heuristic scorer. Their outputs are combined into a single attribution score, which is converted into a confidence value and a transparency label. The submission, scores, label, and status are written to the audit log, and the API returns the decision to the caller.

If the creator disputes the decision, they submit `POST /appeal` with the `content_id` and a free-text explanation. The system records the appeal, changes the content status to `under_review`, appends the appeal to the audit log alongside the original decision, and returns a confirmation payload.

## Detection Signals

### Signal 1: Groq semantic classification

- Measures: whether the text reads like human writing or AI-generated prose when judged for semantic coherence, fluency, and genericness.
- Output: a score from `0.0` to `1.0` where `0.0` means strongly human-like and `1.0` means strongly AI-like.
- Why it helps: LLMs are good at recognizing broad discourse patterns, repetitive phrasing, and the polished but shallow tone that often shows up in generated writing.
- Blind spots: a skilled prompt edit, a lightly revised AI draft, or a human writer with formal style may all confuse this signal.

### Signal 2: Stylometric heuristic scoring

- Measures: sentence-length variance, type-token ratio, punctuation density, repeated phrase patterns, and capitalization irregularity.
- Output: a score from `0.0` to `1.0` where `0.0` means more human-like and `1.0` means more AI-like.
- Why it helps: human writing usually has more uneven rhythm, more idiosyncratic punctuation, and less uniform sentence structure than generated prose.
- Blind spots: poetry, highly edited prose, terse microfiction, and writing by non-native speakers can look artificially regular.

### Combination rule

- Final attribution score = `0.65 * groq_score + 0.35 * stylometric_score`
- Final confidence score = `max(attribution_score, 1 - attribution_score)`
- The confidence score represents how sure the system is about the chosen side, not a separate probability of AI generation.

### Stretch: Compression-based signal (added later)

- Measures: compressibility / repetitiveness via a zlib compressed size ratio.
- Output: `compression_score` in `0.0-1.0` where higher means more AI-like (more predictable).
- Combination (implemented as stretch): `attribution_score = 0.60*groq + 0.30*stylometric + 0.10*compression`.


## Uncertainty Representation

- A confidence score of `0.6` means the system has only modest support for its chosen attribution and should not present a strong claim.
- A confidence score of `0.95` means the system sees a strong pattern and can use a high-confidence label.
- The label thresholds are asymmetric because a false positive is worse than a false negative for this project.
- Thresholds:
  - High-confidence AI: `attribution_score >= 0.80` and `confidence >= 0.80`
  - High-confidence human: `attribution_score <= 0.30` and `confidence >= 0.80`
  - Otherwise: uncertain

## API Surface

### `POST /submit`

Request body:

- `creator_id`: string
- `text`: string

Response body:

- `content_id`: string
- `creator_id`: string
- `attribution`: `likely_ai` | `likely_human` | `uncertain`
- `attribution_score`: number between `0` and `1`
- `confidence`: number between `0` and `1`
- `label`: string
- `signal_scores`: object with individual signal scores
- `status`: `classified` or `under_review`

### `POST /appeal`

Request body:

- `content_id`: string
- `creator_reasoning`: string

Response body:

- `content_id`: string
- `status`: `under_review`
- `message`: confirmation text

### `GET /log`

Response body:

- `entries`: array of structured audit log rows

## Transparency Labels

The label text is stored verbatim and returned in the submission response.

### High-confidence AI

"Likely AI-generated. Confidence: high. This text shows strong signals of machine-generated writing and should be treated as AI-assisted unless reviewed otherwise."

### High-confidence human

"Likely human-written. Confidence: high. This text does not show strong signs of AI generation and should be treated as human-authored unless challenged."

### Uncertain

"Uncertain attribution. Confidence: mixed. The system cannot reliably tell whether this text was human-written or AI-generated, so readers should treat the label as provisional."

## Appeals Workflow

- Who can appeal: the creator associated with the submission, using the `content_id` returned by `POST /submit`.
- What they provide: a `creator_reasoning` field that explains why the work should be reconsidered.
- What happens on appeal:
  - the content record status changes to `under_review`
  - the original decision stays intact in storage
  - the appeal is appended to the audit log with the original decision metadata
  - the endpoint returns a confirmation response
- Reviewer view: a human reviewer should see the original text metadata, the attribution score, both signal scores, the label shown to the reader, and the creator's reasoning.

## Anticipated Edge Cases

- A poem with repeated refrains and very even line lengths may look AI-like to the stylometric signal even when it is clearly human-crafted.
- A lightly edited AI draft that adds slang, typos, or a personal anecdote may still look human enough to lower the Groq signal's certainty.
- Formal academic prose by a non-native English speaker may be scored as AI-generated because of consistent sentence structure and low punctuation variety.
- Dialogue-heavy fiction can confuse both signals because short sentences and fragmented speech are not the same thing as generated text.

## Architecture

```text
Submission flow
POST /submit
  -> normalize input and assign content_id
  -> Groq semantic signal (raw text -> ai_likelihood)
  -> stylometric signal (raw text -> ai_likelihood)
  -> weighted attribution score
  -> confidence score
  -> transparency label text
  -> structured audit log entry
  -> JSON response

Appeal flow
POST /appeal
  -> validate content_id and creator reasoning
  -> update stored content status to under_review
  -> append appeal to audit log
  -> JSON response
```

The submission flow keeps the attribution pipeline separate from the label layer so the same score can be displayed with different wording depending on confidence. The appeal flow does not reclassify content automatically; it preserves the original decision, marks the record under review, and records the creator's challenge for a human reviewer.

## AI Tool Plan

### M3: submission endpoint + first signal

- Spec sections to provide: Detection Signals, API Surface, Architecture
- Ask the AI tool for: a Flask app skeleton with `POST /submit`, plus the first Groq signal function
- Verification: call the first signal directly on a few inputs, then hit `POST /submit` and confirm the route returns `content_id`, attribution, confidence placeholder, and label placeholder

### M4: second signal + confidence scoring

- Spec sections to provide: Detection Signals, Uncertainty Representation, Architecture
- Ask the AI tool for: a stylometric signal function plus scoring logic that combines both signals into the weighted attribution score and confidence value
- Verification: test clearly human, clearly AI, and borderline inputs; confirm the scores vary meaningfully and map to the planned thresholds

### M5: production layer

- Spec sections to provide: Transparency Labels, Appeals Workflow, Architecture
- Ask the AI tool for: label generation logic and the `POST /appeal` endpoint
- Verification: confirm all three label variants are reachable, confirm the appeal updates status to `under_review`, and confirm the appeal is logged with the original decision