# 从多种格式的文档中提取纯文本内容，并做统一的清洗处理
# 包含:非扫描件生成的pdf  、 docx文件

from pathlib import Path

import docx
import pymupdf4llm


def extract_docx(path: str) -> str:
    document = docx.Document(path) 
    # 提取所有非空段落的文本。
    parts = [p.text for p in document.paragraphs if p.text.strip()]
    # 把表格内容也提取出来：每一行用 | 拼接单元格，作为独立段落加入结果。
    for table in document.tables:
        for row in table.rows:
            cells = [c.text.strip() for c in row.cells if c.text.strip()]
            if cells:
                parts.append(" | ".join(cells))
    return "\n\n".join(parts) #  用双换行 \n\n 连接所有段落。

# 解析 PDF 文档
def extract_pdf(path: str) -> str:
    return pymupdf4llm.to_markdown(path)

# 统一清洗
def clean_text(text: str) -> str:
    text = text.replace("\x00", "") # 删除空字符 \x00
    lines = [ln.rstrip() for ln in text.splitlines()] # 去掉每行末尾的空白字符
    cleaned = "\n".join(lines)
    while "\n\n\n" in cleaned:#把连续 3 个以上换行压缩成 2 个（即最多保留一个空行）。
        cleaned = cleaned.replace("\n\n\n", "\n\n")
    return cleaned.strip() # 最终 strip() 去掉首尾空白。

#  统一入口
def extract_text(full_path: str) -> str:
    suffix = Path(full_path).suffix.lower()
    if suffix == ".docx":
        raw = extract_docx(full_path)
    elif suffix == ".pdf":
        raw = extract_pdf(full_path)
    else:
        with open(full_path, "r", errors="ignore") as f:
            raw = f.read() # 其他格式（如 .txt、.md）→ 直接按文本读取
    return clean_text(raw)