"""从本轮需求和可验证的构建结果抽取摘要，优先召回同项目的相关历史。"""
from __future__ import annotations

import logging
import math
import re

from .memory_store import CATEGORIES

logger = logging.getLogger(__name__)

# 仅用明示的用户陈述生成候选记录；“确认”和“完成”标签不由模型推测。
_TOPICS = {
    "decisions": r"决定|改用|替换|迁移|弃用|取舍",
    "completed": r"已完成|验收通过|已交付",
    "pending": r"待办|待处理|尚未|未解决|报错|bug|todo",
    "repairs": r"修复|排错|回滚|修正|fix\b",
    "database": r"数据库|索引|表结构|字段|sql|redis|mongo",
    "style": r"编码规范|缩进|注释|命名|格式化|lint|pep8",
    "architecture": r"架构|微服务|框架|模块|前端|后端|fastapi|react|vue",
    "requirements": r"需求|要求|必须|禁止|需要|实现|支持",
}
# 离线无向量模型时也能匹配常见同义概念。中文双字片段保留领域名和标识符信息。
_CONCEPTS = (
    ("登录", "登陆", "登入", "鉴权", "认证", "login", "auth"),
    ("数据库", "存储", "持久化", "sql", "表结构"),
    ("测试", "用例", "pytest", "test"),
    ("报错", "异常", "故障", "错误", "error", "bug"),
    ("前端", "页面", "界面", "ui"),
)


def brief(text: str, limit: int = 180) -> str:
    """摘要不保留代码块，过滤常见凭证赋值；不能替代用户对敏感内容的检查。"""
    text = re.sub(r"```.*?(?:```|$)", " ", text, flags=re.S)
    text = re.sub(r"(?i)(password|token|api[_-]?key|secret|密码)\s*[:=：]\s*\S+", r"\1=[已隐藏]", text)
    text = " ".join(text.split())
    if len(text) <= limit:
        return text
    return text[:limit // 2] + "…" + text[-(limit // 2 - 1):]


def summarize(current: str, meta: dict) -> list[tuple[str, str]]:
    """抽取每个主题最后一句，单次最多保留四个主题及一条构建事实。"""
    topics = {}
    for line in re.split(r"[。！？；\n]+", re.sub(r"```.*?(?:```|$)", " ", current, flags=re.S)):
        if not line.strip():
            continue
        for category, pattern in _TOPICS.items():
            if re.search(pattern, line, re.I):
                topics.pop(category, None)
                topics[category] = brief(line)
                break
    if not topics:
        fallback = brief(current)
        if fallback and fallback not in {"继续", "继续开发", "再试一次"}:
            topics["requirements"] = fallback
    items = [(key, "用户提及：" + value) for key, value in list(topics.items())[-4:]]
    status = meta.get("status")
    files = ", ".join(str(p) for p in (meta.get("files") or [])[:4])
    if status == "done" and files:
        items.append(("completed", "构建检查通过，功能待验收：" + brief(files)))
    elif status in ("failed", "partial", "write_failed"):
        items.append(("pending", "生成或构建未完全通过：" + brief(meta.get("issue") or current)))
    if meta.get("repair"):
        items.append(("repairs", "已尝试的修复（最终状态 %s）：" % status + brief(meta["repair"])))
    return items


def _terms(text: str) -> set[str]:
    text = text.lower()
    words = set(re.findall(r"[a-z0-9_]+", text))
    words.update(re.findall(r"(?=([\u4e00-\u9fff]{2}))", text))
    words.update("@" + group[0] for group in _CONCEPTS if any(word in text for word in group))
    return words


def _cosine(a, b) -> float:
    scale = math.sqrt(sum(x*x for x in a) * sum(y*y for y in b))
    return sum(x*y for x, y in zip(a, b)) / scale if scale else 0.0


def rank(query: str, rows: list[dict]) -> list[dict]:
    """相关性优先，同分按时间倒序。无关键词时仍需取回近期任务，而非只有构建状态。"""
    if not rows:
        return []
    q = brief(query, 600)
    terms = _terms(q)
    scores = []
    for row in rows:
        words = _terms(row["body"])
        scores.append(len(words & terms) / math.sqrt(max(1, len(words) * len(terms))))
    try:
        from app.api.knowledge import get_knowledge_base
        embedder = get_knowledge_base().embedder
        # 哈希向量没有语义距离，不把它用于相似度排序。
        if embedder.backend == "sentence-transformers":
            vectors = embedder.semantic_vectors([q] + [row["body"] for row in rows])
            for i, vector in enumerate(vectors[1:]):
                similarity = _cosine(vectors[0], vector)
                if similarity > 0.35:
                    scores[i] += similarity
    except Exception:
        logger.warning("本地语义召回不可用，沿用词项和同义概念排序")
    order = sorted(range(len(rows)), key=lambda i: -scores[i])
    return [rows[i] for i in order if scores[i] > 0][:4] or rows[:3]


def memory_blocks(current: str, snapshot: dict) -> list[str]:
    """人工记录优先。同类已有人工说明时，历史自动摘要不再参与推理。"""
    notes = snapshot["notes"]
    blocks = [f"【项目记录·{label}，以本轮为准】{notes[key]}"
              for key, label in CATEGORIES.items() if key in notes]
    if snapshot["preferences"]:
        blocks.append("【个人偏好，仅作默认值】" + snapshot["preferences"])
    candidates = [r for r in snapshot["history"] if r["category"] not in notes]
    for row in rank(current, candidates):
        label = CATEGORIES[row["category"]]
        blocks.append(f"【历史线索·{label}，未核实，仅供参考】{row['body']}")
    return blocks
