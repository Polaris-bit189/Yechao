import { describe, expect, it } from 'vitest'
import {
  DWELL_THRESHOLD_MS,
  debounce,
  resetSignalsForTest,
  shouldReportDwell,
  shouldReportExposure,
} from './signals'

describe('信号上报的纯函数', () => {
  it('同一条目在同一个会话只曝光一次', () => {
    resetSignalsForTest()
    expect(shouldReportExposure(1, 's1')).toBe(true)
    expect(shouldReportExposure(1, 's1')).toBe(false)
    expect(shouldReportExposure(1, 's2')).toBe(true)
  })

  it('停留只在达到阈值时上报', () => {
    expect(shouldReportDwell(DWELL_THRESHOLD_MS - 1)).toBe(false)
    expect(shouldReportDwell(DWELL_THRESHOLD_MS)).toBe(true)
    expect(shouldReportDwell(Number.NaN)).toBe(false)
  })

  it('搜索上报防抖只保留最后一次', async () => {
    const seen: string[] = []
    const run = debounce((value: string) => seen.push(value), 10)
    run('a')
    run('b')
    run('c')
    await new Promise((resolve) => setTimeout(resolve, 30))
    expect(seen).toEqual(['c'])
  })
})
