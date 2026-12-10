<script setup>
import { reactive } from 'vue';
import { store as s, act, addText, uploadFiles, createCourse, saveSkill } from '../store';
const form = reactive({ title: '', content: '', name: '', term: '', chapter_count: 12, system_prompt: '', granularity: 'standard', source_policy: 'timestamp_and_page' });
const selected = reactive({ files: [] });
function submit() {
  if (s.modal.type === 'text') return act(() => addText({ name: form.title, content: form.content, tag: '学生输入' }));
  if (s.modal.type === 'course') return act(() => createCourse({ name: form.name, term: form.term, chapter_count: Number(form.chapter_count) }));
  if (s.modal.type === 'skill') return act(() => saveSkill(s.modal.skill.name, { system_prompt: form.system_prompt, granularity: form.granularity, source_policy: form.source_policy }));
  if (s.modal.type === 'upload') return act(() => uploadFiles(selected.files));
}
if (s.modal.type === 'skill') Object.assign(form, s.modal.skill.config || {});
</script>
<template><div class="modal-backdrop" @click.self="s.modal = null"><section class="modal" role="dialog" aria-modal="true">
  <header class="modal-header"><h2>{{ s.modal.type === 'text' ? '粘贴课堂文本' : s.modal.type === 'upload' ? '添加课堂资料' : s.modal.type === 'course' ? '新建课程' : s.modal.type === 'skill' ? `${s.modal.skill.label} · 配置` : `${s.modal.name} · 完整转写` }}</h2><button class="close-button" aria-label="关闭" @click="s.modal = null">×</button></header>
  <form class="modal-body" @submit.prevent="submit">
    <template v-if="s.modal.type === 'text'"><div class="field"><label for="textTitle">内容标题</label><input id="textTitle" v-model="form.title" placeholder="例如：第 04 讲课堂补充"></div><div class="field"><label for="textContent">课堂内容</label><textarea id="textContent" v-model="form.content" required placeholder="粘贴课堂板书、教材摘录或自己的速记…"></textarea></div></template>
    <template v-else-if="s.modal.type === 'upload'"><div class="drop-zone"><strong>选择课堂录音、课件或教材</strong><small>支持 MP3、WAV、PDF、PPTX、DOCX、TXT</small><input type="file" multiple accept=".mp3,.wav,.m4a,.pdf,.pptx,.docx,.txt,.md,.csv" @change="selected.files = [...$event.target.files]"></div><small v-if="selected.files.length">已选择 {{ selected.files.map(file => file.name).join('、') }}</small></template>
    <template v-else-if="s.modal.type === 'course'"><div class="field"><label>课程名称</label><input v-model="form.name" required maxlength="120"></div><div class="field"><label>学期</label><input v-model="form.term" maxlength="60"></div><div class="field"><label>章节数</label><input v-model="form.chapter_count" type="number" min="1" max="100"></div></template>
    <template v-else-if="s.modal.type === 'skill'"><div class="field"><label>系统提示词</label><textarea v-model="form.system_prompt"></textarea></div><div class="field"><label>输出粒度</label><select v-model="form.granularity"><option value="standard">标准详尽</option><option value="quick">快速复习</option><option value="deep">深度讲解</option></select></div><div class="field"><label>来源引用策略</label><select v-model="form.source_policy"><option value="timestamp_and_page">录音时间戳 + 课件页码</option><option value="page_only">只引用课件页码</option></select></div></template>
    <pre v-else-if="s.modal.type === 'transcript'" class="transcript-output">{{ s.modal.content }}</pre>
    <div class="modal-footer"><button type="button" class="secondary-button" @click="s.modal = null">取消</button><button v-if="s.modal.type !== 'transcript'" type="submit" class="primary-button" :data-confirm-text="s.modal.type === 'text' ? '' : null" :disabled="s.modal.type === 'upload' && !selected.files.length">{{ s.modal.type === 'text' ? '保存文本' : s.modal.type === 'upload' ? '上传并解析' : s.modal.type === 'course' ? '创建课程' : '保存配置' }}</button></div>
  </form>
</section></div></template>
