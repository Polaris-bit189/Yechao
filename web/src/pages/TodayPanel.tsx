import { useEffect, useRef, useState, type ChangeEvent } from 'react'
import {
  ApiError,
  addFavorite,
  createManualTask,
  deleteManualTask,
  excludeSchedule,
  removeFavorite,
  getToday,
  importCourses,
  planRoute,
  type Conflict,
  type Course,
  type CourseImportResponse,
  type Item,
  type ManualTask,
  type RoutePlanResponse,
  type RoutePreview,
  type RouteStop,
  type RouteUnplaced,
  type TodayEntry,
  type TodayPage,
} from '../api'
import { dueInfo, hmText, today as todayKey } from '../lib/time'
import { kindColor } from '../lib/theme'
import { IcClock, IcFileText, IcMap, IcPin, IcStar, IcWarn } from '../ui/icons'
import './TodayPanel.css'

type Pending = {
  payload: {
    format: string
    filename: string
    content: string
    content_base64: string
    apply: boolean
  }
  result: CourseImportResponse
}

const REASON: Record<string, string> = {
  no_place: '没有地点',
  unsafe_place: '地点不适合发给地图',
  geocode_failed: '地图里找不到这个地点',
  no_route: '没有可走的路线',
  after_deadline: '截止时间已过',
  no_free_window: '固定安排之间放不下',
  fixed_conflict: '固定安排撞车',
}

const STATUS: Record<RoutePlanResponse['status'], string> = {
  ok: '已排好',
  partial: '部分排入',
  blocked: '无法安排',
}

/**
 * 今天要做 —— 日报首屏右侧/手机顶部的待做栏。
 *
 * 三件事各说各的：
 *   · 课表读不出来 —— 不是「今天没课」；
 *   · 今天没有行动条目 —— 空态，不是错误；
 *   · 路线先预览、再确认 —— 预览零出网；确认前把将发送的地点原样列出来。
 */
