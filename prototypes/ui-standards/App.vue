<script setup lang="ts">
import { computed, nextTick, reactive, ref, watch } from 'vue'
import type { TableInstance } from 'element-plus'
import RulesPanel from './RulesPanel.vue'

type Host = { id:number; name:string; address:string; group:string; login:string; jump:string; updated:string; status:number }
type Group = { id:number; name:string; remark:string }
const initialGroups:Group[] = [{id:1,name:'生产环境',remark:'生产业务主机'},{id:2,name:'预发布环境',remark:'发布前验证'},{id:3,name:'开发环境',remark:'日常开发与联调'},{id:4,name:'待归档',remark:'空分组示例'}]
const initialHosts:Host[] = Array.from({length:14},(_,i)=>({id:i+1,name:['app-prod-01','app-prod-02','db-primary','cache-prod','gateway-prod','worker-prod','staging-app','staging-db','dev-app','dev-db','dev-worker','dev-tools','app-prod-03','staging-worker'][i],address:`10.24.${Math.floor(i/6)+1}.${11+i}`,group:initialGroups[Math.floor(i/6)%3].name,login:i%2?'ops · SSH 密钥':'root · 密码',jump:i%3?'生产跳板机':'直接访问',updated:'2026-11-30 14:32',status:i%5}))
const statuses = [{text:'未测试',symbol:'○',tone:''},{text:'测试中',symbol:'◷',tone:'info'},{text:'通过',symbol:'✓',tone:'success'},{text:'待核对',symbol:'!',tone:'warning'},{text:'未通过',symbol:'×',tone:'danger'}]
const hosts = ref(initialHosts.map(h=>({...h})))
const groups = ref(initialGroups.map(g=>({...g})))
const tab = ref('hosts')
const width = ref('1280')
const navCollapsed = ref(false)
const groupCollapsed = ref(false)
const collapseGroupButton = ref<{ $el:HTMLButtonElement }>()
const expandGroupButton = ref<{ $el:HTMLButtonElement }>()
async function toggleGroups(){
  groupCollapsed.value=!groupCollapsed.value
  await nextTick()
  ;(groupCollapsed.value?expandGroupButton:collapseGroupButton).value?.$el.focus()
}
const query = ref('')
const group = ref('')
const page = ref(1)
const mode = ref('normal')
const statusSample = ref(-1)
const table = ref<TableInstance>()
const selected = ref<Host[]>([])
const filtered = computed(()=>hosts.value.filter(h=>(!group.value || h.group===group.value) && `${h.name} ${h.address}`.toLowerCase().includes(query.value.trim().toLowerCase())))
const visible = computed(()=>filtered.value.slice((page.value-1)*6,page.value*6))
const normal = computed(()=>mode.value==='normal')
const recordCount = computed(()=>tab.value==='hosts'?filtered.value.length:groups.value.length)
function clearSelection(){ selected.value=[]; table.value?.clearSelection() }
watch([query,group],()=>{page.value=1;clearSelection()},{flush:'sync'})
watch([page,mode,tab],clearSelection,{flush:'sync'})
function refresh(){hosts.value=initialHosts.map(h=>({...h}));groups.value=initialGroups.map(g=>({...g}));query.value='';group.value='';mode.value='normal';page.value=1;clearSelection()}
const operation = ref('')
const operationOpen = ref(false)
function explain(action:string){operation.value=action;operationOpen.value=true}
const formOpen = ref(false)
const editingId = ref<number|null>(null)
const formKind = ref('hosts')
const form = reactive({name:'',address:'',group:'',remark:''})
const nameInput = ref<{focus:()=>void}>()
const addressInput = ref<{focus:()=>void}>()
const groupInput = ref<{focus:()=>void}>()
const formError = ref('')
const errorField = ref('')
function invalid(field:'name'|'address'|'group',message:string){
  errorField.value=field;formError.value=message
  ;({name:nameInput,address:addressInput,group:groupInput}[field])?.value?.focus()
}
function openForm(row?:Host|Group){
  formKind.value=tab.value;editingId.value=row?.id??null
  Object.assign(form,{name:row?.name??'',address:row && 'address' in row?row.address:'',group:row && 'group' in row?row.group:groups.value[0]?.name??'',remark:row && 'remark' in row?row.remark:''})
  formError.value='';errorField.value='';formOpen.value=true
}
function save(){
  const name=form.name.trim()
  if(!name){invalid('name','请输入名称。');return}
  if(formKind.value==='groups' && groups.value.some(g=>g.name===name && g.id!==editingId.value)){invalid('name','分组名称不能重复。');return}
  if(formKind.value==='hosts' && !form.address.trim()){invalid('address','请填写演示地址。');return}
  if(formKind.value==='hosts' && !groups.value.some(g=>g.name===form.group)){invalid('group','请选择分组。');return}
  if(formKind.value==='hosts'){
    if(editingId.value!==null) hosts.value=hosts.value.map(h=>h.id===editingId.value?{...h,name,address:form.address.trim(),group:form.group}:h)
    else hosts.value.push({id:Math.max(0,...hosts.value.map(h=>h.id))+1,name,address:form.address.trim(),group:form.group,login:'ops · SSH 密钥',jump:'直接访问',updated:'本地演示',status:0})
  }else{
    const oldName=groups.value.find(g=>g.id===editingId.value)?.name
    if(editingId.value!==null){groups.value=groups.value.map(g=>g.id===editingId.value?{...g,name,remark:form.remark}:g);hosts.value=hosts.value.map(h=>h.group===oldName?{...h,group:name}:h);if(group.value===oldName)group.value=name}
    else groups.value.push({id:Math.max(0,...groups.value.map(g=>g.id))+1,name,remark:form.remark})
  }
  clearSelection();formOpen.value=false
}
const deleteTarget = ref<Host|Group|null>(null)
const deleteKind = ref('hosts')
function askDelete(row:Host|Group){deleteKind.value=tab.value;deleteTarget.value=row}
function remove(){
  if(!deleteTarget.value)return
  if(deleteKind.value==='hosts') hosts.value=hosts.value.filter(h=>h.id!==deleteTarget.value!.id)
  else {
    if(group.value===deleteTarget.value.name)group.value=''
    groups.value=groups.value.filter(g=>g.id!==deleteTarget.value!.id)
  }
  deleteTarget.value=null;page.value=Math.max(1,Math.min(page.value,Math.ceil(filtered.value.length/6)));clearSelection()
}
function menu(command:string,row:Host){if(command==='edit')openForm(row);if(command==='info')explain(`获取基础信息 · ${row.name}`);if(command==='delete')askDelete(row)}
const cellStyle = {height:'40px',padding:'6px 0'}
const headerStyle = {height:'40px',padding:'6px 0',background:'var(--ui-surface-muted)',color:'var(--ui-text-secondary)'}
</script>

