# LLM 可观测性：追踪+评估，用 Langfuse，初始化模块
# 用 settings 显式建好 Langfuse 单例（解决 .env 不进 os.environ 的坑），
# @observe 才能拿到它。幂等，重复调不重建。
from langfuse import Langfuse

from core.config import settings

_initialized = False


def init_tracing() -> None:
    global _initialized
    if _initialized:
        return
    if settings.LANGFUSE_PUBLIC_KEY and settings.LANGFUSE_SECRET_KEY:
        Langfuse(
            public_key=settings.LANGFUSE_PUBLIC_KEY,
            secret_key=settings.LANGFUSE_SECRET_KEY,
            base_url=settings.LANGFUSE_HOST,
        )
        _initialized = True