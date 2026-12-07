# llmops_best_practice

一个面向中文文档语料的 RAG / LLMOps 工程实践项目。目标不是演示“能问答”，而是把**数据如何可靠地流入向量库、如何被检索、如何被评估**这条链路做成可复现、可观测、可迭代的工程系统。

## 项目定位

大多数 RAG 示例停留在“批量灌库 → 检索 → 生成”的单向流程。本项目把**数据新鲜度**当作一等公民处理：

- 文档的 INSERT / UPDATE / DELETE 通过 CDC 链路增量同步到向量库；
- 索引构建具备幂等性，重复运行不会重复计算未变更的块；
- 检索侧采用稠密 + 稀疏（BM25）混合召回，并接入 rerank 精排；
- 评估接入 Langfuse，对忠实度与相关性做可追踪的量化打分。

它是一份学习型项目，但在数据管线与可运维性上按生产级系统的约束来设计。

## 核心特性

- **增量数据同步**：MongoDB oplog → RabbitMQ → 消费者 → Milvus，以 `entry_id` 为锚点贯穿三路变更。
- **幂等索引构建**：基于内容 MD5 指纹做逐块向量缓存，重跑时跳过未变更块。
- **混合检索**：稠密向量召回与 BM25 稀疏召回并行，融合后经 rerank 精排（融合策略与 rerank 模型以 `scripts/build_vector_index.py` 及检索模块为准）。
- **服务化**：FastAPI 对外提供检索/问答接口，Docker 化部署。
- **可观测评估**：LLM-as-judge 对 faithfulness / relevance 打分，写入 Langfuse 做链路追踪与回归分析。

## 架构总览
┌─────────────┐
文档源 ──────────▶│ MongoDB1  MongoDB2  MongoDB3│
(仓库/语料) └──────┬──────┘
│ oplog (CDC)
▼
┌─────────────┐
│ RabbitMQ │
└──────┬──────┘
│ 消费者
▼
┌──────────────────────────────────────────┐
│ Milvus (向量库) │
│ dense: bge-base-zh-v1.5 (768d) │
│ sparse: BM25 倒排 │
└──────────────────┬───────────────────────┘
│ 混合召回
▼
┌─────────┐
│ SelfQuery
  QueryExpansion
  Rerank │
└────┬────┘
│
▼
┌───────────────┐
│ FastAPI 服务 │──▶ Langfuse (trace + score)
└───────────────┘

## 目录结构
llmops_best_practice/
├── scripts/
│ └── build_vector_index.py # 索引构建：切块、嵌入、BM25、写入 Milvus
├── src/
│ ├── core/ # config / errors / logger_utils / mq 等基础模块
│ └── ... # 检索、服务、消费者等业务模块
├── evaluate_rag.py # RAG 评估脚本（LLM-as-judge + Langfuse）
├── journal.md # 开发日志与架构决策记录
├── README.md
└── ... # Docker / CI 等工程配置

## 快速开始

### 1. 环境准备

- Python 3.x
- MongoDB集群（需开启 oplog，用于 CDC）
- RabbitMQ 
- Milvus（开发环境可用 Milvus Lite；注意其单进程锁特性，build / 搜索 / 消费者需互斥运行）

### 2. 配置

配置通过 `src/core/config.py` 集中管理，关键项包括：

| 配置项 | 说明 |
|---|---|
| MongoDB 连接 | 文档源与 oplog 监听 |
| RabbitMQ 连接 | CDC 消息队列 |
| Milvus 连接 | 向量库地址与集合名 |
| 嵌入模型 | `bge-base-zh-v1.5`，768 维，512 token |
| 切块参数 | 段落切分、合并阈值、重叠长度（以代码为准） |
| 检索参数 | top-k、混合融合权重、rerank 模型（以代码为准） |

> 具体环境变量名与默认值请以 `src/core/config.py` 为准。

### 3. mongo中全量数据，构建向量库

python scripts/build_vector_index.py

该脚本会完成：文档读取 → 切块 → MD5 缓存校验 → 向量化 → BM25 索引构建 → 写入 Milvus。

### 4. 启动服务
bash
### 以实际 Docker / 启动脚本为准
docker compose up -d



### 5. 运行评估
bash
python evaluate_rag.py

评估结果会写入 Langfuse，可在对应 trace 中查看 faithfulness 与 relevance 分数。


## 核心链路说明
### 1.索引构建与切块
scripts/build_vector_index.py 当前采用段落级切块：按空行切段，合并至目标长度，超长部分带重叠硬切，过短碎片丢弃。构建流程先校验 Milvus 连接再计算向量，并用内容指纹避免重复嵌入。

### 2.混合检索与精排
检索侧同时走稠密向量召回与 BM25 稀疏召回，两路结果融合后进入 rerank 精排，再交给生成环节。混合检索用于覆盖语义相似与精确词项匹配两类需求，rerank 用于在候选集上做更细粒度的相关性排序。

### 3.CDC 增量同步
INSERT：新文档写入 Mongo 后，经 RabbitMQ 触发向量插入。

UPDATE：按 entry_id 先删除旧向量，再插入新向量。

DELETE：按 entry_id 删除对应向量。

删除先于写入的显式处理，用于避免向量库中残留孤儿向量导致的静默检索退化。

### 4.评估与可观测性
evaluate_rag.py 使用 LLM-as-judge 对生成结果打分，指标包括 faithfulness（忠实度）与 relevance（相关性）。

分数通过 score_current_span 写入 Langfuse，检索与生成过程以 span 形式记录，便于定位问题环节。

### 5.已知限制与路线图
当前项目在 Evaluation 与 Governance 维度仍处于原型级，以下为明确的改进方向：

- 扩充评估集：现有评估样本量过小，需覆盖更多查询类型与难度分布。
- 补齐检索侧指标：增加 context precision / context recall，使“检索是否召回正确内容”可度量，而不仅评生成侧。
- 评估接入 CI 门禁：将评估绑定到切块策略、嵌入模型、检索参数的变更触发点，形成回归基线。
- 切块策略结构化：引入 Markdown 标题层级、代码块边界等结构感知切分，替代全局单一参数。
- 完善 README 与文档：补齐使用说明与架构决策记录。
- 上游删除对账（仓库删文件触发 Mongo 删文档）为已知缺口，暂不在当前迭代范围内。

### 6.参考
架构决策与踩坑记录见 journal.md

嵌入模型：bge-base-zh-v1.5

向量库：Milvus（开发环境 Milvus Lite）