export function TodayPanel() {
  const [data, setData] = useState<TodayPage | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [msg, setMsg] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [pending, setPending] = useState<Pending | null>(null)
  const [preview, setPreview] = useState<RoutePreview | null>(null)
  const [route, setRoute] = useState<RoutePlanResponse | null>(null)
  const [routeBusy, setRouteBusy] = useState(false)
  const [routeMsg, setRouteMsg] = useState<string | null>(null)
  const [taskTitle, setTaskTitle] = useState('')
  const [taskMinutes, setTaskMinutes] = useState(30)
  const [taskDeadline, setTaskDeadline] = useState('')
  const [taskPlace, setTaskPlace] = useState('')
  const [taskBusy, setTaskBusy] = useState(false)
  const pick = useRef<HTMLInputElement>(null)

  function load() {
    setErr(null)
    getToday(todayKey())
      .then(setData)
      .catch((e: unknown) => setErr(e instanceof Error ? e.message : '读取失败'))
  }

  useEffect(() => {
    load()
  }, [])

  async function onFile(e: ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0]
    e.target.value = ''
    if (!file) return
    const suffix = file.name.toLowerCase().split('.').pop() ?? ''
    if (!['ics', 'csv', 'xlsx'].includes(suffix)) {
      setMsg('只支持 .ics / .csv / .xlsx 课表文件')
      return
    }
    setBusy(true)
    setMsg(null)
    try {
      const content_base64 = suffix === 'xlsx' ? await fileToBase64(file) : ''
      const content = suffix === 'xlsx' ? '' : await file.text()
      const payload = {
        format: 'auto',
        filename: file.name,
        content,
        content_base64,
        apply: false,
      }
      const result = await importCourses(payload)
      setPending({ payload, result })
    } catch (e: unknown) {
      setMsg(e instanceof Error ? e.message : '课表读取失败')
    } finally {
      setBusy(false)
    }
  }

  async function applyImport() {
    if (!pending) return
    setBusy(true)
    setMsg(null)
    try {
      const r = await importCourses({ ...pending.payload, apply: true })
      setMsg(
        `已导入 ${r.count} 节课` +
          (r.duplicates_removed ? `，去重 ${r.duplicates_removed} 节` : ''),
      )
      setPending(null)
      // 课表变了，之前的路线预览/结果不再对应当前数据。
      setPreview(null)
      setRoute(null)
      setRouteMsg(null)
      setData(await getToday(todayKey()))
    } catch (e: unknown) {
      setMsg(e instanceof Error ? e.message : '导入失败')
    } finally {
      setBusy(false)
    }
  }

  async function previewRoute() {
    if (!data) return
    setRouteBusy(true)
    setRouteMsg(null)
    setRoute(null)
    try {
      const r = (await planRoute({
        day: data.day,
        confirm: false,
      })) as RoutePreview
      setPreview(r)
      if (!r.ready) {
        setRouteMsg(r.blocked_text.join('；') || '现在还不能规划路线。')
      }
    } catch (e: unknown) {
      setRouteMsg(e instanceof Error ? e.message : '读取路线预览失败')
    } finally {
      setRouteBusy(false)
    }
  }

  async function confirmRoute() {
    if (!preview || !data) return
    setRouteBusy(true)
    setRouteMsg(null)
    try {
      const r = (await planRoute({
        day: data.day,
        confirm: true,
        fingerprint: preview.fingerprint,
      })) as RoutePlanResponse
      setRoute(r)
      setPreview(null)
    } catch (e: unknown) {
      setRouteMsg(e instanceof Error ? e.message : '路线规划失败')
      // 409 = 日程/课表变了；旧 fingerprint 不能再确认，必须重新预览。
      if (e instanceof ApiError && e.status === 409) setPreview(null)
    } finally {
      setRouteBusy(false)
    }
  }

  async function addTask() {
    if (!data) return
    const title = taskTitle.trim()
    if (!title) {
      setMsg('先写一条待办的标题')
      return
    }
    setTaskBusy(true)
    setMsg(null)
    try {
      const deadline_ts = taskDeadline
        ? Math.floor(new Date(taskDeadline).getTime() / 1000)
        : null
      await createManualTask({
        title,
        duration_minutes: Number(taskMinutes),
        place: taskPlace.trim(),
        deadline_ts,
        day: data.day,
      })
      setTaskTitle('')
      setTaskPlace('')
      setTaskDeadline('')
      setPreview(null)
      setRoute(null)
      setRouteMsg(null)
      setData(await getToday(data.day))
    } catch (e: unknown) {
      setMsg(e instanceof Error ? e.message : '添加待办失败')
    } finally {
      setTaskBusy(false)
    }
  }

  async function removeTask(task: ManualTask) {
    setTaskBusy(true)
    setMsg(null)
    try {
      await deleteManualTask(task.task_id)
      setPreview(null)
      setRoute(null)
      setRouteMsg(null)
      if (data) setData(await getToday(data.day))
    } catch (e: unknown) {
      setMsg(e instanceof Error ? e.message : '删除待办失败')
    } finally {
      setTaskBusy(false)
    }
  }

  async function toggleFav(itemId: number) {
    const on = (data?.favorites ?? []).some((i) => i.item_id === itemId)
    setTaskBusy(true)
    setMsg(null)
    try {
      if (on) await removeFavorite(itemId)
      else await addFavorite(itemId)
      setPreview(null)
      setRoute(null)
      setRouteMsg(null)
      if (data) setData(await getToday(data.day))
    } catch (e: unknown) {
      setMsg(e instanceof Error ? e.message : '收藏失败')
    } finally {
      setTaskBusy(false)
    }
  }

  async function excludeStop(key: string) {
    if (!data) return
    setTaskBusy(true)
    setMsg(null)
    try {
      await excludeSchedule(data.day, key)
      setPreview(null)
      setRoute(null)
      setRouteMsg(null)
      setData(await getToday(data.day))
    } catch (e: unknown) {
      setMsg(e instanceof Error ? e.message : '移出安排失败')
    } finally {
      setTaskBusy(false)
    }
  }

  if (err) {
    return (
      <section className="todo" aria-label="今天要做">
        <div className="todo__head">
          <h2>今天要做</h2>
        </div>
        <div className="fail">
          <span>{err}</span>
          <button type="button" className="todo__retry" onClick={load}>
            重试
          </button>
        </div>
      </section>
    )
  }

  if (!data) {
    return (
      <section className="todo" aria-label="今天要做">
        <div className="todo__head">
          <h2>今天要做</h2>
        </div>
        <p className="quiet">读取今天的安排…</p>
      </section>
    )
  }

  const folded = new Set(
    Object.keys(data.duplicates)
      .map(Number)
      .filter((n) => Number.isInteger(n)),
  )
  const entries = data.entries.filter((e) => !folded.has(e.item.item_id))
  const courseErrors: { error: string }[] = []
  const courseConflicts: Conflict[] = []
  for (const c of data.course_conflicts) {
    if ('error' in c) courseErrors.push(c)
    else courseConflicts.push(c)
  }
  const favIds = new Set(data.favorites.map((i) => i.item_id))
  const entryIds = new Set(entries.map((e) => e.item.item_id))
  const extraFavorites = data.favorites.filter((i) => !entryIds.has(i.item_id))
  const empty =
    entries.length === 0 &&
    data.courses.length === 0 &&
    data.manual_tasks.length === 0 &&
    data.favorites.length === 0

  return (
    <section className="todo" aria-label="今天要做">
      <div className="todo__head">
        <h2>今天要做</h2>
        <span className="todo__day">{data.day}</span>
      </div>

      {data.courses_error && (
        <p className="todo__warn">
          <IcWarn />
          课表还没导入，或文件读不出来。
        </p>
      )}

      {data.courses.length > 0 && (
        <div className="todo__group">
          <h3 className="todo__label">课表</h3>
          {data.courses.map((c, i) => (
            <CourseRow key={`${c.label}-${c.start}-${i}`} course={c} />
          ))}
        </div>
      )}

      {entries.length > 0 && (
        <div className="todo__group">
          <h3 className="todo__label">要做的</h3>
          {entries.map((e) => (
            <EntryRow
              key={e.item.item_id}
              entry={e}
              favorited={favIds.has(e.item.item_id)}
              onFav={() => void toggleFav(e.item.item_id)}
            />
          ))}
        </div>
      )}

      {data.manual_tasks.length > 0 && (
        <div className="todo__group">
          <h3 className="todo__label">手工待办</h3>
          {data.manual_tasks.map((t) => (
            <ManualRow
              key={t.task_id}
              task={t}
              busy={taskBusy}
              onDelete={() => removeTask(t)}
            />
          ))}
        </div>
      )}

      {extraFavorites.length > 0 && (
        <div className="todo__group">
          <h3 className="todo__label">收藏</h3>
          {extraFavorites.map((item) => (
            <FavoriteRow
              key={item.item_id}
              item={item}
              busy={taskBusy}
              onRemove={() => void toggleFav(item.item_id)}
            />
          ))}
        </div>
      )}

      <div className="todo__form">
        <input
          value={taskTitle}
          onChange={(e) => setTaskTitle(e.target.value)}
          placeholder="手工加一条待办"
          aria-label="待办标题"
          onKeyDown={(e) => {
            if (e.key === 'Enter') void addTask()
          }}
        />
        <div className="todo__formrow">
          <label className="todo__field">
            预计
            <input
              type="number"
              min={5}
              max={1440}
              step={5}
              value={taskMinutes}
              onChange={(e) => setTaskMinutes(Number(e.target.value))}
              aria-label="预计分钟数"
            />
            分钟
          </label>
          <input
            type="datetime-local"
            value={taskDeadline}
            onChange={(e) => setTaskDeadline(e.target.value)}
            aria-label="截止时间（可选）"
          />
          <input
            value={taskPlace}
            onChange={(e) => setTaskPlace(e.target.value)}
            placeholder="地点（可选）"
            aria-label="地点（可选）"
          />
          <button
            type="button"
            className="todo__add"
            onClick={addTask}
            disabled={taskBusy}
            aria-busy={taskBusy}
          >
            {taskBusy ? '保存中…' : '添加'}
          </button>
        </div>
      </div>

      {empty && !data.courses_error && (
        <p className="todo__none">今天没有要行动的条目。</p>
      )}

      {data.conflicts.length > 0 && (
        <p className="todo__warn">
          <IcWarn />
          {data.conflicts.length} 处活动时间撞车，需要你自己取舍。
        </p>
      )}

      {!data.courses_error &&
        courseErrors.map((c, i) => (
          <p className="todo__warn" key={`ce${i}`}>
            <IcWarn />
            {c.error}
          </p>
        ))}
      {courseConflicts.length > 0 && (
        <p className="todo__warn">
          <IcWarn />
          {courseConflicts.length} 处与课表撞车。
        </p>
      )}

      <div className="todo__acts">
        <button
          type="button"
          className="todo__import"
          onClick={() => pick.current?.click()}
          disabled={busy}
          aria-busy={busy}
        >
          <IcFileText />
          {busy ? '读取中…' : '导入课表'}
        </button>
        <button
          type="button"
          className="todo__route"
          onClick={previewRoute}
          disabled={busy || routeBusy}
          aria-busy={routeBusy}
        >
          <IcMap />
          {routeBusy ? '查询中…' : '规划路线'}
        </button>
        <input
          ref={pick}
          type="file"
          accept=".ics,.csv,.xlsx"
          hidden
          onChange={onFile}
        />
      </div>

      {pending && (
        <div className="todo__preview">
          <p>
            识别到 {pending.result.count} 节课。导入会<b>覆盖</b>当前课表。
          </p>
          {pending.result.duplicates_removed > 0 && (
            <p className="todo__dim">
              其中 {pending.result.duplicates_removed} 节重复，会合并。
            </p>
          )}
          {pending.result.warnings.map((w, i) => (
            <p className="todo__warn" key={i}>
              <IcWarn />
              {w}
            </p>
          ))}
          <div className="todo__acts">
            <button
              type="button"
              className="todo__cancel"
              onClick={() => setPending(null)}
              disabled={busy}
            >
              取消
            </button>
            <button
              type="button"
              className="todo__confirm"
              onClick={applyImport}
              disabled={busy}
            >
              {busy ? '导入中…' : '覆盖导入'}
            </button>
          </div>
        </div>
      )}

      {preview && (
        <div className="todo__preview">
          <p>
            {preview.ready ? '将查询地图' : '现在还不能规划'} · {preview.provider}
          </p>
          {preview.ready && (
            <>
              <p className="todo__dim">将把这些地点发给地图：</p>
              <ul className="todo__queries">
                {preview.outbound_queries.map((q) => (
                  <li key={q}>{q}</li>
                ))}
              </ul>
              <p className="todo__dim">
                只发：{preview.outbound_fields.join('、')}。
                只在本机用：{preview.local_only_fields.join('、')}。
                不发：{preview.never_sent_fields.join('、')}。
              </p>
              <p className="todo__dim">
                预计 {preview.estimate.geocode_requests} 次地点查询、
                {preview.estimate.matrix_requests} 次行程查询。
              </p>
            </>
          )}
          {!preview.ready &&
            preview.blocked_text.map((t, i) => (
              <p className="todo__warn" key={i}>
                <IcWarn />
                {t}
              </p>
            ))}
          {preview.warnings.map((w, i) => (
            <p className="todo__warn" key={`w${i}`}>
              <IcWarn />
              {w}
            </p>
          ))}
          <div className="todo__acts">
            <button
              type="button"
              className="todo__cancel"
              onClick={() => setPreview(null)}
              disabled={routeBusy}
            >
              取消
            </button>
            {preview.ready && (
              <button
                type="button"
                className="todo__confirm"
                onClick={confirmRoute}
                disabled={routeBusy}
              >
                {routeBusy ? '规划中…' : '确认并规划'}
              </button>
            )}
          </div>
        </div>
      )}

      {route && (
        <RouteResult plan={route} busy={taskBusy} onExclude={excludeStop} />
      )}
      {routeMsg && <p className="todo__msg">{routeMsg}</p>}
      {msg && <p className="todo__msg">{msg}</p>}
    </section>
  )
}

