<template>
  <div class="page">
    <div class="page-head">
      <div><h1>车间扫码与工位报工终端</h1><p>支持扫码枪或手工输入流转卡条码（BC:WO:... / WO... / SO... / PK...），一键核对受控图纸版本、拦截重大变更暂停单据并完成工序报工或领料过账。</p></div>
    </div>

    <div class="panel scan-box">
      <el-input v-model="code" size="large" clearable placeholder="请扫描流转卡二维码/条码，或直接输入单号（如 WO... / SO... / PK...）按回车" @keyup.enter="doScan">
        <template #prepend>扫码/单号</template>
        <template #append><el-button type="primary" :loading="loading" @click="doScan">查询单据</el-button></template>
      </el-input>
      <div class="quick" v-if="quickWos.length">
        <span class="muted small">在制工单快捷点选：</span>
        <el-tag v-for="w in quickWos" :key="w.id" size="small" style="cursor:pointer;margin-right:6px" @click="code = w.wo_no; doScan()">{{ w.wo_no }} ({{ w.name }})</el-tag>
      </div>
    </div>

    <div class="panel" v-if="card">
      <div class="card-head">
        <div>
          <h2>{{ card.title }}</h2>
          <p class="muted small">状态：<b>{{ card.status }}</b>　<router-link to="/m/scan" class="small">切换手机/PDA全屏扫码页</router-link></p>
        </div>
        <div style="display:flex;align-items:center;gap:12px">
          <BarcodeBox :value="card.barcode" :label="card.no" :size="64" />
          <el-button size="small" @click="printIt">打印标准流转卡</el-button>
        </div>
      </div>

      <el-alert v-if="card.hold_alert" type="error" :closable="false" show-icon title="红牌拦截：该单据关联的受控图纸因重大安全/质量变更已被强制暂停（Hold），请联系技术部裁定后再作业！" style="margin-bottom: 14px" />

      <template v-if="card.doc_type === 'WORK_ORDER'">
        <div class="facts">
          <div><span>加工物料</span><b>{{ card.material }}</b></div>
          <div><span>受控图号</span><b class="no">{{ card.drawing_no || '免图纸' }}</b></div>
          <div><span>关联订单</span><b class="no">{{ card.order_no }}</b></div>
          <div><span>完工 / 计划</span><b class="num">{{ num(card.done_qty) }} / {{ num(card.qty) }}</b></div>
        </div>
        <h3 style="margin: 16px 0 8px">工序路线与工位报工</h3>
        <el-table :data="card.operations" size="small">
          <el-table-column prop="seq" label="序号" width="65" />
          <el-table-column prop="op_code" label="工序码" width="80" />
          <el-table-column prop="op_name" label="工序名称" min-width="160" />
          <el-table-column prop="workstation" label="工位/机台" width="130" />
          <el-table-column label="定额/实耗(h)" width="120" align="right"><template #default="{ row }"><span class="num">{{ num(row.std_hours) }} / {{ num(row.actual_hours) }}</span></template></el-table-column>
          <el-table-column prop="worker" label="操作工" width="95" />
          <el-table-column label="状态" width="90"><template #default="{ row }"><el-tag size="small" :type="row.status === 'DONE' ? 'success' : row.status === 'WORKING' ? 'warning' : 'info'">{{ { PENDING: '待开工', WORKING: '加工中', DONE: '已完工' }[row.status] }}</el-tag></template></el-table-column>
          <el-table-column width="160" label="工位操作">
            <template #default="{ row }">
              <el-button v-if="row.status === 'PENDING'" size="small" type="primary" :disabled="card.hold_alert" @click="reportOp(row, 'start')">工序开工</el-button>
              <el-button v-if="row.status !== 'DONE'" size="small" type="success" :disabled="card.hold_alert" @click="reportOp(row, 'complete')">完工报工</el-button>
            </template>
          </el-table-column>
        </el-table>
      </template>

      <template v-else-if="card.doc_type === 'SALES_ORDER'">
        <div class="facts">
          <div><span>客户</span><b>{{ card.customer }}</b></div>
          <div><span>整机机型</span><b>{{ card.material }}</b></div>
          <div><span>数量</span><b class="num">{{ num(card.qty) }}</b></div>
          <div><span>工位 / 交期</span><b>{{ card.station || '—' }} / {{ card.due_date }}</b></div>
        </div>
        <h3 style="margin: 16px 0 8px">受控图纸版本核查</h3>
        <el-table :data="card.drawings" size="small">
          <el-table-column prop="drawing_no" label="图号" width="160" />
          <el-table-column prop="material" label="对应物料" min-width="180" />
          <el-table-column prop="version" label="批准版本" width="90" />
          <el-table-column label="确认状态" min-width="160"><template #default="{ row }"><span v-if="row.hold" class="short">暂停：{{ row.hold_reason }}</span><span v-else-if="row.confirmed" class="ok">已确认批准版</span><span v-else class="wait">待确认</span></template></el-table-column>
        </el-table>
      </template>

      <template v-else-if="card.doc_type === 'PICK'">
        <el-table :data="card.lines" size="small">
          <el-table-column prop="code" label="物料编码" width="140" />
          <el-table-column prop="name" label="物料名称" min-width="180" />
          <el-table-column label="实领数量" width="120" align="right"><template #default="{ row }"><b class="num">{{ num(row.qty) }}</b> {{ row.unit }}</template></el-table-column>
        </el-table>
        <div v-if="card.status === 'DRAFT' && auth.can('WAREHOUSE')" style="margin-top: 12px">
          <el-button type="primary" @click="postPick">扫码确认并过账出库</el-button>
        </div>
      </template>
    </div>
  </div>
