import uuid

from flask import Flask, jsonify, request
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from dotenv import load_dotenv

from detection import classify_text
from storage import get_content, get_recent_log_entries, init_db, log_event, save_content, update_content_for_appeal, now_iso


load_dotenv()

app = Flask(__name__)
limiter = Limiter(
    get_remote_address,
    app=app,
    default_limits=[],
    storage_uri="memory://",
)


def error_response(message: str, status_code: int = 400):
    return jsonify({"error": message}), status_code


@app.route("/submit", methods=["POST"])
@limiter.limit("10 per minute;100 per day")
def submit():
    payload = request.get_json(silent=True) or {}
    creator_id = str(payload.get("creator_id", "")).strip()
    text = str(payload.get("text", "")).strip()

    if not creator_id:
        return error_response("creator_id is required")
    if not text:
        return error_response("text is required")

    content_id = str(uuid.uuid4())
    classification = classify_text(text)
    timestamp = now_iso()
    record = {
        "content_id": content_id,
        "creator_id": creator_id,
        "text": text,
        "attribution": classification["attribution"],
        "attribution_score": classification["attribution_score"],
        "confidence": classification["confidence"],
        "label": classification["label"],
        "groq_score": classification["signal_scores"]["groq"],
        "stylometric_score": classification["signal_scores"]["stylometric"],
        "compression_score": classification["signal_scores"].get("compression"),
        "status": "classified",
        "created_at": timestamp,
        "updated_at": timestamp,
    }
    save_content(record)

    log_event(
        "submission",
        content_id,
        creator_id,
        {
            "content_id": content_id,
            "creator_id": creator_id,
            "timestamp": timestamp,
            "text": text,
            "attribution": classification["attribution"],
            "attribution_score": classification["attribution_score"],
            "confidence": classification["confidence"],
            "label": classification["label"],
                "signal_scores": classification["signal_scores"],
            "status": "classified",
        },
    )

    return jsonify(
        {
            "content_id": content_id,
            "creator_id": creator_id,
            "attribution": classification["attribution"],
            "attribution_score": classification["attribution_score"],
            "confidence": classification["confidence"],
            "label": classification["label"],
            "signal_scores": classification["signal_scores"],
            "status": "classified",
        }
    )


@app.route("/appeal", methods=["POST"])
def appeal():
    payload = request.get_json(silent=True) or {}
    content_id = str(payload.get("content_id", "")).strip()
    creator_reasoning = str(payload.get("creator_reasoning", "")).strip()

    if not content_id:
        return error_response("content_id is required")
    if not creator_reasoning:
        return error_response("creator_reasoning is required")

    existing = get_content(content_id)
    if existing is None:
        return error_response("content_id not found", 404)

    updated = update_content_for_appeal(content_id, creator_reasoning)
    if updated is None:
        return error_response("unable to update content", 500)

    timestamp = now_iso()
    appeal_payload = {
        "content_id": content_id,
        "creator_id": updated["creator_id"],
        "timestamp": timestamp,
        "creator_reasoning": creator_reasoning,
        "status": "under_review",
        "original_decision": {
            "attribution": updated["attribution"],
            "attribution_score": updated["attribution_score"],
            "confidence": updated["confidence"],
            "label": updated["label"],
            "signal_scores": {
                "groq": updated["groq_score"],
                    "stylometric": updated["stylometric_score"],
                    "compression": updated.get("compression_score"),
            },
        },
    }
    log_event("appeal", content_id, updated["creator_id"], appeal_payload)

    return jsonify(
        {
            "content_id": content_id,
            "status": "under_review",
            "message": "Appeal received and content marked for human review.",
        }
    )


@app.route("/log", methods=["GET"])
def log_view():
    try:
        limit = int(request.args.get("limit", "50"))
    except ValueError:
        limit = 50
    limit = max(1, min(limit, 100))
    return jsonify({"entries": get_recent_log_entries(limit=limit)})


@app.route("/content/<content_id>", methods=["GET"])
def content_view(content_id: str):
    content = get_content(content_id)
    if content is None:
        return error_response("content_id not found", 404)

    return jsonify(content)


@app.route("/health", methods=["GET"])
def health():
    return jsonify({"status": "ok"})


init_db()


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=True)