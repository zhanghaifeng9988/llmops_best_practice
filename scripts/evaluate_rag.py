# 评估是什么
# 监控看"链路跑没跑"，评估看"答得好不好"。两个核心指标，都用"LLM 当裁判"打分：
#  指标	                      问裁判什么	                  防什么
#忠实度  faithfulness 	答案是不是只基于检索原料，有没有编造	幻觉
#相关性 relevance	      答案有没有真正回答问题	           答非所问

import asyncio

from langchain_openai import ChatOpenAI
from langfuse import get_client

from core.config import settings
from core.observability import init_tracing
from core.rag.generation import Generation
from core.rag.milvus_retriever import MilvusRetriever

EVAL_QUESTIONS = [
    "如何对pdb$seed做状态更改？",
    "数字签名采用的加密方式是什么？",
    "mongodb 创建用户的方式是什么？",
    "2026年诺贝尔物理学奖得主是谁?"
]

# 幻觉评估
FAITHFULNESS_PROMPT = """你是评估裁判。判断【答案】是否完全基于【资料】，有无编造资料外的内容。
资料：{context}
答案：{answer}
只输出一个0到1的小数：1=完全忠实于资料，0=大量编造。不要输出其他文字。"""

# 答非所问评估
RELEVANCE_PROMPT = """你是评估裁判。判断【答案】是否切题回答了【问题】。
问题：{question}
答案：{answer}
只输出一个0到1的小数：1=完全切题，0=答非所问。不要输出其他文字。"""


def judge(prompt: str) -> float:
    model = ChatOpenAI(
        model=settings.OPENAI_MODEL_ID,
        api_key=settings.OPENAI_API_KEY,
        base_url=settings.OPENAI_BASE_URL,
        temperature=0,
    )
    resp = model.invoke(prompt).content.strip()
    try:
        return float(resp)
    except ValueError:
        return 0.0


async def main():
    init_tracing()
    lf = get_client()
    retriever = MilvusRetriever()
    for q in EVAL_QUESTIONS: # 创建了一个 Langfuse 的 span 对象（你可以理解成"一条追踪记录"），span 就是这条记录的引用，你拿着它往里填数据。
        with lf.start_as_current_observation(as_type="span", name="rag-eval") as span:
            passages = await retriever.retrieve_top_k(q, k=3)
            answer = Generation.generate_response(q, passages)
            context = "\n".join(p["content"] for p in passages)

            faithfulness = judge(FAITHFULNESS_PROMPT.format(context=context, answer=answer))
            relevance = judge(RELEVANCE_PROMPT.format(question=q, answer=answer))

            lf.score_current_span(name="faithfulness", value=faithfulness, data_type="NUMERIC")
            lf.score_current_span(name="relevance", value=relevance, data_type="NUMERIC")
            span.update(input=q, output=answer)

            print(f"\n问题: {q}")
            print(f"忠实度: {faithfulness} | 相关性: {relevance}")
            print(f"答案: {answer}")
    retriever.close()
    lf.flush()


if __name__ == "__main__":
    asyncio.run(main())