"""Tests for the building blocks of hybrid retrieval."""

from types import SimpleNamespace

import numpy as np

from app.rag.embeddings import hashed_embedding
from app.rag.retriever import rank_bm25, rank_hybrid
from app.rag.rrf import reciprocal_rank_fusion
from app.rag.tokenization import tokenize
from app.rag.vector_store import VectorStore


def test_tokenizer_keeps_english_and_chinese_terms() -> None:
    tokens = tokenize("RAG 是知识增强生成")

    assert "rag" in tokens
    assert "知识" in tokens


def test_rrf_rewards_items_found_by_both_retrievers() -> None:
    ranking = reciprocal_rank_fusion(
        {"bm25": ["a", "b"], "vector": ["b", "c"]},
        {"bm25": 1.0, "vector": 1.0},
        k=60,
    )

    assert [item_id for item_id, _ in ranking] == ["b", "a", "c"]


def test_bm25_places_exact_refund_chunk_first() -> None:
    chunks = [
        {
            "chunk_id": "1",
            "source": "delivery.txt",
            "snippet": "普通订单在签收后七天内可以申请退换货。",
        },
        {
            "chunk_id": "2",
            "source": "refund.txt",
            "snippet": "退款审核通过后，款项将在 3-5 个工作日内原路退回。",
        },
        {
            "chunk_id": "3",
            "source": "member.txt",
            "snippet": "会员积分每年年底统一清零。",
        },
    ]

    assert rank_bm25("退款多久到账", chunks, 2)[0] == "2"


def test_bm25_keeps_real_overlap_in_a_two_document_corpus() -> None:
    chunks = [
        {
            "chunk_id": "rag",
            "source": "agent.txt",
            "snippet": "RAG retrieves relevant context before generation.",
        },
        {
            "chunk_id": "detail",
            "source": "detail.txt",
            "snippet": "Knowledge base detail content.",
        },
    ]

    assert rank_bm25("根据上传文档回答：RAG 是什么？", chunks, 2) == ["rag"]


def test_hashed_embedding_is_normalized_and_prefers_related_text() -> None:
    query = hashed_embedding("退款多久到账", 512)
    related = hashed_embedding("退款审核后三到五个工作日到账", 512)
    unrelated = hashed_embedding("会员积分在年底清零", 512)

    assert np.isclose(np.linalg.norm(query), 1.0)
    assert float(np.dot(query, related)) > float(np.dot(query, unrelated))


def test_local_vector_search_rejects_weak_matches() -> None:
    chunks = [
        {
            "chunk_id": "1",
            "source": "agent.txt",
            "snippet": "RAG retrieves relevant context before generation.",
        }
    ]

    assert VectorStore()._local_search(
        "一个完全不存在的中文售后问题是什么？",
        chunks,
        top_k=3,
    ) == []


class _EmptyVectorStore:
    embedder = SimpleNamespace(backend="sentence-transformers")

    def search(self, _query, _chunks, _top_k):
        return []


def test_hybrid_rejects_weak_chinese_overlap_without_vector_evidence() -> None:
    chunks = [
        {
            "chunk_id": "member",
            "source": "member.txt",
            "snippet": "会员积分会在次年一月一日清零。",
        }
    ]

    assert rank_hybrid(
        "会员生日会送什么礼品？",
        chunks,
        3,
        _EmptyVectorStore(),
    ) == []


def test_hybrid_allows_distinctive_english_term_without_vector() -> None:
    chunks = [
        {
            "chunk_id": "rag",
            "source": "agent.txt",
            "snippet": "RAG retrieves relevant context before generation.",
        }
    ]

    assert rank_hybrid(
        "根据上传文档回答：RAG 是什么？",
        chunks,
        3,
        _EmptyVectorStore(),
    ) == ["rag"]


def test_hybrid_allows_strong_chinese_term_coverage_without_vector() -> None:
    chunks = [
        {
            "chunk_id": "refund",
            "source": "refund.txt",
            "snippet": "退款审核通过后，款项会到账。",
        }
    ]

    assert rank_hybrid(
        "退款多久到账？",
        chunks,
        3,
        _EmptyVectorStore(),
    ) == ["refund"]


def test_hybrid_uses_customer_service_synonyms_for_coverage() -> None:
    chunks = [
        {
            "chunk_id": "refund",
            "source": "refund.txt",
            "snippet": "退款申请通过后，款项将在三个工作日内原路退回。",
        }
    ]

    assert rank_hybrid(
        "退款多久到账？",
        chunks,
        3,
        _EmptyVectorStore(),
    ) == ["refund"]
