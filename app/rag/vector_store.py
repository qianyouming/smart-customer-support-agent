"""Chroma 向量索引及其离线回退实现。"""

import logging
from functools import lru_cache
from pathlib import Path

import numpy as np

from app.core.config import settings
from app.rag.embeddings import ChromaEmbeddingFunction, TextEmbedder

logger = logging.getLogger(__name__)


class VectorStore:
    """维护文档片段的 Chroma 向量索引。

    如果 Chroma 未安装、不可初始化或查询失败，则使用同一嵌入器在内存中
    对当前数据库片段计算余弦相似度。回退路径不需要额外服务和模型下载。
    """

    def __init__(self) -> None:
        self.embedder = TextEmbedder(
            backend=settings.embedding_backend,
            model_name=settings.embedding_model,
            dimensions=settings.embedding_dimensions,
        )
        self._collection = None
        self._unavailable_reason: str | None = None
        self._synced = False

    @property
    def backend_name(self) -> str:
        return "chroma" if self._collection is not None else "local-vector-fallback"

    def _get_collection(self):
        if self._collection is not None or self._unavailable_reason is not None:
            return self._collection
        try:
            import chromadb

            Path(settings.chroma_path).mkdir(parents=True, exist_ok=True)
            client = chromadb.PersistentClient(path=settings.chroma_path)
            collection_metadata = {
                "hnsw:space": "cosine",
                "embedding_backend": self.embedder.backend,
                "embedding_model": self.embedder.model_name,
                "embedding_dimensions": str(self.embedder.dimensions),
            }
            collection = client.get_or_create_collection(
                name="knowledge_chunks",
                embedding_function=ChromaEmbeddingFunction(self.embedder),
                metadata=collection_metadata,
            )
            existing_metadata = collection.metadata or {}
            if any(
                existing_metadata.get(key) != value
                for key, value in collection_metadata.items()
            ):
                client.delete_collection("knowledge_chunks")
                collection = client.get_or_create_collection(
                    name="knowledge_chunks",
                    embedding_function=ChromaEmbeddingFunction(self.embedder),
                    metadata=collection_metadata,
                )
            self._collection = collection
            self._sync_from_database()
        except Exception as exc:
            self._unavailable_reason = f"{type(exc).__name__}: {exc}"
            logger.warning(
                "Chroma 不可用，向量检索将使用本地回退：%s",
                self._unavailable_reason,
            )
        return self._collection

    def _sync_from_database(self) -> None:
        """将尚未写入 Chroma 的 SQLite 片段补齐，并移除过期索引。"""
        if self._collection is None or self._synced:
            return
        from app.db.crud import list_search_chunks

        chunks = list_search_chunks()
        current_ids = {chunk["chunk_id"] for chunk in chunks}
        existing = self._collection.get(include=[])
        existing_ids = {str(item) for item in existing.get("ids", [])}
        stale_ids = sorted(existing_ids - current_ids)
        if stale_ids:
            self._collection.delete(ids=stale_ids)

        missing = [chunk for chunk in chunks if chunk["chunk_id"] not in existing_ids]
        if missing:
            self._collection.upsert(
                ids=[chunk["chunk_id"] for chunk in missing],
                documents=[chunk["snippet"] for chunk in missing],
                embeddings=self.embedder.embed_documents(
                    [chunk["snippet"] for chunk in missing]
                ),
                metadatas=[
                    {
                        "document_id": chunk["chunk_id"].rsplit(":", 1)[0],
                        "filename": chunk["source"],
                    }
                    for chunk in missing
                ],
            )
        self._synced = True

    def replace_document(
        self,
        document_id: str,
        filename: str,
        chunk_ids: list[str],
        chunks: list[str],
    ) -> None:
        """为一份新文档建立向量索引，并移除同名旧文档的残留片段。"""
        collection = self._get_collection()
        if collection is None:
            return
        try:
            if not chunk_ids:
                return
            collection.upsert(
                ids=chunk_ids,
                documents=chunks,
                embeddings=self.embedder.embed_documents(chunks),
                metadatas=[
                    {
                        "document_id": document_id,
                        "filename": filename,
                        "chunk_index": chunk_index,
                    }
                    for chunk_index in range(len(chunks))
                ],
            )
        except Exception as exc:
            self._disable_chroma("replace_document", exc)

    def delete_document(self, document_id: str) -> None:
        """从 Chroma 删除一份文档的索引。"""
        collection = self._get_collection()
        if collection is None:
            return
        try:
            collection.delete(where={"document_id": document_id})
        except Exception as exc:
            self._disable_chroma("delete_document", exc)

    def search(self, query: str, chunks: list[dict[str, str]], top_k: int) -> list[str]:
        """返回向量检索命中的 chunk ID。

        ``chunks`` 是数据库当前片段快照，用于在本地回退时计算相似度。
        """
        if not chunks or top_k <= 0:
            return []

        collection = self._get_collection()
        if collection is not None:
            try:
                result = collection.query(
                    query_embeddings=[self.embedder.embed_query(query)],
                    n_results=min(top_k, len(chunks)),
                    include=["documents", "distances"],
                )
                ids = result.get("ids", [[]])[0]
                distances = result.get("distances", [[]])[0]
                if ids:
                    current_ids = {chunk["chunk_id"] for chunk in chunks}
                    return [
                        str(item)
                        for item, distance in zip(ids, distances, strict=True)
                        if str(item) in current_ids
                        and 1.0 - float(distance) >= self._minimum_similarity()
                    ]
            except Exception as exc:
                self._disable_chroma("search", exc)

        return self._local_search(query, chunks, top_k)

    def _local_search(self, query: str, chunks: list[dict[str, str]], top_k: int) -> list[str]:
        """使用特征哈希向量做内存余弦检索。"""
        query_vector = np.asarray(self.embedder.embed_query(query), dtype=np.float32)
        if not np.any(query_vector):
            return []
        rows = []
        for chunk in chunks:
            vector = np.asarray(
                self.embedder.embed_documents([chunk["snippet"]])[0],
                dtype=np.float32,
            )
            score = float(np.dot(query_vector, vector))
            if score >= self._minimum_similarity():
                rows.append((score, chunk["chunk_id"]))
        rows.sort(key=lambda item: (-item[0], item[1]))
        return [chunk_id for _, chunk_id in rows[:top_k]]

    def _minimum_similarity(self) -> float:
        """按嵌入后端选择最低相关性阈值。"""
        if self.embedder.backend == "sentence-transformers":
            return settings.hybrid_min_semantic_similarity
        return settings.hybrid_min_vector_similarity

    def _disable_chroma(self, operation: str, exc: Exception) -> None:
        self._unavailable_reason = f"{operation}: {type(exc).__name__}: {exc}"
        self._collection = None
        self._synced = False
        logger.warning(
            "Chroma %s 失败，本次及后续检索使用本地向量回退：%s",
            operation,
            self._unavailable_reason,
        )


@lru_cache(maxsize=1)
def get_vector_store() -> VectorStore:
    """返回进程内共享的向量索引实例。"""
    return VectorStore()
