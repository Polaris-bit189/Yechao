/**
 * 后端接口。
 *
 * 字段形状全部取自 `yechao/interfaces/view.py` 与 `api.py` —— 读的是
 * 本仓库自己的后端代码，不是别处。
 */

import { noteCacheHit, noteOffline, noteOnline } from './pwa/offline'

export interface Item {
  item_id: number
  /** 类目 slug。判据是「这条消息**要读者做什么**」—— 见后端 categories.py。 */
  kind: string
  kind_label: string
  title: string
  detail: string | null
  event_ts: number
  deadline_ts: number | null
  group_id: number
  group_name: string
  actor: string | null
  /** 账号（源系统里的标识）。匿名条目为 null。 */
  actor_account: number | null
  place: string | null
  amount: string | null
  links: string[]
  source_count: number
  start_ts: number | null
}

export interface Source {
  msg_id: number
  ts: number
  sender: string
  group_name: string
  /**
   * 这条消息从哪个源读来的（`messages.source` 的 slug）。
   *
   * ※ 空串是**合法值**，含义是「这条消息没标来源」—— 与「我不认识这个源」
   * 不是一回事。显示映射见 `lib/source.ts`。
   */
  source: string
  content: string
}

export interface ItemDetail extends Item {
  sources: Source[]
}

export interface ItemPage {
  items: Item[]
  total: number
  limit: number
  offset: number
}

export interface ConflictSide {
  label: string
  start: number
  end: number
  item_id: number | null
  kind: 'activity' | 'course' | 'task'
}

export interface Conflict {
  a: ConflictSide
  b: ConflictSide
  /** 重叠分钟数 —— 按「假定活动 90 分钟」推的，界面不显示。 */
  minutes: number
}

export interface CalendarPage {
  items: Item[]
  total: number
  duplicates: Record<string, number>
  conflicts: Conflict[]
  course_conflicts: Array<Conflict | { error: string }>
}

export interface UrgentPage {
  items: Item[]
  total: number
}

export interface CategoryDetail {
  slug: string
  label: string
  /** 判据，逐字进提示词。 */
  desc: string
  count: number
}

export interface CategoriesResponse {
  categories: CategoryDetail[]
  aliases: Record<string, string>
}

export interface DigestSummary {
  digest_id: number
  day: string
  window_from: number
  window_to: number
  created_at: number
  item_count: number
  preview?: string
}

export interface DigestDetail extends DigestSummary {
  body_md: string
  items: Item[]
}

export interface Person {
  /** 账号（源系统里的标识）。后端叫 `account`，不叫某个平台的原生词。 */
  account: number
  label: string
  note: string
  count: number
}

export interface GroupRow {
  id: number
  name: string
  messages: number
  last_ts: number
  watched: boolean
  known: boolean
}

export interface GroupsResponse {
  available: boolean
  reason: string
  generated_at: number | null
  groups: GroupRow[]
}

export interface LlmSettings {
  base_url: string
  model: string
  /** null = 请求里不带这个字段。与 false 不是一回事。 */
  enable_thinking: boolean | null
}

export interface JobRow {
  job_id: string
  kind: string
  state: 'running' | 'done' | 'failed' | 'cancelled'
  total: number
  /** 最后成功那一批的序号，不是已完成批次数。 */
  done: number
  message: string
  error: string
  actor: string
  started_at: number
  finished_at: number | null
}

export interface RunRow {
  run_id: string
  /** `ingest` / `refine` / `digest` —— 见后端 `domain/errors.py` 的闭集。 */
  kind: string
  /** `ok` / `failed`。 */
  status: string
  started_at: number
  /** 0 = **还没收尾**。不是「1970 年」，也不要补成当前时刻。 */
  finished_at: number
  /** 读到多少条。 */
  seen: number
  /** 交给库多少条。与 `seen` 不是一回事。 */
  produced: number
  model_eligible: number
  model_sent: number
}

