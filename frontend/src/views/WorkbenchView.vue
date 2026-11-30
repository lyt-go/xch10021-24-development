<template>
  <section class="page" :data-module="meta.key">
    <header class="page-head">
      <div>
        <h2>{{ meta.name }}</h2>
        <p class="page-desc">{{ meta.desc }}</p>
      </div>
      <div class="page-actions">
        <button class="btn primary" data-testid="open-create" type="button" @click="openCreate">
          登记{{ meta.entity }}
        </button>
        <button class="btn" data-testid="export" type="button" @click="exportRows">
          导出{{ meta.name }}清单
        </button>
      </div>
    </header>

    <div class="stat-row">
      <article v-for="item in stats" :key="item.label" class="stat-card">
        <span class="stat-label">{{ item.label }}</span>
        <strong class="stat-value">{{ item.value }}</strong>
      </article>
    </div>

    <p class="status-legend">
      <span v-for="item in statusSummary" :key="item.status" class="legend-item">
        {{ item.status }}：{{ item.count }}
      </span>
    </p>

    <form class="filter-bar" @submit.prevent="reload">
      <label v-for="field in filterFields" :key="field" class="filter-item">
        <span>{{ field }}</span>
        <input v-model="filters[field]" :data-testid="`filter-${field}`" :placeholder="`按${field}检索`" />
      </label>
      <button class="btn" data-testid="query" type="submit">查询</button>
      <button class="btn ghost" data-testid="reset" type="button" @click="resetFilters">重置条件</button>
    </form>

    <p v-if="notice" class="notice-bar" data-testid="action-notice" role="status">{{ notice }}</p>

    <div class="table-scroll"><table class="data-table">
      <thead>
        <tr>
          <th v-for="column in meta.fields" :key="column">{{ column }}</th>
          <th>当前状态</th>
          <th>可执行动作</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="row in rows" :key="String(row.id)" :data-testid="`row-${row.id}`" :data-status="String(row.status)">
          <td v-for="column in meta.fields" :key="column">{{ row[column] ?? '—' }}</td>
          <td>{{ row.status }}</td>
          <td class="row-actions">
            <button
              v-for="action in meta.actions"
              :key="action"
              class="link"
              type="button"
              :data-testid="`action-${row.id}-${action}`"
              @click="runAction(action, row)"
            >
              {{ action }}
            </button>
          </td>
        </tr>
        <tr v-if="!rows.length">
          <td :colspan="meta.fields.length + 2" class="empty-state">
            暂无{{ meta.name }}数据，可先登记{{ meta.entity }}
          </td>
        </tr>
      </tbody>
    </table></div>

    <div v-if="showAction" class="modal-backdrop" data-testid="action-modal">
      <form class="modal" @submit.prevent="submitAction">
        <h3>{{ pendingAction?.action }} · {{ pendingAction?.row.领取编号 || pendingAction?.row.回执编号 || pendingAction?.row.任务编号 || pendingAction?.row.排查区域 || pendingAction?.row.id }}</h3>
        <p v-if="actionHint" class="action-hint">{{ actionHint }}</p>
        <label v-for="field in actionFields" :key="field" class="create-field">
          <span>{{ field }}</span>
          <input
            v-model="actionValues[field]"
            :data-testid="`action-input-${field}`"
            :required="actionRequired.includes(field)"
          />
        </label>
        <label class="create-field">
          <span>操作说明（可选）</span>
          <input v-model="actionRemark" data-testid="action-remark" />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="showAction = false">取消</button>
          <button class="btn primary" data-testid="submit-action" type="submit" :disabled="running">
            {{ running ? '处理中…' : '确认执行' }}
          </button>
        </div>
      </form>
    </div>

    <div v-if="showCreate" class="modal-backdrop" data-testid="create-modal">
      <form class="modal" @submit.prevent="submitCreate">
        <h3>登记{{ meta.entity }}</h3>
        <label v-for="field in meta.fields" :key="field" class="create-field">
          <span>{{ field }}</span>
          <input v-model="createValues[field]" :data-testid="`create-${field}`" :required="createRequired.includes(field)" />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="showCreate = false">取消</button>
          <button class="btn primary" data-testid="submit-create" type="submit" :disabled="creating">
            {{ creating ? '提交中…' : '确认登记' }}
          </button>
        </div>
      </form>
    </div>

    <footer class="page-foot">
      <span>共 {{ total }} 条{{ meta.name }}记录</span>
      <span v-if="errorMessage" class="error-text">{{ errorMessage }}</span>
    </footer>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import {
  createEntry,
  downloadEntries,
  listEntries,
  moduleMeta,
  runAction as applyAction,
} from '@/api/backend-service'
import type { EntryRow } from '@/data/types'

