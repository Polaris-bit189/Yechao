import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import {
  addFavorite,
  dropItem,
  getCategories,
  getFavorites,
  getItem,
  getItems,
  getPersons,
  patchKind,
  removeFavorite,
  type CategoryDetail,
  type Item,
  type ItemPage,
  type Person,
  type Source,
} from '../api'
import { ago, dueInfo, groupLabel, hmText, mdhmText, ymd } from '../lib/time'
import { kindColor, kindIcon } from '../lib/theme'
import { IcChevron, IcClock, IcMap, IcPin, IcSearch, IcStar } from '../ui/icons'
import { SourceTag } from '../ui/SourceTag'
import { StatusStrip } from '../ui/Status'
import './StreamPage.css'

const STEP = 50

/**
 * 信息流 —— 全部条目的时间线。
 *
 * 这是「翻查」用的页面，密度优先：一屏要能看到五条以上。所以每条只占
 * 两三行，元信息横排一行，详情不折行成段。
 *
 * 三处数量说法分开：读取中说「读取中」，没拿到说「条目数未知」，
 * 拿到了才说「共 N 条」。0 只配在确认读到空结果时用。
 */
export function StreamPage({ onChanged }: { onChanged: () => void }) {
  const [cats, setCats] = useState<CategoryDetail[]>([])
  const [people, setPeople] = useState<Person[]>([])
  const [kinds, setKinds] = useState<string[]>([])
  const [persons, setPersons] = useState<number[]>([])
  const [typing, setTyping] = useState('')
  const [q, setQ] = useState('')
  const [peopleOpen, setPeopleOpen] = useState(false)
  const [page, setPage] = useState<ItemPage | null>(null)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  const [sheet, setSheet] = useState<Item | null>(null)
  const [favs, setFavs] = useState<Set<number>>(new Set())
  // 打开抽屉的那个按钮。关闭后焦点要回到它 —— 触屏上没有「下一条」可点，
  // 焦点落在哪就是用户下一次操作的位置。
  const sheetOpener = useRef<HTMLElement | null>(null)

  // 停下再请求。每敲一下都发的话，输入会一顿一顿。
  useEffect(() => {
    const id = setTimeout(() => setQ(typing.trim()), 260)
    return () => clearTimeout(id)
  }, [typing])

  useEffect(() => {
    getCategories()
      .then((r) => setCats(r.categories))
      .catch(() => setCats([]))
    getPersons()
      .then((r) => setPeople(r.persons))
      .catch(() => setPeople([]))
    getFavorites()
      .then((r) => setFavs(new Set(r.item_ids)))
      .catch(() => setFavs(new Set()))
  }, [])

  const load = useCallback(async () => {
    setBusy(true)
    setErr(null)
    try {
      const r = await getItems({
        kinds: kinds.length ? kinds : undefined,
        persons: persons.length ? persons : undefined,
        q: q || undefined,
        limit: STEP,
      })
      setPage(r)
    } catch (e) {
      // 失败时置空，不让上一轮结果冒充这一轮。
      setPage(null)
      setErr(e instanceof Error ? e.message : '读取失败')
    } finally {
      setBusy(false)
    }
  }, [kinds, persons, q])

  useEffect(() => {
    void load()
  }, [load])

  async function more() {
    if (!page) return
    setBusy(true)
    try {
      const r = await getItems({
        kinds: kinds.length ? kinds : undefined,
        persons: persons.length ? persons : undefined,
        q: q || undefined,
        limit: STEP,
        offset: page.items.length,
      })
      // 两次请求之间可能有新条目插进来导致分页错位，去一下重。
      const seen = new Set(page.items.map((x) => x.item_id))
      const fresh = r.items.filter((x) => !seen.has(x.item_id))
      setPage({ ...r, items: [...page.items, ...fresh] })
    } catch (e) {
      setErr(e instanceof Error ? e.message : '读取失败')
    } finally {
      setBusy(false)
    }
  }

  function toggle<T>(list: T[], v: T): T[] {
    return list.includes(v) ? list.filter((x) => x !== v) : [...list, v]
  }

  async function recolor(id: number, kind: string) {
    try {
      await patchKind(id, kind)
      await load()
      onChanged()
    } catch (e) {
      setErr(e instanceof Error ? e.message : '改类目失败')
    }
  }

  async function toggleFav(id: number) {
    const on = favs.has(id)
    try {
      if (on) await removeFavorite(id)
      else await addFavorite(id)
      setFavs((prev) => {
        const next = new Set(prev)
        if (on) next.delete(id)
        else next.add(id)
        return next
      })
      onChanged()
    } catch (e) {
      setErr(e instanceof Error ? e.message : '收藏失败')
    }
  }

  async function remove(id: number) {
    try {
      await dropItem(id)
      await load()
      onChanged()
    } catch (e) {
      setErr(e instanceof Error ? e.message : '删除失败')
    }
  }

  const days = useMemo(() => {
    if (!page) return []
    const out: Array<{ key: string; rows: Item[] }> = []
    for (const it of page.items) {
      const k = ymd(it.event_ts)
      const tail = out[out.length - 1]
      if (tail && tail.key === k) tail.rows.push(it)
      else out.push({ key: k, rows: [it] })
    }
    return out
  }, [page])

  const count = page ? `共 ${page.total} 条` : busy ? '读取中…' : '条目数未知'

  const empty = q
    ? `没有匹配「${q}」的条目。`
    : kinds.length || persons.length
      ? '当前筛选下还没有条目。'
      : '还没有任何条目。'

  return (
    <div className="wrap">
      <header className="phead">
        <div>
          <h1 className="phead__title">信息流</h1>
          <div className="phead__tag">feed</div>
        </div>
        <div className="phead__side">{count}</div>
      </header>

      {/* ※ 状态条挂在**这一页**，不是配置页里 —— 「这些内容多久更新一次、
          从哪儿来的」是读信息流时才会冒出来的问题，要跳去另一页才看得到
          的答案，等于没有答案。 */}
      <StatusStrip />

      <label className="find">
        <IcSearch />
        <input
          type="search"
          value={typing}
          placeholder="搜标题或正文，两个字起搜"
          aria-label="搜索条目"
          onChange={(e) => setTyping(e.target.value)}
        />
      </label>

      <div className="chips" role="group" aria-label="按类目筛选">
        <button
          type="button"
          className={kinds.length === 0 ? 'chip is-on' : 'chip'}
          onClick={() => setKinds([])}
        >
          全部
        </button>
        {cats.map((c) => {
          const Icon = kindIcon(c.slug)
          return (
            <button
              key={c.slug}
              type="button"
              className={kinds.includes(c.slug) ? 'chip is-on' : 'chip'}
              aria-pressed={kinds.includes(c.slug)}
              onClick={() => setKinds((cur) => toggle(cur, c.slug))}
            >
              <span style={{ color: kindColor(c.slug) }}>
                <Icon />
              </span>
              {c.label}
            </button>
          )
        })}
      </div>

      {people.length > 0 && (
        <div className="people">
          <button
            type="button"
            className={persons.length ? 'people__btn is-on' : 'people__btn'}
            aria-expanded={peopleOpen}
            onClick={() => setPeopleOpen((v) => !v)}
          >
            按人物筛选{persons.length ? `（已选 ${persons.length}）` : ''}
          </button>
          {peopleOpen && (
            <div className="people__list">
              {people.map((p) => (
                <button
                  key={p.account}
                  type="button"
                  className={persons.includes(p.account) ? 'chip is-on' : 'chip'}
                  aria-pressed={persons.includes(p.account)}
                  onClick={() => setPersons((cur) => toggle(cur, p.account))}
                >
                  {p.label}
                  <span className="chip__n">{p.count}</span>
                </button>
              ))}
            </div>
          )}
        </div>
      )}

      {err && (
        <div className="fail">
          <span>{err}</span>
          <button type="button" onClick={() => void load()}>
            重试
          </button>
        </div>
      )}

      {page && page.items.length === 0 && !busy && <p className="quiet">{empty}</p>}

      {days.map((g) => (
        <section key={g.key} className="daygroup">
          <h2 className="daygroup__label">
            <span>{groupLabel(g.key)}</span>
            {/* 组头后面一条延伸的发丝线，把这一天的条目框在一起。 */}
            <span className="daygroup__rule" />
          </h2>
          {g.rows.map((it) => (
            <Row
              key={it.item_id}
              item={it}
              kinds={cats}
              onOpen={(opener) => {
                sheetOpener.current = opener
                setSheet(it)
              }}
              onRecolor={(k) => void recolor(it.item_id, k)}
              onRemove={() => void remove(it.item_id)}
              favorited={favs.has(it.item_id)}
              onFav={() => void toggleFav(it.item_id)}
            />
          ))}
        </section>
      ))}

      {page && page.items.length > 0 && page.items.length < page.total && (
        <div className="more">
          <button type="button" disabled={busy} onClick={() => void more()}>
            {busy ? '读取中…' : `加载更多（还有 ${page.total - page.items.length} 条）`}
          </button>
        </div>
      )}

      {sheet && (
        <Sheet
          item={sheet}
          kinds={cats}
          returnTo={sheetOpener.current}
          onClose={() => setSheet(null)}
          onRecolor={(k) => {
            void recolor(sheet.item_id, k)
            setSheet(null)
          }}
          onRemove={() => {
            void remove(sheet.item_id)
            setSheet(null)
          }}
          favorited={favs.has(sheet.item_id)}
          onFav={() => void toggleFav(sheet.item_id)}
        />
      )}
    </div>
  )
}

