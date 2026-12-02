"""BM25、向量检索与 RRF 混合检索。

数据库负责保存原始片段，Chroma 负责语义索引；查询时两路检索分别排名，
再通过 Reciprocal Rank Fusion 合并。这样既保留精确术语召回能力，也能处理
同义表达和自然语言问法。
"""

import math
from collections import Counter

from app.core.config import settings
from app.db.crud import list_search_chunks
from app.rag.rrf import reciprocal_rank_fusion
from app.rag.tokenization import tokenize, tokenize_words
from app.rag.vector_store import VectorStore, get_vector_store


def _rank_with_rank_bm25(
    query: str,
    chunks: list[dict[str, str]],
    top_k: int,
) -> list[str]:
    from rank_bm25 import BM25Okapi

    corpus_tokens = [tokenize(chunk["snippet"]) for chunk in chunks]
    query_tokens = tokenize(query)
    if not query_tokens:
        return []
    query_token_set = set(query_tokens)
    scores = BM25Okapi(corpus_tokens).get_scores(query_tokens)
    rows = [
        (float(score), chunk["chunk_id"])
        for score, tokens, chunk in zip(scores, corpus_tokens, chunks, strict=True)
        if query_token_set & set(tokens)
    ]
    rows.sort(key=lambda item: (-item[0], item[1]))
    return [chunk_id for _, chunk_id in rows[:top_k]]


def _rank_with_local_bm25(
    query: str,
    chunks: list[dict[str, str]],
    top_k: int,
) -> list[str]:
    """在 rank-bm25 未安装时提供等价的 BM25 排名。"""
    corpus_tokens = [tokenize(chunk["snippet"]) for chunk in chunks]
    query_tokens = tokenize(query)
    if not query_tokens or not corpus_tokens:
        return []

    document_count = len(corpus_tokens)
    average_length = sum(len(tokens) for tokens in corpus_tokens) / document_count
    document_frequency = Counter(
        token for tokens in corpus_tokens for token in set(tokens)
    )
    k1 = 1.5
    b = 0.75
    rows: list[tuple[float, str]] = []

    for chunk, tokens in zip(chunks, corpus_tokens, strict=True):
        frequencies = Counter(tokens)
        length = len(tokens)
        score = 0.0
        for token in query_tokens:
            frequency = frequencies[token]
            if frequency == 0:
                continue
            idf = math.log(
                1
                + (document_count - document_frequency[token] + 0.5)
                / (document_frequency[token] + 0.5)
            )
            denominator = frequency + k1 * (
                1 - b + b * length / max(average_length, 1.0)
            )
            score += idf * frequency * (k1 + 1) / denominator
        if score > 0:
            rows.append((score, chunk["chunk_id"]))

    rows.sort(key=lambda item: (-item[0], item[1]))
    return [chunk_id for _, chunk_id in rows[:top_k]]


def rank_bm25(
    query: str,
    chunks: list[dict[str, str]],
    top_k: int,
) -> list[str]:
    """按 BM25 分值返回候选片段 ID。"""
    if not chunks or top_k <= 0:
        return []
    try:
        return _rank_with_rank_bm25(query, chunks, top_k)
    except ImportError:
        return _rank_with_local_bm25(query, chunks, top_k)


def rank_vector(
    query: str,
    chunks: list[dict[str, str]],
    top_k: int,
    store: VectorStore | None = None,
) -> list[str]:
    """按向量相似度返回候选片段 ID。"""
    if not chunks or top_k <= 0:
        return []
    return (store or get_vector_store()).search(query, chunks, top_k)


def rank_hybrid(
    query: str,
    chunks: list[dict[str, str]],
    top_k: int,
    store: VectorStore | None = None,
    *,
    candidate_k: int | None = None,
) -> list[str]:
    """融合 BM25 与向量排名，返回 chunk ID。"""
    if not chunks or top_k <= 0:
        return []
    candidate_limit = min(
        max(candidate_k or settings.hybrid_candidate_k, top_k),
        len(chunks),
    )
    active_store = store or get_vector_store()
    lexical_ids = rank_bm25(query, chunks, candidate_limit)
    vector_ids = rank_vector(query, chunks, candidate_limit, active_store)
    semantic_backend = (
        getattr(getattr(active_store, "embedder", None), "backend", "")
        == "sentence-transformers"
    )
    if (
        semantic_backend
        and not vector_ids
        and not _has_strong_lexical_match(query, chunks, lexical_ids)
    ):
        return []
    fused = reciprocal_rank_fusion(
        {"bm25": lexical_ids, "vector": vector_ids},
        {
            "bm25": settings.hybrid_bm25_weight,
            "vector": settings.hybrid_vector_weight,
        },
        k=settings.hybrid_rrf_k,
    )
    return [chunk_id for chunk_id, _ in fused[:top_k]]


