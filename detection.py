import json
import math
import os
import re
import statistics
import string
from dataclasses import dataclass

from groq import Groq


LABEL_HIGH_AI = (
    "Likely AI-generated. Confidence: high. This text shows strong signals of "
    "machine-generated writing and should be treated as AI-assisted unless reviewed otherwise."
)

LABEL_HIGH_HUMAN = (
    "Likely human-written. Confidence: high. This text does not show strong signs of AI "
    "generation and should be treated as human-authored unless challenged."
)

LABEL_UNCERTAIN = (
    "Uncertain attribution. Confidence: mixed. The system cannot reliably tell whether this "
    "text was human-written or AI-generated, so readers should treat the label as provisional."
)

SENTENCE_SPLIT = re.compile(r"[.!?]+")
TOKEN_PATTERN = re.compile(r"[A-Za-z0-9']+")


def clamp(value: float, lower: float = 0.0, upper: float = 1.0) -> float:
    return max(lower, min(upper, value))


def tokenize(text: str) -> list[str]:
    return TOKEN_PATTERN.findall(text.lower())


def split_sentences(text: str) -> list[str]:
    sentences = [segment.strip() for segment in SENTENCE_SPLIT.split(text) if segment.strip()]
    return sentences or ([text.strip()] if text.strip() else [])


def semantic_fallback_score(text: str) -> tuple[float, dict]:
    lowered = text.lower()
    generic_phrases = [
        "it is important to note",
        "furthermore",
        "moreover",
        "in conclusion",
        "overall",
        "on the other hand",
        "various sectors",
        "responsible deployment",
        "ethical implications",
        "transformative",
        "crucial",
    ]
    hedges = ["may", "might", "could", "often", "generally", "typically", "tends", "appears"]
    transitions = ["however", "therefore", "thus", "meanwhile", "additionally", "furthermore"]

    phrase_hits = sum(1 for phrase in generic_phrases if phrase in lowered)
    hedge_hits = sum(len(re.findall(rf"\b{re.escape(term)}\b", lowered)) for term in hedges)
    transition_hits = sum(len(re.findall(rf"\b{re.escape(term)}\b", lowered)) for term in transitions)

    tokens = tokenize(text)
    total_tokens = len(tokens) or 1
    unique_tokens = len(set(tokens))
    generic_ratio = clamp((phrase_hits * 0.22 + hedge_hits * 0.05 + transition_hits * 0.04), 0.0, 1.0)
    lexical_evenness = clamp(1.0 - abs((unique_tokens / total_tokens) - 0.58) / 0.58, 0.0, 1.0)
    sentence_count = max(len(split_sentences(text)), 1)
    sentence_balance = clamp(1.0 - abs(sentence_count - 4) / 10.0, 0.0, 1.0)

    score = clamp(0.5 * generic_ratio + 0.3 * lexical_evenness + 0.2 * sentence_balance, 0.0, 1.0)
    details = {
        "source": "fallback",
        "phrase_hits": phrase_hits,
        "hedge_hits": hedge_hits,
        "transition_hits": transition_hits,
        "generic_ratio": round(generic_ratio, 4),
        "lexical_evenness": round(lexical_evenness, 4),
        "sentence_balance": round(sentence_balance, 4),
    }
    return round(score, 4), details


def _extract_json_payload(text: str) -> dict:
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", text, re.DOTALL)
        if match:
            return json.loads(match.group(0))
        raise


def groq_semantic_score(text: str) -> tuple[float, dict]:
    api_key = os.getenv("GROQ_API_KEY")
    if not api_key:
        score, details = semantic_fallback_score(text)
        details["source"] = "fallback-no-key"
        return score, details

    client = Groq(api_key=api_key)
    prompt = (
        "Classify the following creative writing sample for AI generation likelihood. "
        "Return JSON only with keys: ai_likelihood (number 0-1), confidence_note (string), "
        "and evidence (array of short strings). Higher ai_likelihood means more AI-like. "
        "Be conservative and reflect uncertainty honestly.\n\n"
        f"TEXT:\n{text}"
    )

    try:
        completion = client.chat.completions.create(
            model="llama-3.3-70b-versatile",
            temperature=0,
            messages=[
                {
                    "role": "system",
                    "content": (
                        "You are a careful content provenance classifier. "
                        "Return valid JSON and no extra text."
                    ),
                },
                {"role": "user", "content": prompt},
            ],
            response_format={"type": "json_object"},
        )
        payload = completion.choices[0].message.content or "{}"
        data = _extract_json_payload(payload)
        score = clamp(float(data.get("ai_likelihood", 0.5)))
        details = {
            "source": "groq",
            "confidence_note": str(data.get("confidence_note", "")),
            "evidence": data.get("evidence", []),
        }
        return round(score, 4), details
    except Exception as exc:  # pragma: no cover - external API failure path
        score, details = semantic_fallback_score(text)
        details["source"] = "fallback-error"
        details["error"] = str(exc)
        return score, details


