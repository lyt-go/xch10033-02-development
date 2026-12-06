"""验收覆盖图领域引擎。

把施工分区、施工图版本、阶段验收单与余区复测任务放在同一份覆盖图聚合里核对：

* 所有面积统一按「整数平方米」口径计算（同一套测区口径，取到平方米）；
* 阶段验收单在办理时冻结当时的图版、分区与实际面积快照，后续版图重绘不改写老记录；
* 同一块重叠土面只能挂接一张验收单占用面积配额，验收侧做交叠配额硬校验；
* 复测任务领取时裁决交叠面「随哪一张单办理」，台账按交叠键去重，
  已验收面积不会在两份任务中重复占用；
* 同一方案的新边界不得并入另一方案的未验收分区，待复核区域不得当作已通过。

持久化复用 ``app.store`` 的 JSON 模块仓库：整张覆盖图（含全部子实体）是
``acceptance_coverage`` 模块下的一条聚合记录，所有写操作都在
``store.edit("acceptance_coverage")`` 的 ``BEGIN IMMEDIATE`` 事务内完成，
并发提交由 SQLite 写锁串行化。
"""
from __future__ import annotations

import copy
import re
from datetime import datetime
from typing import Any

from app.store import store

MODULE = "acceptance_coverage"
CALIBER = "平方米（整数测区口径）"

# 已经通过验收、可以占用面积配额的状态。
ACCEPTED_STATUSES = {"已验收", "已闭环", "复核通过"}
# 仍需核对、不能当作通过的问题状态。
REVIEW_OPEN_STATUSES = {"待复核", "复测中"}
TASK_OPEN_STATUSES = {"待领取", "已领取", "复测中"}


class CoverageError(Exception):
    """覆盖图业务规则不满足；路由层统一翻译成 ``ok=False`` 回执。"""


# ---------------------------------------------------------------------------
# 基础工具
# ---------------------------------------------------------------------------

def now_text() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def today_text() -> str:
    return datetime.now().strftime("%Y-%m-%d")


def to_m2(value: Any, *, field_name: str = "面积") -> int:
    """把 ``20`` / ``"20㎡"`` / ``"20.4 平方米"`` 统一成整数平方米。"""
    if value is None or value == "":
        raise CoverageError(f"缺少{field_name}（统一按平方米计）")
    if isinstance(value, bool):
        raise CoverageError(f"{field_name}不是有效面积：{value!r}")
    if isinstance(value, (int, float)):
        return int(round(float(value)))
    text = str(value).strip().replace(",", "")
    match = re.search(r"-?\d+(?:\.\d+)?", text)
    if not match:
        raise CoverageError(f"{field_name}无法按平方米识别：{value!r}")
    return int(round(float(match.group(0))))


def pick(data: dict[str, Any] | None, *names: str, default: Any = None) -> Any:
    """按中英文别名从请求体里取字段，空字符串视为缺省。"""
    if not isinstance(data, dict):
        return default
    for name in names:
        if name in data and data[name] not in (None, ""):
            return data[name]
    lowered = {str(k).casefold(): v for k, v in data.items()}
    for name in names:
        value = lowered.get(name.casefold())
        if value not in (None, ""):
            return value
    return default


def normalize_cells(raw: Any) -> list[str]:
    """把网格单元（``[x,y]`` / ``"x,y"`` / ``"x,y;x,y"``）规范成 ``"x,y"`` 集合。"""
    if not raw:
        return []
    if isinstance(raw, str):
        raw = [token for token in re.split(r"[;\s]+", raw.strip()) if token]
    cells: set[str] = set()
    for item in raw:
        if isinstance(item, (list, tuple)) and len(item) >= 2:
            nums = [item[0], item[1]]
        else:
            nums = re.findall(r"-?\d+", str(item))
            if len(nums) < 2:
                continue
            nums = nums[:2]
        try:
            cells.add(f"{int(nums[0])},{int(nums[1])}")
        except (TypeError, ValueError):
            continue
    return sorted(cells)


def version_kind(raw: str | None) -> str:
    text = str(raw or "")
    if any(token in text for token in ("旧", "原申请", "v1", "V1", "old", "OLD", "初版")):
        return "旧图"
    if any(token in text for token in ("新", "修订", "v2", "V2", "new", "NEW", "改版")):
        return "新图"
    return text or "已提交图版"


def rect_cells(x0: int, y0: int, width: int, height: int) -> list[str]:
    """生成矩形测区网格（每格 1 平方米），供示例版图做真实交叠计算与渲染。"""
    return [f"{x},{y}" for x in range(x0, x0 + width) for y in range(y0, y0 + height)]


# ---------------------------------------------------------------------------
# 引擎
# ---------------------------------------------------------------------------

