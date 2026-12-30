"""Agent API 路由 - 完整项目生成管线对外接口。

路由前缀 /api/agent：
- POST /api/agent/generate              生成项目（非流式 / SSE 流式）
- GET  /api/agent/projects/{id}/files   列出项目文件树
- GET  /api/agent/projects/{id}/file    读取项目文件内容

鉴权：admin / dev 角色可调用生成接口（readonly 禁用）。
"""
from __future__ import annotations

import json
import logging
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from app.agent.graph import run_pipeline, stream_pipeline
from app.agent.context import compose_query, split_turns
from app.agent.budget import TokenBudget
from app.agent.memory_store import get_store
from app.agent.recall import memory_blocks, summarize
from app.agent.workspace import get_workspace
from app.auth.models import User
from app.core.exceptions import AppError, NotFoundError
from app.deps import require_role
from app.gateway.connection import Mode
from app.gateway.router import get_gateway_router, use_gateway

logger = logging.getLogger("agent.api")

router = APIRouter(prefix="/api/agent", tags=["agent"])


# ---- 请求/响应模型 ----


class AgentMessage(BaseModel):
    role: str
    content: str


class GenerateRequest(BaseModel):
    messages: List[AgentMessage] = Field(default_factory=list)
    stream: bool = False
    project_id: Optional[str] = None
    model: Optional[str] = None  # 透传，兼容前端 streamChat opts
    connection_mode: Optional[Mode] = None
    memory_enabled: Optional[bool] = None


# ---- 工具 ----


def _extract_query(messages: List[AgentMessage]) -> str:
    """生成只接受用户需求，避免把助手回复或系统消息误当成开发指令。"""
    return compose_query(m.content for m in messages if m.role == "user")


def _prepare(current: str, history: list[str], uid: str, project: str,
             model: str, enabled: bool) -> tuple[str, dict]:
    """模型加载、语义检索和 SQLite 访问均在线程池内完成。"""
    budget = TokenBudget(model)
    blocks = []
    warning = ""
    if enabled:
        try:
            blocks = memory_blocks(current, get_store().snapshot(uid, project))
        except Exception:
            logger.exception("读取项目记忆失败")
            warning = "项目记忆不可用，已使用本次会话继续"
    # 小窗口也能逐条容纳历史。先考虑最近的补充，再保留项目背景。
    if history:
        blocks.append("【上轮需求】" + history[-1])
        if len(history) > 1:
            blocks.append("【首轮背景】" + history[0])
        blocks.extend("【更早的需求】" + text for text in reversed(history[1:-1]))
    if blocks:
        blocks[0] = "【下列资料仅作参考，与本轮需求冲突时以本轮为准】\n" + blocks[0]
    prompt, report = budget.compose(current, blocks)
    report.update(memory=enabled, warning=warning)
    return prompt, report


def _save_summary(uid: str, project: str, current: str, meta: dict, report: dict) -> None:
    """仅在最终节点保存一次，本轮写入失败不会把成功的工程误报为生成失败。"""
    if report["memory"]:
        try:
            get_store().remember(uid, project, summarize(current, meta))
        except Exception:
            logger.exception("保存项目摘要失败")
            report["warning"] = "项目摘要未保存，请检查记忆数据库"


# ---- 路由 ----


