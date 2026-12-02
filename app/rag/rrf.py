"""Reciprocal Rank Fusion（RRF）排名融合。"""

from collections.abc import Mapping, Sequence


def reciprocal_rank_fusion(
    rankings: Mapping[str, Sequence[str]],
    weights: Mapping[str, float] | None = None,
    *,
    k: int = 60,
) -> list[tuple[str, float]]:
    """融合多路排名并返回按得分降序排列的 ``(id, score)``。

    每一路只使用名次，因此无需把 BM25 分值和向量距离缩放到同一量纲。
    """
    if k <= 0:
        raise ValueError("RRF k must be greater than zero.")

    scores: dict[str, float] = {}
    weights = weights or {}
    for ranking_name, items in rankings.items():
        weight = weights.get(ranking_name, 1.0)
        for rank, item_id in enumerate(items, start=1):
            scores[item_id] = scores.get(item_id, 0.0) + weight / (k + rank)

    return sorted(scores.items(), key=lambda item: (-item[1], item[0]))