export interface UnreadableRow {
  run_id: string
  run_started_at: number
  /** 源名。解不出来时是空串 —— 见后端 `view.unreadable_out`。 */
  source: string
  /** 原始原因码，形如 `qq:SourceError`。 */
  reason: string
  /** `reason` 里冒号后面那一段（异常类型名）。 */
  why: string
}

export interface SourceCount {
  source: string
  messages: number
  /** 这个源最新一条消息的时间。0 = 没有。 */
  last_ts: number
}

export interface StatusResponse {
  generated_at: number
  runs: RunRow[]
  unreadable: UnreadableRow[]
  /** **库里现在**按来源的分布，不是「上一轮各读了多少」。 */
  by_source: SourceCount[]
  messages: number
  /** 代码里**注册**了哪些源。与「读到了哪些」是两件事。 */
  known_sources: string[]
}

export interface ConsentState {
  protocol_id: string
  /** 当前协议版本。 */
  version: string
  /** 这台机器上签过的那一版。没签过是 null（不是空串）。 */
  accepted_version: string | null
  accepted_at: number | null
  note: string
  /** 协议正文在磁盘上的位置。读不到正文时靠它指路。 */
  doc_path: string
  /** 协议正文（Markdown）。读不到时是 null —— 见 `doc_error`。 */
  doc_md: string | null
  /** 正文读不到的原因。读到了就是空串。 */
  doc_error: string
  /** 只有 POST 的响应里有：这一次是不是**真的**记了一条。 */
  recorded?: boolean
}

export interface PrivacyDirty {
  surface: string
  batch: number
  name_hits: number
  num_hits: number
  sha256: string
}

export interface PrivacyPreference {
  profile_version: number
  signal_count: number
  last_analysis_at: number | null
  last_egress_at: number | null
  egress_surfaces: Record<string, number>
  egress_field_classes: string[]
  egress_chars: number
  names_were_checked: boolean
  model_analysis: boolean
  storage_scope: string
  has_records: boolean
  records_hint: string | null
}

export interface PrivacyResponse {
  records: number
  files: number
  surfaces: Record<string, number>
  messages: number
  chars: number
  known_name_hits: number
  names_checked: number
  names_were_checked: boolean
  num_hits: number
  name_placeholders: number
  num_placeholders: number
  clean: boolean
  dirty: PrivacyDirty[]
  hint: string | null
  preference?: PrivacyPreference
}

export interface ItemQuery {
  kinds?: string[]
  persons?: number[]
  since?: string
  until?: string
  group?: number
  q?: string
  limit?: number
  offset?: number
}

export class ApiError extends Error {
  readonly status: number
  readonly field?: string
  readonly allowedRange?: string
  constructor(message: string, status: number, field?: string, allowedRange?: string) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.field = field
    this.allowedRange = allowedRange
  }
}

/* 只有 5xx 与网络层失败算后端不可达。4xx 说明服务器是活的，
 * 只是这个请求有问题 —— 把它算成掉线，用户会在一次 404 之后
 * 看到一个莫名其妙的离线提示。 */
let alive = true
const watchers = new Set<(v: boolean) => void>()

export function backendAlive(): boolean {
  return alive
}

export function watchBackend(fn: (v: boolean) => void): () => void {
  watchers.add(fn)
  return () => {
    watchers.delete(fn)
  }
}

function setAlive(v: boolean): void {
  if (alive === v) return
  alive = v
  for (const fn of watchers) fn(v)
}

