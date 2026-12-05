from contextlib import asynccontextmanager
import logging
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from core.rag.generation import Generation
from core.rag.milvus_retriever import MilvusRetriever
from core.observability import init_tracing

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
    handlers=[logging.StreamHandler()]
)
logger = logging.getLogger(__name__)
retriever: MilvusRetriever | None = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    global retriever
    # ===== 启动阶段：服务接收请求前执行 =====
    init_tracing()
    # retriever = MilvusRetriever()
    try:
        retriever = MilvusRetriever() # 启动时加载 embedding 模型，避免首个请求才加载
        logger.info("MilvusRetriever 初始化成功")
    except Exception:
        logger.exception("MilvusRetriever 初始化失败")
        raise
    yield 
    # ===== 停止阶段：服务停止时执行 =====
    try:
        retriever.close()
        logger.info("retriever 关闭成功")
    except Exception:
        logger.exception("retriever 关闭失败")
    finally:
        retriever = None
    logger.info("服务已关闭，资源已清理")


app = FastAPI(title="LLM Twin RAG", lifespan=lifespan)


class QueryRequest(BaseModel):
    question: str
    k: int = 3


class QueryResponse(BaseModel):
    answer: str
    sources: list[dict]


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/query", response_model=QueryResponse)
async def query(req: QueryRequest):
    if retriever is None:
        raise HTTPException(status_code=503, detail="检索器尚未初始化")
    try:
        passages = await retriever.retrieve_top_k(req.question, k=req.k)
    except Exception as e:
        logger.exception("检索失败: query=%r", req.question)
        raise HTTPException(status_code=502, detail="检索服务调用失败") from e

    if not passages:
        raise HTTPException(status_code=404, detail="未检索到相关内容")

    try:
        answer = Generation.generate_response(req.question, passages)
    except Exception as e:
        logger.exception("生成失败: query=%r", req.question)
        raise HTTPException(status_code=502, detail="生成服务调用失败") from e

    sources = [
        {"repo_name": p.get("repo_name"), "file_path": p.get("file_path")}
        for p in passages
    ]
    return QueryResponse(answer=answer, sources=sources)