function FavoriteRow({
  item,
  busy,
  onRemove,
}: {
  item: Item
  busy: boolean
  onRemove: () => void
}) {
  const due = item.deadline_ts !== null ? dueInfo(item.deadline_ts) : null
  return (
    <div className="todo__row">
      <span className={`todo__time todo__time--${due?.level ?? 'start'}`}>
        {due
          ? due.text
          : item.start_ts !== null
            ? hmText(item.start_ts)
            : '今天内'}
      </span>
      <span className="todo__body">
        <span className="todo__title">{item.title}</span>
        {item.place && (
          <span className="todo__meta">
            <IcPin />
            {item.place}
          </span>
        )}
      </span>
      <button
        type="button"
        className="todo__del"
        aria-label={`取消收藏：${item.title}`}
        onClick={onRemove}
        disabled={busy}
      >
        取消收藏
      </button>
    </div>
  )
}

function ManualRow({
  task,
  busy,
  onDelete,
}: {
  task: ManualTask
  busy: boolean
  onDelete: () => void
}) {
  const due = task.deadline_ts ? dueInfo(task.deadline_ts) : null
  return (
    <div className="todo__row">
      <span className={`todo__time todo__time--${due?.level ?? 'start'}`}>
        {due ? due.text : '今天内'}
      </span>
      <span className="todo__body">
        <span className="todo__title">{task.title}</span>
        <span className="todo__meta">
          <IcClock />
          预计 {task.duration_minutes} 分钟
        </span>
        {task.place && (
          <span className="todo__meta">
            <IcPin />
            {task.place}
          </span>
        )}
      </span>
      <button
        type="button"
        className="todo__del"
        aria-label={`删除待办：${task.title}`}
        onClick={onDelete}
        disabled={busy}
      >
        删除
      </button>
    </div>
  )
}

