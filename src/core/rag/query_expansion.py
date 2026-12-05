# （查询扩展）：它用一次 LLM 调用，
# 把用户一个原始问题改写成多个不同角度、
# 但语义相关的查询，用来提升后续向量检索的召回率。

from langfuse.langchain import CallbackHandler
from core.config import settings
from langchain_openai import ChatOpenAI

from core.rag.prompt_templates import QueryExpansionTemplate


class QueryExpansion:
    @staticmethod
    def generate_response(query: str, to_expand_to_n: int) -> list[str]:
        query_expansion_template = QueryExpansionTemplate()
        prompt = query_expansion_template.create_template(to_expand_to_n)
        model = ChatOpenAI(
            model=settings.OPENAI_MODEL_ID,
            api_key=settings.OPENAI_API_KEY,
            base_url=settings.OPENAI_BASE_URL,
            temperature=0,
        )
        chain = prompt | model
        chain = chain.with_config({"callbacks": [CallbackHandler()]})

        response = chain.invoke({"question": query})
        response = response.content

        queries = response.strip().split(query_expansion_template.separator)
        stripped_queries = [
            stripped_item for item in queries if (stripped_item := item.strip(" \\n"))
        ]

        return stripped_queries