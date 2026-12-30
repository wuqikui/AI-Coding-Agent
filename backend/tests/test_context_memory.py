"""验证生成上下文、知识通道和修复经验批量读取的边界。"""
import pytest

from app.agent.api import AgentMessage, _extract_query
from app.agent.context import HISTORY_LIMIT, compose_query
from app.agent.fix_memory import FixMemory
from app.knowledge.classifier import DocumentClassifier


def test_generation_roles_and_retries():
    """构建日志不能成为用户指令，重复提交同一需求只保留一次。"""
    response = AgentMessage(role="assistant", content="旧的构建日志")
    request = AgentMessage(role="user", content="继续修复")
    assert _extract_query([response]) == ""
    assert _extract_query([request, response, request]) == "继续修复"


def test_long_history():
    """当前轮不截断，历史留首轮约束和近期修改，附件后的任务描述不能丢。"""
    current = "文" * 16000 + "改用 Python"
    turns = [f"版本{i}：" + "旧" * 5000 + f"约束{i}。" for i in range(100)]
    result = compose_query([*turns, current])
    assert result.startswith(current)
    assert len(result) <= len(current) + HISTORY_LIMIT
    assert result.index("版本0：") < result.index("约束0。") < result.index("版本99：")
    assert "约束99。" in result and "版本1：" not in result


@pytest.mark.parametrize("name,content,expected", [
    ("api/OpenAPI.yaml", "", "dataapi"),
    ("contract.yml", "---\nopenapi: 3.1.0", "dataapi"),
    ("spec.json", '{"swagger": "2.0"}', "dataapi"),
    ("docker-compose.yml", "  image: swagger-ui", "buildops"),
    ("openapi/client.py", "def call(): pass", "code"),
    ("需求.md", "业务流程", "business"),
])
def test_classification(name, content, expected):
    assert DocumentClassifier().classify(content, name) == expected


def test_bulk_lookup(tmp_path):
    """用 SQLite 实际执行记录验证批次数，避免以易波动的运行时间作为断言。"""
    memory = FixMemory(str(tmp_path / "memory.db"))
    try:
        for key in ("失败", "成功过"):
            for _ in range(3):
                memory.record_attempt(key, "修复")
        memory.record_outcome("成功过", True)
        expected = memory.lookup("失败")
        statements = []
        memory._conn.set_trace_callback(statements.append)
        assert memory.known_bad_sigs([]) == {}
        assert memory.known_bad_sigs(["失败", "成功过"] * 500) == {"失败": expected}
        assert len(statements) == 1
        assert memory.known_bad_sigs([str(i) for i in range(500)] + ["失败"]) == {"失败": expected}
        assert len(statements) == 3
    finally:
        memory.close()