function CourseRow({ course }: { course: Course }) {
  return (
    <div className="todo__row">
      <span className="todo__time">
        {hmText(course.start)}–{hmText(course.end)}
      </span>
      <span className="todo__body">
        <span className="todo__title">{course.label}</span>
        {course.place && (
          <span className="todo__meta">
            <IcPin />
            {course.place}
          </span>
        )}
      </span>
    </div>
  )
}

function EntryRow({
  entry,
  favorited,
  onFav,
}: {
  entry: TodayEntry
  favorited: boolean
  onFav: () => void
}) {
  const due = entry.action === 'deadline' ? dueInfo(entry.action_ts) : null
  const color = kindColor(entry.item.kind)
  return (
    <div className="todo__row">
      <span className={`todo__time todo__time--${due?.level ?? 'start'}`}>
        {due ? due.text : hmText(entry.action_ts)}
      </span>
      <span className="todo__body">
        <span className="todo__title">
          <span className="todo__dot" style={{ background: color }} />
          {entry.item.title}
          <button
            type="button"
            className="todo__fav"
            aria-label={favorited ? '取消收藏' : '收藏'}
            aria-pressed={favorited}
            onClick={onFav}
          >
            <IcStar filled={favorited} />
          </button>
        </span>
        {entry.item.place && (
          <span className="todo__meta">
            <IcPin />
            {entry.item.place}
          </span>
        )}
        {!entry.item.place && (
          <span className="todo__meta">
            <IcClock />
            没有地点，路线不会排它
          </span>
        )}
      </span>
    </div>
  )
}

