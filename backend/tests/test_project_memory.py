"""验证账号、项目、上下文窗口以及两种生成路径的边界。"""
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.agent import api
from app.agent.budget import TokenBudget
from app.agent.memory_store import CATEGORIES, HISTORY_SIZE, MemoryStore, get_store
from app.agent.recall import memory_blocks, rank, summarize
from app.agent.workspace import get_workspace
from app.api import knowledge
from app.config import get_settings
from app.core.exceptions import AppError
from app.deps import get_current_user
from app.main import app


@pytest.fixture
def session(tmp_path, monkeypatch):
    """仅替换登录身份，使用实际权限依赖、工作区、数据库和路由。"""
    monkeypatch.setattr(get_settings(), "PROJECT_MEMORY_PATH", str(tmp_path / "memory.db"))
    user = SimpleNamespace(id=93217, role="dev")
    monkeypatch.setitem(app.dependency_overrides, get_current_user, lambda: user)
    project = get_workspace().create_project(str(user.id), "当前工程")
    return TestClient(app), user, project


def test_restart_and_retention(tmp_path):
    path = str(tmp_path / "test.db")
    db = MemoryStore(path)
    db.update("a", "p", {"preferences": "用中文", "style": "四空格"})
    db.remember("a", "p", [("database", str(i)) for i in range(100)])
    db.remember("a", "p", [("database", "91")])
    # 模拟重启后重新打开同一个文件。
    db = MemoryStore(path)
    snapshot = db.snapshot("a", "p")
    assert len(snapshot["history"]) == HISTORY_SIZE
    assert snapshot["history"][0]["body"] == "91"
    assert snapshot["notes"] == {"style": "四空格"}
    assert db.snapshot("a", "other") == {"preferences": "用中文", "notes": {}, "history": []}
    assert db.snapshot("b", "p") == {"preferences": "", "notes": {}, "history": []}


def test_project_permissions_and_editing(session):
    client, user, pid = session
    url = "/api/agent/memory?project_id=" + pid
    assert any(p["id"] == pid for p in client.get("/api/agent/projects").json())
    fields = {key: "确认：" + label for key, label in CATEGORIES.items()}
    assert len(fields) == 8
    assert client.patch(url, json={"notes": fields, "preferences": "优先 Go"}).is_success
    assert client.get(url).json()["notes"] == fields
    assert client.patch(url, json={"notes": {"unknown": "x"}}).status_code == 400
    assert client.patch(url, json={"notes": {"style": " "}}).is_success
    assert "style" not in client.get(url).json()["notes"]
    assert client.patch("/api/agent/memory", json={"notes": fields}).status_code == 400
    user.id += 1
    assert client.get(url).status_code == 404
    assert client.delete(url).status_code == 404
    assert client.patch(url, json={"notes": fields}).status_code == 404
    assert not any(p["id"] == pid for p in client.get("/api/agent/projects").json())
    user.id -= 1
    user.role = "readonly"
    assert client.get(url).status_code == 403
    user.role = "dev"
    get_store().remember(str(user.id), pid, [("style", "旧约定")])
    item = client.get(url).json()["history"][0]
    assert client.delete(url + "&item_id=" + str(item["id"])).is_success
    assert not client.get(url).json()["history"]
    assert client.delete(url).is_success
    snapshot = client.get(url).json()
    assert snapshot["preferences"] == "优先 Go" and not snapshot["notes"]
    assert get_workspace().exists(pid)


def test_window_and_overflow(monkeypatch):
    monkeypatch.setattr(get_settings(), "MODEL_CONTEXT_WINDOWS", {"small": 1024, "big": 32768})
    small, big = TokenBudget("small"), TokenBudget("big")
    prompt, report = small.compose("任务", ["长" * 900, "短"])
    assert prompt == "任务\n\n短" and report["omitted"] == 1
    assert report["used"] <= report["limit"]
    assert big.compose("任务", ["长" * 900])[1]["omitted"] == 0
    assert small.output_limit("系统", "请求", 4096) < 1024
    with pytest.raises(AppError) as exc:
        small.compose("需求" * 800, [])
    assert exc.value.status_code == 413
    with pytest.raises(AppError):
        small.output_limit("系统", "巨大日志" * 500, 4096)


def test_recall_and_manual_override(monkeypatch):
    monkeypatch.setattr(knowledge, "get_knowledge_base", lambda: SimpleNamespace(
        embedder=SimpleNamespace(backend="hashing")))
    history = [{"category": "database", "body": "订单字段"}, {"category": "style", "body": "登录规范"}]
    assert rank("认证", history)[0]["category"] == "style"
    blocks = memory_blocks("认证", {"notes": {"style": "新规范"}, "preferences": "中文", "history": history})
    assert "登录规范" not in str(blocks) and "新规范" in str(blocks)
    # 模拟完全没有字面重叠但向量相近的场景。
    monkeypatch.setattr(knowledge, "get_knowledge_base", lambda: SimpleNamespace(embedder=SimpleNamespace(
        backend="sentence-transformers", semantic_vectors=lambda texts: [[1, 0], [0, 1], [1, 0]])))
    assert rank("xyz", history)[0]["category"] == "style"


