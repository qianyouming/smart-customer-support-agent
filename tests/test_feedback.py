"""Tests for answer feedback, updates, statistics, and cascades."""

from uuid import uuid4

from fastapi.testclient import TestClient

from app.main import app


client = TestClient(app)


def _chat(session_id: str) -> dict:
    response = client.post(
        "/api/chat",
        json={"message": "23 * 47 等于多少？", "session_id": session_id},
    )
    assert response.status_code == 200
    return response.json()


def test_feedback_upsert_history_and_stats() -> None:
    session_id = f"feedback-{uuid4().hex}"
    before = client.get("/api/feedback/stats").json()
    body = _chat(session_id)
    message_id = body["assistant_message_id"]

    try:
        helpful = client.post(
            "/api/feedback",
            json={
                "assistant_message_id": message_id,
                "rating": "helpful",
                "reason": "  回答准确  ",
            },
        )
        assert helpful.status_code == 200
        assert helpful.json()["reason"] == "回答准确"

        after_helpful = client.get("/api/feedback/stats").json()
        assert after_helpful["total"] == before["total"] + 1
        assert after_helpful["helpful"] == before["helpful"] + 1
        assert after_helpful["unhelpful"] == before["unhelpful"]

        unhelpful = client.post(
            "/api/feedback",
            json={
                "assistant_message_id": message_id,
                "rating": "unhelpful",
                "reason": "没有解决追问",
            },
        )
        assert unhelpful.status_code == 200
        assert unhelpful.json()["id"] == helpful.json()["id"]

        after_unhelpful = client.get("/api/feedback/stats").json()
        assert after_unhelpful["total"] == before["total"] + 1
        assert after_unhelpful["helpful"] == before["helpful"]
        assert after_unhelpful["unhelpful"] == before["unhelpful"] + 1

        history = client.get(f"/api/sessions/{session_id}/messages")
        assert history.status_code == 200
        assistant = next(
            item for item in history.json() if item["role"] == "assistant"
        )
        assert assistant["id"] == message_id
        assert assistant["feedback_rating"] == "unhelpful"
        assert assistant["feedback_reason"] == "没有解决追问"
    finally:
        client.delete(f"/api/sessions/{session_id}")

    restored = client.get("/api/feedback/stats").json()
    assert restored == before


def test_feedback_validation_and_message_check() -> None:
    invalid_rating = client.post(
        "/api/feedback",
        json={"assistant_message_id": 1, "rating": "maybe"},
    )
    assert invalid_rating.status_code == 422

    missing_message = client.post(
        "/api/feedback",
        json={"assistant_message_id": 999_999_999, "rating": "helpful"},
    )
    assert missing_message.status_code == 404


def test_citation_hit_statistics_for_retrieval_answers() -> None:
    filename = f"feedback-citation-{uuid4().hex}.txt"
    session_id = f"feedback-citation-{uuid4().hex}"
    before = client.get("/api/feedback/stats").json()
    upload = client.post(
        "/api/files",
        files={
            "file": (
                filename,
                "退款到账时间为三个工作日，款项会按原支付路径退回。".encode("utf-8"),
                "text/plain",
            )
        },
    )
    document_id = upload.json()["document_id"]
    try:
        response = client.post(
            "/api/chat",
            json={
                "message": "根据上传文档回答：退款多久到账？",
                "session_id": session_id,
            },
        )
        assert response.status_code == 200
        assert response.json()["citations"]

        after = client.get("/api/feedback/stats").json()
        assert after["retrieval_requests"] == before["retrieval_requests"] + 1
        assert after["citation_hits"] == before["citation_hits"] + 1
    finally:
        client.delete(f"/api/files/{document_id}")
        client.delete(f"/api/sessions/{session_id}")

    assert client.get("/api/feedback/stats").json() == before
