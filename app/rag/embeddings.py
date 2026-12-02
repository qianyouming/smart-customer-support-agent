"""文本向量化组件。

默认使用确定性的特征哈希向量，离线即可运行，也不需要模型下载。
配置 ``EMBEDDING_BACKEND=sentence-transformers`` 后可切换到语义模型；
模型不可用时自动回退到哈希向量，保证知识库上传和问答链路不中断。
"""

import hashlib
import logging
from collections import Counter
from typing import Any

import numpy as np

from app.rag.tokenization import tokenize

logger = logging.getLogger(__name__)


def hashed_embedding(text: str, dimensions: int) -> np.ndarray:
    """用词项频率特征哈希生成归一化稠密向量。"""
    vector = np.zeros(dimensions, dtype=np.float32)
    counts = Counter(tokenize(text))
    if not counts:
        return vector

    for token, frequency in counts.items():
        digest = hashlib.blake2b(token.encode("utf-8"), digest_size=8).digest()
        number = int.from_bytes(digest, byteorder="little", signed=False)
        index = number % dimensions
        sign = 1.0 if (number >> 63) == 0 else -1.0
        # 次线性词频避免长片段被单一高频词主导。
        vector[index] += sign * (1.0 + np.log1p(frequency))

    norm = float(np.linalg.norm(vector))
    if norm > 0:
        vector /= norm
    return vector


class TextEmbedder:
    """按配置生成文档和查询向量。"""

    def __init__(self, backend: str, model_name: str, dimensions: int) -> None:
        self.backend = backend
        self.model_name = model_name
        self.dimensions = dimensions
        self._model = None

    def _sentence_transformer(self):
        if self.backend != "sentence-transformers" or self._model is not None:
            return self._model
        try:
            from sentence_transformers import SentenceTransformer

            self._model = SentenceTransformer(self.model_name)
        except Exception:
            logger.warning(
                "Sentence Transformer 模型 %s 不可用，回退到特征哈希向量。",
                self.model_name,
                exc_info=True,
            )
            self.backend = "hashing"
        return self._model

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        model = self._sentence_transformer()
        if model is not None:
            values = model.encode(
                texts,
                normalize_embeddings=True,
                show_progress_bar=False,
            )
            return np.asarray(values, dtype=np.float32).tolist()
        return [hashed_embedding(text, self.dimensions).tolist() for text in texts]

    def embed_query(self, text: str) -> list[float]:
        return self.embed_documents([text])[0]


class ChromaEmbeddingFunction:
    """Chroma 自定义嵌入函数适配器，避免触发默认模型下载。"""

    def __init__(self, embedder: TextEmbedder) -> None:
        self.embedder = embedder

    def __call__(self, input) -> list[list[float]]:
        return self.embedder.embed_documents([str(item) for item in input])

    @staticmethod
    def name() -> str:
        """为 Chroma 的新旧版本提供稳定的函数名称。"""
        return "knowledge-agent-embeddings"

    def get_config(self) -> dict[str, Any]:
        """返回 Chroma 持久化所需的可序列化配置。"""
        return {
            "backend": self.embedder.backend,
            "model_name": self.embedder.model_name,
            "dimensions": self.embedder.dimensions,
        }

    @staticmethod
    def build_from_config(config: dict[str, Any]) -> "ChromaEmbeddingFunction":
        """从 Chroma 保存的配置恢复嵌入函数。"""
        embedder = TextEmbedder(
            backend=str(config["backend"]),
            model_name=str(config["model_name"]),
            dimensions=int(config["dimensions"]),
        )
        return ChromaEmbeddingFunction(embedder)

    def is_legacy(self) -> bool:
        """声明当前实现使用 Chroma 的新版配置协议。"""
        return False

    def default_space(self) -> str:
        """归一化向量使用余弦相似度。"""
        return "cosine"

    def supported_spaces(self) -> list[str]:
        """Chroma 新版接口要求的可用距离空间。"""
        return ["cosine"]
