"""验收覆盖图模块服务：通用资源路由的入口，业务规则全部在 coverage_engine。"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services.coverage_engine import CoverageError, engine


class AcceptanceCoverageService(BaseModuleService):
    """验收覆盖图聚合模块：列表/登记走通用契约，动作分派到覆盖图引擎。"""

    MODULE = "acceptance_coverage"
    ENTITY = "验收覆盖图"
    LIST_FIELDS = [
        "覆盖图编号", "关联地块", "关联方案", "图版状态", "分区数量",
        "申报总面积", "已验收面积", "剩余可测面积", "更新人", "更新日期", "备注说明",
    ]
    REQUIRED_FIELDS = ["覆盖图编号", "关联方案"]
    STATUS_ORDER = ["核对中", "存在交叠冲突", "已核对", "已闭环"]
    ACTION_RULES: dict[str, str] = {}

    def create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        try:
            result = engine.create_map(values)
        except CoverageError:
            raise
        return result["map"], []

    def run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        try:
            return engine.map_action(entry_id, action)
        except CoverageError as exc:
            return None, str(exc)
