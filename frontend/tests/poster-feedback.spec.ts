import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ApiError } from '../src/api/client'
import type { Fields, Job, Task, TemplateSummary } from '../src/api/types'
import { emptyFields } from '../src/api/types'
import { modelFallbackPrefix } from '../src/api/modelFallback'
import { textOverflowFeedback } from '../src/api/errorFeedback'
import CreatePage from '../src/pages/CreatePage.vue'

const mock = vi.hoisted(() => {
  class FakeApiError extends Error {
    constructor(public status: number, public code: string, message: string,
      public details: Record<string, unknown> = {}, public requestId = '') {
      super(message)
      this.name = 'ApiError'
    }
  }
  return {
    ApiError: FakeApiError,
    api: {} as Record<string, ReturnType<typeof vi.fn>>,
    routeParams: {} as { taskId?: string },
    replace: async (_target: unknown) => undefined,
    service: { health: { status: 'ok', mode: 'real' as 'real' | 'mock', version: '0.1.0' }, error: '', connect: async () => undefined },
  }
})

vi.mock('../src/api/client', () => ({
  ApiError: mock.ApiError,
  api: mock.api,
  ensureSession: vi.fn().mockResolvedValue({}),
  errorText: (error: unknown) => error instanceof Error ? error.message : '操作未能完成，请重试',
  getSessionScope: () => 'poster-feedback-session',
  invalidateSession: vi.fn(),
}))

vi.mock('vue-router', () => ({
  RouterLink: { render: () => null },
  useRoute: () => ({ params: mock.routeParams }),
  useRouter: () => ({ replace: mock.replace }),
  onBeforeRouteLeave: () => undefined,
}))

vi.mock('../src/stores/service', () => ({ useServiceStore: () => mock.service }))

const stamp = '2026-12-22T10:00:00Z'
const templateSummary: TemplateSummary = {
  id: 'poster-fresh-v2', version: 2, name: '清新校园活动海报', scenario: 'poster', style: 'fresh',
  thumbnailUrl: '/api/templates/poster-fresh-v2/thumbnail',
}

function makeFields(overrides: Partial<Fields> = {}): Fields {
  return { ...emptyFields(), title: 'AI赋能中小企业降本增效', subtitle: '3个抓手，让效率提升看得见',
    body: '流程自动化：自动汇总订单。', ...overrides }
}

function makeTask(overrides: Partial<Task> = {}): Task {
  return {
    id: 'task-poster-1', revision: 1, scenario: 'poster', style: null,
    rawText: '标题：AI赋能中小企业降本增效。正文：流程自动化。',
    fields: emptyFields(), assetIds: [], templateId: null, templateVersion: null,
    analysis: null, analysisMode: null, confirmedRevision: null, previewAssetId: null,
    previewRevision: null, phase: 'draft', lastError: null, createdAt: stamp, updatedAt: stamp,
    userEditedFields: [], displayName: null, managementRevision: 1, activeJob: null,
    ...overrides,
  }
}

function completedTask(mode: 'mock' | 'real', warnings: readonly string[] = [], rawText: string): Task {
  const fields = makeFields()
  return makeTask({
    rawText, fields, revision: 2, analysisMode: mode, phase: 'needs_input',
    analysis: {
      intentType: 'event', summary: '已提取用户提供的字段，请核对内容与关键事实。',
      fields, missingFields: [], questions: [], facts: [], warnings: [...warnings],
      recommendedTemplateIds: ['poster-fresh-v2'],
    },
  })
}

function makeJob(overrides: Partial<Job> = {}): Job {
  return {
    id: 'job-analysis-1', taskId: 'task-poster-1', kind: 'analyze', revision: 1,
    status: 'running', stage: 'classifying', progress: 10, error: null, result: null,
    createdAt: stamp, startedAt: stamp, finishedAt: null, ...overrides,
  }
}

const wrappers: { unmount(): void }[] = []
function render() {
  const wrapper = mount(CreatePage, {
    attachTo: document.body,
    global: { stubs: { RouterLink: true, AppIcon: true, MaterialPicker: true, LayoutEditor: true } },
  })
  wrappers.push(wrapper)
  return wrapper
}

async function beginAnalysis(wrapper: ReturnType<typeof render>, rawText: string) {
  await wrapper.get('#raw-text').setValue(rawText)
  await wrapper.get('.recommendation-action button').trigger('click')
  await flushPromises()
}