async function call<T>(url: string, init?: RequestInit): Promise<T> {
  let res: Response
  try {
    res = await fetch(url, init)
  } catch {
    noteOffline()
    setAlive(false)
    throw new ApiError('请求没能发出去，检查服务是否在运行', 0)
  }

  // SW 的离线约定：503 + X-Yechao-Offline 表示「没网且没有缓存」；
  // X-Yechao-Cache: hit 表示这次读的是缓存，并带缓存时间（秒）。
  if (res.headers.get('X-Yechao-Offline') === '1') noteOffline()
  else if (navigator.onLine) noteOnline()

  if (res.headers.get('X-Yechao-Cache') === 'hit') {
    const at = Number(res.headers.get('X-Yechao-Cached-At'))
    if (Number.isFinite(at)) noteCacheHit(at)
  }

  setAlive(res.status < 500)

  if (!res.ok) {
    let text = `HTTP ${res.status}`
    let field: string | undefined
    let allowedRange: string | undefined
    try {
      const body = (await res.json()) as {
        detail?: unknown
        field?: unknown
        allowed_range?: unknown
      }
      if (typeof body.detail === 'string') text = body.detail
      if (typeof body.field === 'string') field = body.field
      if (typeof body.allowed_range === 'string') allowedRange = body.allowed_range
    } catch {
      // 后端没按 JSON 回错误，用状态码。
    }
    throw new ApiError(text, res.status, field, allowedRange)
  }

  // 204 没有响应体，解析会抛。
  if (res.status === 204) return undefined as T
  return (await res.json()) as T
}

const get = <T>(url: string) => call<T>(url)

function send<T>(url: string, method: string, body?: unknown): Promise<T> {
  // 没有 body 时不要带 Content-Type：声明了 JSON 却给空体，
  // 服务端读体时抛的错和真实原因无关。
  const has = body !== undefined
  return call<T>(url, {
    method,
    headers: has ? { 'Content-Type': 'application/json' } : undefined,
    body: has ? JSON.stringify(body) : undefined,
  })
}

export function getItems(q: ItemQuery): Promise<ItemPage> {
  const sp = new URLSearchParams()
  // 同一维度多个值必须 append。用 set 会让最后一个覆盖前面的，
  // 「选了三个类目」发出去变成「只筛最后一个」，而页面不报错。
  for (const k of q.kinds ?? []) if (k) sp.append('kind', k)
  for (const p of q.persons ?? []) sp.append('person', String(p))
  if (q.since) sp.set('since', q.since)
  if (q.until) sp.set('until', q.until)
  if (q.group !== undefined) sp.set('group', String(q.group))
  if (q.q) sp.set('q', q.q)
  if (q.limit !== undefined) sp.set('limit', String(q.limit))
  if (q.offset !== undefined) sp.set('offset', String(q.offset))
  return get<ItemPage>(`/api/items?${sp.toString()}`)
}

export const getItem = (id: number) => get<ItemDetail>(`/api/items/${id}`)

export const patchKind = (id: number, kind: string) =>
  send<{ edit_id: number }>(`/api/items/${id}`, 'PATCH', { kind })

export const dropItem = (id: number) => send<{ edit_id: number }>(`/api/items/${id}`, 'DELETE')

export const stepBack = (editId?: number) =>
  send<{ undone: boolean }>('/api/undo', 'POST', { edit_id: editId ?? null })

export const bulkPatchKind = (ids: number[], kind: string) =>
  send<{ actor: string; count: number }>('/api/items/batch-kind', 'POST', {
    item_ids: ids,
    kind,
  })

export const bulkStepBack = (actor: string) =>
  send<{ undone: boolean; count: number }>('/api/undo/batch', 'POST', { actor })

export function getCalendar(range?: { since?: string; until?: string }): Promise<CalendarPage> {
  const sp = new URLSearchParams()
  if (range?.since) sp.set('since', range.since)
  if (range?.until) sp.set('until', range.until)
  const tail = sp.toString()
  return get<CalendarPage>(`/api/calendar${tail ? `?${tail}` : ''}`)
}

export const getUrgent = () => get<UrgentPage>('/api/urgent')

export const getCategories = () => get<CategoriesResponse>('/api/categories')

export const newCategory = (slug: string, label: string, desc: string) =>
  send<{ slug: string }>('/api/categories', 'POST', { slug, label, desc })

// slug 在路径里，要转义。同一组的 dropCategory 也必须同样处理 ——
// 一处编码一处不编码，照着哪一处写都说得通。
export const patchCategory = (
  slug: string,
  patch: { slug?: string; label?: string; desc?: string },
) => send<{ slug: string }>(`/api/categories/${encodeURIComponent(slug)}`, 'PUT', patch)

