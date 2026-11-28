import { useEffect, useMemo, useState } from 'react'
import {
  getRecommendations,
  revokePreferenceSignal,
  type RecommendItem,
  type RecommendationsResponse,
} from '../api'
import { dueInfo, mdhmText } from '../lib/time'
import { kindColor, kindIcon } from '../lib/theme'
import { reportSignal, shouldReportExposure } from '../lib/signals'
import { formatCacheTime, getSnapshot } from '../pwa/offline'
import { PreferencePanel } from '../ui/PreferencePanel'
import './RecommendPage.css'

const FEEDBACK_LABELS: Record<string, string> = {
  interested: '感兴趣',
  not_interested: '不感兴趣',
  later: '稍后看',
  read: '已读',
}

function ReasonBox({ item }: { item: RecommendItem }) {
  const [open, setOpen] = useState(false)
  if (!item.reasons.length) {
    return <p className="rec__reason">{item.exploration ? '探索位' : '按时间与紧迫程度推荐'}</p>
  }
  return (
    <div className="rec__reasonbox">
      <button
        type="button"
        className="rec__why"
        aria-expanded={open}
        onClick={() => setOpen((v) => !v)}
      >
        为什么推荐
      </button>
      {open && (
        <ul className="rec__evidence">
          {item.reasons.map((reason) => (
            <li key={reason.code}>
              <span>{reason.text}</span>
              {reason.dimensions.map((dim) => (
                <em key={`${dim.type}:${dim.label}`}>
                  {dim.label} · {dim.band} · {dim.evidence_count} 条
                  {dim.last_evidence_at ? ` · ${mdhmText(dim.last_evidence_at)}` : ''}
                </em>
              ))}
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}

export function RecommendPage({ onChanged }: { onChanged?: () => void }) {
  const [data, setData] = useState<RecommendationsResponse | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState<Set<number>>(new Set())
  const [feedback, setFeedback] = useState<string | null>(null)
  const [removed, setRemoved] = useState<number[]>([])
  const [receipts, setReceipts] = useState<Record<number, string>>({})
  const session = useMemo(() => `s-${Math.random().toString(36).slice(2)}`, [])

  useEffect(() => {
    if (data === null) return
    if (typeof IntersectionObserver === 'undefined') return
    const nodes = document.querySelectorAll<HTMLElement>('[data-rec-item]')
    const observer = new IntersectionObserver((entries) => {
      for (const entry of entries) {
        if (!entry.isIntersecting) continue
        const itemId = Number(entry.target.getAttribute('data-rec-item'))
        if (!Number.isFinite(itemId) || !shouldReportExposure(itemId, session)) continue
        void reportSignal({
          item_id: itemId,
          signal_type: 'exposure',
          source_surface: 'recommend',
        }).catch(() => {
          // 曝光失败不改变界面；下一次可见还会再试（会话内尚未记过）。
        })
      }
    })
    nodes.forEach((node) => observer.observe(node))
    return () => observer.disconnect()
  }, [data, session])

  const load = (refresh = false) => {
    setError(null)
    getRecommendations(refresh ? { refresh: true } : undefined)
      .then((body) => {
        setData(body)
        setRemoved([])
      })
      .catch((e: unknown) => setError(e instanceof Error ? e.message : '读取失败'))
  }

  useEffect(() => {
    load()
  }, [])

  async function send(item: RecommendItem, signalType: string) {
    setBusy((prev) => new Set(prev).add(item.item_id))
    setFeedback(null)
    try {
      const receipt = await reportSignal({
        item_id: item.item_id,
        signal_type: signalType,
        source_surface: 'recommend',
      })
      if (signalType === 'not_interested' || signalType === 'later' || signalType === 'read') {
        setRemoved((prev) => [...prev, item.item_id])
      }
      if (receipt.revocable) {
        setReceipts((prev) => ({ ...prev, [item.item_id]: receipt.signal_id }))
      }
      setFeedback(
        receipt.deduped
          ? '这个动作已经记录过'
          : `${FEEDBACK_LABELS[signalType]}已记录${
              receipt.revocable ? `，可撤销（${receipt.signal_id}）` : ''
            }`,
      )
      onChanged?.()
    } catch (e) {
      setFeedback(e instanceof Error ? e.message : '本次反馈未记录')
    } finally {
      setBusy((prev) => {
        const next = new Set(prev)
        next.delete(item.item_id)
        return next
      })
    }
  }

  async function undo(signalId: string) {
    try {
      const result = await revokePreferenceSignal(signalId)
      setFeedback(result.already_revoked ? '这条反馈已经撤销过' : '已撤销')
      load()
    } catch (e) {
      setFeedback(e instanceof Error ? e.message : '撤销失败')
    }
  }

  if (error) {
    return (
      <section className="rec">
        <h1 className="rec__title">为你推荐</h1>
        <p className="rec__notice is-bad">{error}</p>
        <button type="button" className="rec__retry" onClick={() => load()}>
          重试
        </button>
        <PreferencePanel />
      </section>
    )
  }

  if (data === null) {
    return <section className="rec"><p className="rec__notice">正在读取推荐…</p></section>
  }

  const visible = data.items.filter((it) => !removed.includes(it.item_id))
  const headline = data.personalized && !data.cold_start ? '为你推荐' : '最新内容'
  const cachedAt = getSnapshot().cachedAt

  return (
    <section className="rec">
      <header className="rec__head">
        <h1 className="rec__title">{headline}</h1>
        <p className="rec__meta">
          画像版本 {data.profile_version || '—'} · 候选 {data.candidate_total}
          {data.truncated ? `（只看前 ${data.candidate_considered} 条）` : ''}
          {cachedAt ? ` · 缓存于 ${formatCacheTime(cachedAt)}` : ''}
        </p>
      </header>

      {!data.personalized && data.reason_text && (
        <p className="rec__notice">{data.reason_text}</p>
      )}
      {data.cold_start && (
        <p className="rec__notice">个性化尚未生效，当前按时间与紧迫程度排序</p>
      )}
      {data.degraded && <p className="rec__notice is-warn">个性化排序超时，已按时间排序</p>}
      {data.no_change && <p className="rec__notice">没有新变化，显示的是同一批结果</p>}
      {data.diversity_relaxed && (
        <p className="rec__notice">候选不足，已放宽多样性约束</p>
      )}
      {feedback && <p className="rec__feedback" role="status">{feedback}</p>}
      {visible.length === 0 && (
        <p className="rec__notice">
          {data.empty_reason === 'no_candidates'
            ? '这段时间没有新的可推荐内容'
            : '暂无推荐结果'}
        </p>
      )}

      <ul className="rec__list">
        {visible.map((item) => {
          const Icon = kindIcon(item.kind)
          const deadline = item.deadline_ts === null ? null : dueInfo(item.deadline_ts)
          return (
            <li className="rec__card" key={item.item_id} data-rec-item={item.item_id}>
              <div className="rec__cardhead">
                <a
                  className="rec__cardtitle"
                  href={`/api/items/${item.item_id}`}
                  onClick={(event) => {
                    event.preventDefault()
                    void reportSignal({
                      item_id: item.item_id,
                      signal_type: 'expand',
                      source_surface: 'recommend',
                    }).catch(() => {})
                    window.setTimeout(() => {
                      void reportSignal({
                        item_id: item.item_id,
                        signal_type: 'dwell',
                        duration_ms: 5000,
                        source_surface: 'recommend',
                      }).catch(() => {})
                    }, 5000)
                  }}
                >
                  <span className="rec__icon" style={{ color: kindColor(item.kind) }}>
                    <Icon />
                  </span>
                  {item.title}
                </a>
                <span className="rec__rank">#{item.rank}</span>
              </div>
              <div className="rec__tags">
                <span className="rec__badge">{item.kind_label}</span>
                {item.exploration && <span className="rec__badge is-accent">探索</span>}
                {item.overdue && <span className="rec__badge is-warn">已逾期</span>}
                {item.deadline_ts !== null && (
                  <span className="rec__badge">
                    截止 {mdhmText(item.deadline_ts)}
                    {deadline?.text ? ` · ${deadline.text}` : ''}
                  </span>
                )}
              </div>
              <ReasonBox item={item} />
              <div className="rec__actions">
                {(['interested', 'not_interested', 'later', 'read'] as const).map((type) => (
                  <button
                    key={type}
                    type="button"
                    className={type === 'interested' ? 'rec__act is-on' : 'rec__act'}
                    disabled={busy.has(item.item_id)}
                    onClick={() => void send(item, type)}
                  >
                    {FEEDBACK_LABELS[type]}
                  </button>
                ))}
              </div>
              {receipts[item.item_id] && (
                <button
                  type="button"
                  className="rec__undo"
                  onClick={() => void undo(receipts[item.item_id])}
                >
                  撤销这条反馈
                </button>
              )}
            </li>
          )
        })}
      </ul>

      <div className="rec__foot">
        <button type="button" className="rec__retry" onClick={() => load(true)}>
          手动刷新
        </button>
      </div>

      <PreferencePanel />
    </section>
  )
}
