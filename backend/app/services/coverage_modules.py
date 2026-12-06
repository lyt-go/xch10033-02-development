"""验收覆盖图子实体的通用模块投影。

``coverage_zone`` / ``construction_drawing`` / ``acceptance_order`` /
``retest_task`` 没有独立的仓库行，它们是 ``acceptance_coverage`` 聚合记录内的
集合。这里把集合投影成通用资源路由（``/api/{module}``）可列表、可登记、可执行
动作的扁平模块，使现场既可以用统一工作台契约驱动，也可以使用
``/api/coverage/*`` 专用接口。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services.coverage_engine import CoverageError, engine


class _CoverageProjectionService(BaseModuleService):
    PROJECTION = ""
    ENTITY = "覆盖图子记录"
    LIST_FIELDS: list[str] = []

    def list_entries(
        self,
        *,
        filters: dict[str, str] | None = None,
        keyword: str | None = None,
        status: str | None = None,
        page: int = 1,
        size: int = 20,
    ) -> tuple[list[dict[str, Any]], int]:
        rows = [self._display_row(row) for row in engine.projected_rows(self.PROJECTION)]
        for field, expected in (filters or {}).items():
            if field in self.LIST_FIELDS:
                rows = [
                    row for row in rows
                    if expected.casefold() in str(row.get(field, "")).casefold()
                ]
        if keyword and self.LIST_FIELDS:
            field = self.LIST_FIELDS[0]
            rows = [row for row in rows if keyword.casefold() in str(row.get(field, "")).casefold()]
        if status:
            rows = [row for row in rows if row.get("status") == status]
        total = len(rows)
        start = (page - 1) * size
        return rows[start:start + size], total

    def get_entry(self, entry_id: int) -> dict[str, Any] | None:
        row = engine.projected_row(self.PROJECTION, entry_id)
        return self._display_row(row) if row else None

    def create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        row = engine.create_projected(self.MODULE, values)
        return self._display_row(row), []

    def run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        try:
            row, message = engine.projected_action(self.MODULE, entry_id, action)
        except CoverageError as exc:
            return None, str(exc)
        return self._display_row(row) if row else None, message

    def _display_row(self, row: dict[str, Any]) -> dict[str, Any]:
        """给投影行补中文展示字段（不回写聚合存储）。"""
        out = dict(row)
        if self.PROJECTION == "drawings":
            regions = row.get("regions", []) or []
            overlaps = row.get("overlaps", []) or []
            out.setdefault("图号", row.get("code", ""))
            out.setdefault("图版", row.get("version", ""))
            out.setdefault("图纸名称", row.get("title", ""))
            out.setdefault("提交人", row.get("submitted_by", ""))
            out.setdefault("提交时间", row.get("submitted_at", ""))
            out.setdefault("分区面积摘要", "；".join(f"{r.get('zone')}={r.get('area_m2')}㎡" for r in regions))
            out.setdefault("交叠面积", f"{sum(int(o.get('area_m2', 0)) for o in overlaps)}㎡")
            out.setdefault("状态", row.get("status", ""))
            out.setdefault("备注说明", row.get("note", ""))
        return out


class CoverageZoneService(_CoverageProjectionService):
    MODULE = "coverage_zone"
    ENTITY = "施工分区"
    PROJECTION = "zones"
    LIST_FIELDS = ["分区编号", "分区名称", "关联方案", "原面积", "测区口径", "状态", "负责人", "备注说明"]
    STATUS_ORDER = ["未验收", "待验收", "验收中", "已验收", "待复核", "复测中", "复核通过"]
    ACTION_RULES = {"复核确认": "复核通过", "标记待复核": "待复核"}


class ConstructionDrawingService(_CoverageProjectionService):
    MODULE = "construction_drawing"
    ENTITY = "施工版图"
    PROJECTION = "drawings"
    LIST_FIELDS = ["图号", "图版", "图纸名称", "提交人", "提交时间", "分区面积摘要", "交叠面积", "状态", "备注说明"]
    STATUS_ORDER = ["已提交待核对", "在用", "已废止"]
    ACTION_RULES = {"启用图版": "在用", "作废图版": "已废止"}


class AcceptanceOrderService(_CoverageProjectionService):
    MODULE = "acceptance_order"
    ENTITY = "阶段验收单"
    PROJECTION = "orders"
    LIST_FIELDS = ["验收单号", "分区编号", "关联方案", "施工阶段", "依据图版", "申报面积", "实际面积", "状态", "办理人", "办理时间", "可随单验收单", "备注说明"]
    STATUS_ORDER = ["待办理", "办理中", "已验收", "已驳回"]
    ACTION_RULES = {"办理阶段验收": "已验收", "驳回验收": "已驳回"}


class RetestTaskService(_CoverageProjectionService):
    MODULE = "retest_task"
    ENTITY = "复测任务"
    PROJECTION = "tasks"
    LIST_FIELDS = ["任务号", "复测来源", "分区编号", "复测面积", "状态", "评估员", "领取时间", "可随单验收单", "复测结论", "备注说明"]
    STATUS_ORDER = ["待领取", "已领取", "复测中", "已完成", "已取消"]
    ACTION_RULES = {"领取复测任务": "已领取", "完成复测": "已完成", "取消任务": "已取消"}
