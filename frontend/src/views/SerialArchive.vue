<template>
  <div class="page">
    <div class="page-head">
      <div><h1>一机一档（整机 SN 数字履历与批次召回追溯）</h1><p>整机完工自动生成唯一出厂铭牌序列号（SN），永久冻结其使用的原料批次、供应商、自制工单与受控图纸版本，支持正向查履历与反向查问题批次召回。</p></div>
      <div class="toolbar">
        <el-input v-model="kw" placeholder="搜索出厂SN / 订单号 / 客户" clearable style="width: 220px" @change="load" />
        <el-input v-model="lotKw" placeholder="反向召回：输入原料批次号或物料编码" clearable style="width: 250px" @change="load" />
        <el-button type="primary" @click="load">查询追溯</el-button>
      </div>
    </div>

    <div class="split">
      <div class="panel">
        <el-table :data="list" size="small" highlight-current-row @current-change="pick">
          <el-table-column prop="sn_code" label="出厂铭牌 SN" width="190"><template #default="{ row }"><span class="no">{{ row.sn_code }}</span></template></el-table-column>
          <el-table-column prop="product" label="整机机型" min-width="180" />
          <el-table-column prop="customer" label="客户" width="140" />
          <el-table-column prop="manufactured_date" label="出厂日期" width="100" />
          <el-table-column prop="lot_count" label="追溯批次" width="76" align="right" />
        </el-table>
      </div>

      <div class="panel" v-if="cur">
        <div class="dh">
          <div>
            <h2 style="margin:0">{{ cur.sn_code }} — 出厂数字履历档案</h2>
            <p class="muted small">订单：<span class="no">{{ cur.order_no }}</span>　客户：<b>{{ cur.customer }}</b>　质保期至：{{ cur.warranty_until }}</p>
          </div>
          <BarcodeBox :value="`BC:SN:${cur.id}:${cur.sn_code}`" :label="cur.product" :size="64" />
        </div>

        <h3>1. 关键零部件与原料批次谱系（正向/反向批次追溯）</h3>
        <el-table :data="cur.genealogy.lots || []" size="small">
          <el-table-column prop="code" label="物料编码" width="130" />
          <el-table-column prop="name" label="物料名称" min-width="160" />
          <el-table-column prop="drawing_no" label="图号" width="140" />
          <el-table-column prop="lot_no" label="实领批次号" width="130"><template #default="{ row }"><span class="no">{{ row.lot_no }}</span></template></el-table-column>
          <el-table-column prop="qty" label="装配数量" width="90" align="right" />
          <el-table-column prop="supplier" label="供货商/来源" min-width="140" />
        </el-table>

        <h3 style="margin-top: 16px">2. 出厂冻结的受控图纸版本快照（售后备件防错依据）</h3>
        <el-table :data="cur.genealogy.drawings || []" size="small">
          <el-table-column prop="drawing_no" label="受控图号" width="160" />
          <el-table-column prop="material" label="对应部件" min-width="180" />
          <el-table-column prop="version" label="出厂绑定版本" width="110"><template #default="{ row }"><el-tag size="small" type="success">{{ row.version }} 版</el-tag></template></el-table-column>
        </el-table>
      </div>
      <div class="panel muted" v-else>点击左侧整机序列号查看完整数字履历档案</div>
    </div>
  </div>
</template>

<script setup>
import { onMounted, ref } from 'vue'
import { get } from '../api'
import BarcodeBox from '../components/BarcodeBox.vue'

defineOptions({ name: 'SerialArchive' })
const kw = ref('')
const lotKw = ref('')
const list = ref([])
const cur = ref(null)

async function load() {
  list.value = await get('/platform/serials', { keyword: kw.value, lot_no: lotKw.value })
  if (list.value.length && !cur.value) cur.value = list.value[0]
}
function pick(row) {
  if (row) cur.value = row
}
onMounted(load)
</script>

<style scoped>
.split { display: grid; grid-template-columns: 1fr 1.3fr; gap: 16px; align-items: start; }
@media (max-width: 1100px) { .split { grid-template-columns: 1fr; } }
.split .panel + .panel { margin-top: 0; }
.dh { display: flex; justify-content: space-between; align-items: center; margin-bottom: 14px; flex-wrap: wrap; gap: 10px; }
h3 { font-size: 14px; margin: 10px 0 6px; }
</style>
