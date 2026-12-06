<template>
  <section class="coverage-link-panel" data-testid="coverage-link-panel">
    <div class="clp-head">
      <div>
        <h3>验收覆盖图联动 · 剩余分区核对</h3>
        <p>效果评估按验收覆盖图确认剩余可用分区；评估员可发起余区复测，领取时系统裁决交叠土面随哪一张验收单办理。</p>
      </div>
      <RouterLink class="btn primary clp-link" data-testid="coverage-link-to-map" to="/acceptance_coverage">
        打开验收覆盖图
      </RouterLink>
    </div>

    <div v-if="errorMessage" class="clp-error" data-testid="coverage-link-error">{{ errorMessage }}</div>

    <div v-if="state" class="clp-body">
      <div class="clp-metrics">
        <div class="clp-metric"><span>已验收配额</span><strong>{{ state.summary.accepted_area_m2 }} ㎡</strong></div>
        <div class="clp-metric"><span>交叠待复核</span><strong class="overlap">{{ state.summary.overlap_area_m2 }} ㎡</strong></div>
        <div class="clp-metric"><span>剩余可用余区</span><strong>{{ state.summary.remaining_area_m2 }} ㎡</strong></div>
        <div class="clp-metric"><span>待领取复测</span><strong>{{ state.summary.pending_task_count }}</strong></div>
      </div>

      <div class="clp-remaining">
        <span class="clp-subtitle">剩余可用分区：</span>
        <template v-if="state.summary.remaining_zones.length">
          <span v-for="zone in state.summary.remaining_zones" :key="zone.zone" class="area-chip">
            {{ zone.zone }} 余 {{ zone.area_m2 }}㎡
          </span>
        </template>
        <span v-else class="muted">暂无未覆盖余区</span>
        <span v-for="issue in state.summary.open_overlap_issues" :key="issue.id" class="area-chip overlap-chip">
          交叠 {{ issue.zones.join('∩') }} {{ issue.area_m2 }}㎡（{{ issue.status }}）
        </span>
      </div>

      <div v-if="banner" class="clp-banner" data-testid="coverage-link-routing">
        <strong>随单裁决：{{ banner.carrier_order_no ?? '暂无可随单' }}</strong>
        <span>{{ banner.reason }}</span>
      </div>

      <div class="clp-actions">
        <button class="btn primary" data-testid="coverage-launch-retest" type="button" :disabled="busy" @click="launchRetest">
          {{ busy ? '处理中…' : '发起余区复测' }}
        </button>
        <button
          v-for="task in pendingTasks"
          :key="task.id"
          class="btn"
          :data-testid="`coverage-claim-task-${task.id}`"
          type="button"
          :disabled="busy"
          @click="claim(task)"
        >
          领取 {{ task.task_no }}（{{ task.area_m2 }}㎡{{ task.carrier_order_no ? `·随${task.carrier_order_no}` : '' }}）
        </button>
        <span v-if="!pendingTasks.length" class="muted">当前没有待领取的复测任务</span>
      </div>

      <ul v-if="recentClaimed.length" class="clp-done">
        <li v-for="task in recentClaimed" :key="task.id">
          <span class="status-badge badge-ok">{{ task.status }}</span>
          {{ task.task_no }} · {{ task.zone }} {{ task.area_m2 }}㎡ · 评估员 {{ task.evaluator || '—' }}
          <template v-if="task.carrier_order_no"> ｜ 随单 <strong>{{ task.carrier_order_no }}</strong>，配额不重复占用</template>
        </li>
      </ul>
    </div>
    <p v-else-if="!errorMessage" class="muted clp-loading">覆盖图数据加载中…</p>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { RouterLink } from 'vue-router'

import { coverageGet, coveragePost, type CoverageState, type RetestTask, type RoutingDecision } from '@/api/coverage'

const state = ref<CoverageState | null>(null)
const errorMessage = ref('')
const busy = ref(false)
const lastRouting = ref<RoutingDecision | null>(null)

