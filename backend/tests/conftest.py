"""在导入应用单例前隔离测试数据，避免重复运行时命中历史符号或写入真实用户库。"""
import os
import tempfile
from pathlib import Path

# Windows 上数据库连接可能活到解释器退出，交由 系统临时目录存放这些独立文件。
def pytest_configure(config):
    """为本次测试会话创建独立的数据目录，各模块共享同一份测试配置。"""
    root = Path(tempfile.mkdtemp(prefix="local-agent-tests-"))
    os.environ["DATABASE_URL"] = "sqlite:///" + (root / "app.db").as_posix()
    for key, name in {
        "SYMBOL_GRAPH_PATH": "symbols.db", "CHROMA_PERSIST_PATH": "chroma",
        "WORKSPACE_ROOT": "workspace", "AUDIT_LOG_PATH": "audit",
        "FIX_MEMORY_PATH": "fix.db",
        "PROJECT_MEMORY_PATH": "project_memory.db",
    }.items():
        os.environ[key] = str(root / name)