beforeEach(() => {
  vi.useFakeTimers()
  vi.setSystemTime(new Date('2026-12-22T10:00:00Z'))
  Object.defineProperty(document, 'hidden', { configurable: true, value: false })
  localStorage.clear()
  mock.routeParams.taskId = undefined
  mock.replace = vi.fn().mockImplementation(async (target: { params?: { taskId?: string } }) => {
    mock.routeParams.taskId = target?.params?.taskId
  })
  mock.service.connect = vi.fn()
  mock.service.health.mode = 'real'
  for (const key of ['templates', 'template', 'task', 'create', 'patch', 'confirm', 'start', 'job', 'upload', 'download']) {
    mock.api[key] = vi.fn()
  }
  mock.api.templates.mockResolvedValue({ items: [templateSummary] })
  mock.api.template.mockResolvedValue({ id: templateSummary.id, fields: {} })
})

afterEach(() => {
  wrappers.splice(0).forEach(wrapper => wrapper.unmount())
  vi.useRealTimers()
  localStorage.clear()
})

describe('字段容量反馈', () => {
  it('formats the selected template limit with the real backend field and counts', () => {
    const feedback = textOverflowFeedback({
      fields: [{ field: 'subtitle', actualChars: 139, maxChars: 36 }],
    }, true)
    expect(feedback.items).toEqual([
      '副标题共 139 字，当前模板最多 36 字。请将要点移到正文，或修改后重试。',
    ])
    expect(feedback.generic).toBe('')
    expect(feedback.field).toBe('subtitle')
  })

  it('does not present one candidate limit as the limit of every template before selection', () => {
    const feedback = textOverflowFeedback({
      fields: [{ field: 'subtitle', actualChars: 139, maxChars: 36 }],
    }, false)
    expect(feedback.items[0]).toContain('副标题共 139 字')
    expect(feedback.items[0]).toContain('候选模板')
    expect(feedback.items[0]).toContain('36 字')
    expect(feedback.items[0]).not.toContain('当前模板')
  })

  it('shows only valid backend fields and falls back to common advice when details are missing', () => {
    expect(textOverflowFeedback({
      fields: [
        { field: 'unknown', actualChars: 99, maxChars: 10 },
        { field: 'subtitle', actualChars: '139', maxChars: 36 },
        { field: 'body', actualChars: 170, maxChars: '160' },
        null,
      ],
    }, true)).toEqual({
      items: [],
      generic: '文字超过模板容量。请精简内容，或将要点移到正文后重试。',
      field: null,
    })
    expect(textOverflowFeedback({}, true).generic).toBe('文字超过模板容量。请精简内容，或将要点移到正文后重试。')
    expect(textOverflowFeedback({ fields: [{ field: 'body', actualChars: 170, maxChars: 160 }] }, true).items)
      .toEqual(['正文共 170 字，当前模板最多 160 字。请精简正文，或修改后重试。'])
  })
})

