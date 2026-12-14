<template>
  <div class="page">
    <div class="page-head">
      <div><h1>经营与制造效能分析</h1><p>汇总在制订单材料与外协成本偏差、车间各工位定额/实耗工时达成率、以及供应商交期准时率与来料合格率绩效卡。</p></div>
      <div class="toolbar"><el-button @click="load" :loading="loading">刷新数据</el-button></div>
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
  </div>
</template>

<script setup>
import { onMounted, ref } from 'vue'
import { get } from '../api'
import { num, pct } from '../utils'

defineOptions({ name: 'Analytics' })
const data = ref(null)
const loading = ref(false)

async function load() {
  loading.value = true
  try {
    data.value = await get('/platform/analytics')
  } finally {
    loading.value = false
  }
}

onMounted(load)
</script>

<style scoped>
h2 { font-size: 15px; }
.grid2 { display: grid; grid-template-columns: 1fr 1fr; gap: 16px; margin-top: 16px; }
@media (max-width: 1100px) { .grid2 { grid-template-columns: 1fr; } }
.grid2 .panel + .panel { margin-top: 0; }
</style>
