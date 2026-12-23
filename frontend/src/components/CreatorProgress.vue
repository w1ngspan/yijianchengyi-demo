<script setup lang="ts">
import { onUnmounted, ref, watch } from 'vue'
import type { Job } from '../api/types'

const props = defineProps<{ job: Job | null; label: string; waitLong: boolean; startedAt?: number }>()
// Measure the actual wait in this view, independent of server time and model speed.
const mountedAt = Date.now()
const elapsedSeconds = () => Math.max(0, Math.floor((Date.now() - (props.startedAt ?? mountedAt)) / 1000))
const elapsed = ref(elapsedSeconds())
const timer = window.setInterval(() => { elapsed.value = elapsedSeconds() }, 1000)
watch(() => [props.startedAt, props.job?.id] as const, () => { elapsed.value = elapsedSeconds() })
onUnmounted(() => window.clearInterval(timer))
</script>

<template>
  <div class="preview-progress">
    <span class="spinner big" aria-hidden="true" />
    <h3 role="status">{{ label }}</h3>
    <p v-if="job?.queuePosition">当前排队位置为第 {{ job.queuePosition }} 位</p>
    <p v-else-if="job?.status === 'queued'">任务已进入队列，正在等待处理。</p>
    <p v-else-if="job?.kind === 'analyze'">正在提取文案信息，请勿重复提交。</p>
    <p v-else-if="job?.kind === 'render'">正在生成作品预览。</p>
    <p v-else>正在查询任务状态。</p>
    <strong role="timer" aria-live="off">本次已等待 {{ elapsed }} 秒</strong>
    <template v-if="job?.kind === 'render'">
      <div class="progress-track"><span :style="{ width: job.progress + '%' }" /></div>
      <span>{{ job.progress }}%</span>
    </template>
    <p v-if="waitLong || elapsed >= 150">任务仍在处理，可以离开页面，稍后继续查看。</p>
  </div>
</template>

<style scoped>
.preview-progress h3, .preview-progress strong { color: #264e40; }
.preview-progress p { color: #476350; font-size: 14px; line-height: 1.65; }
.preview-progress strong { font-size: 14px; font-variant-numeric: tabular-nums; }
</style>
