/** 验收覆盖图专用接口封装：覆盖图状态、施工图、验收单、复测任务。 */
import { request } from './client'

export type CoveragePayload = Record<string, unknown>

export async function coverageGet<T = any>(path: string): Promise<T> {
  const response = await request(`/api/coverage${path}`)
  if (!response.ok) {
    throw new Error(`验收覆盖图接口返回 ${response.status}`)
  }
  return (await response.json()) as T
}

export async function coveragePost<T = any>(path: string, body: CoveragePayload = {}): Promise<T> {
  const response = await request(`/api/coverage${path}`, {
    method: 'POST',
    body: JSON.stringify(body),
  })
  const data = (await response.json().catch(() => ({}))) as T & { ok?: boolean; message?: string }
  if (!response.ok && data && typeof data === 'object' && 'detail' in data) {
    throw new Error(String((data as { detail: unknown }).detail))
  }
  return data
}

export interface CoverageState {
  ok: boolean
  message?: string
  map: CoverageMap
  summary: CoverageSummary
  ledger: LedgerEntry[]
  maps: MapBrief[]
}

export interface MapBrief {
  id: number
  覆盖图编号: string
  关联地块: string
  关联方案: string
  status: string
  分区数量: number
  施工图数量: number
  验收单数量: number
  复测任务数量: number
  canonical: boolean
}

export interface CoverageSummary {
  caliber: string
  zone_count: number
  drawing_count: number
  order_count: number
  accepted_order_count: number
  task_count: number
  pending_task_count: number
  claimed_task_count: number
  original_total_m2: number
  current_total_m2: number
  accepted_area_m2: number
  overlap_area_m2: number
  review_pending_area_m2: number
  remaining_area_m2: number
  remaining_zones: { zone: string; area_m2: number; reason: string }[]
  zone_view: ZoneView[]
  open_overlap_issues: OverlapIssue[]
  occupancy: Occupancy
  dual_drawing_versions: boolean
}

export interface ZoneView {
  code: string
  name: string
  plan: string
  original_area_m2: number
  current_drawing_code?: string
  current_drawing_version?: string
  current_area_m2: number
  accepted_area_m2: number
  remaining_area_m2: number
  review_area_m2: number
  status: string
  owner: string
}

export interface Overlap {
  zones: string[]
  area_m2: number
  cells: string[]
  source: string
  issue_id?: number
}

export interface Drawing {
  id: number
  code: string
  title: string
  version: string
  version_raw?: string
  kind: string
  plan: string
  submitted_by: string
  submitted_at: string
  status: string
  regions: { zone: string; name: string; area_m2: number; cells: string[] }[]
  overlaps: Overlap[]
  note: string
  boundary_changes?: unknown[]
}

export interface AcceptanceOrder {
  id: number
  order_no: string
  status: string
  zone: string
  stage: string
  drawing_id: number
  drawing_code: string
  drawing_version: string
  snapshot: {
    drawing_code: string
    drawing_version: string
    zone: string
    region: { zone: string; area_m2: number; cells: string[] }
    captured_at: string
  }
  declared_area_m2: number
  area_m2: number
  acceptor: string
  created_at: string
  accepted_at: string
  remark: string
  routing?: RoutingDecision | null
  验收单号?: string
  依据图版?: string
  实际面积?: string
  办理人?: string
  办理时间?: string
}

export interface RoutingCandidate {
  order_id: number
  order_no: string
  zone: string
  area_m2: number
  score: number
}

export interface RoutingDecision {
  carrier_order_id: number | null
  carrier_order_no: string | null
  carrier_zone: string | null
  carrier_drawing_code?: string
  carrier_drawing_version?: string
  carrier_snapshot_area_m2?: number
  rule: string
  reason: string
  candidates: RoutingCandidate[]
  conflict: boolean
}

export interface RetestTask {
  id: number
  task_no: string
  status: string
  source: string
  target_kind: string
  zone: string
  zones: string[]
  area_m2: number
  issue_id: number | null
  carrier_order_id: number | null
  carrier_order_no: string | null
  routing: RoutingDecision | null
  evaluator: string
  claimed_at: string
  result: string
  conclusion: string
  remark: string
  created_at: string
  任务号?: string
  可随单验收单?: string
  评估员?: string
  领取时间?: string
  复测结论?: string
}

export interface OverlapIssue {
  id: number
  kind: string
  status: string
  drawing_id: number
  drawing_code: string
  drawing_version: string
  zones: string[]
  area_m2: number
  carrier_order_id: number | null
  task_id: number | null
  message: string
  created_at: string
}

export interface LedgerEntry {
  id: number
  kind: string
  at: string
  order_no?: string
  task_no?: string
  zone?: string
  area_m2: number
  dedup?: string
  message: string
}

export interface Occupancy {
  caliber: string
  accepted_quota_gross_m2: number
  accepted_quota_unique_m2: number
  retest_reserved_m2: number
  retest_attached_order_nos: string[]
  double_occupancy: { dedup: string; occurrences: number }[]
  ledger_count: number
}

export interface CoverageMap {
  id: number
  覆盖图编号: string
  关联地块: string
  关联方案: string
  图版状态: string
  备注说明: string
  zones: ZoneRecord[]
  drawings: Drawing[]
  orders: AcceptanceOrder[]
  tasks: RetestTask[]
  issues: OverlapIssue[]
  ledger: LedgerEntry[]
  events: { id: number; at: string; kind: string; message: string }[]
  summary?: CoverageSummary
}

export interface ZoneRecord extends ZoneView {
  id: number
  code: string
  original_area_m2: number
  current_drawing_id?: number | null
  remark?: string
}

export interface ActionEnvelope {
  ok: boolean
  message: string
  task?: RetestTask
  order?: AcceptanceOrder
  routing?: RoutingDecision
  occupancy?: Occupancy
  summary?: CoverageSummary
  drawing?: Drawing
  map?: CoverageMap
}