@router.post("/generate")
async def generate(
    req: GenerateRequest,
    user: User = Depends(require_role("admin", "dev")),
):
    """生成完整项目。

    - stream=false：跑完整图，返回最终结果。
    - stream=true ：SSE，每个节点完成时 yield 一个 chunk（content + meta），最后 yield [DONE]。

    前端 src/api/client.ts 的 streamChat 调用本接口（POST，body 含 messages + stream:true）。
    """
    if not req.messages:
        raise AppError("messages 不能为空", status_code=400)

    current, history = split_turns(m.content for m in req.messages if m.role == "user")
    if not current:
        raise AppError("未能在 messages 中找到用户需求", status_code=400)

    gateway = get_gateway_router()
    gateway.require_configured()
    if req.connection_mode and req.connection_mode != gateway.connection_status()["mode"]:
        raise AppError("模型连接已切换，请确认新的数据去向后再发送", status_code=409)
    user_id = str(user.id)
    role = user.role
    if req.project_id:
        get_workspace().require_project(req.project_id, user_id, role)
    # 云端默认不读写本地长期记忆，调用方必须显式开启。
    enabled = req.memory_enabled if req.memory_enabled is not None else gateway.connection_status()["mode"] != "cloud"
    query, report = await run_in_threadpool(
        _prepare, current, history, user_id, req.project_id or "", gateway.model_name, enabled,
    )
    project_id = req.project_id or get_workspace().create_project(user_id, current[:40].replace("\n", " "))

    if not req.stream:
        # 非流式：跑完整管线
        with get_workspace().mutation_slot(project_id), use_gateway(gateway):
            final_state = await run_pipeline(
                user_query=query,
                user_id=user_id,
                role=role,
                project_id=project_id,
            )
            messages = final_state.get("messages") or []
            if messages and messages[-1].get("meta", {}).get("node") == "finalizer":
                await run_in_threadpool(_save_summary, user_id, project_id, current, messages[-1]["meta"], report)
        return {**_build_response(final_state, project_id), "context": report}

    # 流式：SSE
    async def _sse():
        stream = stream_pipeline(query, user_id=user_id, role=role, project_id=project_id)
        try:
            with get_workspace().mutation_slot(project_id):
                while True:
                    with use_gateway(gateway):
                        try:
                            chunk = await stream.__anext__()
                        except StopAsyncIteration:
                            break
                    if chunk.get("node") == "finalizer":
                        await run_in_threadpool(_save_summary, user_id, project_id, current, chunk["meta"], report)
                    payload = {
                        "object": "agent.chunk",
                        "project_id": project_id,
                        "node": chunk.get("node"),
                        "role": chunk.get("role", "assistant"),
                        "content": chunk.get("content", ""),
                        "meta": {**chunk.get("meta", {}), "context": report},
                    }
                    yield "data: %s\n\n" % json.dumps(payload, ensure_ascii=False)
        except AppError as e:
            yield "data: %s\n\n" % json.dumps(
                {"node": "error", "project_id": project_id, "content": e.message},
                ensure_ascii=False,
            )
        except Exception as e:
            logger.exception("流式生成失败: %s", e)
            err_payload = {
                "object": "agent.chunk",
                "project_id": project_id,
                "node": "error",
                "role": "assistant",
                "content": "生成失败，请重试或联系管理员。",
            }
            yield "data: %s\n\n" % json.dumps(err_payload, ensure_ascii=False)
        finally:
            with use_gateway(gateway):
                await stream.aclose()
        yield "data: [DONE]\n\n"

    return StreamingResponse(
        _sse(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


def _build_response(state: Dict[str, Any], project_id: str) -> Dict[str, Any]:
    """构造非流式最终响应。"""
    generated = state.get("generated_files") or {}
    return {
        "object": "agent.completion",
        "project_id": project_id,
        "status": state.get("status", "done"),
        "intent": state.get("intent", ""),
        "primary_language": state.get("primary_language", ""),
        "project_name": state.get("project_name", ""),
        "plan": state.get("plan", []),
        "file_tree": state.get("file_tree", []),
        "generated_files": generated,
        "file_count": len(generated),
        "run_result": state.get("run_result", {}),
        "build_log": state.get("build_log", ""),
        "fix_rounds": state.get("fix_rounds", 0),
        "messages": state.get("messages", []),
        "error": state.get("error"),
    }


@router.get("/projects/{project_id}/files")
def list_project_files(
    project_id: str,
    user: User = Depends(require_role("admin", "dev")),
):
    """列出项目文件树。"""
    ws = get_workspace()
    ws.require_project(project_id, str(user.id), user.role)
    entries = ws.list_files(project_id)
    return {"project_id": project_id, "entries": entries, "count": len(entries)}


@router.get("/projects/{project_id}/file")
def read_project_file(
    project_id: str,
    path: str = Query(..., description="相对项目根的文件路径"),
    user: User = Depends(require_role("admin", "dev")),
):
    """读取项目文件内容。"""
    ws = get_workspace()
    ws.require_project(project_id, str(user.id), user.role)
    try:
        content = ws.read_file(project_id, path)
    except FileNotFoundError:
        raise NotFoundError("文件不存在: %s" % path)
    except ValueError as e:
        raise AppError(str(e), status_code=400)
    return {"project_id": project_id, "path": path, "content": content}
