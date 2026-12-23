import { fieldLabels, type FieldKey } from './types'

export interface TextOverflowFeedback {
  items: string[]
  generic: string
  field: FieldKey | null
}

export const genericOverflowAdvice = '文字超过模板容量。请精简内容，或将要点移到正文后重试。'

function isFieldKey(value: unknown): value is FieldKey {
  return typeof value === 'string' && Object.prototype.hasOwnProperty.call(fieldLabels, value)
}

function isCount(value: unknown, allowZero: boolean): value is number {
  return typeof value === 'number' && Number.isInteger(value) && value >= (allowZero ? 0 : 1)
}

function validCapacityDetails(details: unknown) {
  if (!details || typeof details !== 'object') return []
  const fields = (details as { fields?: unknown }).fields
  if (!Array.isArray(fields)) return []
  const result: { field: FieldKey; actualChars: number; maxChars: number }[] = []
  const seen = new Set<string>()
  for (const entry of fields) {
    if (!entry || typeof entry !== 'object') continue
    const value = entry as Record<string, unknown>
    if (!isFieldKey(value.field) || !isCount(value.actualChars, true) || !isCount(value.maxChars, false)) continue
    const key = `${value.field}:${value.actualChars}:${value.maxChars}`
    if (seen.has(key)) continue
    seen.add(key)
    result.push({ field: value.field, actualChars: value.actualChars, maxChars: value.maxChars })
  }
  return result
}

function advice(field: FieldKey) {
  if (field === 'subtitle') return '请将要点移到正文，或修改后重试。'
  if (field === 'body') return '请精简正文，或修改后重试。'
  return '请精简该字段，或修改后重试。'
}

export function firstOverflowField(details: unknown): FieldKey | null {
  return validCapacityDetails(details)[0]?.field || null
}

export function textOverflowFeedback(details: unknown, selectedTemplate: boolean): TextOverflowFeedback {
  const fields = validCapacityDetails(details)
  const items = fields.map(({ field, actualChars, maxChars }) => {
    const limit = selectedTemplate
      ? `当前模板最多 ${maxChars} 字`
      : `后端检测到的候选模板上限为 ${maxChars} 字`
    return `${fieldLabels[field]}共 ${actualChars} 字，${limit}。${advice(field)}`
  })
  return {
    items,
    generic: items.length ? '' : genericOverflowAdvice,
    field: fields[0]?.field || null,
  }
}