/** 一条。信息横排、详情单行，密度优先。 */
function Row({
  item,
  kinds,
  onOpen,
  onRecolor,
  onRemove,
  favorited,
  onFav,
}: {
  item: Item
  kinds: CategoryDetail[]
  onOpen: (opener: HTMLElement | null) => void
  onRecolor: (kind: string) => void
  onRemove: () => void
  favorited: boolean
  onFav: () => void
}) {
  const due = item.deadline_ts !== null ? dueInfo(item.deadline_ts) : null
  const Icon = kindIcon(item.kind)
  const color = kindColor(item.kind)

  return (
    <article className="row">
      <span className="row__bar" style={{ background: color }} aria-hidden="true" />

      <div className="row__body">
        <div className="row__top">
          <span className="row__kind" style={{ color }}>
            <Icon />
            {item.kind_label}
          </span>
          <span className="row__dim">·</span>
          <span className="row__dim">{item.group_name}</span>
          <span className="row__time">{hmText(item.event_ts)}</span>
        </div>

        <h3 className="row__title">
          <button type="button" onClick={(e) => onOpen(e.currentTarget)}>
            {item.title}
          </button>
        </h3>

        {item.detail && <p className="row__text">{item.detail}</p>}

        <div className="row__meta">
          {item.start_ts !== null && (
            <span>
              <IcClock />
              {mdhmText(item.start_ts)}
            </span>
          )}
          {due && (
            <span className={`row__due row__due--${due.level}`}>
              {due.level === 'expired' ? due.text : `${mdTextShort(item.deadline_ts!)} 截止`}
            </span>
          )}
          {item.place && (
            <span>
              <IcPin />
              {item.place}
            </span>
          )}
          {item.actor && <span>@{item.actor}</span>}
          {item.source_count > 0 && <span>{item.source_count} 条源消息</span>}
        </div>

        {item.place && (
          <a
            className="row__map"
            href={`https://www.openstreetmap.org/search?query=${encodeURIComponent(item.place)}`}
            target="_blank"
            rel="noreferrer noopener"
          >
            <IcMap />
            在地图中查看
          </a>
        )}
      </div>

      <div className="row__tools">
        <button
          type="button"
          className="row__fav"
          aria-label={favorited ? '取消收藏' : '收藏'}
          aria-pressed={favorited}
          onClick={onFav}
        >
          <IcStar filled={favorited} />
        </button>
        <select aria-label="改类目" value={item.kind} onChange={(e) => onRecolor(e.target.value)}>
          {kinds.map((k) => (
            <option key={k.slug} value={k.slug}>
              {k.label}
            </option>
          ))}
        </select>
        <button type="button" onClick={onRemove}>
          删除
        </button>
      </div>

      {/* 触屏没有悬停：桌面那套 `.row__tools` 在窄屏隐藏（见 CSS），
          改用这个常驻的 44×44「操作」按钮。它打开的是**同一个**详情抽屉 ——
          改类目与删除都在抽屉里，交互不另起一套。 */}
      <button
        type="button"
        className="row__act"
        aria-label={`操作：${item.title}`}
        onClick={(e) => onOpen(e.currentTarget)}
      >
        <IcChevron />
      </button>
    </article>
  )
}

