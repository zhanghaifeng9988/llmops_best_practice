# 用原始 query 对 passages 重排，只保留最相关的 k 条，返回最终结果：top-k 文本碎片。
# 1 个问题 + 3 段手写候选文本,返回：排好序的文本,测试语句：
# run --no-sync --group rag python - <<'EOF'
# m core.rag.reranking import Reranker
# sages = [
#  "前端路由过滤：filterRoute 递归处理菜单权限。",
#  "爬虫去重：按 repo_link 和 file_path 查找已存在文档，内容相同则跳过 ，避免垃圾重复入库。",
#  "Node.js 用户路由：router.get 返回用户列表。",]
# ked = Reranker.generate_response("怎么防止爬虫抓回垃圾数据", passages, keep_top_k=2)
#  i, p in enumerate(ranked):
#  print(i, p[:50])
# EOF
from core.config import settings
from langchain_openai import ChatOpenAI

from core.rag.prompt_templates import RerankingTemplate


class Reranker:
    @staticmethod
    def generate_response(
        query: str, passages: list[str], keep_top_k: int
    ) -> list[str]:
        reranking_template = RerankingTemplate()
        prompt = reranking_template.create_template(keep_top_k=keep_top_k)
        model = ChatOpenAI(
            model=settings.OPENAI_MODEL_ID, 
            api_key=settings.OPENAI_API_KEY,
            base_url=settings.OPENAI_BASE_URL,
        )
        # 把 prompt 的输出，作为 model 的输入，串成一条可执行的链。
        chain = prompt | model
# 去掉 passages 里每个字符串的首尾空白，并过滤掉去空白后变成空字符串的项。
        stripped_passages = [
            stripped_item for item in passages if (stripped_item := item.strip())
        ]
        # 多个 passage 拼成一个长字符串
        passages = reranking_template.separator.join(stripped_passages)
        response = chain.invoke({"question": query, "passages": passages})
        response = response.content

        reranked_passages = response.strip().split(reranking_template.separator)
        stripped_passages = [
            stripped_item
            for item in reranked_passages
            if (stripped_item := item.strip())
        ]

        return stripped_passages