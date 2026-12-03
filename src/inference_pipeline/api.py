from contextlib import asynccontextmanager
import logging

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from core.rag.generation import Generation
from core.rag.milvus_retriever import MilvusRetriever

logger = logging.getLogger(__name__)

retriever: MilvusRetriever | None = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    global retriever
    try:
        retriever = MilvusRetriever()
    except Exception:
        logger.exception("MilvusRetriever 初始化失败")
        raise
    try:
        yield # ASGI 服务器（比如 uvicorn）启动时，会调用 lifespan 这个上下文管理器，执行到 yield 暂停。此时 FastAPI 开始接收请求。
    finally: # 当 uvicorn 收到关闭信号（Ctrl+C、SIGTERM、容器被停止、进程退出）,跑 finally 里的清理代码。
        retriever = None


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
def query(req: QueryRequest):
    if retriever is None:
        raise HTTPException(status_code=503, detail="检索器尚未初始化")

    try:
        passages = retriever.retrieve_top_k(req.question, k=req.k)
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