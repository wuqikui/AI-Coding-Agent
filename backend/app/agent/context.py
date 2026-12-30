"""生成任务的临时上下文。只处理本次请求，不持久化对话或跨用户复用。"""
from typing import Iterable

# 这里计量 Unicode 字符而非模型 token。当前轮不截断，避免丢失附件后面的具体要求。
HISTORY_LIMIT = 6000
TURN_LIMIT = 1500
HISTORY_HEADER = "\n\n【历史需求，按时间排列；如有冲突以本轮为准】\n"


def _excerpt(text: str) -> str:
    """旧附件往往占据前半段，末尾才是任务要求，因此保留首尾并明确标出省略。"""
    if len(text) <= TURN_LIMIT:
        return text
    marker = "\n…[历史节选]…\n"
    head = TURN_LIMIT // 2
    return text[:head] + marker + text[-(TURN_LIMIT - head - len(marker)):]


def split_turns(turns: Iterable[str]) -> tuple[str, list[str]]:
    """首轮保留项目背景，其余预算从最近一轮往前分配，最终按原顺序展示历史。"""
    unique = []
    for turn in turns:
        text = turn.strip()
        if text and (not unique or unique[-1] != text):
            unique.append(text)
    if len(unique) < 2:
        return (unique[0] if unique else ""), []

    current = unique.pop()
    first = _excerpt(unique[0])
    remaining = HISTORY_LIMIT - len(HISTORY_HEADER) - len(first)
    recent = []
    for turn in reversed(unique[1:]):
        excerpt = _excerpt(turn)
        if len(excerpt) + 2 > remaining:
            break
        recent.append(excerpt)
        remaining -= len(excerpt) + 2
    return current, [first, *reversed(recent)]


def compose_query(turns: Iterable[str]) -> str:
    """保留原有纯文本接口，供不使用分段预算的调用方使用。"""
    current, history = split_turns(turns)
    return current + (HISTORY_HEADER + "\n\n".join(history) if history else "")
