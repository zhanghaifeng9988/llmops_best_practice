
# 数据生命周期管线 · 实现与操作手册
## 一、总体架构
GitHub仓库 ──爬虫──▶ MongoDB ──CDC──▶ RabbitMQ ──消费者──▶ Milvus Lite
(源头)    (拉/克隆)  (原始层)  (推/oplog)  (传送带)   (向量化)    (向量层)  
                                                                    ▲
                                                  build脚本(全量重建)┘ 

## 二、3条事件路径
### 1、INSERT（新文件）
阶段	位置	机制
触发	重跑爬虫	文件不在 Mongo → bulk_insert
捕获	cdc.py	oplog insert 事件，带 fullDocument 全文
打包	cdc.py	加 type/entry_id(=_id)/operation 字段 → MQ
消费	rag_consumer.py	切块→encode→插向量

### 2、UPDATE（老文件改内容）
阶段	位置	机制
触发	重跑爬虫	文件存在但内容字符串不等 → existing.update()
更新	documents.py update()	update_one({_id}, {$set}) 原地改，不新增
捕获	cdc.py	full_document="updateLookup" 让 update 事件也带全文
消费	rag_consumer.py	按 entry_id 删旧向量 → 插新向量（与 insert 同路）
边界	内容清空	chunks 为空也先删旧向量（防残留）

### 3、DELETE（文档被删）
阶段	位置	机制
触发	Mongo 删文档	⚠️ 爬虫不会因仓库删文件而删 Mongo（backlog）
捕获	cdc.py	delete 事件无全文，只取 documentKey._id
打包	cdc.py	{type, entry_id, operation:"delete"}
消费	rag_consumer.py	按 entry_id 删向量，只删不插
entry_id 是贯穿三路的锚：Mongo 文档 id 存进 Milvus 每行向量，删改都靠它定位。

- 没通的半截（上游）：
仓库删文件 ──✗──▶ Mongo 删文档 ──✅──▶ CDC ──✅──▶ 消费者灭向量
        ↑
   爬虫没有对账逻辑，文件消失它不管，Mongo 文档赖着不走


## 三、关键设计点
幂等：爬虫 (repo_link, file_path) 去重；build 脚本先 drop 集合再建 → 重跑不重复
逐块向量缓存（embeddings_cache.pkl）：以块内容为键复用向量，改几个文件只算几块，免重算。
基础设施前置校验：先连 Milvus 建集合，再算向量（防白算）
Milvus Lite 单进程锁：同一时刻只一个进程开库 → build/搜索/消费者互斥，操作前停消费者
消费者防毒消息：成功 ack，异常 nack 不重投
模型：bge-base-zh-v1.5，768 维，512 token 上限 → 切块 400 字符防截断

## 四、操作命令速查
### 基础设施
docker compose up -d mongo1 mongo2 mongo3 mq data_cdc
grep mongo1 /etc/hosts   # 映射：127.0.0.1 mongo1 mongo2 mongo3 mq

### 全量重建（先停消费者）
HF_ENDPOINT=https://hf-mirror.com PYTHONPATH=src uv run --group rag python scripts/build_vector_index.py

### 增量消费（常驻）
HF_HUB_OFFLINE=1 PYTHONPATH=src uv run --no-sync --group rag python scripts/rag_consumer.py


### 触发增量：重爬目标仓库（新仓库、老仓库加文件、老文件改内容，都靠它）
PYTHONPATH=src:src/data_crawling uv run --no-sync python src/data_crawling/main.py

想爬别的仓库，三选一：
改 main.py 的 link
make local-ingest-data（批量爬 links.txt 里全部）
ingest_local_repo.py <本地路径>（大仓库免网络）


### CDC 改代码后必须重建容器
docker compose build data_cdc && docker compose up -d data_cdc

### 验货:尝试向量库内搜索问题（先停消费者释放锁）
HF_HUB_OFFLINE=1 PYTHONPATH=src uv run --no-sync --group rag python - <<'EOF'
from pymilvus import MilvusClient
from sentence_transformers import SentenceTransformer
from core.config import settings
m = SentenceTransformer(settings.EMBEDDING_MODEL_ID)
c = MilvusClient(settings.MILVUS_LITE_PATH)
c.load_collection("embedded_repository_files")   # 必须 load 才能搜
v = m.encode("你的问题", normalize_embeddings=True).tolist()
for h in c.search("embedded_repository_files", data=[v], limit=3,
                  output_fields=["repo_name","file_path","content"])[0]:
    print(h["distance"], h["entity"]["file_path"])