_CONVERSATIONAL_TERMS = {
    "的", "了", "是", "有", "在", "和", "与", "或", "吗", "呢", "啊",
    "什么", "怎么", "怎样", "如何", "多少", "多久", "几天", "几点",
    "哪里", "哪个", "是否", "可以", "能否", "还能", "请问", "一下",
    "根据", "上传", "文档", "资料", "知识库", "回答", "引用",
    "你们", "我们", "我的", "这个", "那个", "具体", "相关", "问题",
    "钱", "能", "会", "要", "给", "把", "被", "用", "做", "有",
}

_TERM_SYNONYMS = {
    "到账": "到账",
    "退回": "到账",
    "入账": "到账",
    "运费": "运费",
    "邮费": "运费",
    "发票": "发票",
    "开票": "发票",
    "账号": "账号",
    "账户": "账号",
}


def _core_terms(text: str) -> set[str]:
    """提取用于判断知识覆盖度的非口语化核心词。"""
    terms = {
        _TERM_SYNONYMS.get(token, token)
        for token in tokenize_words(text)
        if token not in _CONVERSATIONAL_TERMS
        and token.strip()
        and not (len(token) == 1 and "\u3400" <= token <= "\u9fff")
    }
    for phrase, canonical in _TERM_SYNONYMS.items():
        if phrase in text:
            terms.add(canonical)
    return terms


def _has_strong_lexical_match(
    query: str,
    chunks: list[dict[str, str]],
    lexical_ids: list[str],
) -> bool:
    """核心问题词覆盖至少 60% 时，允许 BM25 作为独立证据。"""
    query_terms = _core_terms(query)
    if not query_terms or not lexical_ids:
        return False
    chunk_by_id = {chunk["chunk_id"]: chunk for chunk in chunks}
    for chunk_id in lexical_ids:
        chunk_terms = _core_terms(chunk_by_id[chunk_id]["snippet"])
        coverage = len(query_terms & chunk_terms) / len(query_terms)
        if coverage >= 0.6:
            return True
    return False


def retrieve_ranked(
    query: str,
    top_k: int | None = None,
    *,
    strategy: str = "hybrid",
    store: VectorStore | None = None,
) -> list[dict[str, str]]:
    """返回带 chunk_id 的检索结果，供问答和评测共同使用。"""
    limit = settings.top_k_chunks if top_k is None else top_k
    if limit <= 0:
        return []

    chunks = list_search_chunks()
    if not chunks:
        return []
    candidate_k = min(max(settings.hybrid_candidate_k, limit), len(chunks))
    chunk_by_id = {chunk["chunk_id"]: chunk for chunk in chunks}

    if strategy == "bm25":
        ranked_ids = rank_bm25(query, chunks, candidate_k)
    elif strategy == "vector":
        ranked_ids = rank_vector(query, chunks, candidate_k, store)
    elif strategy == "hybrid":
        ranked_ids = rank_hybrid(
            query,
            chunks,
            candidate_k,
            store,
            candidate_k=candidate_k,
        )
    else:
        raise ValueError("strategy must be one of: bm25, vector, hybrid")

    return [
        chunk_by_id[chunk_id]
        for chunk_id in ranked_ids
        if chunk_id in chunk_by_id
    ][:limit]


def retrieve(query: str, top_k: int | None = None) -> list[dict[str, str]]:
    """返回上层的统一检索结果，保持原有 source/snippet 接口。"""
    results = retrieve_ranked(query, top_k=top_k, strategy="hybrid")
    return [
        {"source": item["source"], "snippet": item["snippet"][:300]}
        for item in results
    ]