function RouteResult({
  plan,
  busy,
  onExclude,
}: {
  plan: RoutePlanResponse
  busy: boolean
  onExclude: (key: string) => void
}) {
  return (
    <div className="todo__routebox">
      <h3 className="todo__label">今日路线 · {STATUS[plan.status]}</h3>
      {plan.stops.length > 0 && (
        <ol className="todo__timeline">
          {plan.stops.map((s) => (
            <StopRow
              key={s.key}
              stop={s}
              busy={busy}
              onExclude={() => onExclude(s.key)}
            />
          ))}
        </ol>
      )}
      {(plan.blocked_text ?? []).map((t, i) => (
        <p className="todo__warn" key={`b${i}`}>
          <IcWarn />
          {t}
        </p>
      ))}
      {plan.unplaced.length > 0 && (
        <div className="todo__unplaced">
          <p className="todo__label">没排进去</p>
          {plan.unplaced.map((u) => (
            <UnplacedRow key={u.key} item={u} />
          ))}
        </div>
      )}
      {plan.warnings.map((w, i) => (
        <p className="todo__warn" key={`rw${i}`}>
          <IcWarn />
          {w}
        </p>
      ))}
      <p className="todo__dim">
        共 {plan.summary.scheduled} 站 · 未排入 {plan.summary.unplaced} 条 ·
        行程约 {minutes(plan.summary.travel_seconds)} 分钟
      </p>
      {plan.notice && <p className="todo__dim">{plan.notice}</p>}
    </div>
  )
}

