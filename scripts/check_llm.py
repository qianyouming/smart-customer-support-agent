"""检查真实 LLM 配置是否可用。

未配置密钥时返回退出码 2；配置完成后会发起一次最小请求，验证接口可用性。
"""

from app.core.config import settings
from app.llm.client import active_generation_mode, generate_answer


def main() -> None:
    mode = active_generation_mode()
    print(f"generation_mode={mode}")
    print(f"use_real_llm={settings.use_real_llm}")
    print(f"base_url_configured={bool(settings.openai_base_url)}")
    print(f"api_key_configured={bool(settings.openai_api_key)}")
    print(f"model={settings.model}")

    if mode != "llm":
        print("真实 LLM 尚未启用；请设置 USE_REAL_LLM、OPENAI_API_KEY 和模型配置。")
        raise SystemExit(2)

    answer = generate_answer("只回复：LLM_OK", context=None)
    print(f"response={answer.strip()}")
    if not answer.strip():
        raise SystemExit(1)


if __name__ == "__main__":
    main()
