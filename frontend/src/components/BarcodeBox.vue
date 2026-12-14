<template>
  <div class="bc-wrap">
    <svg :width="size" :height="size" :viewBox="`0 0 ${grid} ${grid}`" class="qr-svg" aria-label="matrix-code">
      <rect width="100%" height="100%" fill="#fff" />
      <rect v-for="(c, idx) in cells" :key="idx" :x="c.x" :y="c.y" width="1" height="1" fill="#111" />
    </svg>
    <div class="bc-meta">
      <svg :width="barWidth" height="32" :viewBox="`0 0 ${bars.length * 2} 32`" class="bar-svg">
        <rect v-for="(b, idx) in bars" :key="idx" :x="idx * 2" y="0" :width="b ? 1.5 : 0" height="32" fill="#111" />
      </svg>
      <div class="bc-txt">{{ value }}</div>
      <div v-if="label" class="bc-lbl">{{ label }}</div>
    </div>
  </div>
</template>

<script setup>
import { computed } from 'vue'

const props = defineProps({
  value: { type: String, required: true },
  label: { type: String, default: '' },
  size: { type: Number, default: 76 },
  barWidth: { type: Number, default: 150 },
})

const grid = 21

// 确定性矩阵码生成器（含三个标准定位角 + 数据编码区，离线内网零外部依赖渲染 SVG）
const cells = computed(() => {
  const out = []
  const isFinder = (r, c) => {
    const inBox = (r0, c0) => r >= r0 && r < r0 + 7 && c >= c0 && c < c0 + 7
    const ring = (r0, c0) => {
      const dr = r - r0, dc = c - c0
      return dr === 0 || dr === 6 || dc === 0 || dc === 6 || (dr >= 2 && dr <= 4 && dc >= 2 && dc <= 4)
    }
    if (inBox(0, 0)) return ring(0, 0)
    if (inBox(0, grid - 7)) return ring(0, grid - 7)
    if (inBox(grid - 7, 0)) return ring(grid - 7, 0)
    return null
  }
  const str = props.value || 'EQUIP-MES'
  let hash = 2166136261
  for (let i = 0; i < str.length; i++) {
    hash ^= str.charCodeAt(i)
    hash = Math.imul(hash, 16777619)
  }
  for (let r = 0; r < grid; r++) {
    for (let c = 0; c < grid; c++) {
      const f = isFinder(r, c)
      if (f !== null) {
        if (f) out.push({ x: c, y: r })
        continue
      }
      if (r === 6 || c === 6) {
        if ((r + c) % 2 === 0) out.push({ x: c, y: r })
        continue
      }
      const ch = str.charCodeAt((r * grid + c) % str.length)
      const bit = ((ch * 31 + r * 17 + c * 13 + (hash >>> ((r + c) % 16))) & 3) === 0
      if (bit) out.push({ x: c, y: r })
    }
  }
  return out
})

const bars = computed(() => {
  const str = props.value || 'MES'
  const seq = [1, 0, 1, 1, 0]
  for (let i = 0; i < str.length; i++) {
    const code = str.charCodeAt(i)
    for (let b = 6; b >= 0; b--) {
      seq.push((code >> b) & 1)
    }
    seq.push(0)
  }
  seq.push(1, 1, 0, 1)
  return seq
})
</script>

<style scoped>
.bc-wrap { display: inline-flex; align-items: center; gap: 12px; padding: 6px 10px; border: 1px solid #d0d7de; background: #fff; border-radius: 4px; }
.qr-svg { border: 2px solid #fff; flex-shrink: 0; }
.bc-meta { display: flex; flex-direction: column; align-items: flex-start; gap: 2px; }
.bc-txt { font-family: var(--num); font-size: 12px; font-weight: 700; letter-spacing: 0.05em; color: #111; }
.bc-lbl { font-size: 11px; color: #555; }
</style>
