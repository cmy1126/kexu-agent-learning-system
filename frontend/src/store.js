import { reactive } from 'vue';
import { request, send, TOKEN_KEY } from './api';

export const views = {
  overview: '课程总览', materials: '课堂资料', skills: 'Agent Skills', history: '生成记录',
  output: '学习成果', homework: '课后习题', classroom: '班级成员', favorites: '我的收藏', settings: '设置',
};
const initial = () => ({ user: null, course: null, permissions: {}, materials: [], history: [], skills: [],
  selected: [], result: null, taskId: null, llm: null, portal: { questions: [], reports: null, members: [], users: [] },
  assistantMessages: [], assistantOpen: false, assistantBusy: false, modal: null, online: false });
export const store = reactive({ ...initial(), view: 'overview', tab: 'notes', loading: true, generating: false,
  portalLoading: false, portalError: '', error: '', toast: '', courses: [], courseMenu: false, generationStatus: '' });
let toastTimer;
let sessionVersion = 0;
let contextVersion = 0;
let portalVersion = 0;
let generationController;
export function notify(message) { store.toast = message; clearTimeout(toastTimer); toastTimer = setTimeout(() => { store.toast = ''; }, 4000); }
export function report(error) { if (error.name !== 'AbortError') notify(error.message || String(error)); }
export async function act(action) { try { return await action(); } catch (error) { report(error); } }

function reset() {
  sessionVersion++; contextVersion++; portalVersion++;
  generationController?.abort();
  Object.assign(store, initial(), { view: 'overview', tab: 'notes', generating: false, generationStatus: '',
    loading: false, portalLoading: false, portalError: '', error: '', courseMenu: false, courses: [] });
  localStorage.removeItem('ke-xu-agent-notes-v1');
}
window.addEventListener('kexu:session-expired', () => { reset(); store.error = '登录已过期，请重新登录'; });

export async function bootstrap() {
  const version = sessionVersion;
  const context = ++contextVersion;
  store.loading = true; store.error = '';
  try {
    const payload = await request('/api/bootstrap');
    if (version !== sessionVersion || context !== contextVersion) return;
    const changed = store.course?.id !== payload.course?.id;
    store.user = payload.user; store.course = payload.course; store.permissions = payload.permissions || {};
    store.materials = payload.materials || []; store.history = payload.history || []; store.skills = payload.skills || [];
    store.llm = payload.llm; store.result = payload.latest_result || null;
    store.taskId = store.history.find(item => item.status === '已完成')?.id || null;
    store.selected = changed ? [] : store.selected.filter(id => store.materials.some(item => item.id === id));
    store.online = true;
    if (changed) store.portal = initial().portal;
  } catch (error) {
    if (version === sessionVersion) { store.online = false; store.error = error.message; }
    throw error;
  } finally { if (version === sessionVersion && context === contextVersion) store.loading = false; }
}