export const dropCategory = (slug: string, migrateTo?: string) => {
  const tail = migrateTo ? `?migrate_to=${encodeURIComponent(migrateTo)}` : ''
  return send<void>(`/api/categories/${encodeURIComponent(slug)}${tail}`, 'DELETE')
}

export const stepBackCategory = () =>
  send<{ undone: boolean }>('/api/categories/undo', 'POST')

export const getDigests = () => get<{ digests: DigestSummary[] }>('/api/digests')

export const getDigest = (id: number) => get<DigestDetail>(`/api/digests/${id}`)

export const getPersons = () => get<{ persons: Person[] }>('/api/persons')

export const newPerson = (account: number, label: string, note = '') =>
  send<{ account: number; label: string }>('/api/persons', 'POST', {
    account,
    label,
    note,
  })

export const dropPerson = (account: number) =>
  send<void>(`/api/persons/${account}`, 'DELETE')

export const getGroups = () => get<GroupsResponse>('/api/groups')

export const newGroup = (id: number, name: string, tier: string) =>
  send<{ id: number }>('/api/groups', 'POST', { id, name, tier })

export const patchGroup = (
  id: number,
  patch: { name?: string; enabled?: boolean; tier?: string },
) => send<{ id: number }>(`/api/groups/${id}`, 'PATCH', patch)

export const dropGroup = (id: number) => send<void>(`/api/groups/${id}`, 'DELETE')

export const getLlm = () => get<LlmSettings>('/api/llm')

export const putLlm = (s: LlmSettings) => send<LlmSettings>('/api/llm', 'PUT', s)

export const startReorder = () => send<JobRow>('/api/jobs', 'POST')

export const getJob = (id: string) => get<JobRow>(`/api/jobs/${id}`)

// 这个接口回的是 {cancelled, state}，不是完整 JobRow。
export const stopJob = (id: string) =>
  send<{ cancelled: boolean; state: JobRow['state'] }>(`/api/jobs/${id}/cancel`, 'POST')

export const undoJob = (id: string) =>
  send<{ undone: boolean; count: number }>(`/api/jobs/${id}/undo`, 'POST')

export const getPack = () => get<{ toml: string }>('/api/config/export')

export const putPack = (toml: string, apply: boolean, keepSettings: boolean) =>
  send<Record<string, unknown>>('/api/config/import', 'POST', {
    toml,
    apply,
    keep_settings: keepSettings,
  })

export const getPrivacy = () => get<PrivacyResponse>('/api/privacy')

export const getStatus = () => get<StatusResponse>('/api/status')

export const getConsent = () => get<ConsentState>('/api/consent')

/**
 * 签署。
 *
 * ※ `version` 是**你在页面上读到的那一版**，不是「当前版本」——
 * 服务端会比对，对不上就回 400（协议在你阅读期间改版了）。
 * 传「当前版本」等于让这个校验形同虚设，而那正是它要拦的事。
 */
export const acceptConsent = (version: string, note = '') =>
  send<ConsentState>('/api/consent', 'POST', { version, note })

// ── 待做栏与课表 ────────────────────────────────────────────────────

export interface Course {
  label: string
  start: number
  end: number
  place: string | null
}

export interface TodayEntry {
  item: Item
  /** 决定它落在这一天的那一个时刻。 */
  action_ts: number
  /** `start` = 开始时刻；`deadline` = 截止日。 */
  action: 'start' | 'deadline'
}

export interface TodayPage {
  day: string
  window: { since: number; until: number }
  entries: TodayEntry[]
  courses: Course[]
  /** 非空 = 课表还没导入或读不出来。不要把它读成「今天没课」。 */
  courses_error: string | null
  manual_tasks: ManualTask[]
  favorites: Item[]
  duplicates: Record<string, number>
  conflicts: Conflict[]
  course_conflicts: Array<Conflict | { error: string }>
}

export interface ManualTask {
  task_id: number
  day: string
  title: string
  detail: string | null
  place: string | null
  deadline_ts: number | null
  /** 用户填的「要做多久」。路线排期必须尊重它。 */
  duration_minutes: number
  created_at: number
}

