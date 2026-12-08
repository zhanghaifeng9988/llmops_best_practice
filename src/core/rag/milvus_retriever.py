# 极简 Milvus 向量检索器
# 测试向量检索的语句：
#HF_HUB_OFFLINE=1 uv run --no-sync --group rag python - <<'EOF'
#from core.rag.milvus_retriever import MilvusRetriever
#r = MilvusRetriever()
#for h in r.search("怎么防止爬虫抓回垃圾数据", k=3):
#    print(f"{h['distance']:.3f} | {h['entity']['file_path']}")
#EOF
import asyncio
import logging
from concurrent.futures import ThreadPoolExecutor
from pymilvus import AnnSearchRequest, RRFRanker,MilvusClient
from sentence_transformers import SentenceTransformer
from langfuse import observe
from core.config import settings
from core.rag.query_expansion import QueryExpansion
from core.rag.reranking import Reranker
from core.rag.self_query import SelfQuery

logger = logging.getLogger(__name__)
COLLECTION = "embedded_repository_files"

# 全局线程池：跑所有同步阻塞操作（encode、milvus search、同步 LLM 调用）
# max_workers 不要太大，避免 embedding 模型和 Milvus 连接被打爆
executor = ThreadPoolExecutor(max_workers=8)

class MilvusRetriever:
    def __init__(self) -> None:
      # 模型只加载一次，不要每次检索重新加载
        self._model = SentenceTransformer(
            settings.EMBEDDING_MODEL_ID, device=settings.EMBEDDING_MODEL_DEVICE
        )
        self._client = MilvusClient(settings.MILVUS_LITE_PATH)
        self._client.load_collection(COLLECTION)

    # ================= 底层检索（同步，扔线程池里跑） ================
    def _encode(self, text: str) -> list[float]:
        """向量化（CPU/GPU 密集，必须放线程池，否则会卡死事件循环）"""
        return self._model.encode(
            text, normalize_embeddings=True, batch_size=16
        ).tolist()
# normalize_embeddings=True 的意思是：把编码出来的向量做 L2 归一化，使其长度为 1（单位向量）。
    def search(self, query: str, k: int = 5, owner_id: str | None = None) -> list:
        query_vector = self._encode(query)
        query_filter = f'owner_id == "{owner_id}"' if owner_id else ""

        # 稠密召回请求：bge 向量，余弦相似度
        dense_req = AnnSearchRequest(
            data=[query_vector],
            anns_field="vector",
            param={"metric_type": "COSINE"},
            expr=query_filter,
            limit=k,
        )
        # 稀疏召回请求：BM25。sparse 字段由 BM25 function 驱动，
        # 检索时直接喂原始字符串，Milvus 会走同一个 jieba 分词器
        sparse_req = AnnSearchRequest(
            data=[query],
            anns_field="sparse",
            param={"metric_type": "BM25"},
            expr=query_filter,
            limit=k,
        )

        # RRF 融合：把两路排序变成"倒数排名分"再相加，
        # 对稠密/稀疏分值尺度差异天然免疫，不需要归一化
        ranker = RRFRanker(60)

        try:
            hits = self._client.hybrid_search(
                COLLECTION,
                reqs=[dense_req, sparse_req],
                ranker=ranker,
                limit=k,
                output_fields=["repo_name", "file_path", "content", "owner_id"],
            )
        except Exception:
            # 兜底：hybrid_search 不可用（如 pymilvus 版本过低）时退化为纯稠密
            logger.warning("hybrid_search 失败，退化为稠密检索", exc_info=True)
            hits = self._client.search(
                COLLECTION,
                data=[query_vector],
                limit=k,
                filter=query_filter,
                output_fields=["repo_name", "file_path", "content", "owner_id"],
            )
        return hits[0]
# ================= 对外接口（异步，供 FastAPI / LangChain 调用） =================
    @observe(name="retrieve_top_k")
    async def retrieve_top_k(self, query: str, k: int = 5, expand_to: int = 3, owner_id: str | None = None) -> list[dict]:
        # "获得当前这个正在运行的事件循环的引用，用它来派活"，只能在 async 函数里用
        loop = asyncio.get_running_loop() 

        # =====  SelfQuery 和 QueryExpansion 并行 =====
        tasks = []
        if owner_id is None: # 事件循环把阻塞任务扔给 executor 的线程去跑
            tasks.append(loop.run_in_executor(executor, SelfQuery.generate_response, query))
        else:
            tasks.append(asyncio.sleep(0, result=owner_id))  # 已有 owner_id，不占 LLM 调用

        tasks.append(
            loop.run_in_executor(
                executor, QueryExpansion.generate_response, query, expand_to
            )
        )

        results = await asyncio.gather(*tasks, return_exceptions=True)

        # 异常处理：某一步失败不能拖死整体
        if isinstance(results[0], Exception):
            if owner_id is None:
                logger.warning(f"SelfQuery 失败，放弃 owner 过滤: {results[0]}")
                owner_id_final = None
            else:
                owner_id_final = owner_id
        else:
            owner_id_final = results[0]

        if isinstance(results[1], Exception):
            logger.warning(f"QueryExpansion 失败，只用原始 query: {results[1]}")
            queries = [query]
        else:
            queries = results[1]

        # =====  所有改写 query 的 encode+search 并行 =====
        search_tasks = [
            loop.run_in_executor(executor, self.search, q, k, owner_id_final)
            for q in queries
        ]
        hit_lists = await asyncio.gather(*search_tasks, return_exceptions=True)

        merged: dict = {}
        for hits in hit_lists:
            if isinstance(hits, Exception):
                logger.warning(f"单路检索失败，跳过: {hits}")
                continue
            for hit in hits:
                merged[hit["id"]] = hit

        if not merged:
            return []

        # ===== ④ Reranker（同步 LLM 调用，扔线程池） =====
        meta = {
            h["entity"]["content"].strip(): h["entity"] for h in merged.values()
        }
        try:
            ranked = await loop.run_in_executor(
                executor, Reranker.generate_response, query, list(meta.keys()), k
            )
        except Exception as e:
            logger.warning(f"Reranker 失败，退化为按检索分数排序: {e}")
            ranked = list(meta.keys())[:k]

        results_out = []
        for p in ranked:
            entity = meta.get(p.strip())
            if entity:
                results_out.append(
                    {
                        "content": entity["content"],
                        "repo_name": entity["repo_name"],
                        "file_path": entity["file_path"],
                    }
                )
        return results_out

    def close(self) -> None:
        """关闭时释放连接（可选）"""
        try:
            self._client.close()
        except Exception:
            pass

#按执行顺序：
#
#补全 owner_id：如果调用方没传，就用 SelfQuery.generate_response(query) 从 query 里抽作者，转成 owner_id。
#
#Query Expansion：用 LLM 把原 query 扩展成 expand_to 个变体。
#
#多路召回：对每个扩展查询分别调 self.search(q, k=k, owner_id=owner_id)，每个查询召回 k 条。
#
#合并去重：用 merged 字典，以 hit["id"] 为键去重。多个查询召回到同一个 chunk 只保留一份。
#
#提取文本：从合并后的 hit 里取出 entity.content，组成 passages 列表。
#
#Reranking：调 Reranker.generate_response(query, passages, keep_top_k=k)，用原始 query 对 passages 重排，只保留最相关的 k 条，返回最终结果。    