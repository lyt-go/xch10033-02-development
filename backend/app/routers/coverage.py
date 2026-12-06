"""验收覆盖图专用接口：覆盖图状态、施工图提交、阶段验收单、余区复测任务。

所有写接口沿用系统统一回执风格 ``{ok, message, ...}``：业务规则不满足时
返回 HTTP 200 与 ``ok=false``（与通用资源动作一致），资源不存在返回 404。
路由注册在通用 ``/api/{module}`` 通配路由之前，避免路径被当成模块 id。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, HTTPException, Query

from app.services.coverage_engine import CoverageError, engine

router = APIRouter(tags=["验收覆盖图"])


def _fail(exc: CoverageError) -> dict[str, Any]:
    return {"ok": False, "message": str(exc)}


@router.get("/api/coverage/state", summary="验收覆盖图完整核对状态")
@router.get(
    "/api/acceptance_coverage/state",
    summary="验收覆盖图完整核对状态（下划线别名）",
    operation_id="coverage_state_acceptance_coverage_alias",
)
def coverage_state(
    map_id: int | None = Query(default=None),
    plan: str | None = Query(default=None),
    code: str | None = Query(default=None),
) -> dict[str, Any]:
    try:
        return engine.state(map_id=map_id, plan=plan, code=code)
    except CoverageError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/api/coverage/maps", summary="验收覆盖图列表")
def coverage_maps() -> dict[str, Any]:
    state = engine.state()
    return {"ok": True, "items": state["maps"], "total": len(state["maps"])}


@router.post("/api/coverage/maps", summary="建立验收覆盖图")
def create_coverage_map(body: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    try:
        return engine.create_map(body)
    except CoverageError as exc:
        return _fail(exc)


@router.post("/api/coverage/reset-demo", summary="重置 A-1/A-2 试用覆盖图")
def reset_demo() -> dict[str, Any]:
    return engine.reset_demo()


@router.get("/api/coverage/zones", summary="施工分区清单")
def coverage_zones(
    map_id: int | None = Query(default=None),
    plan: str | None = Query(default=None),
) -> dict[str, Any]:
    state = engine.state(map_id=map_id, plan=plan)
    return {"ok": True, "items": state["summary"]["zone_view"], "summary": state["summary"]}


@router.get("/api/coverage/drawings", summary="施工图版本清单")
def coverage_drawings(
    map_id: int | None = Query(default=None),
    plan: str | None = Query(default=None),
) -> dict[str, Any]:
    state = engine.state(map_id=map_id, plan=plan)
    return {"ok": True, "items": state["map"].get("drawings", []), "map": state["map"]}


@router.post("/api/coverage/drawings", summary="提交施工图新版本（含分区面积与交叠）")
@router.post(
    "/api/acceptance-coverage/drawings",
    summary="提交施工图新版本（连字符别名）",
    operation_id="submit_drawing_hyphen_alias",
)
@router.post(
    "/api/acceptance_coverage/drawings",
    summary="提交施工图新版本（下划线别名）",
    operation_id="submit_drawing_underscore_alias",
)
def submit_drawing(body: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    try:
        return engine.submit_drawing(body)
    except CoverageError as exc:
        return _fail(exc)


@router.get("/api/coverage/orders", summary="阶段验收单清单（含不可变快照）")
def coverage_orders(
    map_id: int | None = Query(default=None),
    plan: str | None = Query(default=None),
) -> dict[str, Any]:
    state = engine.state(map_id=map_id, plan=plan)
    return {"ok": True, "items": state["map"].get("orders", []), "map": state["map"]}


@router.post("/api/coverage/orders", summary="登记并办理 A-1 等分区阶段验收单")
@router.post(
    "/api/acceptance-coverage/orders",
    summary="登记并办理阶段验收单（连字符别名）",
    operation_id="create_order_hyphen_alias",
)
@router.post(
    "/api/acceptance_coverage/orders",
    summary="登记并办理阶段验收单（下划线别名）",
    operation_id="create_order_underscore_alias",
)
def create_order(body: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    try:
        return engine.create_order(body)
    except CoverageError as exc:
        return _fail(exc)


@router.post("/api/coverage/orders/{order_id}/accept", summary="办理阶段验收（按单据）")
def accept_order(order_id: int, body: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    try:
        return engine.accept_order(order_id, body)
    except CoverageError as exc:
        return _fail(exc)


@router.post("/api/coverage/orders/{order_id}/reject", summary="驳回阶段验收单")
def reject_order(order_id: int, body: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    try:
        return engine.reject_order(order_id, body)
    except CoverageError as exc:
        return _fail(exc)


@router.get("/api/coverage/tasks", summary="复测任务清单（含随单裁决）")
def coverage_tasks(
    map_id: int | None = Query(default=None),
    plan: str | None = Query(default=None),
    status: str | None = Query(default=None),
) -> dict[str, Any]:
    state = engine.state(map_id=map_id, plan=plan)
    tasks = state["map"].get("tasks", [])
    if status:
        tasks = [task for task in tasks if task.get("status") == status]
    return {"ok": True, "items": tasks, "total": len(tasks), "map": state["map"]}


@router.post("/api/coverage/tasks", summary="发起余区/原申请复测任务")
@router.post(
    "/api/acceptance-coverage/tasks",
    summary="发起复测任务（连字符别名）",
    operation_id="create_task_hyphen_alias",
)
@router.post(
    "/api/acceptance_coverage/tasks",
    summary="发起复测任务（下划线别名）",
    operation_id="create_task_underscore_alias",
)
def create_task(body: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    try:
        return engine.create_task(body)
    except CoverageError as exc:
        return _fail(exc)


@router.post("/api/coverage/tasks/{task_id}/claim", summary="评估员领取复测任务并裁决随单")
@router.post(
    "/api/acceptance-coverage/tasks/{task_id}/claim",
    summary="领取复测任务（连字符别名）",
    operation_id="claim_task_hyphen_alias",
)
@router.post(
    "/api/acceptance_coverage/tasks/{task_id}/claim",
    summary="领取复测任务（下划线别名）",
    operation_id="claim_task_underscore_alias",
)
def claim_task(task_id: int, body: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    try:
        return engine.claim_task(task_id, body)
    except CoverageError as exc:
        return _fail(exc)


@router.post("/api/coverage/tasks/{task_id}/complete", summary="提交复测结果并完成任务")
def complete_task(task_id: int, body: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    try:
        return engine.complete_task(task_id, body)
    except CoverageError as exc:
        return _fail(exc)


@router.get("/api/coverage/ledger", summary="面积配额占用台账与去重核对")
def coverage_ledger(
    map_id: int | None = Query(default=None),
    plan: str | None = Query(default=None),
) -> dict[str, Any]:
    state = engine.state(map_id=map_id, plan=plan)
    return {
        "ok": True,
        "items": state["ledger"],
        "occupancy": state["summary"]["occupancy"],
        "summary": state["summary"],
    }
