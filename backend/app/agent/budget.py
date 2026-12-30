"""生成管线的两阶段预算：先为任务、记忆分配空间，再按各节点真实提示校验。"""
from __future__ import annotations

import logging
from functools import lru_cache

from app.config import get_settings
from app.core.exceptions import AppError

logger = logging.getLogger(__name__)


@lru_cache(maxsize=4)
def _tokenizer(path: str):
    """仅加载管理员指定的本地文件，不根据模型名自动下载。"""
    try:
        from tokenizers import Tokenizer
        tokenizer = Tokenizer.from_file(path)
        tokenizer.no_truncation()
        tokenizer.no_padding()
        return tokenizer
    except Exception:
        logger.warning("本地分词器不可用，改用字符估算")
        return None


class TokenBudget:
    def __init__(self, model: str):
        settings = get_settings()
        self.window = settings.MODEL_CONTEXT_WINDOWS.get(model, settings.MAX_MODEL_LEN)
        if self.window < 512:
            raise AppError("模型上下文窗口配置过小，请检查模型配置", status_code=400)
        path = settings.MODEL_TOKENIZERS.get(model)
        self.tokenizer = _tokenizer(path) if path else None
        # 为消息模板、特殊符号及不同服务端的分词偏差留余量。
        self.margin = max(64, self.window // (20 if self.tokenizer else 8))

    def count(self, text: str) -> int:
        if self.tokenizer:
            return len(self.tokenizer.encode(text, add_special_tokens=False).ids)
        # 无本地词表时按英文约三字符、非 ASCII 约一个字符估算，不能代替精确计费。
        ascii_count = sum(c.isascii() for c in text)
        return len(text) - ascii_count + (ascii_count + 2) // 3

    def compose(self, current: str, blocks: list[str]) -> tuple[str, dict]:
        """当前需求完整保留，按优先级逐块加入辅助资料，放不下时跳过整块。"""
        output = min(4096, self.window // 4)
        overhead = min(2048, self.window // 5)
        limit = self.window - self.margin - output - overhead
        used = self.count(current)
        if used > limit:
            raise AppError("当前需求超出模型输入预算，请分段提交或切换更大窗口的模型", status_code=413)
        kept = []
        for block in blocks:
            cost = self.count("\n\n" + block)
            if used + cost <= limit:
                kept.append(block)
                used += cost
        return "\n\n".join([current, *kept]), {
            "window": self.window, "limit": limit, "used": used, "estimated": self.tokenizer is None,
            "included": len(kept), "omitted": len(blocks) - len(kept),
        }

    def output_limit(self, system: str, prompt: str, requested: int) -> int:
        """修复日志、文件树等由下游节点追加，实际调用前再约束生成长度。"""
        available = self.window - self.margin - self.count(system) - self.count(prompt)
        if available < min(requested, 128):
            raise AppError("该步骤的代码或日志超出模型窗口，请精简输入或扩大模型窗口", status_code=413)
        return min(available, requested)
