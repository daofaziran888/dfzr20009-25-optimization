/** 工作台的记录、分页结果与操作回执。 */

/** 缺证续办凭据里单笔关联考评的待办。 */
export type DeficiencyItem = {
  assessment_id: number | null
  登记编号: string
  考核项目: string
  状态: string
  需做: string
}

/** 缺证续办凭据：申报缺考评依据时开具，凭此回到原申报继续。 */
export type DeficiencyNote = {
  凭据编号: string
  原因: string
  待办: DeficiencyItem[]
  提示: string
}

/** 受理回执：定案时签发，记录采用的评分版本，同一原申报只有一份。 */
export type AcceptanceReceipt = {
  回执编号: string
  assessment_id: number
  考核登记编号: string
  采用评分: string
  评分版本: string
  确认来源: string
  签发时间: string
}

/** 考核更正记录。 */
export type CorrectionEntry = {
  版本: string
  评分结果: string
  时间: string
}

export type EntryRow = {
  id: number
  status: string
  pending: boolean
  abnormal: boolean
  deficiency?: DeficiencyNote | null
  receipt?: AcceptanceReceipt | null
  confirm_source?: string | null
  score_version?: number
  corrections?: CorrectionEntry[]
  [field: string]: unknown
}

export type ModuleMeta = {
  key: string
  name: string
  entity: string
  desc: string
  fields: string[]
  statuses: string[]
  actions: string[]
  actionTargets: Record<string, string>
  hold?: { action: string; source: string; match_field: string; source_status: string; message: string } | null
  metrics: string[]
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
}

export type OverviewResult = {
  cards: { label: string; value: number }[]
  modules: { name: string; created: number; pending: number; abnormal: number }[]
}