def test_summary_evidence():
    result = summarize("数据库使用 SQLite。注释用中文。禁止 token=abc123", {
        "status": "failed", "issue": "导入失败", "repair": "补充依赖",
    })
    assert {"database", "style", "requirements", "pending", "repairs"} == {k for k, v in result}
    assert "abc123" not in str(result)
    assert "功能待验收" in str(summarize("需求", {"files": ["a.py"], "status": "done"}))


def test_generation_lifecycle(session, monkeypatch):
    """实际运行演示管线，检查普通生成、恢复、流式生成和关闭长期记忆。"""
    client, user, pid = session
    gateway = api.get_gateway_router()
    assert gateway.connection_status()["mode"] == "mock"
    store = get_store()
    store.update(str(user.id), pid, {"preferences": "中文注释", "style": "四空格缩进"})
    prompts = []
    original = gateway.chat

    async def capture(*args, **kwargs):
        prompts.append(kwargs["messages"][-1]["content"])
        return await original(*args, **kwargs)

    monkeypatch.setattr(gateway, "chat", capture)
    req = {"project_id": pid, "messages": [{"role": "user", "content": "创建 Python 订单数据库"}]}
    url = "/api/agent/generate"
    response = client.post(url, json=req)
    assert response.status_code == 200, response.text
    assert response.json()["context"]["memory"]
    assert "四空格缩进" in prompts[0] and "中文注释" in prompts[0]
    assert store.snapshot(str(user.id), pid)["history"]
    prompts.clear()
    req.update(stream=True, messages=[{"role": "user", "content": "为订单字段增加索引"}])
    stream = client.post(url, json=req)
    assert '"node": "finalizer"' in stream.text and "[DONE]" in stream.text
    assert "创建 Python 订单数据库" in prompts[0]
    before = store.snapshot(str(user.id), pid)
    assert "为订单字段增加索引" in str(before["history"])
    prompts.clear()
    req.update(memory_enabled=False, messages=[{"role": "user", "content": "另一个任务"}])
    assert '"node": "finalizer"' in client.post(url, json=req).text
    assert "四空格缩进" not in prompts[0]
    assert before == store.snapshot(str(user.id), pid)


def test_cloud_requires_opt_in(session, monkeypatch):
    """只模拟云端连接状态，测试中不向网络发送任何信息。"""
    client, user, pid = session
    store = get_store()
    store.update(str(user.id), pid, {"preferences": "私人偏好"})
    fake = SimpleNamespace(model_name="fake", require_configured=lambda: None,
                           connection_status=lambda: {"mode": "cloud"})
    monkeypatch.setattr(api, "get_gateway_router", lambda: fake)
    inputs = []

    async def pipeline(**kwargs):
        inputs.append(kwargs["user_query"])
        return {"messages": [{"meta": {"node": "finalizer", "status": "done"}}]}

    monkeypatch.setattr(api, "run_pipeline", pipeline)
    req = {"project_id": pid, "messages": [{"role": "user", "content": "新增需求"}]}
    url = "/api/agent/generate"
    assert not client.post(url, json=req).json()["context"]["memory"]
    assert inputs == ["新增需求"]
    assert not store.snapshot(str(user.id), pid)["history"]
    req["memory_enabled"] = True
    assert client.post(url, json=req).json()["context"]["memory"]
    assert "私人偏好" in inputs[-1]
    assert store.snapshot(str(user.id), pid)["history"]


def test_local_tokenizer_and_fallback(monkeypatch):
    """本地分词器按实际 ID 数量计数，不可用时报告估算值。"""
    from app.agent import budget
    monkeypatch.setattr(get_settings(), "MODEL_TOKENIZERS", {"local": "local-file"})
    tokenizer = SimpleNamespace(encode=lambda text, add_special_tokens: SimpleNamespace(ids=[1, 2]))
    monkeypatch.setattr(budget, "_tokenizer", lambda path: tokenizer)
    _, info = TokenBudget("local").compose("abcdefg", [])
    assert info["used"] == 2 and not info["estimated"]
    assert TokenBudget("other").compose("abcdefg", [])[1]["estimated"]


def test_memory_storage_failure(monkeypatch):
    """记忆服务不可用时，保留本轮任务并反馈未保存，避免重跑工程。"""
    def broken():
        raise OSError("无法打开数据库")

    monkeypatch.setattr(api, "get_store", broken)
    prompt, report = api._prepare("当前任务", ["上轮"], "1", "p", "mock", True)
    assert prompt.startswith("当前任务") and "上轮" in prompt and report["warning"]
    api._save_summary("1", "p", "当前任务", {}, report)
    assert "未保存" in report["warning"]