class CoverageEngine:
    # ---- 读取 -------------------------------------------------------------

    def _rows(self) -> list[dict[str, Any]]:
        return store.rows(MODULE)

    def _select_map(
        self,
        rows: list[dict[str, Any]],
        payload: dict[str, Any] | None = None,
        *,
        map_id: Any = None,
        plan: str | None = None,
        code: str | None = None,
        zone: str | None = None,
    ) -> dict[str, Any]:
        if not rows:
            raise CoverageError("验收覆盖图尚未初始化，请先提交覆盖图")
        p = payload if isinstance(payload, dict) else {}
        mid = pick(p, "map_id", "mapId", "覆盖图id", "覆盖图ID", "id", default=map_id)
        mcode = pick(p, "map_code", "mapCode", "覆盖图编号", "cover_code", default=code)
        mplan = pick(p, "plan", "关联方案", "scheme", default=plan)
        mzone = pick(p, "zone", "zone_code", "分区编号", "区域编号", default=zone)
        if mid is not None:
            try:
                mid_int = int(mid)
            except (TypeError, ValueError):
                raise CoverageError(f"覆盖图编号无效：{mid!r}")
            found = next((m for m in rows if int(m.get("id", -1)) == mid_int), None)
            if found is None:
                raise CoverageError(f"覆盖图 {mid_int} 不存在")
            return found
        if mcode:
            found = next(
                (
                    m for m in rows
                    if str(m.get("覆盖图编号", "")) == str(mcode)
                    or str(m.get("code", "")) == str(mcode)
                ),
                None,
            )
            if found is None:
                raise CoverageError(f"覆盖图编号 {mcode} 不存在")
            return found
        if mplan:
            found = next((m for m in rows if str(m.get("关联方案", "")) == str(mplan)), None)
            if found is None:
                raise CoverageError(f"未找到方案 {mplan} 的验收覆盖图")
            return found
        if mzone:
            found = next(
                (m for m in rows if any(str(z.get("code")) == str(mzone) for z in m.get("zones", []))),
                None,
            )
            if found is None:
                raise CoverageError(f"分区 {mzone} 尚未纳入任何验收覆盖图")
            return found
        canonical = next((m for m in rows if m.get("canonical")), None)
        return canonical or rows[0]

    def _find_in_maps(
        self,
        rows: list[dict[str, Any]],
        collection: str,
        entity_id: Any,
        payload: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        """在所有覆盖图的某个子集合里按 id 找实体，返回 (map, entity)。"""
        try:
            target = int(entity_id)
        except (TypeError, ValueError):
            raise CoverageError(f"记录编号无效：{entity_id!r}")
        preferred_map = None
        if isinstance(payload, dict):
            preferred_map = pick(payload, "map_id", "mapId", "覆盖图id")
        matches: list[tuple[dict[str, Any], dict[str, Any]]] = []
        for m in rows:
            for entity in m.get(collection, []):
                if int(entity.get("id", -1)) == target:
                    matches.append((m, entity))
        if not matches:
            raise CoverageError(f"{collection} 记录 {target} 不存在")
        if preferred_map is not None:
            try:
                pmid = int(preferred_map)
                for pair in matches:
                    if int(pair[0].get("id", -1)) == pmid:
                        return pair
            except (TypeError, ValueError):
                pass
        return matches[0]

    def state(
        self,
        *,
        map_id: Any = None,
        plan: str | None = None,
        code: str | None = None,
    ) -> dict[str, Any]:
        rows = self._rows()
        m = self._select_map(rows, map_id=map_id, plan=plan, code=code)
        return {
            "ok": True,
            "message": "验收覆盖图状态已读取",
            "map": m,
            "summary": self.build_summary(m),
            "ledger": m.get("ledger", []),
            "maps": [
                {
                    "id": item.get("id"),
                    "覆盖图编号": item.get("覆盖图编号"),
                    "关联地块": item.get("关联地块"),
                    "关联方案": item.get("关联方案"),
                    "status": item.get("status"),
                    "分区数量": len(item.get("zones", [])),
                    "施工图数量": len(item.get("drawings", [])),
                    "验收单数量": len(item.get("orders", [])),
                    "复测任务数量": len(item.get("tasks", [])),
                    "canonical": bool(item.get("canonical")),
                }
                for item in rows
            ],
        }

    # ---- 覆盖图建档 -------------------------------------------------------

    def create_map(self, payload: dict[str, Any]) -> dict[str, Any]:
        values = payload.get("values") if isinstance(payload.get("values"), dict) else payload
        with store.edit(MODULE):
            rows = store.rows(MODULE)
            new_id = max((int(m.get("id", 0)) for m in rows), default=0) + 1
            code = str(pick(values, "map_code", "mapCode", "覆盖图编号", default=f"COV-{new_id:03d}"))
            if any(str(m.get("覆盖图编号")) == code for m in rows):
                raise CoverageError(f"覆盖图编号 {code} 已存在")
            plan = str(pick(values, "plan", "关联方案", default=""))
            plot = str(pick(values, "plot", "关联地块", default=""))
            m = {
                "id": new_id,
                "status": "核对中",
                "pending": True,
                "abnormal": False,
                "覆盖图编号": code,
                "关联地块": plot,
                "关联方案": plan,
                "图版状态": "待提交施工图",
                "分区数量": 0,
                "申报总面积": 0,
                "已验收面积": 0,
                "剩余可测面积": 0,
                "更新人": str(pick(values, "operator", "更新人", default="工程负责人")),
                "更新日期": today_text(),
                "备注说明": str(pick(values, "remark", "备注说明", default="")),
                "canonical": bool(pick(values, "canonical", default=False)),
                "caliber": CALIBER,
                "zones": [],
                "drawings": [],
                "orders": [],
                "tasks": [],
                "issues": [],
                "ledger": [],
                "events": [],
            }
            rows.append(m)
            self._event(m, "create_map", f"建立验收覆盖图 {code}")
            self._rollup(m)
            return {"ok": True, "message": f"验收覆盖图 {code} 已建立", "map": m, "summary": m["summary"]}

    def reset_demo(self) -> dict[str, Any]:
        """把标准 A-1/A-2 试用覆盖图恢复到种子初始状态（演示/回归用）。"""
        from app.seed import SEED_ROWS

        with store.edit(MODULE):
            rows = store.rows(MODULE)
            seed_map = copy.deepcopy(SEED_ROWS[MODULE][0])
            for index, m in enumerate(rows):
                if int(m.get("id", -1)) == int(seed_map["id"]):
                    rows[index] = seed_map
                    m = seed_map
                    break
            else:
                rows.append(seed_map)
                m = seed_map
            self._rollup(m)
            return {"ok": True, "message": "A-1/A-2 试用覆盖图已重置为初始状态", "map": m, "summary": m["summary"]}

    # ---- 施工图（版图版本）提交 ------------------------------------------

    def submit_drawing(self, payload: dict[str, Any]) -> dict[str, Any]:
        with store.edit(MODULE):
            rows = store.rows(MODULE)
            m = self._select_map(rows, payload)
            drawing = self._build_drawing(m, payload)
            self._guard_cross_plan(rows, m, drawing)
            m["drawings"].append(drawing)
            self._upsert_zones(m, drawing, payload)
            overlaps = self._compute_overlaps(drawing)
            drawing["overlaps"] = overlaps
            for ov in overlaps:
                issue = self._add_issue(m, drawing, ov)
                ov["issue_id"] = issue["id"]
            self._link_lineage(m, drawing)
            operator = str(drawing.get("submitted_by") or pick(payload, "operator", "更新人", default="工程负责人"))
            m["更新人"] = operator
            m["更新日期"] = today_text()
            self._event(
                m,
                "submit_drawing",
                f"提交施工图 {drawing['code']}（{drawing['version']}），"
                f"分区 {len(drawing['regions'])} 个，交叠 {sum(o['area_m2'] for o in overlaps)}㎡",
                {"drawing_id": drawing["id"], "overlap_area": sum(o["area_m2"] for o in overlaps)},
            )
            self._rollup(m)
            overlap_total = sum(o["area_m2"] for o in overlaps)
            message = f"施工图 {drawing['code']} 已提交"
            if overlap_total:
                message += f"；识别到 {overlap_total}㎡ 交叠土面，已登记为待复核问题，不得直接计入验收配额"
            return {
                "ok": True,
                "message": message,
                "drawing": drawing,
                "overlaps": overlaps,
                "map": m,
                "summary": m["summary"],
            }

    def _build_drawing(self, m: dict[str, Any], p: dict[str, Any]) -> dict[str, Any]:
        existing_ids = [int(d.get("id", 0)) for d in m.get("drawings", [])]
        did = max(existing_ids, default=0) + 1
        code = str(
            pick(
                p,
                "drawing_code", "drawingCode", "图号", "图纸编号", "drawing_no", "code",
                default=f"DWG-COV{m['id']:03d}-{did:02d}",
            )
        )
        if any(str(d.get("code")) == code for d in m.get("drawings", [])):
            raise CoverageError(f"施工图图号 {code} 已存在，同一版图版本不能重复提交")
        version_raw = pick(p, "version", "drawing_version", "图版", "版本", "revision", "map_version")
        version = version_kind(str(version_raw)) if version_raw else "已提交图版"
        plan = str(pick(p, "plan", "关联方案", default=m.get("关联方案", "")) or m.get("关联方案", ""))
        regions = self._build_regions(p)
        if not regions:
            raise CoverageError("施工图缺少分区面积清单（regions / 分区）")
        # 交叠声明（可能来自请求顶层或 overlaps 列表）。
        declared: list[dict[str, Any]] = []
        raw_overlaps = pick(p, "overlaps", "overlap_list", "交叠", "交叠清单")
        if isinstance(raw_overlaps, list):
            for item in raw_overlaps:
                if isinstance(item, dict):
                    declared.append(self._normalize_overlap_decl(item))
        single_overlap = pick(p, "overlap_area", "交叠面积", "overlap_m2")
        if single_overlap is not None and str(single_overlap) != "":
            pair_zones = pick(p, "overlap_zones", "交叠分区", "overlap_pairs")
            if isinstance(pair_zones, list) and len(pair_zones) >= 2:
                pair = [str(pair_zones[0]), str(pair_zones[1])]
            elif isinstance(pair_zones, str) and "+" in pair_zones:
                pair = [part.strip() for part in pair_zones.split("+", 1)]
            else:
                pair = [regions[0]["zone"], regions[1]["zone"]] if len(regions) >= 2 else [regions[0]["zone"], regions[0]["zone"]]
            declared.append({"zones": pair, "area_m2": to_m2(single_overlap, field_name="交叠面积")})
        drawing = {
            "id": did,
            "code": code,
            "title": str(pick(p, "title", "图名", "图纸名称", default=f"{code} 施工分区图")),
            "version": version,
            "version_raw": str(version_raw or version),
            "kind": "revised" if version == "新图" else ("original" if version == "旧图" else "submitted"),
            "plan": plan,
            "plot": str(pick(p, "plot", "关联地块", default=m.get("关联地块", ""))),
            "submitted_by": str(pick(p, "submitted_by", "提交人", "制图人", default="工程负责人")),
            "submitted_at": str(pick(p, "submitted_at", "提交时间", "日期", default=now_text())),
            "status": "在用" if version == "旧图" else "已提交待核对",
            "regions": regions,
            "_declared_overlaps": declared,
            "overlaps": [],
            "note": str(pick(p, "remark", "备注说明", "note", default="")),
            "created_at": now_text(),
        }
        return drawing

    def _build_regions(self, p: dict[str, Any]) -> list[dict[str, Any]]:
        raw = pick(p, "regions", "分区清单", "zones", "分区", "areas")
        regions: list[dict[str, Any]] = []
        if isinstance(raw, dict):
            # 形如 {"A-1": 20, "A-2": {"area_m2": 30, "cells": [...]}}
            for zone, body in raw.items():
                if isinstance(body, dict):
                    area = pick(body, "area_m2", "area", "面积", "面积_m2", "original_area_m2")
                    cells = pick(body, "cells", "网格", "单元", "polygon_cells")
                    name = pick(body, "name", "分区名称")
                else:
                    area, cells, name = body, None, None
                regions.append(self._normalize_region(zone, area, cells, name))
        elif isinstance(raw, list):
            for item in raw:
                if isinstance(item, dict):
                    zone = pick(item, "zone", "zone_code", "分区编号", "code", "区域", "name")
                    area = pick(item, "area_m2", "area", "面积", "面积_m2", "original_area_m2", "面积值")
                    cells = pick(item, "cells", "网格", "单元", "polygon_cells", "grid")
                    name = pick(item, "name", "分区名称", "区域名称")
                    regions.append(self._normalize_region(zone, area, cells, name))
                elif isinstance(item, str) and ":" in item:
                    zone, area_text = item.split(":", 1)
                    regions.append(self._normalize_region(zone.strip(), area_text.strip(), None, None))
        # 顶层单分区便利写法
        if not regions:
            zone = pick(p, "zone", "zone_code", "分区编号", "分区")
            area = pick(p, "area_m2", "area", "面积", "面积_m2")
            if zone and area is not None:
                regions.append(
                    self._normalize_region(
                        zone,
                        area,
                        pick(p, "cells", "网格", "单元"),
                        pick(p, "name", "分区名称"),
                    )
                )
        # 去重（同图同分区只保留一条，面积取最后声明并校验一致）
        merged: dict[str, dict[str, Any]] = {}
        for region in regions:
            if region["zone"] in merged:
                old = merged[region["zone"]]
                if old["area_m2"] != region["area_m2"]:
                    raise CoverageError(
                        f"施工图中分区 {region['zone']} 面积前后不一致：{old['area_m2']}㎡ 与 {region['area_m2']}㎡"
                    )
                if region["cells"]:
                    old["cells"] = sorted(set(old["cells"]) | set(region["cells"]))
            else:
                merged[region["zone"]] = region
        return list(merged.values())

    def _normalize_region(
        self, zone: Any, area: Any, cells: Any, name: Any
    ) -> dict[str, Any]:
        if zone is None or str(zone).strip() == "":
            raise CoverageError("施工图分区缺少分区编号（如 A-1）")
        return {
            "zone": str(zone).strip(),
            "name": str(name).strip() if name else f"{str(zone).strip()} 施工分区",
            "area_m2": to_m2(area, field_name=f"分区 {zone} 面积"),
            "caliber": CALIBER,
            "cells": normalize_cells(cells),
        }

    def _normalize_overlap_decl(self, item: dict[str, Any]) -> dict[str, Any]:
        zones_raw = pick(item, "zones", "overlap_zones", "分区", "pair")
        if isinstance(zones_raw, str):
            zones = [part.strip() for part in re.split(r"[+、,，\s]+", zones_raw) if part.strip()]
        elif isinstance(zones_raw, list):
            zones = [str(z).strip() for z in zones_raw]
        else:
            a = pick(item, "a", "zone_a", "分区A")
            b = pick(item, "b", "zone_b", "分区B")
            zones = [str(a).strip(), str(b).strip()] if a and b else []
        if len(zones) < 2:
            raise CoverageError("交叠清单必须给出两个分区编号")
        area = pick(item, "area_m2", "area", "交叠面积", "overlap_area")
        return {"zones": zones[:2], "area_m2": to_m2(area, field_name="交叠面积"), "cells": normalize_cells(pick(item, "cells", "网格"))}

    def _compute_overlaps(self, drawing: dict[str, Any]) -> list[dict[str, Any]]:
        regions = drawing["regions"]
        by_zone = {r["zone"]: r for r in regions}
        declared = drawing.pop("_declared_overlaps", [])
        result: list[dict[str, Any]] = []
        seen_pairs: set[tuple[str, str]] = set()

        def pair_key(a: str, b: str) -> tuple[str, str]:
            return tuple(sorted((a, b)))  # type: ignore[return-value]

        for decl in declared:
            a, b = decl["zones"]
            key = pair_key(a, b)
            if key in seen_pairs:
                continue
            seen_pairs.add(key)
            ra, rb = by_zone.get(a), by_zone.get(b)
            if ra is None or rb is None:
                raise CoverageError(f"交叠分区 {a}/{b} 未在分区面积清单中声明")
            area = decl["area_m2"]
            if area > min(ra["area_m2"], rb["area_m2"]):
                raise CoverageError(
                    f"{a} 与 {b} 交叠 {area}㎡ 超过较小分区面积 "
                    f"{min(ra['area_m2'], rb['area_m2'])}㎡，测区口径下不成立"
                )
            cells = decl.get("cells", []) or []
            if ra["cells"] and rb["cells"]:
                cells = sorted(set(ra["cells"]) & set(rb["cells"]))
                if cells:
                    area = len(cells)  # 有真实网格时以网格交叠为准（每格 1㎡）
            result.append(
                {
                    "zones": [a, b],
                    "area_m2": int(area),
                    "cells": cells,
                    "source": "grid" if cells else "declared",
                }
            )
        # 未显式声明、但网格相交的分区对
        for i, ra in enumerate(regions):
            for rb in regions[i + 1 :]:
                key = pair_key(ra["zone"], rb["zone"])
                if key in seen_pairs:
                    continue
                if ra["cells"] and rb["cells"]:
                    common = sorted(set(ra["cells"]) & set(rb["cells"]))
                    if common:
                        seen_pairs.add(key)
                        result.append(
                            {
                                "zones": [ra["zone"], rb["zone"]],
                                "area_m2": len(common),
                                "cells": common,
                                "source": "grid",
                            }
                        )
        result.sort(key=lambda o: (-o["area_m2"], o["zones"]))
        return result

    def _guard_cross_plan(
        self,
        rows: list[dict[str, Any]],
        current: dict[str, Any],
        drawing: dict[str, Any],
    ) -> None:
        """同一方案的新边界不得并入另一方案的未验收区；待复核同样不算通过。"""
        foreign: dict[str, dict[str, Any]] = {}
        for m in rows:
            for z in m.get("zones", []):
                foreign.setdefault(str(z.get("code")), {"map": m, "zone": z})
        for region in drawing["regions"]:
            code = region["zone"]
            owner = foreign.get(code)
            if owner is None:
                continue
            zrec = owner["zone"]
            zplan = str(zrec.get("plan") or owner["map"].get("关联方案") or "")
            dplan = str(drawing.get("plan") or current.get("关联方案") or "")
            if zplan and dplan and zplan != dplan:
                zstatus = str(zrec.get("status", "未验收"))
                if zstatus not in ACCEPTED_STATUSES:
                    raise CoverageError(
                        f"新图 {drawing['code']} 属于方案 {dplan}，但边界包含方案 {zplan} 的分区 {code}，"
                        f"该分区状态为「{zstatus}」（未验收/待复核不得并入）；"
                        "同一方案的新边界不能把另一方案的未验收区合进来"
                    )

    def _upsert_zones(self, m: dict[str, Any], drawing: dict[str, Any], p: dict[str, Any]) -> None:
        owner_default = str(pick(p, "owner", "负责人", default=""))
        for region in drawing["regions"]:
            code = region["zone"]
            zone = next((z for z in m["zones"] if z["code"] == code), None)
            if zone is None:
                m["zones"].append(
                    {
                        "id": max((int(z.get("id", 0)) for z in m["zones"]), default=0) + 1,
                        "code": code,
                        "name": region["name"],
                        "plan": drawing["plan"] or m.get("关联方案", ""),
                        "plot": drawing.get("plot") or m.get("关联地块", ""),
                        "original_area_m2": region["area_m2"],
                        "caliber": CALIBER,
                        "status": "未验收",
                        "owner": owner_default,
                        "current_drawing_id": drawing["id"],
                        "accepted_area_m2": 0,
                        "remark": "由施工图登记的施工分区",
                    }
                )
                self._zh_zone(m["zones"][-1])
            else:
                zone["current_drawing_id"] = drawing["id"]
                if region.get("name") and not str(zone.get("name", "")).endswith("施工分区"):
                    zone["name"] = region["name"]
                if owner_default:
                    zone["owner"] = owner_default
                self._zh_zone(zone)

    def _add_issue(self, m: dict[str, Any], drawing: dict[str, Any], ov: dict[str, Any]) -> dict[str, Any]:
        issue_id = max((int(i.get("id", 0)) for i in m.get("issues", [])), default=0) + 1
        issue = {
            "id": issue_id,
            "kind": "overlap",
            "type": "重叠交叠待复核",
            "status": "待复核",
            "drawing_id": drawing["id"],
            "drawing_code": drawing["code"],
            "drawing_version": drawing["version"],
            "zones": list(ov["zones"]),
            "area_m2": ov["area_m2"],
            "cells": ov.get("cells", []),
            "carrier_order_id": None,
            "task_id": None,
            "created_at": now_text(),
            "message": (
                f"施工图 {drawing['code']}（{drawing['version']}）中 "
                f"{ov['zones'][0]} 与 {ov['zones'][1]} 存在 {ov['area_m2']}㎡ 同一块重叠土面，"
                "需复核裁决随哪一张验收单办理，不得同时占用两个已验收面积配额"
            ),
        }
        m.setdefault("issues", []).append(issue)
        return issue

    def _link_lineage(self, m: dict[str, Any], drawing: dict[str, Any]) -> None:
        """记录新版图相对旧版图的网格沿革（转出/转入），供原验收单继续办理被转出区域。"""
        previous = [d for d in m["drawings"] if d["id"] != drawing["id"]]
        if not previous:
            return
        old = max(previous, key=lambda d: d["id"])
        old_regions = {r["zone"]: r for r in old.get("regions", [])}
        changes: list[dict[str, Any]] = []
        for region in drawing["regions"]:
            old_region = old_regions.get(region["zone"])
            if not old_region or not region.get("cells") or not old_region.get("cells"):
                continue
            old_cells = set(old_region["cells"])
            new_cells = set(region["cells"])
            transferred_out = sorted(old_cells - new_cells)
            transferred_in = sorted(new_cells - old_cells)
            if transferred_out or transferred_in:
                changes.append(
                    {
                        "zone": region["zone"],
                        "from_drawing_id": old["id"],
                        "to_drawing_id": drawing["id"],
                        "transferred_out_cells": transferred_out,
                        "transferred_out_area_m2": len(transferred_out),
                        "transferred_in_cells": transferred_in,
                        "transferred_in_area_m2": len(transferred_in),
                    }
                )
        if changes:
            drawing["boundary_changes"] = changes
            self._event(
                m,
                "boundary_adjusted",
                f"版图 {drawing['code']} 相对 {old['code']} 发生边界调整："
                + "；".join(
                    f"{c['zone']} 转出 {c['transferred_out_area_m2']}㎡/转入 {c['transferred_in_area_m2']}㎡"
                    for c in changes
                ),
            )

    # ---- 阶段验收单 -------------------------------------------------------

    def create_order(self, payload: dict[str, Any], *, auto_accept: bool = True) -> dict[str, Any]:
        with store.edit(MODULE):
            rows = store.rows(MODULE)
            m = self._select_map(rows, payload)
            zone_code = str(pick(payload, "zone", "zone_code", "分区编号", "区域编号", default="") or "").strip()
            if not zone_code:
                raise CoverageError("办理阶段验收必须指定施工分区（如 A-1）")
            zone = next((z for z in m["zones"] if z["code"] == zone_code), None)
            if zone is None:
                raise CoverageError(f"分区 {zone_code} 未在覆盖图登记，请先提交含该分区的施工图")
            drawing = self._resolve_drawing(m, zone_code, payload)
            region = next((r for r in drawing["regions"] if r["zone"] == zone_code), None)
            if region is None:
                raise CoverageError(f"图版 {drawing['code']} 中没有分区 {zone_code} 的边界记录")
            actual_raw = pick(
                payload, "actual_area_m2", "actual_area", "实际面积", "核定面积", "验收面积", "actual_m2"
            )
            actual = to_m2(actual_raw, field_name=f"{zone_code} 实际验收面积") if actual_raw not in (None, "") else region["area_m2"]
            oid = max((int(o.get("id", 0)) for o in m.get("orders", [])), default=0) + 1
            order_no = str(
                pick(payload, "order_no", "order_code", "验收单号", "单据编号", default=f"ACC-{zone_code}-{oid:03d}")
            )
            if any(str(o.get("order_no") or o.get("验收单号")) == order_no for o in m["orders"]):
                raise CoverageError(f"验收单 {order_no} 已存在")
            order = {
                "id": oid,
                "order_no": order_no,
                "status": "待办理",
                "pending": True,
                "abnormal": False,
                "zone": zone_code,
                "zones": [zone_code],
                "plan": m.get("关联方案", ""),
                "plot": m.get("关联地块", ""),
                "stage": str(pick(payload, "stage", "施工阶段", "阶段名称", default=f"{zone_code} 分区阶段验收")),
                "drawing_id": drawing["id"],
                "drawing_code": drawing["code"],
                "drawing_version": drawing["version"],
                # 办理当时的不可变快照：区域 + 实际面积 + 图版。
                "snapshot": copy.deepcopy(
                    {
                        "drawing_id": drawing["id"],
                        "drawing_code": drawing["code"],
                        "drawing_version": drawing["version"],
                        "title": drawing.get("title", ""),
                        "zone": zone_code,
                        "region": region,
                        "captured_at": now_text(),
                    }
                ),
                "declared_area_m2": region["area_m2"],
                "area_m2": actual,
                "caliber": CALIBER,
                "acceptor": str(pick(payload, "acceptor", "办理人", "验收人", "负责人", default=zone.get("owner") or "现场负责人")),
                "progress_id": pick(payload, "progress_id", "关联进展", "remedy_progress_id"),
                "remark": str(pick(payload, "remark", "备注说明", default="")),
                "created_at": now_text(),
                "accepted_at": "",
                "routing": None,
                "ledger_refs": [],
            }
            self._zh_order(order)
            m.setdefault("orders", []).append(order)
            self._event(m, "create_order", f"登记 {zone_code} 阶段验收单 {order_no}（依据 {drawing['version']} {drawing['code']}）")
            if auto_accept or pick(payload, "accept", "auto_accept", "提交即验收", "办理") in (True, "true", "1", "是"):
                self._accept_order(m, order, payload)
            self._rollup(m)
            return {
                "ok": True,
                "message": (
                    f"{zone_code} 阶段验收单 {order_no} 已办理：按 {drawing['version']} {drawing['code']} 冻结区域，"
                    f"实际验收面积 {actual}㎡（{CALIBER}）"
                    if order["status"] == "已验收"
                    else f"验收单 {order_no} 已登记，待办理"
                ),
                "order": order,
                "map": m,
                "summary": m["summary"],
            }

    def accept_order(self, order_id: Any, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        with store.edit(MODULE):
            rows = store.rows(MODULE)
            m, order = self._find_in_maps(rows, "orders", order_id, payload)
            self._accept_order(m, order, payload or {})
            self._rollup(m)
            return {"ok": True, "message": f"验收单 {order['order_no']} 阶段验收已通过", "order": order, "map": m, "summary": m["summary"]}

    def reject_order(self, order_id: Any, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        with store.edit(MODULE):
            rows = store.rows(MODULE)
            m, order = self._find_in_maps(rows, "orders", order_id, payload)
            if order["status"] == "已验收":
                raise CoverageError(f"验收单 {order['order_no']} 已验收，不能驳回；请走复测流程")
            order["status"] = "已驳回"
            order["pending"] = False
            order["abnormal"] = True
            order["reject_reason"] = str(pick(payload or {}, "reason", "驳回原因", "remark", default="验收资料不符"))
            self._zh_order(order)
            self._event(m, "reject_order", f"驳回验收单 {order['order_no']}：{order['reject_reason']}")
            self._rollup(m)
            return {"ok": True, "message": f"验收单 {order['order_no']} 已驳回", "order": order, "map": m}

    def _resolve_drawing(self, m: dict[str, Any], zone_code: str, p: dict[str, Any]) -> dict[str, Any]:
        drawings = m.get("drawings", [])
        if not drawings:
            raise CoverageError("覆盖图还没有任何施工图版本，无法办理验收")
        did = pick(p, "drawing_id", "drawingId", "图版id", "图纸id")
        code = pick(p, "drawing_code", "drawingCode", "图号", "图纸编号")
        version = pick(p, "drawing_version", "version", "图版")
        use_old = pick(p, "use_old", "prefer_old", "依据旧图", "按旧图", "old")
        candidates = [d for d in drawings if any(r["zone"] == zone_code for r in d.get("regions", []))]
        if not candidates:
            raise CoverageError(f"所有施工图版本都不含分区 {zone_code}")
        if did is not None:
            try:
                target = int(did)
            except (TypeError, ValueError):
                raise CoverageError(f"图版编号无效：{did!r}")
            found = next((d for d in candidates if int(d["id"]) == target), None)
            if found is None:
                raise CoverageError(f"图版 {target} 不存在或不含分区 {zone_code}")
            return found
        if code:
            found = next((d for d in candidates if str(d["code"]) == str(code)), None)
            if found is None:
                raise CoverageError(f"施工图图号 {code} 不存在或不含分区 {zone_code}")
            return found
        if version:
            wanted = version_kind(str(version))
            matched = [d for d in candidates if d.get("version") == wanted or str(version) in str(d.get("version_raw", ""))]
            if matched:
                return sorted(matched, key=lambda d: d["id"])[0]
            return sorted(candidates, key=lambda d: d["id"])[0]
        if use_old in (True, "true", "1", "是", "yes"):
            old = [d for d in candidates if d.get("version") == "旧图" or d.get("kind") == "original"]
            return sorted(old or candidates, key=lambda d: d["id"])[0]
        zone = next((z for z in m["zones"] if z["code"] == zone_code), None)
        current_id = zone.get("current_drawing_id") if zone else None
        if current_id is not None:
            found = next((d for d in candidates if int(d["id"]) == int(current_id)), None)
            if found:
                return found
        return sorted(candidates, key=lambda d: d["id"])[-1]

    def _accept_order(self, m: dict[str, Any], order: dict[str, Any], p: dict[str, Any]) -> None:
        if order.get("status") == "已验收":
            return
        # ---- 配额硬校验：同一块土面不能占两个已验收配额 ----
        rows = self._rows()  # 事务内即活跃聚合列表
        snapshot_cells = set((order.get("snapshot", {}).get("region", {}) or {}).get("cells", []))
        for other_map in rows:
            for other in other_map.get("orders", []):
                if other["id"] == order["id"] and other_map is m:
                    continue
                if other.get("status") not in ACCEPTED_STATUSES:
                    continue
                other_cells = set((other.get("snapshot", {}).get("region", {}) or {}).get("cells", []))
                common = snapshot_cells & other_cells
                if common:
                    raise CoverageError(
                        f"{order['zone']} 本次验收 {order['area_m2']}㎡ 与已验收单 {other['order_no']} "
                        f"（{other['zone']}，{other['area_m2']}㎡）存在 {len(common)}㎡ 同一土面网格交叠，"
                        "同一块重叠土面不能同时占用两个已经验收的面积配额"
                    )
        # 声明式交叠规则：按本次依据图版的交叠清单核对另一侧是否已有验收单。
        drawing = next((d for d in m["drawings"] if d["id"] == order["drawing_id"]), None)
        if drawing is not None:
            for ov in drawing.get("overlaps", []):
                if order["zone"] not in ov["zones"]:
                    continue
                other_zone = ov["zones"][1] if ov["zones"][0] == order["zone"] else ov["zones"][0]
                other_orders = [
                    o for o in m["orders"]
                    if o.get("zone") == other_zone and o.get("status") in ACCEPTED_STATUSES and o["id"] != order["id"]
                ]
                routed = next(
                    (i for i in m.get("issues", [])
                     if i.get("drawing_id") == drawing["id"] and set(i.get("zones", [])) == set(ov["zones"])
                     and i.get("carrier_order_id") not in (None, order["id"])),
                    None,
                )
                if other_orders or routed is not None:
                    carrier = other_orders[0] if other_orders else None
                    carrier_no = carrier["order_no"] if carrier else f"验收单#{routed['carrier_order_id']}"
                    carrier_zone = carrier["zone"] if carrier else other_zone
                    raise CoverageError(
                        f"{order['zone']} 本次验收面积含与 {carrier_zone} 交叠的 {ov['area_m2']}㎡ 土面，"
                        f"该交叠面已随 {carrier_zone} 的验收单 {carrier_no} 占用配额，"
                        "不能在两张验收单中重复占用；请按交叠裁决后以净面积办理或随原单复测"
                    )
        # ---- 通过：冻结快照已在创建时写入，这里只落状态与台账 ----
        order["status"] = "已验收"
        order["pending"] = False
        order["abnormal"] = False
        order["accepted_at"] = now_text()
        if p.get("acceptor") or p.get("办理人"):
            order["acceptor"] = str(pick(p, "acceptor", "办理人", "验收人") or order.get("acceptor"))
        ledger_entry = {
            "id": max((int(e.get("id", 0)) for e in m.get("ledger", [])), default=0) + 1,
            "kind": "accept_quota",
            "at": now_text(),
            "order_id": order["id"],
            "order_no": order["order_no"],
            "zone": order["zone"],
            "drawing_id": order["drawing_id"],
            "drawing_code": order["drawing_code"],
            "area_m2": int(order["area_m2"]),
            "cells": sorted(snapshot_cells),
            "dedup": f"accept:{m['id']}:{order['id']}",
            "message": f"验收单 {order['order_no']} 冻结 {order['drawing_version']} {order['drawing_code']} 的 {order['zone']} 区域 {order['area_m2']}㎡ 配额",
        }
        m.setdefault("ledger", []).append(ledger_entry)
        order.setdefault("ledger_refs", []).append(ledger_entry["id"])
        # 若该单正好覆盖某条交叠问题的一侧且尚无承运单，登记为候选承运单。
        if drawing is not None:
            for issue in m.get("issues", []):
                if issue.get("drawing_id") == drawing["id"] and order["zone"] in issue.get("zones", []) and not issue.get("carrier_order_id"):
                    issue["carrier_order_id"] = order["id"]
        self._zh_order(order)
        self._event(m, "accept_order", f"阶段验收通过：{order['order_no']}（{order['zone']}，{order['area_m2']}㎡，快照不可改写）")

    # ---- 复测任务 ---------------------------------------------------------

    def create_task(self, payload: dict[str, Any]) -> dict[str, Any]:
        with store.edit(MODULE):
            rows = store.rows(MODULE)
            m = self._select_map(rows, payload)
            return self._create_task(m, payload)

    def _create_task(self, m: dict[str, Any], payload: dict[str, Any]) -> dict[str, Any]:
        source = str(pick(payload, "source", "任务来源", "来源", default="余区复测"))
        issue = self._resolve_task_target(m, payload)
        if issue is not None:
            zones = list(issue["zones"])
            area_m2 = int(issue["area_m2"])
            target_kind = "overlap"
            issue_id = issue["id"]
            dedup = f"overlap:{issue['drawing_id']}:{'-'.join(zones)}"
            primary_zone = str(pick(payload, "zone", "zone_code", "分区编号", default=zones[0]))
            if primary_zone not in zones:
                primary_zone = zones[0]
        else:
            zone_code = str(pick(payload, "zone", "zone_code", "分区编号", "区域编号") or "").strip()
            if not zone_code:
                # 未指定分区/交叠时，回到原申请提交中仍需复测的区域；
                # 若原申请清单为空，则取现行版图下仍有剩余面积的第一个分区。
                fallback = self._default_retest_target(m)
                if fallback is None:
                    raise CoverageError("发起余区复测需要指定分区或交叠问题")
                zone_code, area_m2, target_kind, dedup = fallback
                zones = [zone_code]
                issue_id = None
                primary_zone = zone_code
            else:
                zone = next((z for z in m["zones"] if z["code"] == zone_code), None)
                if zone is None:
                    raise CoverageError(f"分区 {zone_code} 未登记")
                area_raw = pick(payload, "area_m2", "area", "复测面积", "面积")
                if area_raw not in (None, ""):
                    area_m2 = to_m2(area_raw, field_name="复测面积")
                else:
                    cur_d = next((d for d in m["drawings"] if d["id"] == zone.get("current_drawing_id")), None)
                    region = next((r for r in (cur_d or {}).get("regions", []) if r["zone"] == zone_code), None)
                    area_m2 = int(region["area_m2"] if region else zone.get("original_area_m2", 0))
                zones = [zone_code]
                target_kind = str(pick(payload, "target_kind", "目标类型", default="remaining"))
                issue_id = None
                dedup = f"remaining:{m['id']}:{zone_code}"
                primary_zone = zone_code
        tid = max((int(t.get("id", 0)) for t in m.get("tasks", [])), default=0) + 1
        task_no = str(pick(payload, "task_no", "task_code", "任务号", default=f"RT-{tid:03d}"))
        if any(str(t.get("task_no") or t.get("任务号")) == task_no for t in m["tasks"]):
            raise CoverageError(f"复测任务号 {task_no} 已存在")
        routing = self._route(m, issue, zones, primary_zone)
        task = {
            "id": tid,
            "task_no": task_no,
            "status": "待领取",
            "pending": True,
            "abnormal": False,
            "source": source,
            "target_kind": target_kind,
            "zone": primary_zone,
            "zones": zones,
            "area_m2": area_m2,
            "caliber": CALIBER,
            "issue_id": issue_id,
            "drawing_id": issue["drawing_id"] if issue else None,
            "drawing_code": issue["drawing_code"] if issue else None,
            "carrier_order_id": routing.get("carrier_order_id"),
            "carrier_order_no": routing.get("carrier_order_no"),
            "routing": routing,
            "occupancy_dedup": dedup,
            "evaluator": "",
            "claimed_at": "",
            "result": "",
            "conclusion": "",
            "remark": str(pick(payload, "remark", "备注说明", default="")),
            "created_at": now_text(),
        }
        self._zh_task(task)
        m.setdefault("tasks", []).append(task)
        if issue is not None:
            issue["task_id"] = tid
        self._event(
            m,
            "create_task",
            f"发起{source}任务 {task_no}：{primary_zone} 系 {area_m2}㎡；"
            + (f"裁决随验收单 {routing.get('carrier_order_no')} 办理" if routing.get("carrier_order_no") else "暂无可随验收单"),
        )
        self._rollup(m)
        return {
            "ok": True,
            "message": (
                f"复测任务 {task_no} 已发起（{source}，{area_m2}㎡），等待评估员领取"
                + (f"；经覆盖图裁决可随验收单 {routing['carrier_order_no']} 办理" if routing.get("carrier_order_no") else "")
            ),
            "task": task,
            "routing": routing,
            "map": m,
            "summary": m["summary"],
        }

    def _resolve_task_target(self, m: dict[str, Any], p: dict[str, Any]) -> dict[str, Any] | None:
        issue_id = pick(p, "issue_id", "issueId", "问题id", "交叠问题id")
        if issue_id is not None:
            try:
                target = int(issue_id)
            except (TypeError, ValueError):
                raise CoverageError(f"交叠问题编号无效：{issue_id!r}")
            issue = next((i for i in m.get("issues", []) if int(i.get("id", -1)) == target), None)
            if issue is None:
                raise CoverageError(f"交叠问题 {target} 不存在")
            return issue
        target = str(pick(p, "target", "目标", default="") or "")
        want_overlap = target in ("overlap", "交叠", "重叠", "overlap_issue") or pick(p, "kind", "类型") == "overlap"
        has_zone = bool(pick(p, "zone", "zone_code", "分区编号"))
        has_area = pick(p, "area_m2", "area", "复测面积") not in (None, "")
        if want_overlap or (not has_zone and not has_area):
            open_issues = [i for i in m.get("issues", []) if i.get("kind") == "overlap" and i.get("status") in REVIEW_OPEN_STATUSES]
            if open_issues:
                return sorted(open_issues, key=lambda i: i["id"])[-1]
        return None

    def _default_retest_target(self, m: dict[str, Any]) -> tuple[str, int, str, str] | None:
        """无明确目标时，回到「原申请提交仍需复测的区域」。"""
        requests = m.get("original_retest_requests") or []
        for req in requests:
            zone_code = str(req.get("zone", ""))
            if not zone_code or not any(z.get("code") == zone_code for z in m.get("zones", [])):
                continue
            area = to_m2(req.get("area_m2") or req.get("area") or 0, field_name="原申请复测面积")
            return zone_code, area, "original", f"original:{m['id']}:{zone_code}"
        summary = self.build_summary(m)
        for zone in summary.get("zone_view", []):
            if zone.get("remaining_area_m2", 0) > 0:
                return zone["code"], int(zone["remaining_area_m2"]), "remaining", f"remaining:{m['id']}:{zone['code']}"
        return None

    def _route(
        self,
        m: dict[str, Any],
        issue: dict[str, Any] | None,
        zones: list[str],
        primary_zone: str,
    ) -> dict[str, Any]:
        """裁决一块（交叠）土面可随哪一张验收单办理。"""
        issue_cells = set((issue or {}).get("cells", []) or [])
        drawing_id = (issue or {}).get("drawing_id")
        candidates: list[dict[str, Any]] = []
        for order in m.get("orders", []):
            if order.get("status") not in ACCEPTED_STATUSES:
                continue
            if order.get("zone") not in zones:
                continue
            score = 0
            reason_parts: list[str] = []
            snap_cells = set((order.get("snapshot", {}).get("region", {}) or {}).get("cells", []))
            if issue_cells and snap_cells and issue_cells & snap_cells:
                score += 100
                reason_parts.append(f"网格包含同一 {len(issue_cells & snap_cells)}㎡ 土面")
            if drawing_id is not None and int(order.get("drawing_id", -1)) != int(drawing_id):
                score += 20
                reason_parts.append(f"验收单依据{order.get('drawing_version')}旧版图 {order.get('drawing_code')}")
            if order.get("zone") == primary_zone:
                score += 5
                reason_parts.append("正是该分区的原阶段验收单")
            score -= int(order.get("id", 0)) * 0.01  # 同分时优先更早的单
            candidates.append(
                {
                    "order": order,
                    "score": score,
                    "reason": "；".join(reason_parts) or "同一分区已验收单",
                }
            )
        candidates.sort(key=lambda c: c["score"], reverse=True)
        if not candidates:
            return {
                "carrier_order_id": None,
                "carrier_order_no": None,
                "carrier_zone": None,
                "rule": "no-carrier",
                "reason": f"{'/'.join(zones)} 交叠/余区目前没有已验收的阶段验收单可随单，需先办理对应分区阶段验收",
                "candidates": [],
                "conflict": False,
            }
        best = candidates[0]["order"]
        tied = [c for c in candidates if abs(c["score"] - candidates[0]["score"]) < 0.01]
        conflict = len(tied) > 1 and len({c["order"]["zone"] for c in tied}) > 1
        area = (issue or {}).get("area_m2")
        surface = f"{area}㎡ 交叠土面" if area else f"{'/'.join(zones)} 余区"
        return {
            "carrier_order_id": best["id"],
            "carrier_order_no": best["order_no"],
            "carrier_zone": best["zone"],
            "carrier_drawing_code": best.get("drawing_code"),
            "carrier_drawing_version": best.get("drawing_version"),
            "carrier_snapshot_area_m2": int(best.get("area_m2", 0)),
            "rule": "cell-containment" if candidates[0]["score"] >= 100 else (
                "dual-version-lineage" if candidates[0]["score"] >= 20 else "single-side-order"
            ),
            "reason": (
                f"{surface}按同一测区口径裁决随验收单 {best['order_no']}"
                f"（{best['zone']}，依据 {best.get('drawing_version')} {best.get('drawing_code')}，"
                f"办理时冻结实际面积 {best.get('area_m2')}㎡）办理：{candidates[0]['reason']}；"
                "版图调整后原验收单仍可继续办理被转出/交叠区域，面积配额不重复占用"
            ),
            "candidates": [
                {
                    "order_id": c["order"]["id"],
                    "order_no": c["order"]["order_no"],
                    "zone": c["order"]["zone"],
                    "area_m2": c["order"].get("area_m2"),
                    "score": round(c["score"], 2),
                }
                for c in candidates
            ],
            "conflict": conflict,
        }

    def claim_task(self, task_id: Any, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        payload = payload or {}
        with store.edit(MODULE):
            rows = store.rows(MODULE)
            m, task = self._find_in_maps(rows, "tasks", task_id, payload)
            return self._claim_task(m, task, payload)

    def _claim_task(self, m: dict[str, Any], task: dict[str, Any], payload: dict[str, Any]) -> dict[str, Any]:
        if task.get("status") == "已领取":
            raise CoverageError(f"复测任务 {task['task_no']} 已由 {task.get('evaluator') or '评估员'} 领取，不能重复领取")
        issue = None
        if task.get("issue_id") is not None:
            issue = next((i for i in m.get("issues", []) if i["id"] == task["issue_id"]), None)
        routing = self._route(m, issue, task.get("zones", [task["zone"]]), task.get("zone", task["zone"]))
        task["routing"] = routing
        task["carrier_order_id"] = routing["carrier_order_id"]
        task["carrier_order_no"] = routing["carrier_order_no"]
        # 台账去重：同一交叠键的复测预留只能存在一份。
        dedup = task.get("occupancy_dedup") or f"task:{task['id']}"
        for entry in m.get("ledger", []):
            if entry.get("dedup") == dedup and entry.get("kind") == "retest_reserve" and entry.get("task_id") != task["id"]:
                raise CoverageError(
                    f"{task['area_m2']}㎡ 土面已在复测任务 {entry.get('task_no')} 中领取占用，"
                    "已验收面积不会在两份任务中重复占用"
                )
        evaluator = str(pick(payload, "evaluator", "评估员", "领取人", "assignee", default="林小红"))
        task["status"] = "已领取"
        task["pending"] = False
        task["evaluator"] = evaluator
        task["claimed_at"] = now_text()
        reserve = {
            "id": max((int(e.get("id", 0)) for e in m.get("ledger", [])), default=0) + 1,
            "kind": "retest_reserve",
            "at": now_text(),
            "task_id": task["id"],
            "task_no": task["task_no"],
            "order_id": routing.get("carrier_order_id"),
            "order_no": routing.get("carrier_order_no"),
            "zone": task["zone"],
            "area_m2": int(task["area_m2"]),
            "dedup": dedup,
            "message": (
                f"评估员 {evaluator} 领取 {task['task_no']}（{task['area_m2']}㎡），"
                + (f"随验收单 {routing['carrier_order_no']} 办理" if routing.get("carrier_order_no") else "暂未挂接验收单")
            ),
        }
        m.setdefault("ledger", []).append(reserve)
        if issue is not None:
            issue["status"] = "复测中"
            issue["task_id"] = task["id"]
            if routing.get("carrier_order_id"):
                issue["carrier_order_id"] = routing["carrier_order_id"]
        self._zh_task(task)
        self._event(
            m,
            "claim_task",
            f"评估员 {evaluator} 领取复测任务 {task['task_no']}（{task['area_m2']}㎡）"
            + (f"，裁决随单 {routing['carrier_order_no']}" if routing.get("carrier_order_no") else ""),
            {"task_id": task["id"], "carrier_order_id": routing.get("carrier_order_id")},
        )
        self._rollup(m)
        return {
            "ok": True,
            "message": (
                f"复测任务 {task['task_no']} 已由 {evaluator} 领取；"
                + (f"系统判定 {task['area_m2']}㎡ 可随验收单 {routing['carrier_order_no']} 办理，配额不重复占用"
                   if routing.get("carrier_order_no") else "暂无可随验收单，请先办理分区阶段验收")
            ),
            "task": task,
            "routing": routing,
            "occupancy": self.occupancy(m),
            "map": m,
            "summary": m["summary"],
        }

    def complete_task(self, task_id: Any, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        payload = payload or {}
        with store.edit(MODULE):
            rows = store.rows(MODULE)
            m, task = self._find_in_maps(rows, "tasks", task_id, payload)
            if task.get("status") == "已完成":
                raise CoverageError(f"复测任务 {task['task_no']} 已完成")
            conclusion = str(pick(payload, "conclusion", "result", "复测结论", "检测结论", default="复测合格"))
            task["status"] = "已完成"
            task["pending"] = False
            task["result"] = str(pick(payload, "result", "复测结果", default=conclusion))
            task["conclusion"] = conclusion
            task["completed_at"] = now_text()
            passed = any(token in conclusion for token in ("合格", "达标", "通过", "正常"))
            if task.get("issue_id") is not None:
                issue = next((i for i in m.get("issues", []) if i["id"] == task["issue_id"]), None)
                if issue is not None:
                    issue["status"] = "已复核通过" if passed else "待复核"
            m.setdefault("ledger", []).append(
                {
                    "id": max((int(e.get("id", 0)) for e in m.get("ledger", [])), default=0) + 1,
                    "kind": "retest_done",
                    "at": now_text(),
                    "task_id": task["id"],
                    "task_no": task["task_no"],
                    "order_id": task.get("carrier_order_id"),
                    "order_no": task.get("carrier_order_no"),
                    "zone": task["zone"],
                    "area_m2": int(task["area_m2"]),
                    "dedup": task.get("occupancy_dedup"),
                    "message": f"复测任务 {task['task_no']} 完成：{conclusion}",
                }
            )
            self._zh_task(task)
            self._event(m, "complete_task", f"完成复测任务 {task['task_no']}：{conclusion}")
            self._rollup(m)
            return {"ok": True, "message": f"复测任务 {task['task_no']} 已完成（{conclusion}）", "task": task, "map": m, "summary": m["summary"]}

    # ---- 投影读取（供通用资源路由 / 前端列表） -----------------------------

    def projected_rows(self, collection: str) -> list[dict[str, Any]]:
        rows = self._rows()
        out: list[dict[str, Any]] = []
        for m in rows:
            for entity in m.get(collection, []):
                row = dict(entity)
                row["map_id"] = m["id"]
                row["map_code"] = m.get("覆盖图编号")
                out.append(row)
        return out

    def projected_row(self, collection: str, entity_id: int) -> dict[str, Any] | None:
        for row in self.projected_rows(collection):
            if int(row.get("id", -1)) == int(entity_id):
                return row
        return None

    def create_projected(self, collection: str, values: dict[str, Any]) -> dict[str, Any]:
        if collection == "construction_drawing":
            result = self.submit_drawing(values)
            return self.projected_row("drawings", result["drawing"]["id"]) or result["drawing"]
        if collection == "acceptance_order":
            result = self.create_order(values, auto_accept=bool(pick(values, "auto_accept", "提交即验收", default=False)))
            return self.projected_row("orders", result["order"]["id"]) or result["order"]
        if collection == "retest_task":
            result = self.create_task(values)
            return self.projected_row("tasks", result["task"]["id"]) or result["task"]
        if collection == "coverage_zone":
            return self.add_zone(values)
        raise CoverageError(f"未知覆盖图集合：{collection}")

    def projected_action(self, collection: str, entity_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        action = action.strip()
        if collection == "acceptance_order":
            if action in ("办理阶段验收", "阶段验收", "验收通过", "确认验收"):
                result = self.accept_order(entity_id, {})
                return result["order"], result["message"]
            if action in ("驳回验收", "验收驳回"):
                result = self.reject_order(entity_id, {"reason": "现场核验不通过"})
                return result["order"], result["message"]
        if collection == "retest_task":
            if action in ("领取复测任务", "领取任务", "领取", "认领任务"):
                result = self.claim_task(entity_id, {})
                return result["task"], result["message"]
            if action in ("完成复测", "复测完成", "提交复测结果"):
                result = self.complete_task(entity_id, {})
                return result["task"], result["message"]
            if action in ("取消任务", "撤销任务"):
                return self._cancel_task(entity_id)
        if collection == "construction_drawing":
            if action in ("启用图版", "设为现行", "启用新图"):
                return self._set_drawing_status(entity_id, "在用")
            if action in ("作废图版", "废止图版"):
                return self._set_drawing_status(entity_id, "已废止")
        if collection == "coverage_zone":
            if action in ("复核确认", "分区核对通过"):
                return self._confirm_zone(entity_id)
            if action in ("标记待复核", "列入复核"):
                return self._mark_zone_review(entity_id)
        if collection == "acceptance_coverage":
            return self.map_action(entity_id, action)
        return None, f"动作「{action}」不属于{collection}可执行范围"

    def map_action(self, map_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        action = action.strip()
        with store.edit(MODULE):
            rows = store.rows(MODULE)
            m = self._select_map(rows, {"map_id": map_id})
            if action in ("刷新覆盖图", "核对覆盖图", "重新核对", "覆盖核对"):
                self._rollup(m)
                self._event(m, "refresh_map", "重新核对验收覆盖图")
                return m, "验收覆盖图已按最新施工图、验收单与复测任务重新核对"
            if action in ("发起余区复测", "发起复测", "余区复测"):
                if not [i for i in m.get("issues", []) if i.get("kind") == "overlap" and i.get("status") in REVIEW_OPEN_STATUSES]:
                    raise CoverageError("当前没有待复核的交叠/余区，无需发起余区复测")
                result = self._create_task(m, {"map_id": m["id"], "source": "余区复测"})
                return m, result["message"]
            if action in ("领取复测任务", "领取任务", "认领复测任务"):
                pending = [t for t in m.get("tasks", []) if t.get("status") == "待领取"]
                if not pending:
                    raise CoverageError("当前没有待领取的复测任务")
                task = sorted(pending, key=lambda t: t["id"])[0]
                result = self._claim_task(m, task, {"map_id": m["id"]})
                return m, result["message"]
            if action in ("办理阶段验收", "办理A-1阶段验收", "A-1阶段验收"):
                drafts = [o for o in m.get("orders", []) if o.get("status") in ("待办理", "办理中")]
                if not drafts:
                    raise CoverageError("没有待办理的阶段验收单；请先通过覆盖图接口登记 A-1 阶段验收")
                order = sorted(drafts, key=lambda o: o["id"])[0]
                self._accept_order(m, order, {"map_id": m["id"]})
                self._rollup(m)
                return m, f"验收单 {order['order_no']} 阶段验收已办理，冻结面积 {order['area_m2']}㎡"
            raise CoverageError(f"动作「{action}」不属于验收覆盖图可执行范围")

    # ---- 分区 / 图版状态辅助 ----------------------------------------------

    def add_zone(self, values: dict[str, Any]) -> dict[str, Any]:
        with store.edit(MODULE):
            rows = store.rows(MODULE)
            m = self._select_map(rows, values)
            code = str(pick(values, "zone", "zone_code", "分区编号", default="") or "").strip()
            if not code:
                raise CoverageError("分区编号必填")
            if any(z["code"] == code for z in m["zones"]):
                raise CoverageError(f"分区 {code} 已存在")
            area = to_m2(pick(values, "original_area_m2", "area", "原面积", default=0), field_name=f"分区 {code} 原面积")
            zone = {
                "id": max((int(z.get("id", 0)) for z in m["zones"]), default=0) + 1,
                "code": code,
                "name": str(pick(values, "name", "分区名称", default=f"{code} 施工分区")),
                "plan": str(pick(values, "plan", "关联方案", default=m.get("关联方案", ""))),
                "plot": str(pick(values, "plot", "关联地块", default=m.get("关联地块", ""))),
                "original_area_m2": area,
                "caliber": CALIBER,
                "status": str(pick(values, "status", "分区状态", default="未验收")),
                "owner": str(pick(values, "owner", "负责人", default="")),
                "current_drawing_id": None,
                "accepted_area_m2": 0,
                "remark": str(pick(values, "remark", "备注说明", default="")),
            }
            self._zh_zone(zone)
            m["zones"].append(zone)
            self._event(m, "add_zone", f"登记施工分区 {code}（原面积 {area}㎡）")
            self._rollup(m)
            return zone

    def _set_drawing_status(self, entity_id: int, status: str) -> tuple[dict[str, Any], str]:
        with store.edit(MODULE):
            rows = store.rows(MODULE)
            _m, drawing = self._find_in_maps(rows, "drawings", entity_id)
            drawing["status"] = status
            self._event(_m, "drawing_status", f"施工图 {drawing['code']} 状态更新为 {status}")
            return drawing, f"施工图 {drawing['code']} 已{status}"

    def _confirm_zone(self, entity_id: int) -> tuple[dict[str, Any], str]:
        with store.edit(MODULE):
            rows = store.rows(MODULE)
            for m in rows:
                zone = next((z for z in m.get("zones", []) if int(z.get("id", -1)) == entity_id), None)
                if zone:
                    zone["status"] = "复核通过"
                    self._zh_zone(zone)
                    self._rollup(m)
                    return zone, f"分区 {zone['code']} 复核通过"
        raise CoverageError(f"分区 {entity_id} 不存在")

    def _mark_zone_review(self, entity_id: int) -> tuple[dict[str, Any], str]:
        with store.edit(MODULE):
            rows = store.rows(MODULE)
            for m in rows:
                zone = next((z for z in m.get("zones", []) if int(z.get("id", -1)) == entity_id), None)
                if zone:
                    zone["status"] = "待复核"
                    self._zh_zone(zone)
                    self._rollup(m)
                    return zone, f"分区 {zone['code']} 已列入待复核"
        raise CoverageError(f"分区 {entity_id} 不存在")

    def _cancel_task(self, entity_id: int) -> tuple[dict[str, Any], str]:
        with store.edit(MODULE):
            rows = store.rows(MODULE)
            _m, task = self._find_in_maps(rows, "tasks", entity_id)
            if task.get("status") in ("已完成", "已领取"):
                raise CoverageError("已领取/已完成任务不能取消")
            task["status"] = "已取消"
            task["pending"] = False
            self._zh_task(task)
            return task, f"复测任务 {task['task_no']} 已取消"

    # ---- 台账与汇总 -------------------------------------------------------

    def occupancy(self, m: dict[str, Any]) -> dict[str, Any]:
        ledger = m.get("ledger", [])
        reserves = [e for e in ledger if e.get("kind") == "retest_reserve"]
        accepts = [e for e in ledger if e.get("kind") == "accept_quota"]
        seen_dedup: dict[str, int] = {}
        conflicts: list[dict[str, Any]] = []
        for entry in ledger:
            dedup = entry.get("dedup")
            if not dedup:
                continue
            seen_dedup[dedup] = seen_dedup.get(dedup, 0) + 1
        for dedup, count in seen_dedup.items():
            if count > 1:
                conflicts.append({"dedup": dedup, "occurrences": count})
        cell_union: set[str] = set()
        for entry in accepts:
            cell_union.update(entry.get("cells", []))
        accepted_gross = sum(int(e.get("area_m2", 0)) for e in accepts)
        retest_area = sum(int(e.get("area_m2", 0)) for e in reserves)
        return {
            "caliber": CALIBER,
            "accepted_quota_gross_m2": accepted_gross,
            "accepted_quota_unique_m2": len(cell_union) if cell_union else accepted_gross,
            "retest_reserved_m2": retest_area,
            "retest_attached_order_nos": sorted({e.get("order_no") for e in reserves if e.get("order_no")}),
            "double_occupancy": conflicts,
            "ledger_count": len(ledger),
        }

    def build_summary(self, m: dict[str, Any]) -> dict[str, Any]:
        zones = m.get("zones", [])
        drawings = m.get("drawings", [])
        orders = m.get("orders", [])
        tasks = m.get("tasks", [])
        issues = m.get("issues", [])
        latest = max(drawings, key=lambda d: int(d.get("id", 0))) if drawings else None
        current_overlaps = list((latest or {}).get("overlaps", []))
        overlap_area = sum(int(o.get("area_m2", 0)) for o in current_overlaps)
        open_issues = [i for i in issues if i.get("status") in REVIEW_OPEN_STATUSES]
        review_pending_area = sum(int(i.get("area_m2", 0)) for i in open_issues if i.get("kind") == "overlap")
        accepted_orders = [o for o in orders if o.get("status") in ACCEPTED_STATUSES]
        accepted_by_zone: dict[str, int] = {}
        for o in accepted_orders:
            accepted_by_zone[o["zone"]] = accepted_by_zone.get(o["zone"], 0) + int(o.get("area_m2", 0))
        zone_view: list[dict[str, Any]] = []
        remaining: list[dict[str, Any]] = []
        for z in zones:
            cur_d = next((d for d in drawings if int(d.get("id", -1)) == int(z.get("current_drawing_id") or -1)), latest)
            region = next((r for r in (cur_d or {}).get("regions", []) if r.get("zone") == z["code"]), None)
            current_area = int(region["area_m2"]) if region else int(z.get("original_area_m2", 0))
            accepted_area = accepted_by_zone.get(z["code"], int(z.get("accepted_area_m2", 0) or 0))
            left = max(0, current_area - accepted_area)
            z_issues = [i for i in issues if z["code"] in i.get("zones", [])]
            zone_view.append(
                {
                    "code": z["code"],
                    "name": z.get("name", ""),
                    "plan": z.get("plan", m.get("关联方案", "")),
                    "original_area_m2": int(z.get("original_area_m2", 0)),
                    "current_drawing_code": (cur_d or {}).get("code"),
                    "current_drawing_version": (cur_d or {}).get("version"),
                    "current_area_m2": current_area,
                    "accepted_area_m2": accepted_area,
                    "remaining_area_m2": left,
                    "review_area_m2": sum(int(i.get("area_m2", 0)) for i in z_issues if i.get("status") in REVIEW_OPEN_STATUSES),
                    "status": self._zone_status(z, z_issues, accepted_area, int(z.get("original_area_m2", 0))),
                    "owner": z.get("owner", ""),
                }
            )
            if left > 0:
                remaining.append({"zone": z["code"], "area_m2": left, "reason": "现行版图范围内尚无验收单覆盖的余区"})
        occupancy = self.occupancy(m)
        return {
            "caliber": CALIBER,
            "zone_count": len(zones),
            "drawing_count": len(drawings),
            "order_count": len(orders),
            "accepted_order_count": len(accepted_orders),
            "task_count": len(tasks),
            "pending_task_count": sum(1 for t in tasks if t.get("status") == "待领取"),
            "claimed_task_count": sum(1 for t in tasks if t.get("status") in ("已领取", "复测中")),
            "original_total_m2": sum(int(z.get("original_area_m2", 0)) for z in zones),
            "current_total_m2": sum(zv["current_area_m2"] for zv in zone_view),
            "accepted_area_m2": sum(accepted_by_zone.values()),
            "overlap_area_m2": overlap_area,
            "review_pending_area_m2": review_pending_area,
            "remaining_area_m2": sum(item["area_m2"] for item in remaining),
            "remaining_zones": remaining,
            "zone_view": zone_view,
            "open_overlap_issues": [
                {
                    "id": i["id"],
                    "zones": i["zones"],
                    "area_m2": i["area_m2"],
                    "drawing_code": i["drawing_code"],
                    "status": i["status"],
                    "carrier_order_id": i.get("carrier_order_id"),
                    "task_id": i.get("task_id"),
                }
                for i in issues if i.get("kind") == "overlap"
            ],
            "occupancy": occupancy,
            "dual_drawing_versions": len({d.get("version") for d in drawings}) > 1 or len(drawings) > 1,
        }

    @staticmethod
    def _zone_status(zone: dict[str, Any], issues: list[dict[str, Any]], accepted_area: int, original: int) -> str:
        if any(i.get("status") in REVIEW_OPEN_STATUSES for i in issues):
            return "待复核"
        if accepted_area > 0 and accepted_area >= original:
            return "已验收"
        if accepted_area > 0:
            return "验收中"
        if str(zone.get("status", "")) in ("待验收", "验收中", "复测中"):
            return str(zone["status"])
        return "未验收"

    def _rollup(self, m: dict[str, Any]) -> None:
        m["summary"] = self.build_summary(m)
        s = m["summary"]
        m["分区数量"] = s["zone_count"]
        m["申报总面积"] = f"{s['original_total_m2']}㎡"
        m["已验收面积"] = f"{s['accepted_area_m2']}㎡"
        m["剩余可测面积"] = f"{s['remaining_area_m2']}㎡"
        if s["overlap_area_m2"]:
            m["图版状态"] = f"存在{s['overlap_area_m2']}㎡交叠待复核"
        elif s["accepted_order_count"]:
            m["图版状态"] = "已有阶段验收单"
        else:
            m["图版状态"] = "核对中"
        m["status"] = "存在交叠冲突" if s["review_pending_area_m2"] else ("已核对" if s["accepted_order_count"] else "核对中")

    def _event(self, m: dict[str, Any], kind: str, message: str, extra: dict[str, Any] | None = None) -> None:
        event = {
            "id": max((int(e.get("id", 0)) for e in m.get("events", [])), default=0) + 1,
            "at": now_text(),
            "kind": kind,
            "message": message,
        }
        if extra:
            event.update(extra)
        m.setdefault("events", []).append(event)

    # ---- 中文字段投影（兼容通用列表/导出/前端表格） -------------------------

    @staticmethod
    def _zh_order(o: dict[str, Any]) -> None:
        o.setdefault("验收单号", o.get("order_no"))
        o["分区编号"] = o.get("zone", "")
        o["关联方案"] = o.get("plan", "")
        o["施工阶段"] = o.get("stage", "")
        snap = o.get("snapshot", {}) or {}
        o["依据图版"] = f"{o.get('drawing_version', '')} {o.get('drawing_code', '')}".strip()
        o["申报面积"] = f"{o.get('declared_area_m2', '')}㎡"
        o["实际面积"] = f"{o.get('area_m2', '')}㎡"
        o["状态"] = o.get("status", "")
        o["办理人"] = o.get("acceptor", "")
        o["办理时间"] = o.get("accepted_at") or o.get("created_at", "")
        carrier = o.get("routing") or {}
        o["可随单验收单"] = o.get("carrier_order_no") or carrier.get("carrier_order_no") or ""
        o["备注说明"] = o.get("remark", "")

    @staticmethod
    def _zh_task(t: dict[str, Any]) -> None:
        t.setdefault("任务号", t.get("task_no"))
        t["复测来源"] = t.get("source", "")
        t["分区编号"] = t.get("zone", "")
        t["复测面积"] = f"{t.get('area_m2', '')}㎡"
        t["状态"] = t.get("status", "")
        t["评估员"] = t.get("evaluator", "")
        t["领取时间"] = t.get("claimed_at", "")
        routing = t.get("routing") or {}
        t["可随单验收单"] = t.get("carrier_order_no") or routing.get("carrier_order_no") or ""
        t["复测结论"] = t.get("conclusion") or t.get("result", "")
        t["备注说明"] = t.get("remark", "")

    @staticmethod
    def _zh_zone(z: dict[str, Any]) -> None:
        z["分区编号"] = z.get("code", "")
        z["分区名称"] = z.get("name", "")
        z["关联方案"] = z.get("plan", "")
        z["原面积"] = f"{z.get('original_area_m2', '')}㎡"
        z["测区口径"] = z.get("caliber", CALIBER)
        z["状态"] = z.get("status", "")
        z["负责人"] = z.get("owner", "")
        z["备注说明"] = z.get("remark", "")


engine = CoverageEngine()