function mdTextShort(ts: number): string {
  const d = new Date(ts * 1000)
  return `${d.getMonth() + 1}月${d.getDate()}日`
}

/** 详情抽屉。翻列表时点开一条，看完就回去接着翻。 */
function Sheet({
  item,
  kinds,
  returnTo,
  onClose,
  onRecolor,
  onRemove,
  favorited,
  onFav,
}: {
  item: Item
  kinds: CategoryDetail[]
  returnTo: HTMLElement | null
  onClose: () => void
  onRecolor: (kind: string) => void
  onRemove: () => void
  favorited: boolean
  onFav: () => void
}) {
  const box = useRef<HTMLDivElement>(null)
  const [srcs, setSrcs] = useState<Source[] | null>(null)
  const [srcErr, setSrcErr] = useState<string | null>(null)

  useEffect(() => {
    // 关闭后焦点回到**打开它的那个元素**：键盘用户按 Esc 关闭后，
    // 焦点若掉回 <body>，Tab 要从页首重新数一遍。
    const opener = returnTo ?? (document.activeElement as HTMLElement | null)

    // 移动端抽屉盖住整屏：锁住背景滚动，免得手指在抽屉上滑却滚了下层列表。
    // 桌面右侧抽屉不锁（行为与改造前一致）。
    const mobile = window.matchMedia('(max-width: 767px)').matches
    const prevOverflow = document.body.style.overflow
    if (mobile) document.body.style.overflow = 'hidden'

    function onKey(e: KeyboardEvent) {
      if (e.key === 'Escape') onClose()
    }
    window.addEventListener('keydown', onKey)
    box.current?.focus()

    return () => {
      window.removeEventListener('keydown', onKey)
      if (mobile) document.body.style.overflow = prevOverflow
      opener?.focus()
    }
  }, [onClose, returnTo])

  // 打开抽屉时把源消息拉回来。
  //
  // ※ 列表接口**不带** sources（那是 N+1），只有详情接口带 ——
  // 所以「来源 3 条消息」原来在界面上是一个**点不开的数字**：
  // 用户看得见条数，看不见是哪三条、更看不见它们从哪个源来的。
  // 抽屉正是那个「我要看依据」的时刻，依据就该在这里。
  useEffect(() => {
    let live = true
    setSrcs(null)
    setSrcErr(null)
    getItem(item.item_id)
      .then((d) => {
        if (live) setSrcs(d.sources)
      })
      .catch((e: unknown) => {
        // 拉不到就**说拉不到**，不留一个空的「来源消息」标题 ——
        // 空列表与读取失败在屏幕上长得一样，而下一步完全不同。
        if (live) setSrcErr(e instanceof Error ? e.message : '读取源消息失败')
      })
    return () => {
      live = false
    }
  }, [item.item_id])

  return (
    <div className="sheetbg" onClick={onClose}>
      <aside
        ref={box}
        className="sheet"
        role="dialog"
        aria-label={item.title}
        tabIndex={-1}
        onClick={(e) => e.stopPropagation()}
      >
        <div className="sheet__top">
          <span style={{ color: kindColor(item.kind) }}>{item.kind_label}</span>
          <button
            type="button"
            className="sheet__fav"
            aria-pressed={favorited}
            onClick={onFav}
          >
            <IcStar filled={favorited} />
            {favorited ? '已收藏' : '收藏'}
          </button>
          <button type="button" aria-label="关闭" onClick={onClose}>
            ×
          </button>
        </div>

        <h2 className="sheet__title">{item.title}</h2>
        {item.detail && <p className="sheet__text">{item.detail}</p>}

        <dl className="sheet__facts">
          <dt>群</dt>
          <dd>{item.group_name}</dd>
          <dt>发出</dt>
          <dd>{ago(item.event_ts)}</dd>
          {item.place && (
            <>
              <dt>地点</dt>
              <dd>{item.place}</dd>
            </>
          )}
          {item.amount && (
            <>
              <dt>金额</dt>
              <dd>{item.amount}</dd>
            </>
          )}
          {item.start_ts !== null && (
            <>
              <dt>开始</dt>
              <dd>{mdhmText(item.start_ts)}</dd>
            </>
          )}
          {item.deadline_ts !== null && (
            <>
              <dt>截止</dt>
              <dd>{mdhmText(item.deadline_ts)}</dd>
            </>
          )}
          <dt>来源</dt>
          <dd>{item.source_count} 条消息</dd>
        </dl>

        {/* ※ 一条来源都没有时**不画这一块**：那是抽取没记下来，
            与「记了、但都是空的」不是一件事 —— 后者才是该报警的。 */}
        {item.source_count > 0 && (
          <div className="sheet__srcs">
            <h3 className="seclabel">来源消息</h3>
            {srcErr && <p className="sheet__srcs-err">{srcErr}</p>}
            {!srcErr && srcs === null && <p className="quiet">读取源消息…</p>}
            {srcs?.map((s) => (
              <blockquote key={s.msg_id} className="sheet__src">
                <div className="sheet__src-head">
                  <SourceTag source={s.source} />
                  <span>{s.group_name}</span>
                  <span>·</span>
                  <span>{s.sender}</span>
                  <span className="sheet__src-ago">{mdhmText(s.ts)}</span>
                </div>
                <p>{s.content}</p>
              </blockquote>
            ))}
          </div>
        )}

        <div className="sheet__acts">
          <select value={item.kind} onChange={(e) => onRecolor(e.target.value)}>
            {kinds.map((k) => (
              <option key={k.slug} value={k.slug}>
                {k.label}
              </option>
            ))}
          </select>
          <button type="button" className="sheet__drop" onClick={onRemove}>
            删除
          </button>
        </div>
      </aside>
    </div>
  )
}