</template>

<script setup>
import { onMounted, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { get, post } from '../api'
import { useAuth } from '../store'
import { num } from '../utils'
import BarcodeBox from '../components/BarcodeBox.vue'

defineOptions({ name: 'ShopTerminal' })
const auth = useAuth()
const code = ref('')
const loading = ref(false)
const card = ref(null)
const quickWos = ref([])

async function doScan() {
  if (!code.value.trim()) return
  loading.value = true
  try {
    card.value = await get('/platform/scan', { code: code.value.trim() })
  } finally {
    loading.value = false
  }
}

async function reportOp(op, action) {
  let hours = op.std_hours
  if (action === 'complete') {
    const { value } = await ElMessageBox.prompt('请输入本工序实际耗时（小时）', `完工报工：${op.op_name}`, { inputValue: String(op.std_hours || 2) })
    hours = Number(value || 0)
  }
  await post(`/work-order-ops/${op.id}/report`, { action, done_qty: card.value.qty, actual_hours: hours, worker: auth.user?.name || '' })
  ElMessage.success(action === 'start' ? '工序已开工' : '工序已完工报工')
  await doScan()
}

async function postPick() {
  await post(`/picks/${card.value.id}/post`)
  ElMessage.success('领料单已扫码过账出库')
  await doScan()
}

function printIt() { window.print() }

onMounted(async () => {
  const res = await get('/work-orders', { status: 'PLANNED,STARTED', size: 8 })
  quickWos.value = res.items || []
  if (quickWos.value.length) {
    code.value = quickWos.value[0].wo_no
    await doScan()
  }
})
</script>

<style scoped>
.scan-box { padding: 18px; }
.quick { margin-top: 10px; display: flex; align-items: center; flex-wrap: wrap; gap: 4px; }
.card-head { display: flex; justify-content: space-between; align-items: flex-start; margin-bottom: 12px; }
.card-head h2 { margin: 0 0 4px; font-size: 18px; }
.facts { display: grid; grid-template-columns: repeat(4, 1fr); gap: 12px; background: var(--bg); padding: 12px 14px; border-radius: 4px; }
.facts div { display: flex; flex-direction: column; gap: 3px; }
.facts span { font-size: 12px; color: var(--ink-3); }
</style>