EOF


## 五、特征管线（Feature Streaming，替 Bytewax）
两个自写脚本，先批后增量：
- scripts/build_vector_index.py — 全量重建：Mongo 读文档 → 切块(400字/50重叠) → 逐块缓存向量 → Milvus 建表(FLAT+COSINE)入库。幂等，先 drop 再建。

- scripts/rag_consumer.py — 增量消费：MQ 消息 → 切块 → encode → 按 entry_id 删旧插新（insert/update 同路），delete 只删不插。常驻。


## 六、高级 RAG（src/core/rag/）
LLM：千问 Token Plan（OpenAI 兼容端点，config.OPENAI_BASE_URL）。
- milvus_retriever.py — 检索总指挥：self_query 抽作者 → 扩写 → 多路向量搜索（BM25+语义） → 按主键去重 → 精排，返回「内容+出处」。
- query_expanison.py — 问题扩写成 N 个（中文输出，喂中文 embedding）。
- self_query.py — 从问题抽作者名 → owner_id，供过滤。
- reranking.py — LLM 按相关性精排，留 top-k。
- generation.py — 拼 prompt → LLM 生成答案，带 [来源N] 引用溯源。
- prompt_templates.py — 上述组件的中文提示词模板。
五步闭环：①扩写 ②向量搜索 ③精排 ④生成 ⑤溯源。


## 七、评估与可观测性
1、Langfuse 初始化
src/core/observability.py 负责 Langfuse 客户端初始化，供评估脚本和业务代码共用：

从 settings 读取 LANGFUSE_PUBLIC_KEY、LANGFUSE_SECRET_KEY、LANGFUSE_HOST，显式构造 Langfuse 单例，避免 .env 未进入 os.environ 导致 @observe 拿不到客户端的问题。

init_tracing() 幂等：用 _initialized 标志位控制，重复调用不会重建客户端。两个 key 任一缺失时直接跳过初始化，不抛异常。

2、评估脚本
scripts/evaluate_rag.py 是当前唯一的评估入口，采用 LLM-as-Judge 方式打分，核心结构如下：

评估集：EVAL_QUESTIONS 中硬编码了 4 个问题，覆盖事实查询、操作流程、以及一个明显超出知识库范围的问题（“2026年诺贝尔物理学奖得主是谁?”），用于检验模型是否会因检索不到资料而编造答案。

两个指标：

|指标	|裁判问题	|防御目标|
|-----|----|-----|
|faithfulness（忠实度）|	答案是否完全基于检索到的 context，有无编造	| 幻觉 |
|relevance（相关性）|	答案是否切题回答了原始问题	| 答非所问 |
两个指标各自使用独立的中文 prompt，要求裁判模型只输出一个 0–1 的小数。judge() 函数通过 ||ChatOpenAI 调用裁判模型，temperature=0，解析失败时返回 0.0。

执行流程：对每个问题，先 retriever.retrieve_top_k(q, k=3) 取回 3 个片段，再 Generation.generate_response() 生成答案，然后把 context 与 answer 送入两个裁判 prompt 打分。

Langfuse 记录：每个问题创建一个名为 rag-eval 的 span（as_type="span"），在该 span 上：

lf.score_current_span(name="faithfulness", value=..., data_type="NUMERIC")

lf.score_current_span(name="relevance", value=..., data_type="NUMERIC")

span.update(input=q, output=answer)

跑完后 lf.flush() 确保数据上报。终端同时打印每个问题的忠实度、相关性和完整答案。

3、当前覆盖范围
按代码实际内容，评估侧覆盖了生成质量的两个维度（忠实度、相关性），通过 Langfuse 留存每个问题的打分与输入输出。监控侧目前体现为 Langfuse tracing 基础设施的初始化，代码中未见 MQ 积压、CDC 延迟、孤儿向量对账等管线层面的监控实现。