export async function initialize() {
  localStorage.removeItem('ke-xu-agent-notes-v1');
  if (!localStorage.getItem(TOKEN_KEY)) { store.loading = false; return; }
  await act(bootstrap);
}
export async function authenticate(mode, form) {
  const payload = await send(`/api/auth/${mode}`, 'POST', form);
  reset(); localStorage.setItem(TOKEN_KEY, payload.token);
  store.user = payload.user;
  await bootstrap(); notify(mode === 'login' ? '登录成功' : '注册成功');
}
export async function logout() {
  try { await send('/api/auth/logout', 'POST'); } catch (error) { report(error); }
  finally { localStorage.removeItem(TOKEN_KEY); reset(); notify('你已退出登录'); }
}
export function navigate(view) {
  if (!views[view]) view = 'overview';
  if (view === 'classroom' && store.user?.role !== 'admin') return;
  store.view = view; store.courseMenu = false;
  if (['homework', 'classroom'].includes(view)) act(loadPortal);
}
export async function listCourses() { store.courses = (await request('/api/courses')).items || []; store.courseMenu = !store.courseMenu; }
export async function switchCourse(id) {
  if (store.generating) return notify('请等待当前生成完成后再切换课程');
  await send(`/api/courses/${id}/active`, 'PUT');
  portalVersion++; store.selected = []; store.result = null; store.taskId = null; store.courseMenu = false;
  await bootstrap(); if (['homework', 'classroom'].includes(store.view)) await loadPortal();
}
export async function createCourse(form) {
  await send('/api/courses', 'POST', form); store.modal = null;
  store.selected = []; await bootstrap(); notify('课程已创建并切换');
}
export async function refreshMaterials() { store.materials = (await request('/api/materials')).items || []; }
export async function addText(form) {
  const payload = await send('/api/materials', 'POST', form);
  await refreshMaterials(); store.selected = [payload.item.id]; store.modal = null; navigate('materials'); notify('文本已保存');
}
export async function uploadFiles(files) {
  const ids = [];
  try {
    for (const file of files) {
      const form = new FormData(); form.append('file', file);
      const payload = await send('/api/materials', 'POST', form); ids.push(payload.item.id);
      if (payload.parsing?.warnings?.length) notify(payload.parsing.warnings.join('；'));
    }
  } finally {
    await refreshMaterials(); store.selected = ids.filter(id => store.materials.some(item => item.id === id && item.status === 'ready'));
  }
  store.modal = null; navigate('materials'); notify(`已上传 ${ids.length} 份资料`);
}
export async function removeMaterial(id) {
  if (!confirm('确认删除这份资料？')) return;
  await send(`/api/materials/${id}`, 'DELETE'); await refreshMaterials(); store.selected = store.selected.filter(value => value !== id);
}
export async function transcribe(id) { await send(`/api/materials/${id}/transcribe`, 'POST'); await refreshMaterials(); notify('录音转写完成'); }
export async function transcript(id) { store.modal = { type: 'transcript', ...(await request(`/api/materials/${id}/transcript`)) }; }

