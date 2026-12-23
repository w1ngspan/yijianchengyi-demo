import { mount } from '@vue/test-utils'
import { nextTick } from 'vue'
import { expect, it, vi } from 'vitest'
import CreatorProgress from '../src/components/CreatorProgress.vue'
import type { Job } from '../src/api/types'

it('shows elapsed wait instead of a fixed analysis percentage and releases the timer', async () => {
  vi.useFakeTimers()
  const job: Job = {
    id: 'job', taskId: 'task', kind: 'analyze', revision: 1, status: 'running',
    stage: 'classifying', progress: 10, error: null, result: null,
    createdAt: '2026-12-19T10:00:00Z', startedAt: null, finishedAt: null,
  }
  const wrapper = mount(CreatorProgress, { props: { job, label: '正在理解内容', waitLong: false } })
  try {
    vi.advanceTimersByTime(61000)
    await nextTick()
    expect(wrapper.text()).toContain('已等待 61 秒')
    expect(wrapper.text()).not.toContain('10%')
    await wrapper.setProps({ job: { ...job, kind: 'render', progress: 50 }, label: '正在排版出图' })
    expect(wrapper.text()).toContain('50%')
  } finally {
    wrapper.unmount()
    const pending = vi.getTimerCount()
    vi.useRealTimers()
    expect(pending).toBe(0)
  }
})

it('distinguishes a queued analysis and keeps its real queue position', async () => {
  vi.useFakeTimers()
  const job: Job = {
    id: 'queued', taskId: 'task', kind: 'analyze', revision: 1, status: 'queued',
    stage: 'queued', progress: 10, error: null, result: null,
    createdAt: '2026-12-19T10:00:00Z', startedAt: null, finishedAt: null, queuePosition: 3,
  }
  const wrapper = mount(CreatorProgress, { props: { job, label: '正在排队', waitLong: false } })
  try {
    await vi.advanceTimersByTimeAsync(5000)
    await nextTick()
    expect(wrapper.text()).toContain('当前排队位置为第 3 位')
    expect(wrapper.text()).toContain('本次已等待 5 秒')
    expect(wrapper.text()).not.toContain('10%')
    expect(wrapper.find('.progress-track').exists()).toBe(false)
  } finally {
    wrapper.unmount()
    const pending = vi.getTimerCount()
    vi.useRealTimers()
    expect(pending).toBe(0)
  }
})

it('preserves already elapsed seconds across a polling pause and remount', async () => {
  vi.useFakeTimers()
  vi.setSystemTime(new Date('2026-12-22T10:00:00Z'))
  const startedAt = Date.now() - 151_000
  const job: Job = {
    id: 'running', taskId: 'task', kind: 'analyze', revision: 1, status: 'running',
    stage: 'recommending', progress: 10, error: null, result: null,
    createdAt: '2026-12-22T09:57:00Z', startedAt: '2026-12-22T09:57:00Z', finishedAt: null,
  }
  const first = mount(CreatorProgress, { props: { job, label: '正在匹配模板', waitLong: false, startedAt } })
  try {
    expect(first.text()).toContain('本次已等待 151 秒')
    first.unmount()
    await vi.advanceTimersByTimeAsync(5000)
    const second = mount(CreatorProgress, { props: { job, label: '正在匹配模板', waitLong: false, startedAt } })
    try {
      expect(second.text()).toContain('本次已等待 156 秒')
      expect(second.text()).toContain('任务仍在处理，可以离开页面，稍后继续查看。')
      expect(second.text()).not.toContain('10%')
    } finally {
      second.unmount()
    }
  } finally {
    if (first.exists()) first.unmount()
    const pending = vi.getTimerCount()
    vi.useRealTimers()
    expect(pending).toBe(0)
  }
})