def stylometric_score(text: str) -> tuple[float, dict]:
    cleaned = text.strip()
    tokens = tokenize(cleaned)
    total_tokens = len(tokens)
    token_count = total_tokens or 1
    unique_tokens = len(set(tokens))
    sentences = split_sentences(cleaned)
    sentence_lengths = [len(tokenize(sentence)) for sentence in sentences] or [0]
    avg_sentence_length = sum(sentence_lengths) / len(sentence_lengths)
    variance = statistics.pvariance(sentence_lengths) if len(sentence_lengths) > 1 else 0.0
    punctuation_count = sum(1 for character in cleaned if character in string.punctuation)
    punctuation_density = punctuation_count / max(len(cleaned), 1)
    repetition_ratio = 1.0 - (unique_tokens / token_count)
    contraction_count = sum(1 for token in tokens if "'" in token)

    length_score = clamp((avg_sentence_length - 8.0) / 24.0)
    regularity_score = clamp(1.0 - variance / 50.0)
    vocabulary_evenness = clamp(1.0 - abs((unique_tokens / token_count) - 0.55) / 0.55)
    punctuation_score = clamp(punctuation_density / 0.08)
    repetition_score = clamp(repetition_ratio / 0.35)
    contraction_penalty = clamp(contraction_count / max(total_tokens, 1))

    score = clamp(
        0.30 * length_score
        + 0.28 * regularity_score
        + 0.20 * vocabulary_evenness
        + 0.12 * punctuation_score
        + 0.08 * repetition_score
        - 0.05 * contraction_penalty,
    )

    details = {
        "avg_sentence_length": round(avg_sentence_length, 4),
        "sentence_variance": round(variance, 4),
        "type_token_ratio": round(unique_tokens / token_count, 4),
        "punctuation_density": round(punctuation_density, 4),
        "repetition_ratio": round(repetition_ratio, 4),
        "contraction_count": contraction_count,
    }
    return round(score, 4), details


def compression_signal(text: str) -> tuple[float, dict]:
    """
    Simple compression-based signal: compress the text and measure compressed/original size ratio.
    More repetitive / predictable text compresses more (lower ratio). We map ratio to 0-1
    where higher means more AI-like (more predictable -> higher score).
    """
    try:
        import zlib

        raw = text.encode("utf-8")
        if not raw:
            return 0.0, {"ratio": 1.0}
        compressed = zlib.compress(raw)
        ratio = len(compressed) / len(raw)
        # map ratio: lower ratio -> more predictable -> more AI-like
        # invert and clamp
        score = clamp(1.0 - (ratio - 0.2) / 0.8)
        details = {"ratio": round(ratio, 4)}
        return round(score, 4), details
    except Exception as exc:
        return 0.5, {"error": str(exc)}


def combine_scores(groq_score: float, stylometric: float) -> float:
    # Default two-signal weighting retained for backward compatibility
    return round(clamp(0.65 * groq_score + 0.35 * stylometric), 4)


def confidence_from_score(attribution_score: float) -> float:
    if attribution_score >= 0.5:
        confidence = attribution_score
    else:
        confidence = 1.0 - attribution_score
    return round(clamp(confidence), 4)


def decide_label(attribution_score: float) -> tuple[str, str]:
    confidence = confidence_from_score(attribution_score)
    if attribution_score >= 0.80 and confidence >= 0.80:
        return "likely_ai", LABEL_HIGH_AI
    if attribution_score <= 0.30 and confidence >= 0.80:
        return "likely_human", LABEL_HIGH_HUMAN
    return "uncertain", LABEL_UNCERTAIN


def classify_text(text: str) -> dict:
    groq_score, groq_details = groq_semantic_score(text)
    stylometric, stylometric_details = stylometric_score(text)
    compression, compression_details = compression_signal(text)

    # If a third signal is desired, combine with conservative weights:
    # groq: 0.60, stylometric: 0.30, compression: 0.10
    attribution_score = round(clamp(0.60 * groq_score + 0.30 * stylometric + 0.10 * compression), 4)
    confidence = confidence_from_score(attribution_score)
    attribution, label = decide_label(attribution_score)
    return {
        "attribution": attribution,
        "attribution_score": attribution_score,
        "confidence": confidence,
        "label": label,
        "signal_scores": {
            "groq": groq_score,
            "stylometric": stylometric,
            "compression": compression,
            "groq_details": groq_details,
            "stylometric_details": stylometric_details,
            "compression_details": compression_details,
        },
    }