export const createManualTask = (payload: {
  title: string
  duration_minutes: number
  place?: string
  detail?: string
  deadline_ts?: number | null
  day?: string
}) => send<ManualTask>('/api/manual-tasks', 'POST', payload)

export const deleteManualTask = (taskId: number) =>
  send<{ deleted: boolean }>(`/api/manual-tasks/${taskId}`, 'DELETE')

export const getFavorites = () =>
  get<{ item_ids: number[] }>('/api/favorites')

export const addFavorite = (itemId: number) =>
  send<{ item_id: number; day: string }>('/api/favorites', 'POST', {
    item_id: itemId,
  })

export const removeFavorite = (itemId: number) =>
  send<{ removed: boolean }>(`/api/favorites/${itemId}`, 'DELETE')

export const excludeSchedule = (day: string, key: string) =>
  send<{ excluded: boolean; key: string }>('/api/schedule/exclude', 'POST', {
    day,
    key,
  })

export interface CourseImportResponse {
  applied: boolean
  format: string
  count: number
  courses: Course[]
  warnings: string[]
  duplicates_removed: number
}

export const getToday = (day?: string) =>
  get<TodayPage>(`/api/today${day ? `?day=${encodeURIComponent(day)}` : ''}`)

export const importCourses = (payload: {
  format?: string
  filename?: string
  content?: string
  content_base64?: string
  apply: boolean
}) => send<CourseImportResponse>('/api/courses/import', 'POST', payload)

// ── 路线 ────────────────────────────────────────────────────────────

export interface RouteCounts {
  fixed: number
  flexible: number
  without_place: number
}

export interface RoutePreview {
  day: string
  ready: boolean
  needs_confirmation: boolean
  provider: string
  fingerprint: string
  outbound_queries: string[]
  counts: RouteCounts
  estimate: { geocode_requests: number; matrix_requests: number }
  blocked: string[]
  blocked_text: string[]
  warnings: string[]
  outbound_fields: string[]
  local_only_fields: string[]
  never_sent_fields: string[]
}

export interface RouteStop {
  key: string
  kind: 'course' | 'attend' | 'todo' | 'manual'
  label: string
  place: string | null
  start: number
  end: number
  fixed: boolean
  deadline: number | null
  urgency: string
  travel_seconds: number
  travel_meters: number
}

export interface RouteUnplaced {
  key: string
  label: string
  reason: string
  detail: string
}

export interface RoutePlanResponse {
  day: string
  provider: string
  status: 'ok' | 'partial' | 'blocked'
  stops: RouteStop[]
  unplaced: RouteUnplaced[]
  warnings: string[]
  notice?: string
  blocked?: string[]
  blocked_text?: string[]
  summary: {
    scheduled: number
    unplaced: number
    travel_seconds: number
    travel_meters: number
    cached: number
    matrix_called: boolean
  }
}

/** 先预览（confirm=false），再确认（confirm=true + fingerprint）。 */
export const planRoute = (payload: {
  day?: string
  confirm: boolean
  fingerprint?: string
}) => send<RoutePreview | RoutePlanResponse>('/api/routes/plan', 'POST', payload)
// ── 个性化偏好 ──────────────────────────────────────────────────────

export interface ReasonDimension {
  type: string
  label: string
  band: string
  evidence_count: number
  last_evidence_at: number
}

export interface RecommendReason {
  code: string
  text: string
  dimensions: ReasonDimension[]
}

export interface RecommendItem {
  item_id: number
  rank: number
  match_band: 'strong' | 'weak' | 'neutral' | 'exploration'
  exploration: boolean
  exploration_dimension: string | null
  overdue: boolean
  profile_version: number
  title: string
  kind: string
  kind_label: string
  deadline_ts: number | null
  reasons: RecommendReason[]
}

export interface RecommendationsResponse {
  generated_at: number
  profile_version: number
  status: string
  personalized: boolean
  cold_start: boolean
  degraded: boolean
  degrade_code: string | null
  model_used: boolean
  no_change: boolean
  empty_reason: string | null
  diversity_relaxed: boolean
  truncated: boolean
  candidate_total: number
  candidate_considered: number
  requested: number
  returned: number
  cached_at: number | null
  reason_text: string | null
  items: RecommendItem[]
}

