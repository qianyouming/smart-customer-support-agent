"""中文友好的轻量分词器。

BM25 需要稳定的词项边界。这里优先使用 jieba，同时保留中文双字片段，
以便在未安装分词库或出现未登录词时仍能获得可用的关键词召回。
"""

import re
import unicodedata
from functools import lru_cache


_ASCII_WORD = re.compile(r"[a-z0-9]+")
_CJK_RUN = re.compile(r"[\u3400-\u9fff]+")


@lru_cache(maxsize=1)
def _load_jieba():
    """延迟加载 jieba，避免仅执行评测时也初始化分词器。"""
    try:
        import jieba
    except ImportError:
        return None
    return jieba


def _cjk_terms(run: str) -> list[str]:
    """为一个连续中文片段生成词项和双字片段。"""
    terms = [run] if len(run) > 1 else [run]
    jieba = _load_jieba()
    if jieba is not None:
        terms.extend(word for word in jieba.lcut(run) if word.strip())
    if len(run) == 1:
        return terms
    terms.extend(run[index : index + 2] for index in range(len(run) - 1))
    return terms


def tokenize(text: str) -> list[str]:
    """将文本转换为小写英文词和中文词项。

    返回列表而不是集合，保留词频供 BM25 与特征哈希使用。
    """
    normalized = unicodedata.normalize("NFKC", text or "").lower()
    tokens = _ASCII_WORD.findall(normalized)
    for run in _CJK_RUN.findall(normalized):
        tokens.extend(_cjk_terms(run))
    return tokens


def tokenize_words(text: str) -> list[str]:
    """返回英文词和中文词，不额外加入中文双字片段。

    该结果用于判断问题核心词是否真的被知识片段覆盖。
    """
    normalized = unicodedata.normalize("NFKC", text or "").lower()
    tokens = _ASCII_WORD.findall(normalized)
    jieba = _load_jieba()
    for run in _CJK_RUN.findall(normalized):
        if jieba is None:
            tokens.extend(
                run[index : index + 2]
                for index in range(max(len(run) - 1, 1))
            )
            continue
        tokens.extend(word for word in jieba.lcut(run) if word.strip())
    return tokens