const pendingTasks = computed<RetestTask[]>(() =>
  (state.value?.map.tasks ?? []).filter((task) => task.status === '待领取'),
)

const recentClaimed = computed<RetestTask[]>(() =>
  (state.value?.map.tasks ?? [])
    .filter((task) => task.status === '已领取' || task.status === '已完成')
    .slice(-3)
    .reverse(),
)

const banner = computed<RoutingDecision | null>(() => {
  if (lastRouting.value) return lastRouting.value
  return state.value?.map.tasks.find((task) => task.routing?.carrier_order_no)?.routing ?? null
})

async function reload() {
  try {
    state.value = await coverageGet<CoverageState>('/state')
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '覆盖图联动数据读取失败'
  }
}

async function launchRetest() {
  busy.value = true
  errorMessage.value = ''
  try {
    const res = await coveragePost('/tasks', { source: '余区复测' })
    if (res.ok === false) throw new Error(res.message)
    if (res.routing) lastRouting.value = res.routing
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '发起余区复测失败'
  } finally {
    busy.value = false
  }
}

async function claim(task: RetestTask) {
  busy.value = true
  errorMessage.value = ''
  try {
    const res = await coveragePost(`/tasks/${task.id}/claim`, { evaluator: '林小红' })
    if (res.ok === false) throw new Error(res.message)
    if (res.routing) lastRouting.value = res.routing
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '领取复测任务失败'
  } finally {
    busy.value = false
  }
}

onMounted(reload)
</script>

<style scoped>
.coverage-link-panel {
  background: #fff;
  border: 1px solid var(--border);
  border-left: 4px solid #175849;
  border-radius: 10px;
  padding: 16px 18px;
  margin: 14px 0 18px;
}
.clp-head {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 14px;
  flex-wrap: wrap;
}
.clp-head h3 {
  margin: 0 0 4px;
  font-size: 16px;
}
.clp-head p {
  margin: 0;
  font-size: 12.5px;
  color: var(--muted);
  line-height: 1.7;
  max-width: 720px;
}
.clp-link {
  text-decoration: none;
  white-space: nowrap;
}
.clp-error {
  margin-top: 10px;
  background: #fef3f2;
  border: 1px solid #fecdca;
  color: #b42318;
  border-radius: 6px;
  padding: 8px 12px;
  font-size: 13px;
}
.clp-metrics {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(130px, 1fr));
  gap: 10px;
  margin: 14px 0 10px;
}
.clp-metric {
  background: #f6f8fb;
  border-radius: 8px;
  padding: 10px 12px;
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.clp-metric span {
  font-size: 12px;
  color: var(--muted);
}
.clp-metric strong {
  font-size: 20px;
  font-family: 'IBM Plex Mono', monospace;
}
.overlap {
  color: #b42318;
}
.clp-remaining {
  font-size: 13px;
  line-height: 2;
  margin-bottom: 10px;
}
.clp-subtitle {
  color: #344054;
  font-weight: 600;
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
  color: #b42318;
  font-weight: 700;
}
.clp-banner {
  background: #ecfdf3;
  border: 1px solid #abefc6;
  border-radius: 8px;
  padding: 10px 12px;
  font-size: 12.5px;
  line-height: 1.7;
  color: #05603a;
  margin-bottom: 10px;
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.clp-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
}
.clp-done {
  list-style: none;
  margin: 12px 0 0;
  padding: 0;
}
.clp-done li {
  font-size: 12.5px;
  padding: 5px 0;
  border-bottom: 1px solid #f0f2f5;
  line-height: 1.7;
}
.clp-loading {
  margin: 10px 0 0;
  font-size: 13px;
}
.muted {
  color: var(--muted);
}
.status-badge {
  display: inline-block;
  border-radius: 999px;
  padding: 1px 9px;
  font-size: 12px;
  border: 1px solid transparent;
  margin-right: 6px;
}
.badge-ok {
  background: #ecfdf3;
  color: #067647;
  border-color: #abefc6;
}
</style>
