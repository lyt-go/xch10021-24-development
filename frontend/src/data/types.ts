/** 工作台的记录、分页结果与操作回执。 */

export type EntryRow = {
  id: number
  status: string
  pending: boolean
  abnormal: boolean
  [field: string]: string | number | boolean
}

export type ModuleMeta = {
  key: string
  name: string
  entity: string
  desc: string
  fields: string[]
  /** 登记时的必填字段；不填时沿用前三个字段。 */
  requiredFields?: string[]
  statuses: string[]
  actions: string[]
  actionTargets: Record<string, string>
  hold?: { action: string; source: string; match_field: string; source_status: string; message: string } | null
  metrics: string[]
  /** 指标 2、3 分别对应的状态；不填时按状态顺序推断。 */
  metricStatuses?: string[]
  /** 动作需要用弹窗补填的信息（字段名 → 是否必填）。 */
  actionInputs?: Record<string, { fields: string[]; required?: string[] }>
  /** 列表里额外展示的关联信息字段。 */
  detailFields?: string[]
  /** 过滤栏展示的字段；不填时沿用前三个字段。 */
  filterFields?: string[]
}

export type PageResult = {
  items: EntryRow[]
  total: number
  page: number
  size: number
}

export type ActionResult = {
  ok: boolean
  message: string
  entry?: EntryRow | null
}

export type OverviewResult = {
  cards: { label: string; value: number }[]
  modules: { name: string; created: number; pending: number; abnormal: number }[]
}