const props = defineProps<{ moduleKey: string }>()
const meta = moduleMeta(props.moduleKey)
const rows = ref<EntryRow[]>([])
const total = ref(0)
const errorMessage = ref('')
const notice = ref('')
const filters = ref<Record<string, string>>({})
const filterFields = meta.filterFields ?? meta.fields.slice(0, 3)
const createRequired = meta.requiredFields ?? meta.fields.slice(0, 3)
const showCreate = ref(false)
const creating = ref(false)
const createValues = ref<Record<string, string>>({})

const showAction = ref(false)
const running = ref(false)
const pendingAction = ref<{ action: string; row: EntryRow } | null>(null)
const actionValues = ref<Record<string, string>>({})
const actionRemark = ref('')
const actionFields = computed(() => {
  const action = pendingAction.value?.action ?? ''
  return meta.actionInputs?.[action]?.fields ?? []
})
const actionRequired = computed(() => {
  const action = pendingAction.value?.action ?? ''
  return meta.actionInputs?.[action]?.required ?? []
})
const actionHint = computed(() => {
  const action = pendingAction.value?.action ?? ''
  if (meta.key === 'red_tide_patrol' && action === '领取指派') {
    return '领取时填写实际核验地点，会一并写入来源纠正回执的领取编号。更正未核实前，不能按更正后来源作为现场排查依据。'
  }
  if (meta.key === 'source_correction' && action === '核实更正') {
    return '核实后会把更正写回同一排查案件的已确认来源，引用样点保持不变，并列出需要重新确认的巡查任务。'
  }
  if (meta.key === 'red_tide_patrol' && action === '同步结果') {
    return '现场结果同步后指派仍为已领取，确认完成时才留存当时样点。'
  }
  if (action === '退回重查') {
    return '只退回仍按旧来源领取、尚未完成的指派；已完成的巡查保留当时样点，不回到待办。'
  }
  return ''
})
const stats = computed(() => {
  const second = meta.metricStatuses?.[0]
    ?? meta.statuses[1]
  const third = meta.metricStatuses?.[1]
    ?? (meta.statuses.includes('已确认') ? '已确认' : meta.statuses[meta.statuses.length - 1])
  return [
    { label: meta.metrics[0], value: total.value },
    { label: meta.metrics[1], value: rows.value.filter((row) => row.status === second).length },
    { label: meta.metrics[2], value: rows.value.filter((row) => row.status === third).length },
  ]
})
const statusSummary = computed(() =>
  meta.statuses.map((status) => ({
    status,
    count: rows.value.filter((row) => String(row.status) === status).length,
  })),
)

function resetFilters() {
  filters.value = {}
  void reload()
}

async function exportRows() {
  errorMessage.value = ''
  try {
    await downloadEntries(meta.key, filters.value)
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '导出失败'
  }
}

function openCreate() {
  createValues.value = Object.fromEntries(meta.fields.map((field) => [field, '']))
  errorMessage.value = ''
  showCreate.value = true
}

async function submitCreate() {
  creating.value = true
  errorMessage.value = ''
  try {
    const result = await createEntry(meta.key, createValues.value)
    if (!result.ok) throw new Error(result.message)
    showCreate.value = false
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '登记失败'
  } finally {
    creating.value = false
  }
}

async function runAction(action: string, row: EntryRow) {
  errorMessage.value = ''
  notice.value = ''
  const inputs = meta.actionInputs?.[action]
  if (inputs) {
    pendingAction.value = { action, row }
    actionValues.value = Object.fromEntries(inputs.fields.map((field) => [field, '']))
    actionRemark.value = ''
    showAction.value = true
    return
  }
  await executeAction(action, row)
}

async function submitAction() {
  if (!pendingAction.value) return
  const missing = actionRequired.value.filter((field) => !String(actionValues.value[field] ?? '').trim())
  if (missing.length) {
    errorMessage.value = `请填写：${missing.join('、')}`
    return
  }
  const { action, row } = pendingAction.value
  const executed = await executeAction(action, row, {
    remark: actionRemark.value.trim() || undefined,
    values: { ...actionValues.value },
  })
  if (executed) showAction.value = false
}

async function executeAction(
  action: string,
  row: EntryRow,
  options: { remark?: string; values?: Record<string, string> } = {},
): Promise<boolean> {
  running.value = true
  errorMessage.value = ''
  try {
    const result = await applyAction(meta.key, Number(row.id), action, options)
    if (!result.ok) throw new Error(result.message)
    notice.value = result.message
    await reload()
    return true
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '操作失败'
    return false
  } finally {
    running.value = false
  }
}

let requestNumber = 0
async function reload() {
  const current = ++requestNumber
  errorMessage.value = ''
  try {
    const payload = await listEntries(meta.key, filters.value)
    if (current !== requestNumber) return
    rows.value = payload.items
    total.value = payload.total
  } catch (error) {    if (current === requestNumber) errorMessage.value = error instanceof Error ? error.message : '业务列表读取失败'
  }
}

onMounted(reload)
</script>
