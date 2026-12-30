"""记忆管理接口。账号标识只从登录会话取得，项目权限沿用工作区校验。"""
from typing import Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from app.agent.memory_store import CATEGORIES, get_store
from app.agent.workspace import get_workspace
from app.auth.models import User
from app.core.exceptions import AppError
from app.deps import require_role

router = APIRouter(prefix="/api/agent", tags=["memory"])
editor = require_role("admin", "dev")


class Changes(BaseModel):
    preferences: Optional[str] = Field(None, max_length=1000)
    notes: dict[str, str] = Field(default_factory=dict)


def _check(user: User, project_id: str) -> str:
    uid = str(user.id)
    if project_id:
        get_workspace().require_project(project_id, uid, user.role)
    return uid


@router.get("/projects")
def projects(user: User = Depends(editor)):
    return get_workspace().owned_projects(str(user.id))


@router.get("/memory")
def inspect(project_id: str = "", user: User = Depends(editor)):
    uid = _check(user, project_id)
    return {"categories": CATEGORIES, **get_store().snapshot(uid, project_id)}


@router.patch("/memory")
def edit(changes: Changes, project_id: str = "", user: User = Depends(editor)):
    uid = _check(user, project_id)
    if changes.notes and not project_id:
        raise AppError("请先选择项目", status_code=400)
    if any(k not in CATEGORIES or len(v) > 1200 for k, v in changes.notes.items()):
        raise AppError("未知记忆类别或内容超过 1200 字符", status_code=400)
    fields = dict(changes.notes)
    if changes.preferences is not None:
        fields["preferences"] = changes.preferences
    get_store().update(uid, project_id, fields)
    return {"saved": True}


@router.delete("/memory")
def forget(project_id: str, item_id: Optional[int] = None, user: User = Depends(editor)):
    if not project_id:
        raise AppError("请先选择项目", status_code=400)
    uid = _check(user, project_id)
    with get_workspace().mutation_slot(project_id):
        get_store().forget(uid, project_id, item_id)
    return {"deleted": True}
