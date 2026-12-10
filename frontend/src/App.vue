<script setup>
import { onMounted, ref, computed } from 'vue';
import { store as s, views, initialize, act, bootstrap, navigate, listCourses, switchCourse, logout, chat } from './store';
import AuthView from './components/AuthView.vue';
import WorkspaceView from './components/WorkspaceView.vue';
import MaterialsView from './components/MaterialsView.vue';
import OutputView from './components/OutputView.vue';
import SettingsView from './components/SettingsView.vue';
import PortalView from './components/PortalView.vue';
import ModalHost from './components/ModalHost.vue';
import HistoryView from './components/HistoryView.vue';
import SkillsView from './components/SkillsView.vue';
import FavoritesView from './components/FavoritesView.vue';
import { formatMathText } from './mathText.mjs';
const message = ref('');
const nav = [['overview', '◈', '总览'], ['materials', '▧', '课堂资料'], ['skills', '✦', 'Agent Skills'],
  ['history', '◷', '生成记录'], ['homework', '▤', '课后习题'], ['classroom', '♙', '班级成员'], ['favorites', '♡', '我的收藏'], ['settings', '⚙', '设置']];
const visibleNav = computed(() => nav.filter(([id]) => id !== 'classroom' || s.user?.role === 'admin'));
onMounted(initialize);
function sendMessage() { const text = message.value; message.value = ''; act(() => chat(text)); }
</script>

<template>
  <div v-if="s.loading && !s.user" class="empty-state" role="status">正在恢复账号…</div>
  <AuthView v-else-if="!s.user" />
  <div v-else class="app-shell" @click="s.courseMenu = false">
    <aside class="sidebar" aria-label="主导航">
      <div class="brand"><div class="brand-mark">课</div><div><div class="brand-name">课序</div><div class="brand-subtitle">Agent learning studio</div></div></div>
      <div class="workspace-switcher" @click.stop>
        <span class="eyebrow">当前工作区</span>
        <button id="workspaceButton" class="workspace-button" type="button" :disabled="s.generating || s.loading" :aria-expanded="s.courseMenu" @click="act(listCourses)">
          <span class="workspace-icon">课</span><span class="workspace-copy"><strong>{{ s.course?.name || '加载中' }}</strong><small>{{ s.course?.term }} · {{ s.course?.chapter_count || 0 }} 个章节</small></span><span>⌄</span>
        </button>
        <div v-if="s.courseMenu" class="course-menu" id="courseMenu">
          <div class="course-menu-header">我的课程</div>
          <button v-for="course in s.courses" :key="course.id" class="course-option" :class="{ active: course.id === s.course?.id }" :data-course-id="course.id" @click="act(() => switchCourse(course.id))"><span class="course-option-copy"><strong>{{ course.name }}</strong><small>{{ course.term }}</small></span></button>
          <button v-if="['teacher', 'admin'].includes(s.user.role)" class="course-create" data-create-course @click="s.courseMenu = false; s.modal = { type: 'course' }">＋ 新建课程</button>
        </div>
      </div>
      <nav class="nav-group"><span class="eyebrow nav-label">学习空间</span>
        <button v-for="[id, icon, label] in visibleNav" :key="id" type="button" class="nav-item" :class="{ active: s.view === id }" :data-view="id" @click="navigate(id)"><span class="nav-icon">{{ icon }}</span>{{ label }}<span v-if="id === 'materials'" class="nav-count">{{ s.materials.length }}</span></button>
      </nav>
      <div class="sidebar-footer"><button id="userChip" class="user-chip" type="button" title="退出登录" @click="act(logout)"><div class="avatar">{{ (s.user.display_name || s.user.username).slice(0, 1) }}</div><div><strong id="userDisplayName">{{ s.user.display_name || s.user.username }}</strong><small>{{ s.user.email }}</small></div><span class="more">⇥</span></button></div>
    </aside>
    <main class="main-content">
      <header class="topbar"><div class="breadcrumb"><span>我的课程</span><span>/</span><strong id="pageTitle">{{ views[s.view] }}</strong></div><span id="backendStatus" class="backend-status" :class="s.online ? 'online' : 'offline'"><i></i><span>{{ s.loading ? '正在读取课程' : s.online ? '后端已连接' : '后端未连接' }}</span></span></header>
      <div v-if="s.error" class="error-banner" role="alert">{{ s.error }} <button class="text-button" @click="act(bootstrap)">重试连接</button></div>
      <div id="viewRoot" class="view-root" data-vue-view="workspace">
        <MaterialsView v-if="s.view === 'materials'" />
        <OutputView v-else-if="s.view === 'output'" />
        <SettingsView v-else-if="s.view === 'settings'" />
        <HistoryView v-else-if="s.view === 'history'" :items="s.history" />
        <SkillsView v-else-if="s.view === 'skills'" :items="s.skills" />
        <FavoritesView v-else-if="s.view === 'favorites'" />
        <PortalView v-else-if="['homework', 'classroom'].includes(s.view)" :key="`${s.course?.id}-${s.view}`" />
        <WorkspaceView v-else :key="s.view" />
      </div>
    </main>
    <button id="assistantLauncher" class="assistant-launcher" type="button" :aria-expanded="s.assistantOpen" @click="s.assistantOpen = !s.assistantOpen">✦ 智能助手</button>
    <section v-if="s.assistantOpen" id="assistantPanel" class="assistant-panel" aria-label="课序智能助手">
      <header class="assistant-header"><div><strong>课序智能助手</strong><small>学习答疑 · Agent 产品设计</small></div><button id="assistantClose" type="button" aria-label="关闭助手" @click="s.assistantOpen = false">×</button></header>
      <div id="assistantMessages" class="assistant-messages" aria-live="polite"><p v-if="!s.assistantMessages.length">你好！我是“课序”的智能学习与产品设计助手。</p><div v-for="(item, index) in s.assistantMessages" :key="index" class="assistant-bubble" :class="item.role">{{ formatMathText(item.content) }}</div><div v-if="s.assistantBusy" class="assistant-bubble">正在思考…</div></div>
      <form id="assistantForm" class="assistant-form" @submit.prevent="sendMessage"><textarea id="assistantInput" v-model="message" rows="2" maxlength="3000" aria-label="输入消息" @keydown.enter.exact.prevent="sendMessage"></textarea><button id="assistantSend" :disabled="s.assistantBusy || !message.trim()">发送</button></form>
      <p class="assistant-footnote">可结合当前课程资料和学习记录分析；使用当前账号模型，只读取数据，不会修改课程数据。</p>
    </section>
    <ModalHost v-if="s.modal" :key="s.modal.type" />
  </div>
  <div id="toast" class="toast" :class="{ show: s.toast }" role="status">{{ s.toast }}</div>
</template>
