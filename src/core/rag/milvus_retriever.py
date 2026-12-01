# 极简 Milvus 向量检索器
# 测试向量检索的语句：
#HF_HUB_OFFLINE=1 uv run --no-sync --group rag python - <<'EOF'
#from core.rag.milvus_retriever import MilvusRetriever
#r = MilvusRetriever()
#for h in r.search("怎么防止爬虫抓回垃圾数据", k=3):
#    print(f"{h['distance']:.3f} | {h['entity']['file_path']}")
#EOF
from pymilvus import MilvusClient
from sentence_transformers import SentenceTransformer

from core.config import settings
from core.rag.query_expansion import QueryExpansion
from core.rag.reranking import Reranker
from core.rag.self_query import SelfQuery

COLLECTION = "embedded_repository_files"


class MilvusRetriever:
    def __init__(self) -> None:
        self._model = SentenceTransformer(
            settings.EMBEDDING_MODEL_ID, device=settings.EMBEDDING_MODEL_DEVICE
        )
        self._client = MilvusClient(settings.MILVUS_LITE_PATH)
        self._client.load_collection(COLLECTION)
# normalize_embeddings=True 的意思是：把编码出来的向量做 L2 归一化，使其长度为 1（单位向量）。
    def search(self, query: str, k: int = 5, owner_id: str | None = None) -> list:
        query_vector = self._model.encode(query, normalize_embeddings=True).tolist()
        query_filter = f'owner_id == "{owner_id}"' if owner_id else ""
        hits = self._client.search(
            COLLECTION,
            data=[query_vector],
            limit=k, # 最多返回 k 个最相似的 chunk
            filter=query_filter,
            output_fields=["repo_name", "file_path", "content", "owner_id"],
        )
        return hits[0]

    def retrieve_top_k(self, query: str, k: int = 5, expand_to: int = 3, owner_id: str | None = None) -> list[dict]:
        if owner_id is None:
            owner_id = SelfQuery.generate_response(query)
        queries = QueryExpansion.generate_response(query, to_expand_to_n=expand_to)
        merged = {}
        for q in queries:
            for hit in self.search(q, k=k, owner_id=owner_id):
                merged[hit["id"]] = hit#合并去重
        # 从合并后的 hit 里取出 entity.content，组成 passages 列表。
        meta = {h["entity"]["content"].strip(): h["entity"] for h in merged.values()}
        ranked = Reranker.generate_response(query, list(meta.keys()), keep_top_k=k)
        results = []
        for p in ranked:
            entity = meta.get(p.strip())
            if entity:
                results.append(
                    {"content": entity["content"], "repo_name": entity["repo_name"], "file_path": entity["file_path"]}
                )
        return results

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