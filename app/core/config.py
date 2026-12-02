"""应用配置模块，从环境变量和 .env 文件加载设置。

所有可配置项集中管理，各模块通过导入 settings 单例访问。
支持 OpenAI 兼容接口、数据库路径、RAG 参数等配置。
"""

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """全局配置对象，供 API、数据库、RAG 和 LLM 模块统一使用。

    配置优先级：环境变量 > .env 文件 > 默认值
    """

    # LLM 相关配置
    openai_api_key: str | None = None           # OpenAI 兼容 API 密钥
    openai_base_url: str | None = None          # 自定义 API 端点（支持国产模型代理）
    use_real_llm: bool = False                  # 是否启用真实 LLM，False 时使用 mock 响应
    model: str = "gpt-4.1-mini"                 # 使用的模型名称

    # 应用运行配置
    debug: bool = True                          # 调试模式开关
    data_dir: str = "data"                      # 数据文件存储目录

    # 数据库配置
    database_url: str = "sqlite:///data/knowledge_agent.db"  # SQLite 数据库路径

    # Agent 行为参数
    max_history_messages: int = 8               # 传递给 LLM 的最大历史消息数
    top_k_chunks: int = 3                       # RAG 检索时返回的最相关片段数

    # 混合检索配置
    hybrid_candidate_k: int = 12                 # 每种检索器进入 RRF 融合的候选数
    hybrid_rrf_k: int = 60                       # RRF 平滑常数，常用默认值为 60
    hybrid_bm25_weight: float = 1.0              # BM25 排名在融合中的权重
    hybrid_vector_weight: float = 1.0            # 向量排名在融合中的权重
    hybrid_min_vector_similarity: float = 0.2    # 哈希向量最低余弦相似度
    hybrid_min_semantic_similarity: float = 0.56 # 语义模型最低余弦相似度
    chroma_path: str = "data/chroma"             # Chroma 持久化目录
    embedding_backend: str = "hashing"           # hashing 或 sentence-transformers
    embedding_model: str = "BAAI/bge-small-zh-v1.5"
    embedding_dimensions: int = 512

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


# 全局配置单例，整个应用共享
settings = Settings()
