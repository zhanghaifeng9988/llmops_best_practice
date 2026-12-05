#  RAG 链路的最后一步：生成答案（Generation）
# 把前面检索、重排后的 passages 拼成上下文，
# 连同用户问题一起塞进 prompt，调用 LLM 生成最终回答。
from langchain_openai import ChatOpenAI
from langfuse import observe
from core.config import settings


class Generation:
    @staticmethod
    @observe(name="generation", as_type="generation")
    def generate_response(query: str, passages: list[dict]) -> str:
        context = "\n\n".join(
            f"[来源{i + 1}: {p['repo_name']}/{p['file_path']}]\n{p['content']}"
            for i, p in enumerate(passages)
        )
        prompt = f"""你是用户的数字分身。请仅根据下面提供的资料回答问题。
如果资料不足以回答，就直接说"资料中没有相关信息"，不要编造。
回答时请在相关句子末尾用 [来源N] 标注依据（N对应资料编号）。

资料：
{context}

问题：{query}

请用中文简洁回答："""
        model = ChatOpenAI(
            model=settings.OPENAI_MODEL_ID,
            api_key=settings.OPENAI_API_KEY,
            base_url=settings.OPENAI_BASE_URL,
            temperature=0,
        )
        return model.invoke(prompt).content