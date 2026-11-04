import { useEffect, useState } from 'react'
import {
  getPreferenceExport,
  getPreferenceProfile,
  getPreferenceSettings,
  postPreferenceControl,
  postPreferenceConsent,
  postPreferenceRebuild,
  postPreferenceReset,
  putPreferenceSettings,
  type PreferenceProfileResponse,
  type PreferenceSettings,
} from '../api'
import './PreferencePanel.css'

function numberOr(value: string, fallback: number): number {
  const parsed = Number(value)
  return Number.isFinite(parsed) ? parsed : fallback
}

export function PreferencePanel() {
  const [settings, setSettings] = useState<PreferenceSettings | null>(null)
  const [profile, setProfile] = useState<PreferenceProfileResponse | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [exported, setExported] = useState<string | null>(null)

  function reload() {
    Promise.all([getPreferenceSettings(), getPreferenceProfile()])
      .then(([settingsBody, profileBody]) => {
        setSettings(settingsBody.settings)
        setNotice(settingsBody.defaults_notice)
        setProfile(profileBody)
      })
      .catch((e: unknown) => setError(e instanceof Error ? e.message : '读取失败'))
  }

  useEffect(() => {
    reload()
  }, [])

  async function save(patch: Partial<PreferenceSettings>) {
    setError(null)
    try {
      const body = await putPreferenceSettings(patch)
      setSettings(body.settings)
      setNotice(body.defaults_notice)
      reload()
    } catch (e) {
      setError(e instanceof Error ? e.message : '保存失败')
    }
  }

  async function control(action: 'pause' | 'resume' | 'disable' | 'enable', days?: number) {
    const confirm =
      action === 'disable'
        ? window.prompt('确认关闭个性化，请输入「关闭个性化」') ?? ''
        : action === 'enable'
          ? window.prompt('确认开启个性化，请输入「开启个性化」') ?? ''
          : ''
    try {
      await postPreferenceControl({ action, days, confirm })
      reload()
    } catch (e) {
      setError(e instanceof Error ? e.message : '操作失败')
    }
  }

  async function reset() {
    if (!window.confirm('清空全部画像与行为信号？')) return
    try {
      await postPreferenceReset()
      reload()
    } catch (e) {
      setError(e instanceof Error ? e.message : '清空失败，画像仍保留')
    }
  }

  async function doExport() {
    try {
      const body = await getPreferenceExport()
      setExported(JSON.stringify(body, null, 2))
    } catch (e) {
      setError(e instanceof Error ? e.message : '导出失败')
    }
  }

  async function rebuild() {
    try {
      await postPreferenceRebuild()
      reload()
    } catch (e) {
      setError(e instanceof Error ? e.message : '重建失败，已保留上一版本')
    }
  }

  async function accept() {
    try {
      await postPreferenceConsent('1.0')
      reload()
    } catch (e) {
      setError(e instanceof Error ? e.message : '同意失败')
    }
  }

  if (settings === null) {
    return <section className="pref"><p className="pref__note">正在读取偏好设置…</p></section>
  }

  return (
    <section className="pref">
      <h2 className="pref__title">偏好设置</h2>
      {notice && <p className="pref__note is-warn">{notice}</p>}
      {error && <p className="pref__note is-bad">{error}</p>}
      {settings.accepted_privacy_version !== '1.0' && (
        <div className="pref__consent">
          <p className="pref__note">
            未接受偏好隐私协议时，不采集行为信号。请在
            <a href="/docs/偏好与隐私说明.md">阅读说明</a>后确认。
          </p>
          <button type="button" onClick={() => void accept()}>
            同意偏好隐私协议 1.0
          </button>
        </div>
      )}
      {profile && (
        <div className="pref__summary">
          <p>
            {profile.status_text} · 版本 {profile.profile_version || '—'} ·{' '}
            {profile.signal_count} 条信号
          </p>
          <ul className="pref__dims">
            {profile.dimensions.map((dim) => (
              <li key={`${dim.type}:${dim.label}`}>
                {dim.label} · {dim.band} · {dim.confidence} ·{' '}
                {dim.learning_count + dim.explicit_count} 条
                {dim.manual_override ? ' · 手动设置' : ''}
              </li>
            ))}
            {profile.dimensions.length === 0 && <li>暂无画像维度</li>}
          </ul>
        </div>
      )}

      <div className="pref__grid">
        <label>
          <input
            type="checkbox"
            checked={settings.enabled}
            onChange={(e) => void save({ enabled: e.target.checked })}
          />
          开启个性化
        </label>
        <label>
          探索比例
          <input
            type="number"
            min="0"
            max="0.3"
            step="0.05"
            value={settings.exploration_ratio}
            onChange={(e) =>
              void save({ exploration_ratio: numberOr(e.target.value, 0.1) })
            }
          />
        </label>
        <label>
          屏蔽期（天）
          <input
            type="number"
            min="7"
            max="90"
            value={settings.block_days}
            onChange={(e) => void save({ block_days: numberOr(e.target.value, 30) })}
          />
        </label>
        <label>
          候选窗口（天）
          <input
            type="number"
            min="1"
            max="90"
            value={settings.candidate_window_days}
            onChange={(e) =>
              void save({ candidate_window_days: numberOr(e.target.value, 14) })
            }
          />
        </label>
        <label>
          单页条数
          <input
            type="number"
            min="1"
            max="50"
            value={settings.page_size}
            onChange={(e) => void save({ page_size: numberOr(e.target.value, 20) })}
          />
        </label>
      </div>

      <div className="pref__actions">
        <button type="button" onClick={() => void control('pause', 7)}>
          暂停 7 天
        </button>
        <button type="button" onClick={() => void control('pause', 30)}>
          暂停 30 天
        </button>
        <button type="button" onClick={() => void control('resume')}>
          恢复个性化
        </button>
        <button type="button" onClick={() => void control(settings.enabled ? 'disable' : 'enable')}>
          {settings.enabled ? '关闭个性化' : '开启个性化'}
        </button>
        <button type="button" onClick={() => void rebuild()}>
          重建画像
        </button>
        <button type="button" onClick={() => void doExport()}>
          导出偏好
        </button>
        <button type="button" className="is-danger" onClick={() => void reset()}>
          清空画像
        </button>
      </div>
      {exported && <pre className="pref__export">{exported}</pre>}
    </section>
  )
}
