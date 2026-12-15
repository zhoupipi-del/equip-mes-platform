<template>
  <div class="m-shell">
    <header class="m-top">
      <div><b>车间移动扫码工作台</b><span class="sub">手机 / PDA 现场防呆终端</span></div>
      <el-button size="small" text style="color:#fff" @click="$router.push('/')">返回桌面版</el-button>
    </header>

    <div class="m-body">
      <div class="m-card">
        <div style="display:flex;gap:8px;margin-bottom:10px">
          <el-input v-model="code" size="large" clearable placeholder="扫描或输入工单/订单/批次/SN条码" @keyup.enter="doScan">
            <template #append><el-button type="primary" :loading="loading" @click="doScan">识别</el-button></template>
          </el-input>
          <el-button size="large" :type="camOn ? 'danger' : 'success'" @click="toggleCam">{{ camOn ? '关闭' : '摄像头' }}</el-button>
        </div>
        <div v-show="camOn" id="qr-reader" class="qr-box"></div>
        <div class="m-chips" v-if="quickWos.length">
          <span v-for="w in quickWos" :key="w.id" class="chip" @click="code = w.wo_no; doScan()">{{ w.wo_no }}</span>
        </div>
      </div>

      <div v-if="card" class="m-card">
        <div class="m-title">
          <h3>{{ card.title }}</h3>
          <el-tag size="small" :type="card.hold_alert ? 'danger' : 'success'">{{ card.status }}</el-tag>
        </div>
        <BarcodeBox :value="card.barcode" :label="card.material || card.no" />

        <el-alert v-if="card.hold_alert" type="error" :closable="false" title="重大图纸变更暂停（Hold）：禁止开工或报工！" style="margin-top: 10px" />

        <template v-if="card.doc_type === 'WORK_ORDER'">
          <div class="m-kv">
            <div><span>加工件：</span><b>{{ card.material }}</b></div>
            <div><span>受控图号：</span><b>{{ card.drawing_no || '—' }}</b></div>
            <div><span>来源订单：</span><b>{{ card.order_no }}</b></div>
            <div><span>数量：</span><b>{{ card.done_qty }} / {{ card.qty }}</b></div>
          </div>
          <div class="op-list">
            <div v-for="op in card.operations" :key="op.id" class="op-item" :class="op.status">
              <div>
                <b>{{ op.seq }}. {{ op.op_name }}</b>
                <div class="muted small">{{ op.workstation }} · 定额 {{ op.std_hours }}h / 实耗 {{ op.actual_hours }}h</div>
              </div>
              <div class="op-btns">
                <el-button v-if="op.status === 'PENDING'" size="small" type="primary" :disabled="card.hold_alert" @click="opAct(op, 'start')">开工</el-button>
                <el-button v-if="op.status !== 'DONE'" size="small" type="success" :disabled="card.hold_alert" @click="opAct(op, 'complete')">报工</el-button>
                <el-tag v-else size="small" type="success">已完工</el-tag>
              </div>
            </div>
          </div>
        </template>

        <template v-else-if="card.doc_type === 'MACHINE_SERIAL'">
          <div class="m-kv">
            <div><span>出厂SN：</span><b>{{ card.sn_code }}</b></div>
            <div><span>客户：</span><b>{{ card.customer }}</b></div>
            <div><span>整机机型：</span><b>{{ card.material }}</b></div>
            <div><span>保修期至：</span><b>{{ card.warranty_until }}</b></div>
          </div>
        </template>
      </div>
    </div>
  </div>
</template>

<script setup>
import { onBeforeUnmount, onMounted, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Html5Qrcode } from 'html5-qrcode'
import { get, post } from '../api'
import { useAuth } from '../store'
import BarcodeBox from '../components/BarcodeBox.vue'

defineOptions({ name: 'MobileScan' })
const auth = useAuth()
const code = ref('')
const loading = ref(false)
const card = ref(null)
const quickWos = ref([])
const camOn = ref(false)
let scanner = null

async function toggleCam() {
  if (camOn.value) {
    await stopCam()
    return
  }
  camOn.value = true
  try {
    scanner = new Html5Qrcode('qr-reader')
    await scanner.start(
      { facingMode: 'environment' },
      { fps: 10, qrbox: { width: 220, height: 220 } },
      async (decodedText) => {
        code.value = decodedText
        await stopCam()
        await doScan()
      },
      () => {},
    )
  } catch (e) {
    camOn.value = false
    ElMessage.warning('无法打开摄像头（请确认 HTTPS 或授予相机权限），可直接使用扫码枪或手动输入')
  }
}

async function stopCam() {
  camOn.value = false
  if (scanner) {
    try { await scanner.stop() } catch {}
    try { scanner.clear() } catch {}
    scanner = null
  }
}

onBeforeUnmount(stopCam)

async function doScan() {
  if (!code.value.trim()) return
  loading.value = true
  try {
    card.value = await get('/platform/scan', { code: code.value.trim() })
  } finally {
    loading.value = false
  }
}

async function opAct(op, action) {
  let hours = op.std_hours
  if (action === 'complete') {
    const { value } = await ElMessageBox.prompt('输入实耗工时(h)', op.op_name, { inputValue: String(op.std_hours || 2) })
    hours = Number(value || 0)
  }
  await post(`/work-order-ops/${op.id}/report`, { action, done_qty: card.value.qty, actual_hours: hours, worker: auth.user?.name || '现场工位' })
  ElMessage.success(action === 'start' ? '已开工' : '已报工')
  await doScan()
}

onMounted(async () => {
  const res = await get('/work-orders', { status: 'PLANNED,STARTED', size: 6 })
  quickWos.value = res.items || []
  if (quickWos.value.length) {
    code.value = quickWos.value[0].wo_no
    await doScan()
  }
})
</script>

<style scoped>
.m-shell { max-width: 520px; margin: 0 auto; min-height: 100vh; background: #f2f4f7; display: flex; flex-direction: column; }
.m-top { background: #1e2a33; color: #fff; padding: 14px 16px; display: flex; justify-content: space-between; align-items: center; }
.m-top b { display: block; font-size: 16px; }
.m-top .sub { font-size: 11px; color: #9aa8b4; }
.m-body { padding: 12px; display: flex; flex-direction: column; gap: 12px; }
.m-card { background: #fff; border-radius: 6px; padding: 14px; box-shadow: 0 1px 3px rgba(0,0,0,.06); }
.m-chips { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 10px; }
.chip { font-size: 12px; background: #eef2f6; padding: 3px 8px; border-radius: 4px; cursor: pointer; font-family: var(--num); }
.m-title { display: flex; justify-content: space-between; align-items: center; margin-bottom: 10px; }
.m-title h3 { margin: 0; font-size: 16px; }
.m-kv { margin-top: 12px; display: grid; grid-template-columns: 1fr 1fr; gap: 8px; font-size: 13px; background: #f8fafc; padding: 10px; border-radius: 4px; }
.op-list { margin-top: 12px; display: flex; flex-direction: column; gap: 8px; }
.op-item { display: flex; justify-content: space-between; align-items: center; padding: 10px; border: 1px solid #e5e9ef; border-radius: 4px; }
.op-item.DONE { background: #f4fbf7; border-color: #c6e9d4; }
.qr-box { width: 100%; max-width: 340px; margin: 0 auto 10px; border-radius: 6px; overflow: hidden; }
</style>
