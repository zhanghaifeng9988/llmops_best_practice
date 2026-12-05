# 从问题里抽出"作者是谁"，转成 owner_id，供向量搜索做过滤（"只搜某人的笔记"）。

from core.config import settings
from langchain_openai import ChatOpenAI
# CallbackHandler充当 Langfuse 与 LangChain 之间的“监听器/翻译器”，把 LangChain 内部执行步骤自动记录并上报到 Langfuse。
from langfuse.langchain import CallbackHandler

import core.logger_utils as logger_utils
from core import lib
from core.db.documents import UserDocument
from core.rag.prompt_templates import SelfQueryTemplate

logger = logger_utils.get_logger(__name__)


class SelfQuery:
    @staticmethod
    def generate_response(query: str) -> str | None:
        prompt = SelfQueryTemplate().create_template()
        model = ChatOpenAI(
            model=settings.OPENAI_MODEL_ID,
            base_url=settings.OPENAI_BASE_URL,
            api_key=settings.OPENAI_API_KEY,
            temperature=0,
        )
        chain = prompt | model
        chain = chain.with_config({"callbacks": [CallbackHandler()]})

        response = chain.invoke({"question": query})
        response = response.content
        user_full_name = response.strip("\n ")

        if user_full_name == "none":
            return None

        logger.info(
            "Successfully extracted the user full name from the query.",
            user_full_name=user_full_name,
        )
        first_name, last_name = lib.split_user_full_name(user_full_name)
        logger.info(
            "Successfully extracted the user first and last name from the query.",
            first_name=first_name,
            last_name=last_name,
        )
        user_id = UserDocument.get_or_create(first_name=first_name, last_name=last_name)

        return user_id