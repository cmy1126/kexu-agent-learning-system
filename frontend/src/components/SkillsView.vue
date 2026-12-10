<script setup>
import { act, editSkill } from '../store';
defineProps({ items: { type: Array, default: () => [] } });
</script>
<template><section class="page-heading"><div><h1>Agent Skills</h1><p>按需查看和配置课程学习能力。</p></div></section><div class="skills-layout"><article class="panel"><table class="skills-table"><thead><tr><th>技能</th><th>状态</th><th>操作</th></tr></thead><tbody><tr v-for="skill in items" :key="skill.name"><td><div class="skill-name-cell"><span class="skill-badge blue">✦</span><div><strong>{{ skill.label }}</strong><small>{{ skill.name }}</small></div></div></td><td><span class="table-pill ready">{{ skill.status || '就绪' }}</span></td><td><button class="text-button" data-action="show-skill-spec" @click="act(() => editSkill(skill))">查看配置</button></td></tr></tbody></table></article><article class="panel skill-detail"><h3>Skill 调度策略</h3><p>Agent 根据依赖顺序执行资料解析、知识提取和质量检查。</p></article></div></template>
