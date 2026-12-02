"""Compare BM25, vector retrieval, and RRF hybrid retrieval.

This evaluation uses a fixed customer-support corpus so the report is
repeatable and independent from the working knowledge database. Chroma is
exercised by the application pipeline; this script evaluates the ranking
methods directly on the same corpus.
"""

import argparse
import json
import time
from pathlib import Path

import numpy as np

from app.core.config import settings
from app.rag.embeddings import TextEmbedder
from app.rag.retriever import rank_bm25, rank_hybrid


class InMemoryVectorRanker:
    """Vector ranker that keeps the evaluation corpus wholly in memory."""

    def __init__(self, chunks: list[dict[str, str]], backend: str) -> None:
        self.chunks = chunks
        self.embedder = TextEmbedder(
            backend=backend,
            model_name=settings.embedding_model,
            dimensions=settings.embedding_dimensions,
        )
        self.vectors = np.asarray(
            self.embedder.embed_documents([chunk["snippet"] for chunk in chunks]),
            dtype=np.float32,
        )

    def search(self, query: str, chunks: list[dict[str, str]], top_k: int) -> list[str]:
        query_vector = np.asarray(self.embedder.embed_query(query), dtype=np.float32)
        scores = self.vectors @ query_vector
        minimum = (
            settings.hybrid_min_semantic_similarity
            if self.embedder.backend == "sentence-transformers"
            else settings.hybrid_min_vector_similarity
        )
        order = np.argsort(-scores)[:top_k]
        return [
            chunks[int(index)]["chunk_id"]
            for index in order
            if scores[index] >= minimum
        ]


def _load_inputs() -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    base = Path(__file__).resolve().parent
    corpus = json.loads((base / "retrieval_corpus.json").read_text(encoding="utf-8"))
    questions = [
        json.loads(line)
        for line in (base / "retrieval_questions.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()
        if line.strip()
    ]
    return corpus, questions


def _first_relevant_rank(
    ranked_ids: list[str],
    expected_source: str,
    chunk_by_id: dict[str, dict[str, str]],
) -> int | None:
    for rank, chunk_id in enumerate(ranked_ids, start=1):
        if chunk_by_id[chunk_id]["source"] == expected_source:
            return rank
    return None


def _percentile(values: list[float], percentile: float) -> float:
    """返回升序样本的线性插值百分位。"""
    if not values:
        return 0.0
    ordered = sorted(values)
    position = (len(ordered) - 1) * percentile
    lower = int(position)
    upper = min(lower + 1, len(ordered) - 1)
    fraction = position - lower
    return ordered[lower] + (ordered[upper] - ordered[lower]) * fraction


def _evaluate_strategy(
    name: str,
    questions: list[dict[str, str]],
    chunks: list[dict[str, str]],
    vector_ranker: InMemoryVectorRanker,
) -> tuple[dict[str, float | int | str], list[dict[str, object]]]:
    chunk_by_id = {chunk["chunk_id"]: chunk for chunk in chunks}
    rows = []
    for item in questions:
        started = time.perf_counter()
        if name == "bm25":
            ranked_ids = rank_bm25(item["question"], chunks, 5)
        elif name == "vector":
            ranked_ids = vector_ranker.search(item["question"], chunks, 5)
        else:
            ranked_ids = rank_hybrid(
                item["question"],
                chunks,
                5,
                vector_ranker,
            )
        latency_ms = (time.perf_counter() - started) * 1000
        rank = _first_relevant_rank(
            ranked_ids,
            item["expected_source"],
            chunk_by_id,
        ) if item["expected_source"] else None
        top_snippet = chunk_by_id[ranked_ids[0]]["snippet"] if ranked_ids else ""
        answer_ok = (
            bool(item["expected_phrase"])
            and item["expected_phrase"] in top_snippet
        )
        no_answer_ok = item["expected_source"] is None and not ranked_ids
        rows.append(
            {
                "question": item["question"],
                "type": item["type"],
                "expected_source": item["expected_source"],
                "expected_phrase": item["expected_phrase"],
                "first_relevant_rank": rank,
                "answer_ok_at_1": answer_ok,
                "no_answer_ok": no_answer_ok,
                "ranked_sources": [chunk_by_id[chunk_id]["source"] for chunk_id in ranked_ids],
                "latency_ms": round(latency_ms, 3),
            }
        )

    answerable_rows = [row for row in rows if row["expected_source"]]
    no_answer_rows = [row for row in rows if row["expected_source"] is None]
    answerable_total = len(answerable_rows)
    no_answer_total = len(no_answer_rows)
    latencies = [float(row["latency_ms"]) for row in rows]
    summary: dict[str, float | int | str] = {
        "strategy": name,
        "questions": len(rows),
        "answerable_questions": answerable_total,
        "no_answer_questions": no_answer_total,
        "hit_at_1": round(
            sum(row["first_relevant_rank"] == 1 for row in answerable_rows)
            / answerable_total,
            4,
        ) if answerable_total else 0.0,
        "hit_at_3": round(
            sum(
                row["first_relevant_rank"] is not None
                and int(row["first_relevant_rank"]) <= 3
                for row in answerable_rows
            )
            / answerable_total,
            4,
        ) if answerable_total else 0.0,
        "mrr_at_5": round(
            sum(
                1 / int(row["first_relevant_rank"])
                for row in answerable_rows
                if row["first_relevant_rank"]
            )
            / answerable_total,
            4,
        ) if answerable_total else 0.0,
        "extractive_answer_accuracy_at_1": round(
            sum(bool(row["answer_ok_at_1"]) for row in answerable_rows)
            / answerable_total,
            4,
        ) if answerable_total else 0.0,
        "citation_accuracy_at_3": round(
            sum(
                row["first_relevant_rank"] is not None
                and int(row["first_relevant_rank"]) <= 3
                for row in answerable_rows
            )
            / answerable_total,
            4,
        ) if answerable_total else 0.0,
        "no_answer_accuracy": round(
            sum(bool(row["no_answer_ok"]) for row in no_answer_rows)
            / no_answer_total,
            4,
        ) if no_answer_total else 0.0,
        "avg_latency_ms": round(sum(latencies) / len(latencies), 3),
        "p95_latency_ms": round(_percentile(latencies, 0.95), 3),
    }
    return summary, rows


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--embedding-backend",
        choices=["hashing", "sentence-transformers"],
        default=settings.embedding_backend,
    )
    args = parser.parse_args()

    chunks, questions = _load_inputs()
    vector_ranker = InMemoryVectorRanker(chunks, args.embedding_backend)
    # 预热 jieba 等一次性初始化成本，避免首个查询污染延迟统计。
    rank_bm25(questions[0]["question"], chunks, 1)
    vector_ranker.search(questions[0]["question"], chunks, 1)
    results = {}
    details = {}
    for strategy in ("bm25", "vector", "hybrid"):
        summary, rows = _evaluate_strategy(
            strategy,
            questions,
            chunks,
            vector_ranker,
        )
        results[strategy] = summary
        details[strategy] = rows
        print(json.dumps(summary, ensure_ascii=False))

    report = {
        "embedding_backend": vector_ranker.embedder.backend,
        "corpus_chunks": len(chunks),
        "questions": len(questions),
        "summary": results,
        "details": details,
    }
    path = Path(__file__).with_name("retrieval_report.json")
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"report={path}")


if __name__ == "__main__":
    main()
