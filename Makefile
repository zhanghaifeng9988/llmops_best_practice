# 把 .env 文件内容原样贴进来。
# .env 里是 KEY=value 格式，恰好和 Makefile 变量语法兼容，于是这些键值都成了 make 变量。
include .env
# 把 .env 里的变量导出为环境变量。eval是make的内置函数，把文本展开后，当作 Makefile 语句重新解析执行。
$(eval export $(shell sed -ne 's/ *#.*$$//; /./ s/=.*$$// p' .env))

PYTHONPATH := $(shell pwd)/src

#install: # Create a local Poetry virtual environment and install all required Python dependencies.
#	poetry env use 3.11
#	poetry install --without superlinked_rag

help:
	@grep -E '^[a-zA-Z0-9 -]+:.*#'  Makefile | sort | while read -r l; do printf "\033[1;32m$$(echo $$l | cut -f 1 -d':')\033[00m:$$(echo $$l | cut -f 2- -d'#')\n"; done

# ======================================
# ------- Docker Infrastructure --------
# ======================================

local-start: # Build and start your local Docker infrastructure.
	docker compose -f docker-compose.yml up --build -d

local-stop: # Stop your local Docker infrastructure.
	docker compose -f docker-compose.yml down --remove-orphans

# ======================================
# ---------- Crawling Data -------------
# ======================================

local-test-github: # Make a call to your local AWS Lambda (hosted in Docker) to crawl a Github repository.
	curl -X POST "http://localhost:9010/2015-03-31/functions/function/invocations" \
	  	-d '{"user": "zhang haifeng", "link": "https://github.com/zhanghaifeng9988/llmops_best_practice"}'

local-ingest-data: # Ingest all links from data/links.txt by calling your local AWS Lambda hosted in Docker.
	while IFS= read -r link || [ -n "$$link" ]; do \
		[ -z "$$link" ] && continue; \
		echo "Processing: $$link"; \
		curl -X POST "http://localhost:9010/2015-03-31/functions/function/invocations" \
				-d "{\"user\": \"zhang haifeng\", \"link\": \"$$link\"}"; \
		echo "\n"; \
		sleep 2; \
	done < data/links.txt

# ======================================
# -------- RAG Feature Pipeline --------
# ======================================
手动执行脚本：src/core/rag/milvus_retriever.py
