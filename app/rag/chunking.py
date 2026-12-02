"""文本分块工具，用于简易 RAG 管道。

优先保留自然段落，只有超长段落才使用有重叠的滑动窗口。
"""

import re


def chunk_text(text: str, chunk_size: int = 500, overlap: int = 80) -> list[str]:
    """按自然段落切分文本，并限制单个片段最大长度。

    Args:
        text: 待分块的原始文本
        chunk_size: 每个片段的最大字符数（默认 500）
        overlap: 相邻片段的重叠字符数（默认 80），保留上下文连续性

    Returns:
        切分后的文本片段列表

    短段落独立成块，避免退款、物流、会员等主题被拼进同一向量；
    超过 chunk_size 的段落才使用滑动窗口。
    """
    normalized_text = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    paragraphs = [
        " ".join(paragraph.split())
        for paragraph in re.split(r"\n\s*\n+", normalized_text)
        if paragraph.strip()
    ]
    if not paragraphs:
        return []

    chunks: list[str] = []
    for paragraph in paragraphs:
        if len(paragraph) <= chunk_size:
            chunks.append(paragraph)
            continue

        start = 0
        while start < len(paragraph):
            end = start + chunk_size
            chunks.append(paragraph[start:end])
            start = end if overlap <= 0 else max(end - overlap, start + 1)
    return chunks
