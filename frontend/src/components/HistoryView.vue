<script setup>
import { act, openTask, clearHistory } from '../store';
defineProps({ items: { type: Array, default: () => [] } });
</script>
<template><section class="page-heading"><div><h1>生成记录</h1><p>查看课程学习成果和 Agent 执行状态。</p></div><button class="secondary-button" data-action="clear-history" @click="act(clearHistory)">清空记录</button></section><article class="panel"><div class="history-list"><div v-for="item in items" :key="item.id" class="history-row"><div class="activity-icon blue">▤</div><div><strong>{{ item.title }}</strong><small>{{ item.status }}</small></div><span class="history-kind">{{ item.kind }}</span><span class="history-date">{{ item.date }}</span><button class="text-button" @click="act(() => openTask(item.id))">查看 →</button></div><div v-if="!items.length" class="empty-state">还没有生成记录。</div></div></article></template>
