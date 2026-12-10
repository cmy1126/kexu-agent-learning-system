<script setup>
import { reactive, ref } from 'vue';
import { store, authenticate } from '../store';
const mode = ref('login'); const busy = ref(false); const error = ref('');
const form = reactive({ identifier: '', username: '', email: '', display_name: '', password: '' });
async function submit() {
  busy.value = true; error.value = '';
  try {
    await authenticate(mode.value, mode.value === 'login'
      ? { identifier: form.identifier.trim(), password: form.password }
      : { username: form.username.trim(), email: form.email.trim(), display_name: form.display_name.trim(), password: form.password });
    form.password = '';
  } catch (failure) { error.value = failure.message; }
  finally { busy.value = false; }
}
</script>
<template>
  <div id="authRoot" class="auth-backdrop">
    <section class="auth-brand-panel"><div class="auth-brand"><div class="brand-mark">课</div><div><strong>课序</strong><small>Agent learning studio</small></div></div><div class="auth-message"><span class="eyebrow">FOCUS YOUR LEARNING</span><h1>让每一次课堂记录，都成为下一次进步。</h1><p>上传录音、课件或教材内容，交给 Agent Skill 整理成清晰、可复习的学习成果。</p></div><div class="auth-points"><span>多来源资料融合</span><span>可追溯来源引用</span></div></section>
    <section class="auth-form-panel"><div class="auth-card"><h2>{{ mode === 'login' ? '欢迎回来' : '创建你的工作区' }}</h2><p>登录后继续整理课堂内容。</p><div class="auth-tabs"><button v-for="[id, label] in [['login', '登录'], ['register', '注册']]" :key="id" class="auth-tab" :class="{ active: mode === id }" :data-auth-mode="id" :disabled="busy" @click="mode = id; error = ''; form.password = ''">{{ label }}</button></div>
      <form id="authForm" @submit.prevent="submit">
        <div v-if="mode === 'login'" class="field"><label for="authIdentifier">用户名或邮箱</label><input id="authIdentifier" v-model="form.identifier" required minlength="2" autocomplete="username"></div>
        <template v-else><div class="field"><label for="authUsername">用户名</label><input id="authUsername" v-model="form.username" required minlength="2" maxlength="30" autocomplete="username"></div><div class="field"><label for="authEmail">邮箱</label><input id="authEmail" v-model="form.email" type="email" required autocomplete="email"></div><div class="field"><label for="authDisplayName">显示名称</label><input id="authDisplayName" v-model="form.display_name" maxlength="40"></div></template>
        <div class="field"><label for="authPassword">密码</label><input id="authPassword" v-model="form.password" required minlength="6" maxlength="128" type="password" :autocomplete="mode === 'login' ? 'current-password' : 'new-password'"></div>
        <div id="authError" class="auth-error" role="alert">{{ error || store.error }}</div><button class="primary-button auth-submit" :disabled="busy" type="submit">{{ busy ? '正在连接…' : mode === 'login' ? '登录课序' : '创建账号' }}</button>
      </form>
    </div></section>
  </div>
</template>
