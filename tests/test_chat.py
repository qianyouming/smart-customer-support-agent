"""Tests for health and core chat behavior."""

from uuid import uuid4

from fastapi.testclient import TestClient

from app.main import app


client = TestClient(app)


def test_health() -> None:
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_chat_calculator() -> None:
    response = client.post("/api/chat", json={"message": "23 * 47 等于多少？", "session_id": "test"})
    assert response.status_code == 200
    body = response.json()
    assert body["session_id"] == "test"
    assert body["used_tools"][0]["tool_name"] == "calculator"
    assert body["need_human"] is False
    assert body["generation_mode"] == "mock"


def test_chat_handoff_when_evidence_missing() -> None:
    response = client.post(
        "/api/chat",
        json={"message": "根据上传文档回答：一个完全不存在的问题是什么？", "session_id": "handoff-test"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["need_human"] is True
    assert body["handoff_reason"]


def test_chat_uses_uploaded_evidence_in_mock_answer() -> None:
    filename = f"answer-evidence-{uuid4().hex}.txt"
    session_id = f"test-answer-evidence-{uuid4().hex}"
    upload = client.post(
        "/api/files",
        files={
            "file": (
                filename,
                (
                    "退款申请审核通过后，款项将在3至5个工作日内原路退回。"
                    "会员积分每年12月31日到期，次年1月1日清零。"
                ).encode("utf-8"),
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
        body = response.json()
        assert "根据知识库" in body["answer"]
        assert "3至5个工作日" in body["answer"]
        assert "会员积分" not in body["answer"]
        assert any(item["source"] == filename for item in body["citations"])
    finally:
        client.delete(f"/api/files/{document_id}")
        client.delete(f"/api/sessions/{session_id}")


def test_support_hours_question_is_not_treated_as_handoff_request() -> None:
    filename = f"support-hours-{uuid4().hex}.txt"
    session_id = f"test-support-hours-{uuid4().hex}"
    upload = client.post(
        "/api/files",
        files={
            "file": (
                filename,
                "在线人工客服服务时间为每天09:00至21:00。".encode("utf-8"),
                "text/plain",
            )
        },
    )
    document_id = upload.json()["document_id"]
    try:
        response = client.post(
            "/api/chat",
            json={
                "message": "根据上传文档回答：晚上九点还能联系真人客服吗？",
                "session_id": session_id,
            },
        )
        body = response.json()
        assert body["need_human"] is False
        assert "09:00至21:00" in body["answer"]
    finally:
        client.delete(f"/api/files/{document_id}")
        client.delete(f"/api/sessions/{session_id}")


def test_synonym_answer_keeps_supporting_sentence() -> None:
    filename = f"answer-context-{uuid4().hex}.txt"
    session_id = f"test-answer-context-{uuid4().hex}"
    upload = client.post(
        "/api/files",
        files={
            "file": (
                filename,
                (
                    "退款到账时间为3至5个工作日。"
                    "银行卡到账时间可能因发卡行处理速度略有延迟。"
                    "会员积分将在次年清零。"
                ).encode("utf-8"),
                "text/plain",
            )
        },
    )
    document_id = upload.json()["document_id"]
    try:
        response = client.post(
            "/api/chat",
            json={
                "message": "根据上传文档回答：钱多久能退回到银行卡？",
                "session_id": session_id,
            },
        )
        answer = response.json()["answer"]
        assert "3至5个工作日" in answer
        assert "银行卡到账时间" in answer
        assert "会员积分" not in answer
    finally:
        client.delete(f"/api/files/{document_id}")
        client.delete(f"/api/sessions/{session_id}")
