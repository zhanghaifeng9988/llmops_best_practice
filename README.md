###2026年12月11日更新，置顶，必读###
**突然想起个事情来**，今天我把本项目中，用于获取我的远程仓库中资料的链接地址去掉了1个，那个是私有地址，不便公开。
从而也带来了另1个显而易见的情况：本项目中，没有获取本地磁盘目录中的非结构化数据资料的专门脚本，如果哪位大神愿意PR1个，我是不甚欢喜的。不过也没关系，大家也可以模仿我，为了给自己本地的资料库做备份，将资料库做成仓库，并push到github上，这样，你如果
使用这个项目，那么就不需要再自己写脚本提取本地非结构资料了。
**顺便再啰嗦一点**：本项目中的pdf转换器工具是针对文本pdf的，如果是扫描件，一定需要OCR能力的工具来进行数据转换，
这种工具市面上应该很多，但应该都比较重，朋友们可以根据自己的情况酌情测试。


！！！###---***正文***---###！！！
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
|本地及远程仓库数据采集| 包括作者个人的开源项目代码，学习资料等|
| MongoDB 连接 | 文档源与 oplog 监听 |
| RabbitMQ 连接 | CDC 消息队列 |
| Milvus 连接 | 向量库地址与集合名 |
| 嵌入模型 | `bge-base-zh-v1.5`，768 维，512 token |
| 切块参数 | 段落切分、合并阈值、重叠长度（以代码为准） |
| 检索参数 | top-k、混合融合权重、rerank 模型（以代码为准） |

> 具体环境变量名与默认值请以 `src/core/config.py` 为准。

### 4. 启动服务
bash
### 以实际 Docker / 启动脚本为准
docker compose up -d

### 3.数据采集
#### 数据采集：GitHub 仓库与文章爬取
src/data_crawling 是文档进入 MongoDB 的入口。
它被部署为一个 AWS Lambda 函数，根据传入的链接自动分派到对应的爬虫，而不是一个常驻的扫描进程。

- 调度逻辑
入口在 main.py 的 handler(event, context)，事件体需要提供 user 和 link 两个字段。CrawlerDispatcher 按链接类型注册爬虫，当前注册情况是：

github → GithubCrawler：处理 GitHub 仓库链接，对应你描述的“git clone 远程仓库”。

medium → CustomArticleCrawler：处理 Medium 文章链接。

linkedin 的注册在代码中被注释，当前未启用。

crawlers/ 目录下另有 parsers.py，负责 PDF 和 DOCX 的文本提取。采集范围不限于仓库和网页文章，本地或远程的 PDF / DOCX 文档也具备解析能力。

- 运行方式
由于入口是 Lambda 的 handler，本地调试通过 Docker 模拟 Lambda 调用。Makefile 提供了对应的 target（见下一节）。也可以直接向 handler 传入事件体运行，main.py 末尾自带了一个 GitHub 仓库的示例事件。

- Makefile 功能说明
Makefile 从 .env 读取变量并导出为环境变量，核心 target 覆盖三类操作。

- 基础设施

make local-start	构建并后台启动 docker-compose.yml 中的本地基础设施
make local-stop	停止并移除容器

- 数据采集

make local-test-github	向本地 Lambda（Docker 模拟）发送一个 GitHub 仓库链接进行采集测试
make local-ingest-data	读取 data/links.txt 中的每一行链接，逐条调用本地 Lambda 完成批量采集，每条之间 sleep 2 秒

### 4. mongo中全量数据，构建向量库

python scripts/build_vector_index.py

该脚本会完成：文档读取 → 切块 → MD5 缓存校验 → 向量化 → BM25 索引构建 → 写入 Milvus。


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