function pause(ms, signal) {
  return new Promise((resolve, reject) => {
    const abort = () => { clearTimeout(timer); reject(new DOMException('任务轮询已取消', 'AbortError')); };
    const timer = setTimeout(() => { signal.removeEventListener('abort', abort); resolve(); }, ms);
    signal.addEventListener('abort', abort, { once: true });
    if (signal.aborted) abort();
  });
}
export async function generate(rerun = false) {
  if (store.generating) return;
  const version = sessionVersion; const context = contextVersion;
  generationController = new AbortController(); const signal = generationController.signal;
  store.generating = true; store.generationStatus = '正在提交生成任务'; navigate('output');
  try {
    const selected = store.materials.filter(item => store.selected.includes(item.id));
    const title = selected.length === 1 ? selected[0].name.replace(/\.[^.]+$/, '') : '课堂学习成果';
    let task = await send('/api/tasks/generate', 'POST', { title, kind: '课堂笔记 + 重点难点', rerun,
      material_ids: store.selected.length ? [...store.selected] : undefined, async_mode: true });
    store.taskId = task.id;
    while (['queued', 'running'].includes(task.status)) {
      store.generationStatus = task.status === 'queued' ? '任务已排队，正在启动 Agent Skills' : 'Agent 正在生成与检查学习成果';
      await pause(600, signal); task = await request(`/api/tasks/${task.id}`, { signal });
    }
    if (task.status !== 'completed' || !task.result) throw new Error('生成任务失败，请检查资料和模型设置后重试');
    if (version !== sessionVersion || context !== contextVersion) return;
    store.result = task.result; store.tab = 'notes'; store.history = (await request('/api/history')).items || [];
    notify(task.result.generation_mode === 'llm' ? '学习成果生成完成' : '当前为本地原文抽取，请查看质量提示');
  } finally { if (version === sessionVersion) { store.generating = false; store.generationStatus = ''; } }
}
export async function openTask(id) {
  if (store.generating) return notify('请等待当前生成完成');
  const task = await request(`/api/tasks/${id}`);
  if (task.status !== 'completed') return notify(`当前任务状态：${task.status}`);
  store.result = task.result; store.taskId = id; store.tab = 'notes'; navigate('output');
}
export async function clearHistory() {
  if (store.generating || !confirm('确认清空当前账号的生成记录？')) return;
  await send('/api/history', 'DELETE'); store.history = []; store.result = null; store.taskId = null;
}
export async function saveNotes(content) {
  await send(`/api/notes/${store.taskId}`, 'PUT', { content });
  const task = await request(`/api/tasks/${store.taskId}`); store.result = task.result; store.modal = null; notify('笔记已保存');
}
export async function loadSkills() { store.skills = (await request('/api/skills')).items || []; }
export async function editSkill(skill) { await loadSkills(); store.modal = { type: 'skill', skill: store.skills.find(item => item.name === skill.name) || skill }; }
export async function saveSkill(name, config) { await send(`/api/skills/${name}`, 'PUT', config); store.modal = null; await loadSkills(); notify('Skill 配置已保存'); }
export async function saveModel(config) { store.llm = { ...(await send('/api/llm/config', 'PUT', config)).config, connection_status: 'untested' }; notify('模型配置已加密保存'); }
export async function testModel() {
  try { await send('/api/llm/test', 'POST'); store.llm.connection_status = 'success'; notify('模型连接测试成功'); }
  catch (error) { store.llm.connection_status = 'failed'; throw error; }
}
export async function removeModel() {
  if (!confirm('确认移除当前账号的模型配置？')) return;
  store.llm = (await send('/api/llm/config', 'DELETE')).config; notify('模型配置已移除');
}
export async function loadPortal() {
  const version = ++portalVersion; const courseId = store.course?.id; const view = store.view;
  if (!courseId) return;
  store.portalLoading = true; store.portalError = '';
  try {
    let portal;
    if (view === 'classroom') {
      const [members, users] = await Promise.all([request(`/api/courses/${courseId}/members`), request('/api/admin/users')]);
      portal = { questions: [], reports: null, members: members.items || [], users: users.items || [] };
    } else {
      const [questions, reports] = await Promise.all([request(`/api/courses/${courseId}/questions?include_answers=${!!store.permissions.manage_course}`),
        request(`/api/courses/${courseId}/${store.permissions.manage_course ? 'quiz/analysis' : 'wrong-answers'}`)]);
      portal = { questions: questions.items || [], reports, members: [], users: [] };
    }
    if (version === portalVersion && store.view === view && store.course?.id === courseId) store.portal = portal;
  } catch (error) { if (version === portalVersion) store.portalError = error.message; }
  finally { if (version === portalVersion) store.portalLoading = false; }
}
export async function publishQuestion(form) { await send(`/api/courses/${store.course.id}/questions`, 'POST', form); await loadPortal(); notify('课后习题已发布'); }
export async function submitQuiz(answers) {
  const result = await send(`/api/courses/${store.course.id}/quiz/submit`, 'POST', { answers });
  await loadPortal(); return result;
}
export async function addMember(form) { await send(`/api/courses/${store.course.id}/members`, 'POST', form); await loadPortal(); }
export async function removeMember(id) { if (confirm('确认移出这名学生？')) { await send(`/api/courses/${store.course.id}/members/${id}`, 'DELETE'); await loadPortal(); } }
export async function changeRole(form) { await send(`/api/admin/users/${form.user_id}/role`, 'PUT', { role: form.role }); await loadPortal(); }
export async function chat(text) {
  text = text.trim(); if (!text || store.assistantBusy) return;
  const version = sessionVersion;
  store.assistantMessages.push({ role: 'user', content: text }); store.assistantBusy = true;
  const greeting = text.toLocaleLowerCase().replace(/[\s\p{P}\p{S}]/gu, '');
  if (['你好', '您好', '嗨', '哈喽', 'hello', 'hi'].includes(greeting)) {
    store.assistantMessages.push({ role: 'assistant', content: '你好，需要什么帮助？' });
    store.assistantBusy = false;
    return;
  }
  try {
    const result = await send('/api/assistant/chat', 'POST', { messages: store.assistantMessages.slice(-10) });
    if (version === sessionVersion) store.assistantMessages.push({ role: 'assistant', content: result.reply });
  } catch (error) { if (version === sessionVersion && error.name !== 'AbortError') store.assistantMessages.push({ role: 'assistant', content: `暂时无法回答：${error.message}` }); }
  finally { if (version === sessionVersion) store.assistantBusy = false; }
}