function StopRow({
  stop,
  busy,
  onExclude,
}: {
  stop: RouteStop
  busy: boolean
  onExclude: () => void
}) {
  return (
    <li className="todo__stop">
      <span className="todo__stoptime">{hmText(stop.start)}</span>
      <span className="todo__stopbody">
        <span className="todo__title">{stop.label}</span>
        {stop.place && (
          <span className="todo__meta">
            <IcPin />
            {stop.place}
          </span>
        )}
        {stop.travel_seconds > 0 && (
          <span className="todo__meta">
            <IcMap />
            从上一站约 {minutes(stop.travel_seconds)} 分钟 · {meters(stop.travel_meters)} 米
          </span>
        )}
        {!stop.fixed && stop.kind !== 'manual' && (
          <span className="todo__meta">
            <IcClock />
            按 30 分钟估算
          </span>
        )}
        {stop.kind === 'manual' && (
          <span className="todo__meta">
            <IcClock />
            预计 {Math.round((stop.end - stop.start) / 60)} 分钟
          </span>
        )}
      </span>
      <button
        type="button"
        className="todo__stopdel"
        aria-label={`移出今日安排：${stop.label}`}
        onClick={onExclude}
        disabled={busy}
      >
        移出
      </button>
    </li>
  )
}

function UnplacedRow({ item }: { item: RouteUnplaced }) {
  return (
    <p className="todo__unplaced-row">
      <span>{item.label}</span>
      <span className="todo__dim">
        {REASON[item.reason] ?? item.reason}
        {item.detail ? `：${item.detail}` : ''}
      </span>
    </p>
  )
}

function minutes(seconds: number): number {
  return Math.max(0, Math.round(seconds / 60))
}

function meters(value: number): number {
  return Math.max(0, Math.round(value))
}

async function fileToBase64(file: File): Promise<string> {
  const bytes = new Uint8Array(await file.arrayBuffer())
  let binary = ''
  const chunk = 0x8000
  for (let i = 0; i < bytes.length; i += chunk) {
    binary += String.fromCharCode(...bytes.subarray(i, i + chunk))
  }
  return btoa(binary)
}
