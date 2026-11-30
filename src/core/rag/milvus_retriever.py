# 极简 Milvus 检索器，用于测试
# 测试语句如下：
# uv run --no-sync --group rag python - <<'EOF'
# from langchain_openai import ChatOpenAI
# from core.config import settings
#m = ChatOpenAI(
#    model=settings.OPENAI_MODEL_ID,
#    api_key=settings.OPENAI_API_KEY,
#    base_url=settings.OPENAI_BASE_URL,
#    temperature=0,
#)
#print(m.invoke("用一句话回答：你好，你是谁？").content)
#EOF

from pymilvus import MilvusClient
from sentence_transformers import SentenceTransformer

from core.config import settings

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