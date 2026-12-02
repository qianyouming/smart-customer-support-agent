"""Tests for paragraph-aware text chunking."""

from app.rag.chunking import chunk_text


def test_chunking_keeps_short_paragraphs_separate() -> None:
    chunks = chunk_text("退款在三个工作日内到账。\n\n会员积分在次年清零。")

    assert chunks == ["退款在三个工作日内到账。", "会员积分在次年清零。"]


def test_chunking_splits_an_overlong_paragraph() -> None:
    chunks = chunk_text("退款说明" * 40, chunk_size=60, overlap=10)

    assert len(chunks) > 1
    assert all(len(chunk) <= 60 for chunk in chunks)
