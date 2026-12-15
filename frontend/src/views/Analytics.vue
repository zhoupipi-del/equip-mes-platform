<template>
  <div class="page">
    <div class="page-head">
      <div><h1>经营与制造效能分析</h1><p>汇总在制订单材料与外协成本偏差、车间各工位定额/实耗工时达成率、以及供应商交期准时率与来料合格率绩效卡。</p></div>
      <div class="toolbar">
        <el-button size="small" @click="openSettle">外协/工时对账结算单</el-button>
        <el-button @click="load" :loading="loading">刷新数据</el-button>
      </div>
    </div>

    <div class="panel" v-if="data">
      <h2 style="margin: 0 0 10px">在制与完工整机成本透视（BOM 标准预算 vs 实领批次成本+外协费）</h2>
      <el-table :data="data.order_cost_overview" size="small">
        <el-table-column prop="order_no" label="订单号" width="140" />
        <el-table-column prop="customer" label="客户" min-width="160" />
        <el-table-column prop="product" label="整机机型" min-width="200" />
        <el-table-column label="BOM标准预算(¥)" width="140" align="right"><template #default="{ row }"><span class="num">{{ num(row.budget_cost, 2) }}</span></template></el-table-column>
        <el-table-column label="当前累计实耗(¥)" width="140" align="right"><template #default="{ row }"><span class="num">{{ num(row.actual_cost, 2) }}</span></template></el-table-column>
        <el-table-column label="成本偏差(¥)" width="130" align="right"><template #default="{ row }"><b class="num" :class="{ short: row.variance > 0, ok: row.variance <= 0 }">{{ row.variance > 0 ? '+' : '' }}{{ num(row.variance, 2) }}</b></template></el-table-column>
        <el-table-column width="90"><template #default="{ row }"><el-button link size="small" type="primary" @click="$router.push(`/orders/${row.order_id}`)">详情</el-button></template></el-table-column>
      </el-table>
    </div>

    <div class="panel" v-if="gantt">
      <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:10px">
        <h2 style="margin:0">轻量 APS 车间排产甘特图（每日标准产能 {{ gantt.daily_capacity_hours }}h）</h2>
        <div>
          <el-tag v-if="gantt.overloads.length" type="danger" size="small">{{ gantt.overloads.length }} 个工位日超负荷</el-tag>
          <el-tag v-else type="success" size="small">全工位产能负荷均衡</el-tag>
        </div>
      </div>
      <el-alert v-for="(ov, idx) in gantt.overloads.slice(0, 3)" :key="idx" type="warning" :closable="false"
                :title="`产能预警：${ov.workstation} 在 ${ov.date} 排产 ${ov.load_hours}h（超过日产能 ${ov.capacity_hours}h）`" style="margin-bottom:8px" />
      <el-table :data="gantt.tasks" size="small">
        <el-table-column prop="wo_no" label="工单号" width="130" />
        <el-table-column prop="material" label="自制件" min-width="170" />
        <el-table-column prop="order_no" label="来源" width="120" />
        <el-table-column label="排程甘特条" min-width="240">
          <template #default="{ row }">
            <div class="gantt-bar-bg">
              <div class="gantt-bar" :style="{ width: Math.min(row.days * 14, 100) + '%' }">
                {{ row.start.slice(5) }} ~ {{ row.end.slice(5) }} ({{ row.total_std_hours }}h)
              </div>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="工序" width="75" align="right"><template #default="{ row }">{{ row.done_ops }}/{{ row.op_count }}</template></el-table-column>
      </el-table>
    </div>

    <div class="grid2" v-if="data">
      <div class="panel">
        <h2 style="margin: 0 0 10px">车间工位工序负荷与工时效率</h2>
        <el-table :data="data.workstation_load" size="small">
          <el-table-column prop="workstation" label="工位/跨区" min-width="130" />
          <el-table-column label="完工/总工序" width="100" align="right"><template #default="{ row }"><span class="num">{{ row.done_ops }} / {{ row.total_ops }}</span></template></el-table-column>
          <el-table-column label="定额工时(h)" width="100" align="right"><template #default="{ row }"><span class="num">{{ num(row.std_hours, 1) }}</span></template></el-table-column>
          <el-table-column label="实耗工时(h)" width="100" align="right"><template #default="{ row }"><span class="num">{{ num(row.actual_hours, 1) }}</span></template></el-table-column>
          <el-table-column label="完成率" width="90" align="right"><template #default="{ row }"><span class="num">{{ pct(row.completion_rate) }}</span></template></el-table-column>
        </el-table>
      </div>

      <div class="panel">
        <h2 style="margin: 0 0 10px">供应商与外协厂绩效记分卡</h2>
        <el-table :data="data.supplier_scorecard" size="small">
          <el-table-column prop="name" label="供应商/外协厂" min-width="150" />
          <el-table-column label="类型" width="70"><template #default="{ row }">{{ row.is_outsourcer ? '外协' : '外购' }}</template></el-table-column>
          <el-table-column label="累计采购额(¥)" width="120" align="right"><template #default="{ row }"><span class="num">{{ num(row.total_amount, 0) }}</span></template></el-table-column>
          <el-table-column label="交期准时率" width="95" align="right"><template #default="{ row }"><span class="num" :class="{ short: row.on_time_rate < 0.8 }">{{ pct(row.on_time_rate) }}</span></template></el-table-column>
          <el-table-column label="来料合格率" width="95" align="right"><template #default="{ row }"><span class="num" :class="{ short: row.quality_pass_rate < 0.95 }">{{ pct(row.quality_pass_rate) }}</span></template></el-table-column>
        </el-table>
      </div>
    </div>
    <el-dialog v-model="settleOpen" title="外协加工费与车间计件工时结算单" width="760px">
      <div v-if="settle">
        <h3 style="margin:0 0 8px">1. 外协厂商加工费对账汇总</h3>
        <el-table :data="settle.outsource_settlements" size="small">
          <el-table-column prop="supplier" label="外协厂商" min-width="160" />
          <el-table-column prop="order_count" label="结案单数" width="90" align="right" />
          <el-table-column prop="received_qty" label="合格回厂数" width="110" align="right" />
          <el-table-column label="应付加工费(¥)" width="130" align="right"><template #default="{ row }"><b class="num">¥{{ num(row.payable_amount, 2) }}</b></template></el-table-column>
        </el-table>
        <h3 style="margin:16px 0 8px">2. 车间班组/工人计件与实耗工时统计</h3>
        <el-table :data="settle.worker_piecework" size="small">
          <el-table-column prop="worker" label="操作工/班组" min-width="140" />
          <el-table-column prop="op_count" label="完工工序数" width="100" align="right" />
          <el-table-column prop="done_qty" label="累计完工数" width="110" align="right" />
          <el-table-column prop="std_hours" label="定额工时(h)" width="110" align="right" />
          <el-table-column prop="actual_hours" label="实耗工时(h)" width="110" align="right" />
        </el-table>
      </div>
    </el-dialog>
  </div>
</template>

<script setup>
import { onMounted, ref } from 'vue'
import { get } from '../api'
import { num, pct } from '../utils'

defineOptions({ name: 'Analytics' })
const data = ref(null)
const gantt = ref(null)
const loading = ref(false)

async function load() {
  loading.value = true
  try {
    const [a, g] = await Promise.all([get('/platform/analytics'), get('/platform/aps-gantt')])
    data.value = a
    gantt.value = g
  } finally {
    loading.value = false
  }
}
const settleOpen = ref(false)
const settle = ref(null)
async function openSettle() {
  settle.value = await get('/platform/settlements')
  settleOpen.value = true
}

onMounted(load)
</script>

<style scoped>
h2 { font-size: 15px; }
.grid2 { display: grid; grid-template-columns: 1fr 1fr; gap: 16px; margin-top: 16px; }
@media (max-width: 1100px) { .grid2 { grid-template-columns: 1fr; } }
.grid2 .panel + .panel { margin-top: 0; }
.gantt-bar-bg { background: #f0f2f5; border-radius: 3px; height: 20px; overflow: hidden; }
.gantt-bar { background: var(--primary); color: #fff; font-size: 11px; line-height: 20px; padding: 0 6px; white-space: nowrap; min-width: 110px; }
</style>
