"""文档入库入口模块。

负责将原始文本分块后持久化到数据库，完成从"上传"到"可检索"的转换。
"""

from app.db.crud import create_document
from app.rag.chunking import chunk_text
from app.rag.vector_store import get_vector_store


def ingest_text(filename: str, text: str) -> dict[str, str | int]:
    """将一份文档分块并存入数据库。

    Args:
        filename: 文件名（用于后续检索时标注来源）
        text: 提取好的纯文本内容

    Returns:
        包含 document_id、filename、chunks_created 的结果字典
    """
    chunks = chunk_text(text)
    result = create_document(filename=filename, chunks=chunks)
    document_id = str(result["document_id"])

    # 同名文件覆盖上传时同步清理旧向量；新片段随后写入 Chroma。
    store = get_vector_store()
    for old_document_id in result.get("replaced_document_ids", []):
        store.delete_document(str(old_document_id))
    store.replace_document(
        document_id=document_id,
        filename=filename,
        chunk_ids=[
            f"{document_id}:{chunk_index}"
            for chunk_index in range(len(chunks))
        ],
        chunks=chunks,
    )
    return {
        "document_id": document_id,
        "filename": filename,
        "chunks_created": int(result["chunks_created"]),
    }
