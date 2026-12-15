<template>
  <div class="bc-wrap" ref="wrapRef">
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
      <button v-if="printable" type="button" class="bc-print-btn" @click="printThermal">打印 70×50 标签</button>
    </div>
  </div>
</template>

<script setup>
import { computed, ref } from 'vue'

const props = defineProps({
  value: { type: String, required: true },
  label: { type: String, default: '' },
  size: { type: Number, default: 76 },
  barWidth: { type: Number, default: 150 },
  printable: { type: Boolean, default: true },
})
const wrapRef = ref(null)

function printThermal() {
  const el = wrapRef.value
  if (!el) return
  const qrSvg = el.querySelector('.qr-svg')?.outerHTML || ''
  const barSvg = el.querySelector('.bar-svg')?.outerHTML || ''
  const win = window.open('', '_blank', 'width=420,height=320')
  if (!win) return
  win.document.write(`<!doctype html><html><head><meta charset="utf-8"><title>热敏标签 ${props.value}</title>
  <style>@page{size:70mm 50mm;margin:2mm;}body{margin:0;font-family:sans-serif;display:flex;flex-direction:column;justify-content:space-between;width:66mm;height:46mm;padding:2mm;box-sizing:border-box;border:1px solid #000;}
  .top{display:flex;gap:8px;align-items:center;}.code{font-size:11px;font-weight:700;word-break:break-all;}.lbl{font-size:10px;color:#333;margin-top:2px;}.bot{display:flex;flex-direction:column;align-items:center;}</style></head>
  <body><div class="top">${qrSvg}<div><div class="code">${props.value}</div><div class="lbl">${props.label || 'Equip-MES 制造协同'}</div></div></div>
  <div class="bot">${barSvg}</div><script>window.onload=()=>{window.print();window.close()}<\/script></body></html>`)
  win.document.close()
}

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
.bc-print-btn { margin-top: 3px; font-size: 11px; padding: 2px 7px; border: 1px solid #c0c4cc; background: #f5f7fa; border-radius: 3px; cursor: pointer; color: #303133; }
.bc-print-btn:hover { background: #ecf5ff; border-color: #409eff; color: #409eff; }
</style>