export interface PreferenceSettings {
  enabled: boolean
  exploration_ratio: number
  block_days: number
  candidate_window_days: number
  page_size: number
  paused_until: number
  accepted_privacy_version: string
  model_analysis: boolean
  model_endpoint_class: string
  model_confirmed_at: number | null
  source: string
}

export interface PreferenceSettingsResponse {
  settings: PreferenceSettings
  source: string
  defaults_notice: string | null
}

export interface PreferenceDimension {
  type: string
  label: string
  band: string
  confidence: string
  learning_count: number
  explicit_count: number
  last_evidence_at: number
  manual_override: string | null
}

export interface PreferenceProfileResponse {
  profile_version: number
  generated_at: number
  status: string
  signal_count: number
  decay_half_life_days: number
  used_model: boolean
  model_endpoint_class: string | null
  model_failure_code: string | null
  dimensions: PreferenceDimension[]
  status_text: string
  defaults_notice: string | null
}

export interface PreferenceSignalPayload {
  client_event_id: string
  item_id: number
  signal_type: string
  occurred_at?: number
  source_surface?: string
  reason_code?: string
  old_kind?: string
  new_kind?: string
  duration_ms?: number
  terms?: string[]
}

export interface PreferenceSignalReceipt {
  recorded: boolean
  deduped: boolean
  signal_id: string
  revocable: boolean
  item_state: {
    read: boolean
    snoozed_until: number | null
    blocked_until: number | null
  } | null
}

export const getRecommendations = (params?: {
  limit?: number
  window_days?: number
  refresh?: boolean
}) => {
  const sp = new URLSearchParams()
  if (params?.limit !== undefined) sp.set('limit', String(params.limit))
  if (params?.window_days !== undefined) sp.set('window_days', String(params.window_days))
  if (params?.refresh) sp.set('refresh', '1')
  const tail = sp.toString()
  return get<RecommendationsResponse>(`/api/recommendations${tail ? `?${tail}` : ''}`)
}

export const postPreferenceSignal = (payload: PreferenceSignalPayload) =>
  send<PreferenceSignalReceipt>('/api/preference/signals', 'POST', payload)

export const revokePreferenceSignal = (signalId: string) =>
  send<{ revoked: boolean; already_revoked: boolean; signal_id: string }>(
    `/api/preference/signals/${encodeURIComponent(signalId)}/revoke`,
    'POST',
  )

export const getPreferenceProfile = () =>
  get<PreferenceProfileResponse>('/api/preference/profile')

export const getPreferenceSettings = () =>
  get<PreferenceSettingsResponse>('/api/preference/settings')

export const putPreferenceSettings = (settings: Partial<PreferenceSettings>) =>
  send<PreferenceSettingsResponse>('/api/preference/settings', 'PUT', settings)

export const postPreferenceControl = (payload: {
  action: 'pause' | 'resume' | 'disable' | 'enable'
  days?: number
  confirm?: string
}) => send<Record<string, unknown>>('/api/preference/control', 'POST', payload)

export const postPreferenceConsent = (version: string, note = '') =>
  send<{ recorded: boolean; version: string; accepted_at: number }>(
    '/api/preference/consent',
    'POST',
    { version, note },
  )

export const postPreferenceRebuild = () =>
  send<{ job_id: string; profile_version: number }>('/api/preference/rebuild', 'POST', {
    mode: 'full',
  })

export const postPreferenceReset = () =>
  send<{ cleared: boolean; cleared_at: number; removed: Record<string, number> }>(
    '/api/preference/reset',
    'POST',
    { confirm: '清空画像' },
  )

export const getPreferenceExport = () => get<Record<string, unknown>>('/api/preference/export')

export const postPreferenceImport = (payload: Record<string, unknown>) =>
  send<{ applied: boolean; warnings: string[] }>('/api/preference/import', 'POST', payload)

export const getPreferenceMetrics = () =>
  get<Record<string, unknown>>('/api/preference/metrics')
