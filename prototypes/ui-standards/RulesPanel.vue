<script setup lang="ts">
const comparisons = [
  ['1 · 内容优先', '主机页信息、局部分组与操作争抢宽度', '全列保留；操作列固定右侧 168px，仅连接测试 + 更多。编辑、获取基础信息、分隔后的红色删除收入更多；删除仍确认。系统导航 220 / 64px，局部分组 200px 可收起；筛选在工具栏保留。只让表格横向滚动。'],
  ['2 · 页面一致性', '主机与分组的标题、计数与操作布局不统一', '相同标题区：20px 标题、次要计数、右侧唯一 primary 新增。查询在左、刷新在右。批量测试独立一行，至少选择 2 台可用；仅当前页选择，查找条件与翻页清空选择。分组页不加搜索和批量。'],
  ['3 · 空间节奏', '页面 padding 6px；模块间距 24px', '候选页面 padding 16px、模块间距 16px；panel padding 16px 维持。toolbar gap 8px、上下 16px。正文 14/22、辅助 12/20、标题 20/28 不变；default 32px / small 28px，默认表格行 40px，两行主机自然增高。原生 flex wrap，不新增移动断点。'],
  ['4 · 颜色层级', '多层选中或强语义边框容易争夺注意力', '保留全部品牌与语义色。系统导航浅蓝 + 左 3px 条；工作 tab 白底 + 细蓝下边线；局部分组中性浅底 + 加粗。状态文字 + 符号 + 淡底、无强边框。info 为状态而非链接。边框保留 #7D8898；hover 更深、focus 蓝色 2px，禁用和错误独立保留。'],
  ['5 · Element Plus 维护', '全局内部几何覆盖可能令 small/default 失效', '实际使用 Element Plus size 属性；仅用主题变量映射，业务类负责外部布局。不写 .el-* 内部几何强覆盖，不用 !important，不导入生产 main.css 全部规则。生产实施应复用已有 token；原型同名变量只是隔离快照。'],
]
</script>

<template>
  <section class="rules" aria-label="五项候选规则说明">
    <div class="rule-note"><strong>待用户确认 · 桌面评审候选</strong><p>本页不是正式规范定稿，也不代表生产功能。地址、名称及状态均为 mock；仅演示入口和本地数据变化，不执行连接、采集或真实 API。尺寸按钮改变容器实际宽度，属于桌面比较，非设备验收。</p></div>
    <table class="rules-table"><thead><tr><th scope="col">问题</th><th scope="col">旧 / 现状关注点</th><th scope="col">候选规则</th></tr></thead><tbody><tr v-for="row in comparisons" :key="row[0]"><th scope="row">{{ row[0] }}</th><td>{{ row[1] }}</td><td>{{ row[2] }}</td></tr></tbody></table>
    <section class="panel"><h2>变量候选与覆盖策略</h2><p><code>--ui-page-padding: 6px → 16px</code>；<code>--ui-module-gap: 24px → 16px</code>。其余品牌、文字、控件高度、面板内边距保持基线。<code>--el-component-size: 32px</code>、<code>--el-component-size-small: 28px</code>。表格使用公开 <code>cell-style</code> / <code>header-cell-style</code> 表达 40px 默认行候选。</p><p>来源：正式 UI 规范及 frontend/src/styles/main.css 已核实 token。Element Plus <a href="https://element-plus.org/zh-CN/guide/theming.html" target="_blank" rel="noreferrer">官方主题</a>与<a href="https://element-plus.org/zh-CN/component/config-provider.html" target="_blank" rel="noreferrer">全局配置</a>参考：在线文档 2.14.9，项目声明 ^2.14.7；不依赖新版专有 API。</p></section>
    <section class="panel"><h2>状态与控件图例 · 仅评审</h2><div class="legend"><span class="status-tag">○ 未测试</span><span class="status-tag info">◷ 测试中</span><span class="status-tag success">✓ 通过</span><span class="status-tag warning">! 待核对</span><span class="status-tag danger">× 未通过</span></div><div class="toolbar"><ElButton size="default">default · 32px</ElButton><ElButton size="small" class="prototype-small">small · 28px</ElButton><ElButton disabled>禁用</ElButton><ElButton type="primary">主操作样例</ElButton><ElButton type="danger" plain>危险样例</ElButton></div><p class="secondary">按钮为尺寸 / 视觉样例，无业务动作。Tab 可检查 focus；hover 边框加深；错误反馈在本地表单空名称提交时查看。info 状态不提供点击入口。</p></section>
    <section class="panel"><h2>品牌与静态对比度</h2><p>主色 #285FA8、深顶栏 #252B34、画布 #F3F4F6、白面板保持。静态 sRGB 核算：白 / 主蓝 6.38，正文 / 白 13.48，次要 / 白 6.09，辅助 / 白 4.81，信息 / 浅底 5.89，成功 5.13，警告 5.25，危险 5.26，控件边框 / 白 3.59。保留 palette，通过层级解决竞争；#697381 辅助字仅白底达 4.81，灰画布降至 4.37、muted 底 4.17；这些底上的普通小字使用 #596371（灰底 5.53）。这些比值不代表键盘或设备体验已验收。</p></section>
  </section>
</template>
