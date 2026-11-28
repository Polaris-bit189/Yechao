/**
 * 行为信号上报 —— 只采集偏好相关的短动作。
 *
 * 曝光只在首次可见时上报，且在本次会话内每条目只报一次；停留只在
 * ≥5 秒时上报一次；离线不排队（写请求不会被 SW 拦截，失败会真实抛出）。
 */

import { postPreferenceSignal, type PreferenceSignalPayload, type PreferenceSignalReceipt } from '../api'

export const DWELL_THRESHOLD_MS = 5000
export const SEARCH_DEBOUNCE_MS = 400

const reportedExposures = new Set<string>()

export function newClientEventId(): string {
  const random = Math.random().toString(36).slice(2)
  return `c-${Date.now().toString(36)}-${random}`
}

export function exposureKey(itemId: number, sessionId: string): string {
  return `${sessionId}:${itemId}`
}

export function shouldReportExposure(itemId: number, sessionId: string): boolean {
  const key = exposureKey(itemId, sessionId)
  if (reportedExposures.has(key)) return false
  reportedExposures.add(key)
  return true
}

export function shouldReportDwell(durationMs: number): boolean {
  return Number.isFinite(durationMs) && durationMs >= DWELL_THRESHOLD_MS
}

export function resetSignalsForTest(): void {
  reportedExposures.clear()
}

export function debounce<A extends unknown[]>(
  fn: (...args: A) => void,
  waitMs = SEARCH_DEBOUNCE_MS,
): (...args: A) => void {
  let timer: ReturnType<typeof setTimeout> | null = null
  return (...args: A) => {
    if (timer) clearTimeout(timer)
    timer = setTimeout(() => {
      timer = null
      fn(...args)
    }, waitMs)
  }
}

export async function reportSignal(
  payload: Omit<PreferenceSignalPayload, 'client_event_id'> & { client_event_id?: string },
): Promise<PreferenceSignalReceipt> {
  return postPreferenceSignal({
    ...payload,
    client_event_id: payload.client_event_id ?? newClientEventId(),
    occurred_at: payload.occurred_at ?? Math.floor(Date.now() / 1000),
  })
}