<template>
  <a class="skip-link" href="#page-content">跳到页面内容</a>
  <header class="review-bar">
    <div class="review-title"><strong>UI 候选规范评审 · 待确认</strong><p class="secondary">独立本地原型 · 仅桌面评审，非设备验收 / 生产功能</p></div>
    <div class="review-control"><span>实际宽度</span><ElRadioGroup v-model="width" aria-label="预览实际宽度"><ElRadioButton value="1280">1280</ElRadioButton><ElRadioButton value="1440">1440</ElRadioButton><ElRadioButton value="auto">自适应</ElRadioButton></ElRadioGroup></div>
    <div class="review-control"><label for="review-state">页面状态</label><ElSelect id="review-state" v-model="mode" style="width:130px" aria-label="评审页面状态"><ElOption label="正常" value="normal"/><ElOption label="加载演示" value="loading"/><ElOption label="无记录演示" value="empty"/><ElOption label="无匹配演示" value="nomatch"/><ElOption label="失败演示" value="error"/></ElSelect></div>
    <div class="review-control"><label for="review-status">状态样例</label><ElSelect id="review-status" v-model="statusSample" style="width:130px" aria-label="主机状态评审样例"><ElOption label="混合样例" :value="-1"/><ElOption v-for="(s,i) in statuses" :key="s.text" :label="s.text" :value="i"/></ElSelect></div>
  </header>
  <div class="preview-scroll"><div class="preview" :style="{width:width==='auto'?'100%':`${width}px`}">
    <header class="topbar"><span class="brand">autops <small>运维控制台</small></span><span class="secondary" style="color:var(--ui-header-text)">隔离演示 · 未连接服务</span></header>
    <div class="console">
      <aside class="sidebar" :class="{collapsed:navCollapsed}" aria-label="系统导航">
        <ElButton size="small" class="prototype-small" :aria-label="navCollapsed?'展开系统导航':'折叠系统导航'" :aria-expanded="!navCollapsed" @click="navCollapsed=!navCollapsed">{{navCollapsed?'☰':'☰ 收起导航'}}</ElButton>
        <p v-if="!navCollapsed" class="nav-label">资产管理</p>
        <button class="nav-button" :class="{active:tab==='hosts'}" :aria-current="tab==='hosts'?'page':undefined" aria-label="主机管理" @click="tab='hosts'">{{navCollapsed?'主机':'▤　主机管理'}}</button>
        <button class="nav-button" :class="{active:tab==='groups'}" :aria-current="tab==='groups'?'page':undefined" aria-label="分组管理" @click="tab='groups'">{{navCollapsed?'分组':'▦　分组管理'}}</button>
      </aside>
      <div class="workspace">
        <nav class="worktabs" aria-label="工作页面"><button v-for="t in [{id:'hosts',name:'主机管理'},{id:'groups',name:'分组管理'},{id:'rules',name:'规则说明 · 待确认'}]" :key="t.id" class="worktab" :class="{active:tab===t.id}" :aria-current="tab===t.id?'page':undefined" @click="tab=t.id">{{t.name}}</button></nav>
        <main id="page-content" class="page" tabindex="-1" :class="{'rules-page':tab==='rules'}">
          <template v-if="tab!=='rules'">
            <div class="page-heading"><div class="title-line"><h1>{{tab==='hosts'?'主机管理':'分组管理'}}</h1><span v-if="normal" class="secondary">{{recordCount}} {{tab==='hosts'?'台':'个'}} · 本地示例</span></div><ElButton type="primary" :disabled="!normal || (tab==='hosts'&&!groups.length)" @click="openForm()">{{tab==='hosts'?'新增主机':'新增分组'}}</ElButton></div>
            <div class="asset-layout">
              <aside v-if="tab==='hosts'" v-show="!groupCollapsed" id="group-panel" class="group-panel" aria-label="局部分组筛选"><div class="page-heading"><h2>分组</h2><ElButton size="small" class="prototype-small" ref="collapseGroupButton" aria-label="收起分组面板" :aria-expanded="true" aria-controls="group-panel" @click="toggleGroups">收起</ElButton></div><button class="group-item" :class="{active:!group}" :aria-pressed="!group" @click="group=''">全部主机</button><button v-for="g in groups" :key="g.id" class="group-item" :class="{active:group===g.name}" :aria-pressed="group===g.name" @click="group=g.name">{{g.name}}</button></aside>
              <section class="panel list-panel" :aria-label="tab==='hosts'?'主机列表':'分组列表'">
                <div class="toolbar"><div v-if="tab==='hosts'" class="toolbar-left"><ElButton v-if="groupCollapsed" ref="expandGroupButton" aria-label="展开分组面板" :aria-expanded="false" aria-controls="group-panel" @click="toggleGroups">展开分组</ElButton><ElInput v-model="query" class="search-control" aria-label="按主机名或地址搜索" placeholder="搜索主机名 / 地址" clearable :disabled="!normal"/><ElSelect v-model="group" class="group-control" placeholder="全部主机" aria-label="分组筛选" :disabled="!normal"><ElOption label="全部主机" value=""/><ElOption v-for="g in groups" :key="g.id" :label="g.name" :value="g.name"/></ElSelect></div><div v-else class="toolbar-left secondary">分组用于组织主机</div><ElButton title="恢复本地演示数据，不执行真实刷新" @click="refresh">刷新</ElButton></div>
                <p class="secondary">{{mode==='normal'?'本地演示数据；刷新恢复初始示例并清空筛选。':`评审状态演示：${{loading:'加载',empty:'无记录',nomatch:'无匹配',error:'失败'}[mode]}`}}</p>
                <div v-if="tab==='hosts'" class="batchbar"><ElButton :disabled="!normal || selected.length<2" @click="explain(`批量连接测试 · 已选 ${selected.length} 台`)">批量连接测试</ElButton><template v-if="selected.length"><span class="secondary">已选 {{selected.length}} 台（仅当前页）</span><ElButton link type="primary" @click="clearSelection">取消选择</ElButton></template><span v-else class="secondary">选择当前页至少 2 台后可用</span></div>
                <div v-if="mode==='error'" class="state-box" role="alert"><p>当前服务异常，请稍后再试/联系管理员或开发者</p></div>
                <div v-else-if="mode==='loading'" class="state-box" role="status" aria-busy="true"><ElSkeleton :rows="5" animated/><p>加载中 · 仅状态演示</p></div>
                <div v-else-if="mode==='empty'||mode==='nomatch'" class="state-box"><ElEmpty :description="mode==='empty'?'暂无记录 · 演示':'无匹配记录 · 演示'"/></div>
                <div v-else class="table-region">
                  <ElTable v-if="tab==='hosts'" ref="table" :data="visible" :empty-text="query.trim()||group?'无匹配记录':'暂无记录'" row-key="id" height="100%" :cell-style="cellStyle" :header-cell-style="headerStyle" @selection-change="selected=$event"><ElTableColumn type="selection" width="44"/><ElTableColumn label="主机识别" min-width="190"><template #default="{row}"><strong>{{row.name}}</strong><div class="secondary">{{row.address}}</div></template></ElTableColumn><ElTableColumn prop="group" label="分组" min-width="115"/><ElTableColumn prop="login" label="登录" min-width="145"/><ElTableColumn prop="jump" label="跳板机" min-width="125"/><ElTableColumn prop="updated" label="更新时间" min-width="155"/><ElTableColumn label="状态" min-width="110"><template #default="{row}"><span class="status-tag" :class="statuses[statusSample<0?row.status:statusSample].tone">{{statuses[statusSample<0?row.status:statusSample].symbol}} {{statuses[statusSample<0?row.status:statusSample].text}}</span></template></ElTableColumn><ElTableColumn label="操作" width="168" fixed="right"><template #default="{row}"><div class="row-actions"><ElButton size="small" class="prototype-small" link type="primary" @click="explain(`连接测试 · ${row.name}`)">连接测试</ElButton><ElDropdown trigger="click" @command="menu($event,row)"><ElButton size="small" class="prototype-small" aria-label="更多主机操作">更多 ▾</ElButton><template #dropdown><ElDropdownMenu><ElDropdownItem command="edit">编辑</ElDropdownItem><ElDropdownItem command="info">获取基础信息</ElDropdownItem><ElDropdownItem command="delete" divided class="danger-menu">删除</ElDropdownItem></ElDropdownMenu></template></ElDropdown></div></template></ElTableColumn></ElTable>
                  <ElTable v-else :data="groups" height="100%" :cell-style="cellStyle" :header-cell-style="headerStyle"><ElTableColumn prop="name" label="分组名称" min-width="180"/><ElTableColumn label="主机数量" width="120"><template #default="{row}">{{hosts.filter(h=>h.group===row.name).length}}</template></ElTableColumn><ElTableColumn prop="remark" label="备注" min-width="220"/><ElTableColumn label="操作" width="168" fixed="right"><template #default="{row}"><ElButton link size="small" class="prototype-small" type="primary" @click="openForm(row)">编辑</ElButton><ElButton link size="small" class="prototype-small" type="danger" :disabled="hosts.some(h=>h.group===row.name)" :title="hosts.some(h=>h.group===row.name)?'请先移动或删除组内主机':undefined" @click="askDelete(row)">删除</ElButton></template></ElTableColumn></ElTable>
                </div>
                <footer v-if="normal" class="pagination"><span class="secondary">共 {{recordCount}} {{tab==='hosts'?'台':'个'}}{{tab==='hosts'?' · 每页 6 台':''}}</span><ElPagination v-if="tab==='hosts'" v-model:current-page="page" :page-size="6" :total="filtered.length" layout="prev, pager, next"/></footer>
              </section>
            </div>
          </template>
          <RulesPanel v-else/>
        </main>
      </div>
    </div>
  </div></div>
  <ElDialog v-model="operationOpen" :title="operation" width="440px"><p>仅演示操作入口，不执行连接/采集。</p><p class="secondary">不调用真实 API，不改变测试结果；状态样例请使用评审条。</p><template #footer><ElButton @click="operationOpen=false">关闭</ElButton></template></ElDialog>
  <ElDialog v-model="formOpen" :title="`${editingId===null?'新增':'编辑'}${formKind==='hosts'?'主机':'分组'} · 本地演示`" width="480px" :close-on-click-modal="false"><p class="secondary">简化 mock 表单，非完整业务流程；保存只修改内存，刷新恢复。</p><form class="form-fields" @submit.prevent="save"><div class="field"><label for="demo-name">名称 *</label><ElInput id="demo-name" ref="nameInput" v-model="form.name" maxlength="100" :aria-invalid="errorField==='name'&&!!formError" :aria-describedby="errorField==='name'&&formError?'demo-error':undefined" @input="formError=''"/></div><template v-if="formKind==='hosts'"><div class="field"><label for="demo-address">演示地址 *</label><ElInput id="demo-address" ref="addressInput" v-model="form.address" maxlength="100" :aria-invalid="errorField==='address'&&!!formError" :aria-describedby="errorField==='address'&&formError?'demo-error':undefined" @input="formError=''"/></div><div class="field"><label for="demo-group">分组 *</label><ElSelect id="demo-group" ref="groupInput" v-model="form.group" :aria-invalid="errorField==='group'&&!!formError" :aria-describedby="errorField==='group'&&formError?'demo-error':undefined" @change="formError=''"><ElOption v-for="g in groups" :key="g.id" :label="g.name" :value="g.name"/></ElSelect></div></template><div v-else class="field"><label for="demo-remark">备注</label><ElInput id="demo-remark" v-model="form.remark" type="textarea" :rows="3" maxlength="200"/></div><p v-if="formError" id="demo-error" class="field-error" role="alert">{{formError}}</p><div class="dialog-actions"><ElButton @click="formOpen=false">取消</ElButton><ElButton type="primary" native-type="submit">保存本地示例</ElButton></div></form></ElDialog>
  <ElDialog :model-value="deleteTarget!==null" title="删除本地示例" width="440px" @update:model-value="!$event && (deleteTarget=null)"><p>确定删除“{{deleteTarget?.name}}”吗？本次本地删除不可撤销，刷新可恢复初始演示数据。</p><template #footer><ElButton @click="deleteTarget=null">取消</ElButton><ElButton type="danger" @click="remove">删除</ElButton></template></ElDialog>
</template>