describe('单页分析真实状态与恢复', () => {
  it('shows actual elapsed seconds during a long analysis without inventing a percentage or failing', async () => {
    const rawText = '长文分析样例'
    const running = makeJob()
    mock.api.create.mockResolvedValue(makeTask({ rawText }))
    mock.api.start.mockResolvedValue(running)
    mock.api.job.mockResolvedValue(running)
    const wrapper = render()
    await flushPromises()
    await beginAnalysis(wrapper, rawText)
    const submit = wrapper.get('.recommendation-action button')
    expect((wrapper.get('.editor-fieldset').element as HTMLFieldSetElement).disabled).toBe(true)
    await submit.trigger('click')

    await vi.advanceTimersByTimeAsync(61_000)
    await flushPromises()
    expect(wrapper.get('.preview-progress').text()).toContain('本次已等待 61 秒')
    expect(wrapper.get('.preview-progress').text()).not.toContain('10%')
    expect(wrapper.find('.error-card').exists()).toBe(false)

    await vi.advanceTimersByTimeAsync(90_000)
    await flushPromises()
    expect(wrapper.get('.preview-progress').text()).toContain('本次已等待 151 秒')
    expect(wrapper.get('.preview-progress').text()).toContain('任务仍在处理，可以离开页面，稍后继续查看。')
    expect(mock.api.start).toHaveBeenCalledTimes(1)
    expect(wrapper.find('[role="alert"]').exists()).toBe(false)
  })

  it.each([
    ['real', [], '本次分析由真实模型完成'],
    ['mock', ['当前为 Mock 模式：仅按标签和保守关键词规则提取。'], '本次分析由 Mock 本地规则完成'],
  ] as const)('distinguishes a completed %s analysis from a failure', async (mode, warnings, sourceText) => {
    const rawText = '虚构活动文案'
    const running = makeJob()
    const succeeded = makeJob({ status: 'succeeded', stage: 'done', progress: 100, result: { appliedRevision: 2 } })
    mock.api.create.mockResolvedValue(makeTask({ rawText }))
    mock.api.start.mockResolvedValue(running)
    mock.api.job.mockResolvedValueOnce(running).mockResolvedValueOnce(succeeded)
    mock.api.task.mockResolvedValue(completedTask(mode, warnings, rawText))
    const wrapper = render()
    await flushPromises()
    await beginAnalysis(wrapper, rawText)
    expect(wrapper.get('.preview-progress').text()).toContain('正在理解内容')

    await vi.advanceTimersByTimeAsync(1000)
    await flushPromises()
    expect(wrapper.get('.creator-next').text()).toContain('已推荐 1 款模板')
    expect(wrapper.get('.creator-next').text()).toContain(sourceText)
    expect(wrapper.find('.model-fallback-notice').exists()).toBe(false)
  })

  it('identifies automatic fallback from mock mode plus the backend warning, not as an active Mock result', async () => {
    const rawText = '触发自动回退的样例'
    const warning = `${modelFallbackPrefix}模型响应超时，请核对规则生成的内容。`
    const running = makeJob()
    const succeeded = makeJob({ status: 'succeeded', stage: 'done', progress: 100 })
    mock.api.create.mockResolvedValue(makeTask({ rawText }))
    mock.api.start.mockResolvedValue(running)
    mock.api.job.mockResolvedValueOnce(running).mockResolvedValueOnce(succeeded)
    mock.api.task.mockResolvedValue(completedTask('mock', [warning], rawText))
    const wrapper = render()
    await flushPromises()
    await beginAnalysis(wrapper, rawText)
    await vi.advanceTimersByTimeAsync(1000)
    await flushPromises()

    expect(wrapper.get('.model-fallback-notice').text()).toBe(warning)
    expect(wrapper.get('.creator-next').text()).toContain(warning)
    expect(wrapper.get('.creator-next').text()).toContain('已推荐 1 款模板')
    expect(wrapper.text()).toContain('自动回退')
    expect(wrapper.text()).not.toContain('本次分析由真实模型完成')
  })

  it('shows field-level overflow guidance, keeps the draft editable, and retries without duplicate starts', async () => {
    const rawText = '副标题包含大量设计要求的样例'
    const details = { fields: [{ field: 'subtitle', actualChars: 139, maxChars: 36, message: '此字段超过模板字数上限' }] }
    const lastError = { code: 'TEXT_OVERFLOW', message: '文字超过模板容量，请精简内容或更换模板', details, retryable: false }
    const running = makeJob()
    const failed = makeJob({ status: 'failed', stage: 'failed', progress: 100, error: lastError })
    const failedTask = makeTask({ rawText, phase: 'failed', lastError })
    mock.api.create.mockResolvedValue(makeTask({ rawText }))
    mock.api.start.mockResolvedValueOnce(running).mockResolvedValueOnce(makeJob({ id: 'job-analysis-2' }))
    mock.api.job.mockResolvedValueOnce(failed).mockResolvedValueOnce(makeJob({
      id: 'job-analysis-2', status: 'succeeded', stage: 'done', progress: 100,
    }))
    mock.api.task.mockResolvedValueOnce(failedTask).mockResolvedValueOnce(completedTask('mock', [], '已修正的短文'))
    const wrapper = render()
    await flushPromises()
    await beginAnalysis(wrapper, rawText)

    const alert = wrapper.get('[role="alert"]')
    expect(alert.text()).toContain('副标题共 139 字')
    expect(alert.text()).toContain('36 字')
    expect(alert.text()).toContain('请将要点移到正文，或修改后重试。')
    expect(alert.text()).not.toContain('当前模板')
    expect(wrapper.find('.model-fallback-notice').exists()).toBe(false)
    expect(wrapper.find('.creator-next').exists()).toBe(false)
    expect(mock.api.start).toHaveBeenCalledTimes(1)

    const edit = alert.findAll('button').find(button => button.text() === '修改后重试')!
    await edit.trigger('click')
    await flushPromises()
    expect(document.activeElement).toBe(wrapper.get('#raw-text').element)
    await wrapper.get('#raw-text').setValue('已修正的短文')
    mock.api.patch.mockResolvedValue(makeTask({ rawText: '已修正的短文', phase: 'failed', lastError }))
    await wrapper.get('.recommendation-action button').trigger('click')
    await flushPromises()
    expect(mock.api.start).toHaveBeenCalledTimes(2)
    expect(wrapper.get('#raw-text').element).toHaveProperty('value', '已修正的短文')
    expect(wrapper.get('.creator-next').text()).toContain('已推荐 1 款模板')
  })

  it('after refresh, keeps a failed latest analysis from showing an old fallback as successful', async () => {
    const rawText = '旧结果存在但本轮分析失败的样例'
    const warning = `${modelFallbackPrefix}模型响应超时，请核对规则生成的内容。`
    const details = { fields: [{ field: 'subtitle', actualChars: 139, maxChars: 36 }] }
    const lastError = { code: 'TEXT_OVERFLOW', message: '文字超过模板容量，请精简内容或更换模板', details, retryable: false }
    const fields = makeFields()
    const failed = makeTask({
      id: 'task-failed-refresh', rawText, fields, revision: 3, phase: 'failed', analysisMode: 'mock', lastError,
      analysis: {
        intentType: 'event', summary: '上一次分析结果', fields, missingFields: [], questions: [], facts: [],
        warnings: [warning], recommendedTemplateIds: ['poster-fresh-v2'],
      },
    })
    mock.routeParams.taskId = failed.id
    mock.api.task.mockResolvedValue(failed)
    const wrapper = render()
    await flushPromises()

    expect(wrapper.find('.model-fallback-notice').exists()).toBe(false)
    expect(wrapper.find('.creator-next').exists()).toBe(false)
    expect(wrapper.get('.creator-error').text()).toContain('副标题共 139 字')
    expect(wrapper.get('#raw-text').element).toHaveProperty('value', rawText)
    expect(mock.api.start).not.toHaveBeenCalled()
  })

  it('pauses on polling interruption, keeps the original text, and resumes the same job', async () => {
    const rawText = '断线后仍需保留的原文'
    const running = makeJob()
    const succeeded = makeJob({ status: 'succeeded', stage: 'done', progress: 100 })
    mock.api.create.mockResolvedValue(makeTask({ rawText }))
    mock.api.start.mockResolvedValue(running)
    mock.api.job.mockRejectedValue(new ApiError(503, 'SERVICE_UNAVAILABLE', '服务暂时不可用，请稍后重试'))
    const wrapper = render()
    await flushPromises()
    await beginAnalysis(wrapper, rawText)
    await vi.advanceTimersByTimeAsync(2000)
    await flushPromises()

    expect(wrapper.get('.creator-next').text()).toContain('任务状态暂时无法更新')
    expect(wrapper.get('.creator-next').text()).toContain('继续查看任务')
    expect(wrapper.get('.creator-error').text()).toContain('恢复查询')
    expect(wrapper.get('#raw-text').element).toHaveProperty('value', rawText)
    expect(mock.api.start).toHaveBeenCalledTimes(1)

    mock.api.job.mockReset().mockResolvedValueOnce(succeeded)
    mock.api.task.mockResolvedValue(completedTask('real', [], rawText))
    const resume = wrapper.get('.creator-error').findAll('button').find(button => button.text() === '恢复查询')!
    await resume.trigger('click')
    await flushPromises()
    expect(mock.api.start).toHaveBeenCalledTimes(1)
    expect(wrapper.get('.creator-next').text()).toContain('已推荐 1 款模板')
    expect(wrapper.get('#raw-text').element).toHaveProperty('value', rawText)
  })

  it('recovers the active server job and draft after a refresh without submitting a second analysis', async () => {
    const rawText = '刷新后继续查询的原文'
    const running = makeJob({ id: 'job-refresh' })
    mock.api.create.mockResolvedValue(makeTask({ rawText }))
    mock.api.start.mockResolvedValue(running)
    mock.api.job.mockResolvedValue(running)
    const first = render()
    await flushPromises()
    await beginAnalysis(first, rawText)
    await vi.advanceTimersByTimeAsync(1000)
    await flushPromises()
    expect(mock.routeParams.taskId).toBe('task-poster-1')
    expect(mock.api.start).toHaveBeenCalledTimes(1)
    first.unmount()
    wrappers.splice(wrappers.indexOf(first), 1)

    const succeeded = makeJob({ id: 'job-refresh', status: 'succeeded', stage: 'done', progress: 100 })
    const active = makeTask({ rawText, phase: 'rendering', activeJob: running })
    mock.api.task.mockReset().mockResolvedValueOnce(active).mockResolvedValueOnce(completedTask('real', [], rawText))
    mock.api.job.mockReset().mockResolvedValueOnce(running).mockResolvedValueOnce(succeeded)
    const refreshed = render()
    await flushPromises()
    expect(refreshed.get('#raw-text').element).toHaveProperty('value', rawText)
    expect(refreshed.get('.preview-progress').text()).toContain('正在理解内容')
    await vi.advanceTimersByTimeAsync(1000)
    await flushPromises()

    expect(mock.api.start).toHaveBeenCalledTimes(1)
    expect(mock.api.create).toHaveBeenCalledTimes(1)
    expect(refreshed.get('.creator-next').text()).toContain('已推荐 1 款模板')
    expect(refreshed.get('#raw-text').element).toHaveProperty('value', rawText)
  })
})
