<template>
  <section class="page coverage-page" data-testid="coverage-page">
    <header class="page-head">
      <div>
        <h2>验收覆盖图</h2>
        <p class="page-desc">
          以施工分区为口径核对施工图版本、阶段验收单与面积配额：衔接修复进展与效果评估，
          同一套整数平方米测区口径下，交叠土面只随一张验收单占用配额，老验收记录冻结当时区域与实际面积。
        </p>
      </div>
      <div class="page-actions">
        <button class="btn" data-testid="coverage-refresh" type="button" :disabled="loading" @click="reload">
          {{ loading ? '核对中…' : '刷新覆盖图' }}
        </button>
        <button class="btn ghost" data-testid="coverage-reset" type="button" :disabled="busy === 'reset'" @click="resetDemo">
          重置 A-1/A-2 试用场景
        </button>
      </div>
    </header>

    <div v-if="errorMessage" class="coverage-alert error" data-testid="coverage-error">{{ errorMessage }}</div>

    <!-- 关键指标 -->
    <div class="stat-row" data-testid="coverage-stats">
      <article class="stat-card">
        <span class="stat-label">施工分区</span>
        <strong class="stat-value" data-testid="metric-zones">{{ summary.zone_count }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">原申请总面积（㎡）</span>
        <strong class="stat-value" data-testid="metric-original">{{ summary.original_total_m2 }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">已验收配额（㎡，去重）</span>
        <strong class="stat-value" data-testid="metric-accepted">{{ summary.accepted_area_m2 }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">交叠待复核（㎡）</span>
        <strong class="stat-value overlap" data-testid="metric-overlap">{{ summary.overlap_area_m2 }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">剩余可用余区（㎡）</span>
        <strong class="stat-value" data-testid="metric-remaining">{{ summary.remaining_area_m2 }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">待领取复测任务</span>
        <strong class="stat-value" data-testid="metric-pending-tasks">{{ summary.pending_task_count }}</strong>
      </article>
    </div>

    <!-- 试用场景工作台 -->
    <section class="trial-panel" data-testid="trial-panel">
      <div class="trial-head">
        <h3>A-1 / A-2 交叠并发试用</h3>
        <p>
          A-1 原面积 <b data-testid="trial-a1-area">20</b> ㎡、A-2 原面积
          <b data-testid="trial-a2-area">30</b> ㎡；工程负责人提交含
          <b class="overlap-text" data-testid="trial-overlap-area">5</b> ㎡交叠的新图，
          现场同时按<b>旧图</b>为 A-1 办理阶段验收。评估员领取余区复测任务时，系统裁决这 5 ㎡随 A-1 验收单办理。
        </p>
      </div>
      <div class="trial-actions">
        <button class="btn primary" data-testid="trial-run-all" type="button" :disabled="Boolean(busy)" @click="runAll">
          {{ busy === 'all' ? '跑通中…' : '一键跑通完整试用' }}
        </button>
        <button class="btn primary" data-testid="trial-concurrent" type="button" :disabled="Boolean(busy)" @click="runConcurrent">
          {{ busy === 'concurrent' ? '并发提交中…' : '并发提交：5㎡新图 + A-1旧图验收' }}
        </button>
        <button class="btn" data-testid="trial-create-task" type="button" :disabled="Boolean(busy)" @click="createRetestTask">
          发起余区复测
        </button>
        <button class="btn" data-testid="trial-claim-task" type="button" :disabled="Boolean(busy)" @click="claimFirstPending">
          领取复测任务（评估员）
        </button>
      </div>
      <div v-if="actionLog.length" class="trial-log" data-testid="trial-log">
        <div v-for="(log, index) in actionLog" :key="index" class="trial-log-line" :class="log.ok ? 'ok' : 'bad'">
          <span class="log-time">{{ log.time }}</span>
          <span>{{ log.text }}</span>
        </div>
      </div>
    </section>

    <!-- 裁决横幅 -->
    <div v-if="bannerRouting" class="routing-banner" data-testid="routing-banner">
      <span class="routing-icon">⇄</span>
      <div>
        <strong>交叠土面随单裁决：{{ bannerRouting.carrier_order_no ?? '暂无可随单' }}</strong>
        <p>{{ bannerRouting.reason }}</p>
        <p class="routing-rule">裁决规则：{{ bannerRouting.rule }} ｜ 候选单：
          <span v-for="c in bannerRouting.candidates" :key="c.order_id" class="candidate-chip">
            {{ c.order_no }}（{{ c.zone }}/{{ c.area_m2 }}㎡）
          </span>
        </p>
      </div>
    </div>

    <!-- 覆盖图示意 -->
    <section class="map-panel" data-testid="coverage-map-panel">
      <div class="panel-head">
        <h3>验收覆盖图（分区版图叠加）</h3>
        <div class="drawing-tabs" data-testid="drawing-tabs">
          <button
            v-for="drawing in state?.map.drawings ?? []"
            :key="drawing.id"
            type="button"
            class="drawing-tab"
            :class="{ active: activeDrawingId === drawing.id }"
            :data-testid="`drawing-tab-${drawing.id}`"
            @click="activeDrawingId = drawing.id"
          >
            {{ drawing.version }} · {{ drawing.code }}
          </button>
        </div>
      </div>
      <div class="map-wrap" data-testid="coverage-map">
        <svg v-if="activeDrawing" :viewBox="`0 0 ${mapGeometry.width} ${mapGeometry.height}`" class="coverage-svg" role="img"
             :aria-label="`${activeDrawing.code} 覆盖图`">
          <rect x="0" y="0" :width="mapGeometry.width" :height="mapGeometry.height" fill="#fbfdfc" />
          <g v-for="shape in mapShapes.rects" :key="shape.key">
            <rect
              :x="shape.x" :y="shape.y" :width="shape.w" :height="shape.h"
              :fill="shape.fill" :fill-opacity="shape.opacity ?? 0.28"
              :stroke="shape.stroke" :stroke-width="shape.strokeWidth ?? 1.5"
              :stroke-dasharray="shape.dash"
              rx="4"
            >
              <title>{{ shape.title }}</title>
            </rect>
            <text :x="shape.x + shape.w / 2" :y="shape.y + shape.h / 2 - 2" text-anchor="middle" class="map-label">
              {{ shape.label }}
            </text>
            <text :x="shape.x + shape.w / 2" :y="shape.y + shape.h / 2 + 16" text-anchor="middle" class="map-area-label">
              {{ shape.areaLabel }}
            </text>
          </g>
          <g v-for="shape in mapShapes.marks" :key="`mark-${shape.key}`">
            <rect
              :x="shape.x" :y="shape.y" :width="shape.w" :height="shape.h"
              fill="#d92d20" fill-opacity="0.18" stroke="#d92d20" stroke-width="2"
              stroke-dasharray="6 3" rx="4"
            >
              <title>{{ shape.title }}</title>
            </rect>
            <text :x="shape.x + shape.w / 2" :y="shape.y + shape.h / 2" text-anchor="middle" class="map-overlap-label">
              {{ shape.label }}
            </text>
          </g>
        </svg>
        <p v-else class="empty-state">暂无施工图版本</p>
      </div>
      <div class="map-legend">
        <span><i class="legend-swatch" style="background:#1f6feb"></i>A-1 分区</span>
        <span><i class="legend-swatch" style="background:#175849"></i>A-2 分区</span>
        <span><i class="legend-swatch overlap-swatch"></i>交叠土面（待复核/随单复测）</span>
        <span class="legend-caliber">测区口径：{{ summary.caliber }}</span>
      </div>
    </section>

    <!-- 施工分区 -->
    <section class="table-block">
      <h3>施工分区核对 <span class="block-hint">（原申请面积为基准，现行版图与验收配额分开记账）</span></h3>
      <div class="table-scroll">
        <table class="data-table" data-testid="zone-table">
          <thead>
            <tr>
              <th>分区编号</th><th>分区名称</th><th>所属方案</th><th>原面积</th>
              <th>现行图版</th><th>现行面积</th><th>已验收配额</th><th>剩余可用</th>
              <th>待复核</th><th>状态</th><th>负责人</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="zone in summary.zone_view" :key="zone.code" :data-testid="`zone-row-${zone.code}`">
              <td><strong>{{ zone.code }}</strong></td>
              <td>{{ zone.name }}</td>
              <td>{{ zone.plan }}</td>
              <td>{{ zone.original_area_m2 }} ㎡</td>
              <td>{{ zone.current_drawing_version || '—' }}<br /><span class="muted">{{ zone.current_drawing_code || '—' }}</span></td>
              <td>{{ zone.current_area_m2 }} ㎡</td>
              <td :class="{ 'accepted-cell': zone.accepted_area_m2 > 0 }">{{ zone.accepted_area_m2 }} ㎡</td>
              <td>{{ zone.remaining_area_m2 }} ㎡</td>
              <td :class="{ 'overlap-text': zone.review_area_m2 > 0 }">{{ zone.review_area_m2 }} ㎡</td>
              <td><span class="status-badge" :class="zoneStatusClass(zone.status)">{{ zone.status }}</span></td>
              <td>{{ zone.owner || '—' }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>

    <!-- 施工图版本 -->
    <section class="table-block">
      <h3>施工图版本 <span class="block-hint">（两份图并存；旧图冻结为 A-1 验收依据，新图交叠单独待裁）</span></h3>
      <div class="table-scroll">
        <table class="data-table" data-testid="drawing-table">
          <thead>
            <tr><th>图号</th><th>图版</th><th>图名</th><th>提交人/时间</th><th>分区面积清单</th><th>交叠</th><th>状态</th><th>备注</th></tr>
          </thead>
          <tbody>
            <tr v-for="drawing in state?.map.drawings ?? []" :key="drawing.id" :data-testid="`drawing-row-${drawing.id}`">
              <td><strong>{{ drawing.code }}</strong></td>
              <td><span class="status-badge" :class="drawing.version === '旧图' ? 'badge-old' : 'badge-new'">{{ drawing.version }}</span></td>
              <td>{{ drawing.title }}</td>
              <td>{{ drawing.submitted_by }}<br /><span class="muted">{{ drawing.submitted_at }}</span></td>
              <td>
                <span v-for="r in drawing.regions" :key="r.zone" class="area-chip">{{ r.zone }} {{ r.area_m2 }}㎡</span>
              </td>
              <td>
                <span v-if="drawing.overlaps.length" class="overlap-text">
                  <span v-for="ov in drawing.overlaps" :key="`${ov.zones[0]}-${ov.zones[1]}`" class="area-chip overlap-chip">
                    {{ ov.zones[0] }}∩{{ ov.zones[1] }}={{ ov.area_m2 }}㎡
                  </span>
                </span>
                <span v-else class="muted">无交叠</span>
              </td>
              <td>{{ drawing.status }}</td>
              <td class="remark-cell">{{ drawing.note || '—' }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>

    <!-- 阶段验收单 -->
    <section class="table-block">
      <h3>阶段验收单（老阶段完结记录·快照不可改写）</h3>
      <div class="table-scroll">
        <table class="data-table" data-testid="order-table">
          <thead>
            <tr><th>验收单号</th><th>分区/阶段</th><th>依据图版（办理当时）</th><th>快照区域与实际面积</th><th>状态</th><th>办理人/时间</th><th>备注</th></tr>
          </thead>
          <tbody>
            <tr v-for="order in state?.map.orders ?? []" :key="order.id" :data-testid="`order-row-${order.id}`">
              <td><strong>{{ order.order_no }}</strong></td>
              <td>{{ order.zone }}<br /><span class="muted">{{ order.stage }}</span></td>
              <td>
                <span class="status-badge badge-old">{{ order.drawing_version }}</span>
                <br /><span class="muted">{{ order.drawing_code }}</span>
              </td>
              <td class="snapshot-cell" data-testid="order-snapshot">
                冻结 {{ order.snapshot.zone }}：{{ order.snapshot.region.area_m2 }} ㎡
                （申报 {{ order.declared_area_m2 }}㎡ / 实际核定 {{ order.area_m2 }}㎡）
                <br /><span class="muted">快照时间 {{ order.snapshot.captured_at }}</span>
              </td>
              <td><span class="status-badge" :class="orderStatusClass(order.status)">{{ order.status }}</span></td>
              <td>{{ order.acceptor }}<br /><span class="muted">{{ order.accepted_at || order.created_at }}</span></td>
              <td class="remark-cell">{{ order.remark || '—' }}</td>
            </tr>
            <tr v-if="!(state?.map.orders ?? []).length">
              <td colspan="7" class="empty-state">暂无验收单；点击上方「并发提交」可生成 A-1 旧图阶段验收单</td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>

    <!-- 复测任务 -->
    <section class="table-block">
      <h3>效果评估 · 余区复测任务 <span class="block-hint">（领取时裁决交叠面随单，配额台账去重）</span></h3>
      <div class="table-scroll">
        <table class="data-table" data-testid="task-table">
          <thead>
            <tr><th>任务号</th><th>来源</th><th>分区</th><th>复测面积</th><th>状态</th><th>评估员/领取时间</th><th>可随单验收单（裁决）</th><th>操作</th></tr>
          </thead>
          <tbody>
            <tr v-for="task in state?.map.tasks ?? []" :key="task.id" :data-testid="`task-row-${task.id}`">
              <td><strong>{{ task.task_no }}</strong></td>
              <td>{{ task.source }}</td>
              <td>{{ task.zones.join(' / ') }}</td>
              <td>{{ task.area_m2 }} ㎡</td>
              <td><span class="status-badge" :class="taskStatusClass(task.status)">{{ task.status }}</span></td>
              <td>{{ task.evaluator || '—' }}<br /><span class="muted">{{ task.claimed_at || '' }}</span></td>
              <td>
                <span v-if="task.carrier_order_no" class="carrier-link" :data-testid="`task-carrier-${task.id}`">
                  {{ task.carrier_order_no }}
                </span>
                <span v-else class="muted">待裁决（暂无已验收单）</span>
                <div v-if="task.conclusion" class="muted">结论：{{ task.conclusion }}</div>
              </td>
              <td class="row-actions">
                <button v-if="task.status === '待领取'" class="link" type="button"
                        :data-testid="`claim-task-${task.id}`" :disabled="Boolean(busy)"
                        @click="claimTask(task)">领取任务</button>
                <button v-if="task.status === '已领取' || task.status === '复测中'" class="link" type="button"
                        :data-testid="`complete-task-${task.id}`" :disabled="Boolean(busy)"
                        @click="completeTask(task)">完成复测</button>
                <span v-if="task.status === '已完成'" class="muted">已闭环</span>
              </td>
            </tr>
            <tr v-if="!(state?.map.tasks ?? []).length">
              <td colspan="8" class="empty-state">暂无复测任务；新图交叠登记后，评估员可从效果评估页发起余区复测</td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>

    <!-- 修复进展 / 效果评估衔接 -->
    <div class="linked-grid" data-testid="linked-records">
      <section class="table-block">
        <h3>修复进展（总进度记录） → 覆盖图分区核对</h3>
        <div class="table-scroll">
          <table class="data-table">
            <thead>
              <tr><th>施工阶段</th><th>完成进度</th><th>阶段验收</th><th>负责人</th><th>记录日期</th></tr>
            </thead>
            <tbody>
              <tr v-for="row in linkedProgress" :key="row.id" :data-testid="`linked-progress-${row.id}`">
                <td>{{ row['施工阶段'] }}</td>
                <td>{{ row['完成进度'] }}</td>
                <td>{{ row['阶段验收'] }}</td>
                <td>{{ row['负责人'] }}</td>
                <td>{{ row['记录日期'] }}</td>
              </tr>
              <tr v-if="!linkedProgress.length"><td colspan="5" class="empty-state">该方案暂无修复进展记录</td></tr>
            </tbody>
          </table>
        </div>
      </section>
      <section class="table-block">
        <h3>效果评估 → 余区复测发起</h3>
        <div class="table-scroll">
          <table class="data-table">
            <thead>
              <tr><th>评估指标</th><th>修复后值</th><th>达标情况</th><th>评估人</th><th>评估日期</th></tr>
            </thead>
            <tbody>
              <tr v-for="row in linkedAssess" :key="row.id" :data-testid="`linked-assess-${row.id}`">
                <td>{{ row['评估指标'] }}</td>
                <td>{{ row['修复后值'] || '—' }}</td>
                <td><span class="status-badge" :class="row['达标情况'] === '已达标' ? 'badge-ok' : 'badge-warn'">{{ row['达标情况'] }}</span></td>
                <td>{{ row['评估人'] || '—' }}</td>
                <td>{{ row['评估日期'] || '—' }}</td>
              </tr>
              <tr v-if="!linkedAssess.length"><td colspan="5" class="empty-state">该方案暂无效果评估记录</td></tr>
            </tbody>
          </table>
        </div>
      </section>
    </div>

    <!-- 台账与事件 -->
    <div class="ledger-grid">
      <section class="table-block">
        <h3>面积配额占用台账</h3>
        <ul class="ledger-list" data-testid="ledger-list">
          <li v-for="entry in [...(state?.ledger ?? [])].reverse()" :key="`${entry.kind}-${entry.id}`"
              :class="`ledger-kind-${entry.kind}`">
            <span class="ledger-at">{{ entry.at }}</span>
            <span class="ledger-msg">{{ entry.message }}</span>
            <span class="ledger-area">{{ entry.area_m2 }}㎡</span>
          </li>
          <li v-if="!(state?.ledger ?? []).length" class="muted">台账为空</li>
        </ul>
        <p class="occupancy-line" data-testid="occupancy-line">
          验收配额合计 {{ summary.occupancy.accepted_quota_gross_m2 }}㎡（网格去重
          {{ summary.occupancy.accepted_quota_unique_m2 }}㎡）；复测预留
          {{ summary.occupancy.retest_reserved_m2 }}㎡，挂单：
          {{ summary.occupancy.retest_attached_order_nos.join('、') || '无' }}；
          重复占用：{{ summary.occupancy.double_occupancy.length }} 处
        </p>
      </section>
      <section class="table-block">
        <h3>核对事件流</h3>
        <ul class="event-list" data-testid="event-list">
          <li v-for="event in [...(state?.map.events ?? [])].reverse().slice(0, 12)" :key="event.id">
            <span class="ledger-at">{{ event.at }}</span>
            <span>{{ event.message }}</span>
          </li>
        </ul>
      </section>
    </div>

    <footer class="page-foot">
      <span>覆盖图 {{ state?.map.覆盖图编号 ?? '—' }} ｜ 关联 {{ state?.map.关联方案 ?? '—' }}（{{ state?.map.关联地块 ?? '—' }}）</span>
      <span v-if="errorMessage" class="error-text">{{ errorMessage }}</span>
    </footer>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import {
  coverageGet,
  coveragePost,
  type CoverageState,
  type Drawing,
  type RetestTask,
  type RoutingDecision,
} from '@/api/coverage'
import { listEntries } from '@/api/backend-service'
import type { EntryRow } from '@/data/types'

const NEW_DRAWING_PAYLOAD = {
  drawing_code: 'DWG-A1A2-NEW-UI',
  version: '新图',
  title: 'A-1/A-2 边界修订施工图（新图）',
  submitted_by: '周海涛',
  regions: [
    { zone: 'A-1', area_m2: 20, name: 'A-1 修订分区' },
    { zone: 'A-2', area_m2: 30, name: 'A-2 修订分区' },
  ],
  overlaps: [{ zones: ['A-1', 'A-2'], area_m2: 5 }],
  remark: '工程负责人同时修订 A-1、A-2 边界，两图面存在 5 平方米交叠',
}

const A1_ORDER_PAYLOAD = {
  zone: 'A-1',
  drawing_code: 'DWG-A1A2-OLD-20260605',
  order_no: 'ACC-A1-UI-01',
  stage: 'A-1 分区阶段验收（按旧图）',
  actual_area_m2: 20,
  acceptor: '孙志刚',
  remark: '现场按旧施工图办理 A-1 阶段验收，冻结旧图区域与实际面积 20㎡',
}

interface LogLine {
  time: string
  text: string
  ok: boolean
}

const state = ref<CoverageState | null>(null)
const loading = ref(false)
const busy = ref('')
const errorMessage = ref('')
const actionLog = ref<LogLine[]>([])
const activeDrawingId = ref<number | null>(null)
const lastRouting = ref<RoutingDecision | null>(null)
const progressRows = ref<EntryRow[]>([])
const assessRows = ref<EntryRow[]>([])

const linkedPlan = computed(() => state.value?.map.关联方案 ?? '')
const linkedProgress = computed(() =>
  progressRows.value.filter((row) => String(row['关联方案'] ?? '') === linkedPlan.value),
)
const linkedAssess = computed(() =>
  assessRows.value.filter((row) => String(row['关联方案'] ?? '') === linkedPlan.value),
)

const summary = computed(() => state.value?.summary ?? {
  caliber: '平方米（整数测区口径）', zone_count: 0, drawing_count: 0, order_count: 0,
  accepted_order_count: 0, task_count: 0, pending_task_count: 0, claimed_task_count: 0,
  original_total_m2: 0, current_total_m2: 0, accepted_area_m2: 0, overlap_area_m2: 0,
  review_pending_area_m2: 0, remaining_area_m2: 0, remaining_zones: [], zone_view: [],
  open_overlap_issues: [], occupancy: {
    caliber: '', accepted_quota_gross_m2: 0, accepted_quota_unique_m2: 0,
    retest_reserved_m2: 0, retest_attached_order_nos: [], double_occupancy: [], ledger_count: 0,
  }, dual_drawing_versions: false,
})

const activeDrawing = computed<Drawing | null>(() => {
  const drawings = state.value?.map.drawings ?? []
  if (!drawings.length) return null
  return drawings.find((d) => d.id === activeDrawingId.value) ?? drawings[drawings.length - 1]
})

const bannerRouting = computed<RoutingDecision | null>(() => {
  if (lastRouting.value) return lastRouting.value
  const claimed = (state.value?.map.tasks ?? []).find((t) => t.routing && t.routing.carrier_order_no)
  return claimed?.routing ?? null
})

function nowTime(): string {
  return new Date().toLocaleTimeString('zh-CN', { hour12: false })
}

function pushLog(text: string, ok: boolean) {
  actionLog.value.unshift({ time: nowTime(), text, ok })
  if (actionLog.value.length > 12) actionLog.value.pop()
}

async function reload() {
  loading.value = true
  errorMessage.value = ''
  try {
    state.value = await coverageGet<CoverageState>('/state')
    const drawings = state.value.map.drawings
    if (activeDrawingId.value == null || !drawings.some((d) => d.id === activeDrawingId.value)) {
      activeDrawingId.value = drawings.length ? drawings[drawings.length - 1].id : null
    }
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '覆盖图读取失败'
  } finally {
    loading.value = false
  }
}

async function resetDemo() {
  busy.value = 'reset'
  errorMessage.value = ''
  try {
    const res = await coveragePost('/reset-demo', {})
    lastRouting.value = null
    pushLog(res.message || '试用场景已重置', res.ok !== false)
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '重置失败'
  } finally {
    busy.value = ''
  }
}

async function runConcurrent() {
  busy.value = 'concurrent'
  errorMessage.value = ''
  try {
    await coveragePost('/reset-demo', {})
    const [drawingRes, orderRes] = await Promise.all([
      coveragePost('/drawings', NEW_DRAWING_PAYLOAD),
      coveragePost('/orders', A1_ORDER_PAYLOAD),
    ])
    if (drawingRes.ok === false) throw new Error(`新图提交失败：${drawingRes.message}`)
    if (orderRes.ok === false) throw new Error(`A-1 验收失败：${orderRes.message}`)
    pushLog(`并发提交成功｜${drawingRes.message}`, true)
    pushLog(`并发提交成功｜${orderRes.message}`, true)
    await reload()
  } catch (error) {
    const msg = error instanceof Error ? error.message : '并发提交失败'
    errorMessage.value = msg
    pushLog(msg, false)
  } finally {
    busy.value = ''
  }
}

async function createRetestTask() {
  busy.value = 'create-task'
  errorMessage.value = ''
  try {
    const res = await coveragePost('/tasks', { source: '余区复测' })
    if (res.ok === false) throw new Error(res.message)
    pushLog(`发起余区复测：${res.message}`, true)
    if (res.routing) lastRouting.value = res.routing
    await reload()
  } catch (error) {
    const msg = error instanceof Error ? error.message : '发起复测失败'
    errorMessage.value = msg
    pushLog(msg, false)
  } finally {
    busy.value = ''
  }
}

async function claimTask(task: RetestTask) {
  busy.value = `claim-${task.id}`
  errorMessage.value = ''
  try {
    const res = await coveragePost(`/tasks/${task.id}/claim`, { evaluator: '林小红' })
    if (res.ok === false) throw new Error(res.message)
    pushLog(`领取 ${task.task_no}：${res.message}`, true)
    if (res.routing) lastRouting.value = res.routing
    await reload()
  } catch (error) {
    const msg = error instanceof Error ? error.message : '领取任务失败'
    errorMessage.value = msg
    pushLog(msg, false)
  } finally {
    busy.value = ''
  }
}

async function claimFirstPending() {
  const pending = (state.value?.map.tasks ?? []).find((t) => t.status === '待领取')
  if (!pending) {
    errorMessage.value = '当前没有待领取的复测任务，请先发起余区复测'
    pushLog('没有待领取任务', false)
    return
  }
  await claimTask(pending)
}

async function completeTask(task: RetestTask) {
  busy.value = `complete-${task.id}`
  errorMessage.value = ''
  try {
    const res = await coveragePost(`/tasks/${task.id}/complete`, { conclusion: '复测合格（污染物指标达标）' })
    if (res.ok === false) throw new Error(res.message)
    pushLog(`完成 ${task.task_no}：${res.message}`, true)
    await reload()
  } catch (error) {
    const msg = error instanceof Error ? error.message : '完成复测失败'
    errorMessage.value = msg
    pushLog(msg, false)
  } finally {
    busy.value = ''
  }
}

async function runAll() {
  busy.value = 'all'
  errorMessage.value = ''
  try {
    await coveragePost('/reset-demo', {})
    const [drawingRes, orderRes] = await Promise.all([
      coveragePost('/drawings', NEW_DRAWING_PAYLOAD),
      coveragePost('/orders', A1_ORDER_PAYLOAD),
    ])
    if (drawingRes.ok === false) throw new Error(`新图提交失败：${drawingRes.message}`)
    if (orderRes.ok === false) throw new Error(`A-1 验收失败：${orderRes.message}`)
    pushLog('① 并发提交：5㎡交叠新图 + A-1旧图阶段验收均成功', true)
    const taskRes = await coveragePost('/tasks', { source: '余区复测' })
    if (taskRes.ok === false) throw new Error(taskRes.message)
    pushLog(`② 发起余区复测 ${taskRes.task?.task_no}（${taskRes.task?.area_m2}㎡）`, true)
    const pendingId = taskRes.task?.id
    const claimRes = await coveragePost(`/tasks/${pendingId}/claim`, { evaluator: '林小红' })
    if (claimRes.ok === false) throw new Error(claimRes.message)
    if (claimRes.routing) lastRouting.value = claimRes.routing
    pushLog(`③ 评估员领取任务：${claimRes.message}`, true)
    await reload()
  } catch (error) {
    const msg = error instanceof Error ? error.message : '试用跑通失败'
    errorMessage.value = msg
    pushLog(msg, false)
    await reload()
  } finally {
    busy.value = ''
  }
}

function zoneStatusClass(status: string): string {
  if (status === '已验收' || status === '复核通过') return 'badge-ok'
  if (status === '待复核' || status === '复测中') return 'badge-warn'
  if (status === '验收中') return 'badge-info'
  return 'badge-muted'
}

function orderStatusClass(status: string): string {
  if (status === '已验收') return 'badge-ok'
  if (status === '已驳回') return 'badge-bad'
  return 'badge-warn'
}

function taskStatusClass(status: string): string {
  if (status === '已完成') return 'badge-ok'
  if (status === '已领取' || status === '复测中') return 'badge-info'
  if (status === '已取消') return 'badge-bad'
  return 'badge-warn'
}

// ---- SVG 覆盖图几何 -------------------------------------------------------

interface ShapeRect {
  key: string
  x: number
  y: number
  w: number
  h: number
  fill: string
  opacity?: number
  stroke: string
  strokeWidth?: number
  dash?: string
  label: string
  areaLabel: string
  title: string
}

const ZONE_COLORS: Record<string, string> = { A: '#1f6feb', B: '#175849' }

function zoneColor(zone: string): string {
  const head = zone.replace(/[^A-Za-z]/g, '').charAt(0).toUpperCase()
  if (zone.startsWith('A-1') || zone === 'A-1') return '#1f6feb'
  if (zone.startsWith('A-2') || zone === 'A-2') return '#175849'
  return ZONE_COLORS[head] ?? '#7c5cbf'
}

const mapGeometry = computed(() => {
  const drawing = activeDrawing.value
  const hasGrid = drawing?.regions.some((r) => r.cells.length > 0)
  if (hasGrid) {
    let maxX = 0
    let maxY = 0
    for (const region of drawing!.regions) {
      for (const cell of region.cells) {
        const [x, y] = cell.split(',').map(Number)
        maxX = Math.max(maxX, x)
        maxY = Math.max(maxY, y)
      }
    }
    return { width: (maxX + 2) * 18 + 40, height: (maxY + 2) * 18 + 40 }
  }
  return { width: 760, height: 260 }
})

const mapShapes = computed<{ rects: ShapeRect[]; marks: ShapeRect[] }>(() => {
  const drawing = activeDrawing.value
  if (!drawing) return { rects: [], marks: [] }
  const hasGrid = drawing.regions.some((r) => r.cells.length > 0)
  const rects: ShapeRect[] = []
  const marks: ShapeRect[] = []

  if (hasGrid) {
    const cell = 18
    const ox = 20
    const oy = 20
    for (const region of drawing.regions) {
      const color = zoneColor(region.zone)
      const xs = region.cells.map((c) => Number(c.split(',')[0]))
      const ys = region.cells.map((c) => Number(c.split(',')[1]))
      const minX = Math.min(...xs)
      const minY = Math.min(...ys)
      const maxX = Math.max(...xs)
      const maxY = Math.max(...ys)
      for (const cellToken of region.cells) {
        const [x, y] = cellToken.split(',').map(Number)
        rects.push({
          key: `${region.zone}-cell-${cellToken}`,
          x: ox + x * cell,
          y: oy + y * cell,
          w: cell - 2,
          h: cell - 2,
          fill: color,
          opacity: 0.55,
          stroke: '#ffffff',
          strokeWidth: 0.6,
          label: '',
          areaLabel: '',
          title: `${region.zone} 网格单元 ${cellToken}（1㎡）`,
        })
      }
      rects.push({
        key: `${region.zone}-label`,
        x: ox + minX * cell,
        y: oy + minY * cell - 18,
        w: (maxX - minX + 1) * cell,
        h: 16,
        fill: 'transparent',
        opacity: 0,
        stroke: 'transparent',
        label: `${region.zone}（${region.area_m2}㎡）`,
        areaLabel: '',
        title: region.name,
      })
    }
    for (const ov of drawing.overlaps) {
      for (const cellToken of ov.cells) {
        const [x, y] = cellToken.split(',').map(Number)
        marks.push({
          key: `ov-${ov.zones.join('-')}-${cellToken}`,
          x: ox + x * cell,
          y: oy + y * cell,
          w: cell - 2,
          h: cell - 2,
          fill: '#d92d20',
          opacity: 0.5,
          stroke: '#b42318',
          strokeWidth: 1.2,
          label: '',
          areaLabel: '',
          title: `交叠单元 ${cellToken}`,
        })
      }
    }
    return { rects, marks }
  }

  // 无网格的声明式版图：按面积比例画分区示意块，交叠单独画裁决标记。
  const boxY = 78
  const boxH = 120
  const layout = drawing.regions.slice(0, 4)
  const totalArea = layout.reduce((sum, r) => sum + r.area_m2, 0) || 1
  let cursorX = 48
  const boxes: { region: Drawing['regions'][number]; x: number; w: number }[] = []
  for (const region of layout) {
    const w = Math.max(150, Math.min(280, Math.round((region.area_m2 / totalArea) * 460)))
    boxes.push({ region, x: cursorX, w })
    cursorX += w + 40
  }
  for (const box of boxes) {
    const color = zoneColor(box.region.zone)
    rects.push({
      key: `schematic-${box.region.zone}`,
      x: box.x,
      y: boxY,
      w: box.w,
      h: boxH,
      fill: color,
      opacity: 0.22,
      stroke: color,
      strokeWidth: 2,
      label: box.region.zone,
      areaLabel: `${box.region.area_m2} ㎡`,
      title: `${box.region.zone}：${box.region.name}，${box.region.area_m2}㎡`,
    })
  }
  drawing.overlaps.forEach((ov, index) => {
    const first = boxes.find((b) => b.region.zone === ov.zones[0]) ?? boxes[0]
    const second = boxes.find((b) => b.region.zone === ov.zones[1]) ?? boxes[boxes.length - 1]
    const cx = first && second ? (first.x + first.w + second.x) / 2 : 380
    marks.push({
      key: `schematic-overlap-${index}`,
      x: Math.max(20, cx - 92),
      y: 24,
      w: 184,
      h: 44,
      fill: '#d92d20',
      opacity: 0.16,
      stroke: '#d92d20',
      strokeWidth: 2,
      dash: '6 3',
      label: `${ov.zones[0]} ∩ ${ov.zones[1]} = ${ov.area_m2} ㎡ 交叠`,
      areaLabel: '',
      title: `交叠 ${ov.area_m2}㎡，待复核裁决随单`,
    })
  })
  return { rects, marks }
})

async function loadLinkedRecords() {
  try {
    const [progress, assess] = await Promise.all([
      listEntries('remedy_progress'),
      listEntries('effect_assess'),
    ])
    progressRows.value = progress.items
    assessRows.value = assess.items
  } catch {
    // 衔接记录加载失败不影响覆盖图主流程
  }
}

onMounted(() => {
  void reload()
  void loadLinkedRecords()
})
</script>

<style scoped>
.coverage-page {
  padding-bottom: 24px;
}
.coverage-alert {
  border-radius: 8px;
  padding: 10px 14px;
  margin: 10px 0;
  font-size: 13px;
}
.coverage-alert.error {
  background: #fef3f2;
  border: 1px solid #fecdca;
  color: #b42318;
}
.overlap-text {
  color: #b42318;
  font-weight: 700;
}
.trial-panel {
  background: #fff;
  border: 1px solid var(--border);
  border-left: 4px solid #b42318;
  border-radius: 10px;
  padding: 16px 18px;
  margin: 14px 0;
}
.trial-head h3 {
  margin: 0 0 6px;
  font-size: 16px;
}
.trial-head p {
  margin: 0;
  font-size: 13px;
  line-height: 1.8;
  color: #334155;
}
.trial-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  margin-top: 12px;
}
.trial-log {
  margin-top: 12px;
  background: #1e293b;
  border-radius: 8px;
  padding: 10px 12px;
  max-height: 170px;
  overflow-y: auto;
}
.trial-log-line {
  display: flex;
  gap: 10px;
  font-size: 12px;
  line-height: 1.7;
  font-family: 'IBM Plex Mono', monospace;
}
.trial-log-line .log-time {
  color: #94a3b8;
  flex-shrink: 0;
}
.trial-log-line.ok {
  color: #bbf7d0;
}
.trial-log-line.bad {
  color: #fecaca;
}
.routing-banner {
  display: flex;
  gap: 12px;
  align-items: flex-start;
  background: #ecfdf3;
  border: 1px solid #abefc6;
  border-radius: 10px;
  padding: 14px 16px;
  margin: 14px 0;
}
.routing-icon {
  font-size: 22px;
  color: #067647;
  line-height: 1.2;
}
.routing-banner strong {
  color: #05603a;
  font-size: 15px;
}
.routing-banner p {
  margin: 4px 0 0;
  font-size: 13px;
  line-height: 1.7;
  color: #344054;
}
.routing-rule {
  color: #067647 !important;
}
.candidate-chip {
  display: inline-block;
  background: #d1fadf;
  border-radius: 999px;
  padding: 1px 9px;
  margin: 2px 4px 0 0;
  font-size: 12px;
}
.map-panel,
.table-block,
.ledger-grid section {
  background: #fff;
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 14px 16px;
  margin: 14px 0;
}
.panel-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}
.panel-head h3,
.table-block h3 {
  margin: 0 0 10px;
  font-size: 16px;
}
.block-hint {
  font-size: 12px;
  font-weight: 400;
  color: var(--muted);
}
.drawing-tabs {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.drawing-tab {
  border: 1px solid var(--border);
  background: #fff;
  border-radius: 999px;
  padding: 5px 12px;
  font-size: 12px;
  cursor: pointer;
  color: #344054;
}
.drawing-tab.active {
  background: var(--brand);
  border-color: var(--brand);
  color: #fff;
  font-weight: 700;
}
.map-wrap {
  border: 1px solid var(--border);
  border-radius: 8px;
  overflow: auto;
  background: #fbfdfc;
}
.coverage-svg {
  display: block;
  min-width: 100%;
  height: auto;
}
.map-label {
  font-size: 14px;
  font-weight: 700;
  fill: #10231c;
}
.map-area-label {
  font-size: 12px;
  fill: #334155;
}
.map-overlap-label {
  font-size: 13px;
  font-weight: 700;
  fill: #b42318;
}
.map-legend {
  display: flex;
  flex-wrap: wrap;
  gap: 16px;
  align-items: center;
  margin-top: 10px;
  font-size: 12px;
  color: var(--muted);
}
.legend-swatch {
  display: inline-block;
  width: 12px;
  height: 12px;
  border-radius: 3px;
  margin-right: 5px;
  vertical-align: -1px;
}
.overlap-swatch {
  background: repeating-linear-gradient(45deg, #d92d20, #d92d20 3px, #fff 3px, #fff 6px);
  border: 1px solid #d92d20;
}
.legend-caliber {
  margin-left: auto;
}
.status-badge {
  display: inline-block;
  border-radius: 999px;
  padding: 2px 10px;
  font-size: 12px;
  white-space: nowrap;
  border: 1px solid transparent;
}
.badge-ok {
  background: #ecfdf3;
  color: #067647;
  border-color: #abefc6;
}
.badge-warn {
  background: #fffaeb;
  color: #b54708;
  border-color: #fedf89;
}
.badge-info {
  background: #eff8ff;
  color: #175cd3;
  border-color: #b2ddff;
}
.badge-bad {
  background: #fef3f2;
  color: #b42318;
  border-color: #fecdca;
}
.badge-muted {
  background: #f2f4f7;
  color: #475467;
  border-color: #e4e7ec;
}
.badge-old {
  background: #eff8ff;
  color: #175cd3;
  border-color: #b2ddff;
}
.badge-new {
  background: #f4f3ff;
  color: #5925dc;
  border-color: #d9d6fe;
}
.muted {
  color: var(--muted);
  font-size: 12px;
}
.area-chip {
  display: inline-block;
  background: #f2f4f7;
  border-radius: 6px;
  padding: 1px 8px;
  margin: 1px 3px 1px 0;
  font-size: 12px;
  white-space: nowrap;
}
.overlap-chip {
  background: #fef3f2;
  border: 1px solid #fecdca;
}
.accepted-cell {
  color: #067647;
  font-weight: 700;
}
.snapshot-cell {
  min-width: 240px;
  line-height: 1.7;
}
.remark-cell {
  min-width: 160px;
  max-width: 260px;
  font-size: 12px;
  color: #475467;
}
.carrier-link {
  color: #175cd3;
  font-weight: 700;
  font-family: 'IBM Plex Mono', monospace;
  font-size: 12px;
}
.ledger-grid {
  display: grid;
  grid-template-columns: 1.2fr 1fr;
  gap: 14px;
}
.linked-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 14px;
}
.linked-grid .table-block {
  margin: 14px 0 0;
}
.ledger-grid .table-block {
  margin: 0 0 14px;
}
.ledger-list,
.event-list {
  list-style: none;
  margin: 0;
  padding: 0;
  max-height: 260px;
  overflow-y: auto;
}
.ledger-list li,
.event-list li {
  display: flex;
  gap: 10px;
  align-items: baseline;
  padding: 7px 2px;
  border-bottom: 1px solid #f0f2f5;
  font-size: 12.5px;
  line-height: 1.6;
}
.ledger-at {
  color: var(--muted);
  font-family: 'IBM Plex Mono', monospace;
  font-size: 11px;
  flex-shrink: 0;
}
.ledger-msg {
  flex: 1;
}
.ledger-area {
  font-weight: 700;
  color: #175849;
  flex-shrink: 0;
}
.ledger-kind-retest_reserve .ledger-msg {
  color: #175cd3;
}
.ledger-kind-accept_quota .ledger-msg {
  color: #067647;
}
.occupancy-line {
  margin: 10px 0 0;
  font-size: 12px;
  color: #344054;
  background: #f6f8fb;
  border-radius: 6px;
  padding: 8px 10px;
  line-height: 1.7;
}
@media (max-width: 980px) {
  .ledger-grid,
  .linked-grid {
    grid-template-columns: 1fr;
  }
  .legend-caliber {
    margin-left: 0;
  }
}
</style>
