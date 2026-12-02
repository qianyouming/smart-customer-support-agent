"""Compare BM25, vector retrieval, and RRF hybrid retrieval.

This evaluation uses a fixed customer-support corpus so the report is
repeatable and independent from the working knowledge database. Chroma is
exercised by the application pipeline; this script evaluates the ranking
methods directly on the same corpus.
"""

import argparse
import json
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


def _evaluate_strategy(
    name: str,
    questions: list[dict[str, str]],
    chunks: list[dict[str, str]],
    vector_ranker: InMemoryVectorRanker,
) -> tuple[dict[str, float | int | str], list[dict[str, object]]]:
    chunk_by_id = {chunk["chunk_id"]: chunk for chunk in chunks}
    rows = []
    for item in questions:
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
        rank = _first_relevant_rank(
            ranked_ids,
            item["expected_source"],
            chunk_by_id,
        )
        rows.append(
            {
                "question": item["question"],
                "type": item["type"],
                "expected_source": item["expected_source"],
                "first_relevant_rank": rank,
                "ranked_sources": [chunk_by_id[chunk_id]["source"] for chunk_id in ranked_ids],
            }
        )

    total = len(rows)
    summary: dict[str, float | int | str] = {
        "strategy": name,
        "questions": total,
        "hit_at_1": round(sum(row["first_relevant_rank"] == 1 for row in rows) / total, 4),
        "hit_at_3": round(
            sum(
                row["first_relevant_rank"] is not None
                and int(row["first_relevant_rank"]) <= 3
                for row in rows
            )
            / total,
            4,
        ),
        "mrr_at_5": round(
            sum(1 / int(row["first_relevant_rank"]) for row in rows if row["first_relevant_rank"])
            / total,
            4,
        ),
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
