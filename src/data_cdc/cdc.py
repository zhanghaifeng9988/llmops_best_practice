import json
import logging

from bson import json_util
from config import settings
from core.db.mongo import MongoDatabaseConnector
from core.logger_utils import get_logger
from core.mq import publish_to_rabbitmq

logger = get_logger(__file__)


def stream_process():
    try:
        client = MongoDatabaseConnector()
        db = client["twin"]
        logging.info("Connected to MongoDB.")

        # Watch changes in a specific collection || match 过滤留 insert、update、delete
        # full_document="updateLookup"：update 事件默认只带改了哪些字段，
        # 加这个参数让 Mongo 把改完后的完整文档也附上，下游才能拿到全文
        changes = db.watch(
            [{"$match": {"operationType": {"$in": ["insert", "update", "delete"]}}}],
            full_document="updateLookup",
        )
        for change in changes: # 阻塞式循环，没事件就挂着等，有事件立刻醒
            data_type = change["ns"]["coll"] #取集合名

            if data_type not in ["articles", "posts", "repository_files"]:
                logging.info(f"Unsupported data type: '{data_type}'")
                continue

            op = change["operationType"]
            if op == "delete":
                # 文档已删，没有全文，只有身份证号
                payload = {
                    "type": data_type,
                    "entry_id": str(change["documentKey"]["_id"]),
                    "operation": "delete",
                }
            else:
                entry_id = str(change["fullDocument"]["_id"])  # Convert ObjectId to string
                change["fullDocument"].pop("_id") # 删掉原 _id
                change["fullDocument"]["type"] = data_type
                change["fullDocument"]["entry_id"] = entry_id
                change["fullDocument"]["operation"] = op
                payload = change["fullDocument"]

            # Use json_util to serialize the document
            data = json.dumps(payload, default=json_util.default)
            logger.info(
                f"Change detected and serialized for a data sample of type {data_type} ({op})."
            )

            # Send data to rabbitmq  交给core/mq.py
            publish_to_rabbitmq(queue_name=settings.RABBITMQ_QUEUE_NAME, data=data)
            logger.info(f"Data of type '{data_type}' published to RabbitMQ.")

    except Exception as e:
        logger.error(f"An error occurred: {e}")


if __name__ == "__main__":
    stream_process()