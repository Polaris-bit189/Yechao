import { describe, expect, it } from 'vitest'
import pageSource from './RecommendPage.tsx?raw'
import swSource from '../../pwa/sw-template.js?raw'

describe('推荐页的硬规则', () => {
  const source = pageSource

  it('给出冷启动、关闭、暂停、降级和空候选文案', () => {
    for (const text of [
      '个性化尚未生效',
      '最新内容',
      '个性化排序超时',
      '这段时间没有新的可推荐内容',
      '没有新变化',
    ]) {
      expect(source).toContain(text)
    }
  })

  it('探索与逾期都有显式标记', () => {
    expect(source).toContain('探索')
    expect(source).toContain('已逾期')
  })

  it('没有 emoji', () => {
    expect(source).not.toMatch(/\p{Extended_Pictographic}/u)
  })

  it('反馈控件在卡片上直接可达', () => {
    for (const text of ['感兴趣', '不感兴趣', '稍后看', '已读']) {
      expect(source).toContain(text)
    }
  })

  it('推荐接口进入 SW 白名单，refresh=1 不缓存', () => {
    expect(swSource).toContain("path === '/api/recommendations'")
    expect(swSource).toContain("url.searchParams.get('refresh') !== '1'")
  })
})
