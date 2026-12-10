const STORAGE_KEY = 'ke-xu-agent-notes-v1';
const AUTH_TOKEN_KEY = 'ke-xu-auth-token';
const API_BASE = window.location.port === '4180' ? 'http://localhost:4181' : '';

const defaultState = {
  materials: [
    { id: 1, name: '第 04 讲 · 操作系统基础.mp3', type: 'audio', size: '48.2 MB', date: '今天 09:32', tag: '课堂录音', status: 'ready' },
    { id: 2, name: 'OS-04 进程与线程.pdf', type: 'pdf', size: '3.8 MB', date: '今天 09:31', tag: '课件', status: 'ready' },
    { id: 3, name: '计算机系统概论 · 第三章.pptx', type: 'ppt', size: '12.6 MB', date: '昨天 18:20', tag: '课件', status: 'ready' },
    { id: 4, name: '教材重点摘录.txt', type: 'text', size: '86 KB', date: '8 月 30 日', tag: '教材文本', status: 'ready' }
  ],
  selectedMaterialIds: [],
  history: [
    { id: 1, title: '第 04 讲 · 操作系统基础', kind: '课堂笔记 + 重点难点', date: '今天 09:41', status: '已完成', icon: '▤', color: 'blue' },
    { id: 2, title: '第 03 讲 · 计算机网络概览', kind: '复习提纲', date: '8 月 29 日', status: '已完成', icon: '☷', color: 'mint' },
    { id: 3, title: '第 02 讲 · 数据表示', kind: '课后习题（12 题）', date: '8 月 25 日', status: '已完成', icon: '◇', color: 'amber' },
    { id: 4, title: '第 01 讲 · 课程导论', kind: '课堂笔记', date: '8 月 20 日', status: '已完成', icon: '▤', color: 'violet' }
  ],
  generated: true,
  activeTab: 'notes'
};

let state = loadState();
let currentView = 'overview';
let toastTimer;
let apiOnline = false;
let latestResult = null;
let activeTaskId = null;
let currentUser = null;
let llmStatus = null;
let rolePortal = { loading: false, error: '', questions: [], reports: null, members: [], users: [] };
let portalRequestId = 0;
let coursePermissions = {};
let assistantMessages = [];
let assistantBusy = false;

function loadState() {
  try { return { ...defaultState, ...(JSON.parse(localStorage.getItem(STORAGE_KEY)) || {}) }; } catch { return structuredClone(defaultState); }
}

function saveState() { localStorage.setItem(STORAGE_KEY, JSON.stringify(state)); }

function iconForType(type) { return type === 'audio' ? '♫' : type === 'pdf' ? 'PDF' : type === 'ppt' ? 'PPT' : 'TXT'; }

function showToast(message) {
  const toast = document.getElementById('toast');
  toast.textContent = message;
  toast.classList.add('show');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => toast.classList.remove('show'), 2600);
}

function setView(view) {
  currentView = view;
  document.querySelectorAll('.nav-item').forEach(btn => btn.classList.toggle('active', btn.dataset.view === view));
  const titles = { overview: '课程总览', materials: '课堂资料', skills: 'Agent Skills', history: '生成记录', favorites: '我的收藏', settings: '设置', homework: '课后习题', classroom: '班级成员' };
  document.getElementById('pageTitle').textContent = titles[view] || '课程总览';
  render();
  if (['homework', 'classroom'].includes(view)) loadRolePortal();
}

function render() {
  const root = document.getElementById('viewRoot');
  const renderers = { overview: renderOverview, materials: renderMaterials, skills: renderSkills, history: renderHistory, favorites: renderFavorites, settings: renderSettings, output: renderOutput, homework: renderHomework, classroom: renderClassroom };
  root.innerHTML = (renderers[currentView] || renderOverview)();
  bindViewEvents();
  bindRolePortal();
  document.getElementById('materialCount').textContent = state.materials.length;
}

function renderOverview() {
  const welcomeName = currentUser?.display_name || currentUser?.username || '同学';
  return `
    <section class="page-heading">
      <div><h1>欢迎回来，${escapeHtml(welcomeName)}</h1><p>把今天的课堂内容，整理成下一次复习的起点。</p></div>
      <div class="heading-actions"><button class="secondary-button" data-action="open-upload"><span class="button-icon">＋</span>添加资料</button><button class="primary-button" data-action="generate"><span class="button-icon">✦</span>生成学习成果</button></div>
    </section>
    <section class="stats-grid">
      <article class="stat-card"><div class="stat-top"><span>已整理课堂</span><span class="stat-icon">▤</span></div><div class="stat-value">12<span style="font-size:14px;font-weight:500;margin-left:3px">节</span></div><div class="stat-foot"><span class="delta-up">↑ 3</span><span>较上月</span></div></article>
      <article class="stat-card"><div class="stat-top"><span>累计学习时长</span><span class="stat-icon">◷</span></div><div class="stat-value">28.5<span style="font-size:14px;font-weight:500;margin-left:3px">h</span></div><div class="stat-foot"><span class="delta-up">↑ 12%</span><span>较上月</span></div></article>
      <article class="stat-card"><div class="stat-top"><span>提取知识点</span><span class="stat-icon">◇</span></div><div class="stat-value">186</div><div class="stat-foot"><span class="delta-warm">+24</span><span>本周新增</span></div></article>
      <article class="stat-card"><div class="stat-top"><span>待复习内容</span><span class="stat-icon">◌</span></div><div class="stat-value">8<span style="font-size:14px;font-weight:500;margin-left:3px">项</span></div><div class="stat-foot"><span class="delta-warm">需要关注</span></div></article>
    </section>
    <section class="content-grid">
      <div class="left-stack">
        <article class="panel"><div class="panel-header"><div><div class="panel-title">最近生成</div><div class="panel-subtitle">你的 Agent 工作流动态</div></div><button class="text-button" data-view-link="history">查看全部 →</button></div><div class="activity-list">${state.history.slice(0,4).map(item => `<div class="activity-item"><div class="activity-icon ${item.color}">${item.icon}</div><div class="activity-copy"><strong>${item.title}</strong><p>${item.kind}</p></div><span class="activity-time">${item.date}</span></div>`).join('')}</div></article>
        <article class="panel" style="margin-top:18px"><div class="panel-header"><div><div class="panel-title">课程进度</div><div class="panel-subtitle">按章节查看学习覆盖情况</div></div><button class="text-button" data-action="open-course">课程设置</button></div><div class="course-progress"><div class="course-progress-item"><div class="course-progress-row"><span>第一章 · 计算机基础</span><span>100%</span></div><div class="progress-track"><span style="width:100%"></span></div></div><div class="course-progress-item"><div class="course-progress-row"><span>第二章 · 数据表示</span><span>82%</span></div><div class="progress-track"><span style="width:82%"></span></div></div><div class="course-progress-item"><div class="course-progress-row"><span>第三章 · 计算机网络</span><span>64%</span></div><div class="progress-track"><span style="width:64%"></span></div></div><div class="course-progress-item"><div class="course-progress-row"><span>第四章 · 操作系统</span><span>38%</span></div><div class="progress-track"><span style="width:38%"></span></div></div></div></article>
      </div>
      <div class="right-stack">
        <article class="panel skill-panel"><div class="panel-header"><div><div class="panel-title">Skill 状态</div><div class="panel-subtitle">当前工作区已启用能力</div></div><button class="text-button" data-view-link="skills">管理 →</button></div><div class="skill-list"><div class="skill-row"><span class="skill-badge blue">▤</span><div><strong>课堂笔记生成</strong><small>结构化 · 可引用来源</small></div><span class="skill-status">就绪</span></div><div class="skill-row"><span class="skill-badge mint">◇</span><div><strong>知识点提取</strong><small>概念 · 关系 · 关键词</small></div><span class="skill-status">就绪</span></div><div class="skill-row"><span class="skill-badge amber">△</span><div><strong>重点难点分析</strong><small>难度分级 · 前置知识</small></div><span class="skill-status">就绪</span></div><div class="skill-row"><span class="skill-badge violet">✎</span><div><strong>习题生成</strong><small>多题型 · 自动解析</small></div><span class="skill-status soon">测试中</span></div></div></article>
        <article class="insight-panel"><div class="insight-kicker">TODAY'S INSIGHT</div><h3>先攻克“进程状态”</h3><p>根据你的课堂标注和历史错题，这个知识点是本章的关键连接点，建议优先复习。</p><a class="insight-link" href="#" data-action="open-output">打开复习提纲 <span>→</span></a></article>
      </div>
    </section>`;
}

function renderMaterials() {
  const selectedCount = (state.selectedMaterialIds || []).length;
  return `<section class="page-heading"><div><h1>课堂资料</h1><p>勾选本次要使用的资料，避免不同课程主题混在同一份笔记中。</p></div><div class="heading-actions"><button class="secondary-button" data-action="open-text"><span class="button-icon">⌘</span>粘贴文本</button><button class="secondary-button" data-action="open-upload"><span class="button-icon">＋</span>上传资料</button><button class="primary-button" data-action="generate"><span class="button-icon">✦</span>用所选资料生成</button></div></section><div class="section-toolbar"><div class="search-box"><span>⌕</span><input id="materialSearch" placeholder="搜索资料名称" /></div><div class="material-filter-group"><span class="selection-summary">已选择 ${selectedCount} 份${selectedCount ? '' : ' · 未选择时自动使用可用资料'}</span><select class="filter-select" id="materialFilter"><option value="all">全部类型</option><option value="audio">课堂录音</option><option value="pdf">PDF 课件</option><option value="ppt">PPT 课件</option><option value="text">教材文本</option></select></div></div><div class="materials-grid" id="materialsGrid">${materialCards()}</div>`;
}

function materialCards() {
  if (!state.materials.length) return '<div class="empty-state">还没有资料，上传第一份课堂内容吧。</div>';
  const selected = new Set(state.selectedMaterialIds || []);
  return state.materials.map(item => `<article class="material-card ${selected.has(item.id) ? 'selected' : ''}" data-type="${item.type}" data-name="${item.name.toLowerCase()}"><label class="material-select" title="选择用于本次生成"><input type="checkbox" data-select-material="${item.id}" ${selected.has(item.id) ? 'checked' : ''}><span>用于生成</span></label><button class="material-menu" data-remove-material="${item.id}" title="删除">···</button><div class="file-icon ${item.type}">${iconForType(item.type)}</div><h3 title="${item.name}">${item.name}</h3><div class="material-meta"><span>${item.size}</span><span>${item.date}</span></div><span class="material-tag">${item.tag}</span></article>`).join('');
}

function renderSkills() {
  const skills = [
    ['blue','▤','NoteGenerationSkill','课堂笔记生成','将课堂内容整理为可复习的层级结构','就绪','ready','12 次调用'],
    ['mint','◇','KnowledgeExtractionSkill','知识点提取','识别概念、定义、关系与关键词','就绪','ready','12 次调用'],
    ['amber','△','DifficultyAnalysisSkill','重点难点分析','结合课堂强调和认知复杂度进行分级','就绪','ready','9 次调用'],
    ['violet','✎','ExerciseGenerationSkill','课后习题生成','按照知识点和难度生成带解析习题','测试中','beta','5 次调用'],
    ['rose','♫','AudioTranscriptionSkill','课堂录音转写','保留时间戳，将音频转换为可检索文本','就绪','ready','8 次调用'],
    ['blue','▧','DocumentParsingSkill','课件文档解析','提取 PDF、PPT 和教材中的结构化内容','就绪','ready','16 次调用']
  ];
  return `<section class="page-heading"><div><h1>Agent Skills</h1><p>每项技能都是一个可组合的学习能力，Agent 会根据任务自动编排。</p></div><div class="heading-actions"><button class="secondary-button" data-action="show-skill-spec"><span class="button-icon">＋</span>配置 Skill</button></div></section><div class="skills-layout"><article class="panel"><table class="skills-table"><thead><tr><th>技能</th><th>状态</th><th>调用次数</th><th>操作</th></tr></thead><tbody>${skills.map(s => `<tr><td><div class="skill-name-cell"><span class="skill-badge ${s[0]}">${s[1]}</span><div><strong>${s[3]}</strong><small>${s[2]}</small></div></div></td><td><span class="table-pill ${s[6]}">${s[5]}</span></td><td class="history-kind">${s[7]}</td><td><button class="text-button" data-action="show-skill-spec" data-skill="${s[3]}">查看配置</button></td></tr>`).join('')}</tbody></table></article><article class="panel skill-detail"><h3>Skill 调度策略</h3><p>Agent 会先理解任务，再选择最小的技能集合，并将中间结果交给下一个技能。</p><div class="detail-list"><div class="detail-item"><span>01</span><div><strong>资料可信度优先</strong><small>生成内容必须能回溯到录音时间戳或课件页码。</small></div></div><div class="detail-item"><span>02</span><div><strong>按需调用</strong><small>只运行与用户任务相关的技能，减少等待和上下文噪声。</small></div></div><div class="detail-item"><span>03</span><div><strong>质量检查</strong><small>输出前检查覆盖度、事实一致性和结构完整性。</small></div></div><div class="detail-item"><span>04</span><div><strong>可观测执行</strong><small>保留每次调用的输入、状态和输出，方便追踪。</small></div></div></div></article></div>`;
}

function renderHistory() {
  return `<section class="page-heading"><div><h1>生成记录</h1><p>查看每一次 Agent 工作流的结果和执行状态。</p></div><div class="heading-actions"><button class="secondary-button" data-action="clear-history"><span class="button-icon">⌫</span>清空记录</button></div></section><article class="panel"><div class="history-list">${state.history.length ? state.history.map(item => `<div class="history-row"><div class="activity-icon ${item.color}">${item.icon}</div><div><strong>${item.title}</strong><small>${item.status}</small></div><span class="history-kind">${item.kind}</span><span class="history-date">${item.date}</span><button class="text-button" data-action="open-output">查看 →</button></div>`).join('') : '<div class="empty-state">还没有生成记录。</div>'}</div></article>`;
}

function renderFavorites() {
  return `<section class="page-heading"><div><h1>我的收藏</h1><p>把容易忘记的知识点放在这里，形成你的个人复习清单。</p></div></section><article class="panel"><div class="empty-state">你还没有收藏内容。生成笔记后，可以把重点知识点加入收藏。</div></article>`;
}

function renderSettings() {
  const config = llmStatus || {};
  const providers = config.providers || [
    { id: 'openai', label: 'OpenAI', base_url: 'https://api.openai.com/v1', custom_base_url: false, model_placeholder: '填写账号可用的模型名' },
    { id: 'deepseek', label: 'DeepSeek', base_url: 'https://api.deepseek.com', custom_base_url: false, model_placeholder: '填写 DeepSeek 模型名' },
    { id: 'qwen', label: '通义千问（DashScope）', base_url: 'https://dashscope.aliyuncs.com/compatible-mode/v1', custom_base_url: false, model_placeholder: '填写 DashScope 模型名' },
    { id: 'moonshot', label: 'Moonshot / Kimi', base_url: 'https://api.moonshot.cn/v1', custom_base_url: false, model_placeholder: '填写 Moonshot 模型名' },
    { id: 'custom', label: '其他 OpenAI 兼容接口', base_url: '', custom_base_url: true, model_placeholder: '填写兼容接口的模型名' }
  ];
  const providerId = providers.some(item => item.id === config.provider) ? config.provider : 'openai';
  const provider = providers.find(item => item.id === providerId) || providers[0];
  const model = config.model && config.model !== '未配置' ? config.model : '';
  const baseUrl = config.base_url || provider.base_url;
  const tested = config.connection_status === 'success';
  const failed = config.connection_status === 'failed';
  const statusLabel = tested ? `连接测试成功 · ${config.model}` : failed ? `连接测试失败 · ${config.model}` : config.configured ? `配置已保存，尚未测试 · ${config.model}` : '尚未配置模型';
  const statusText = tested ? '已连接' : failed ? '测试失败' : config.configured ? '已保存' : '未配置';
  return `<section class="page-heading"><div><h1>设置</h1><p>管理生成偏好和当前账号的大语言模型。</p></div></section><div class="content-grid"><article class="panel"><div class="panel-header"><div><div class="panel-title">生成偏好</div><div class="panel-subtitle">会应用到下一次生成任务</div></div></div><div class="modal-body"><div class="field"><label>默认笔记风格</label><select><option>标准详尽</option><option>快速复习</option><option>深度讲解</option></select></div><div class="field"><label>默认习题难度</label><select><option>中等</option><option>基础</option><option>提高</option></select></div><div class="field"><label>来源引用</label><select><option>始终显示</option><option>仅显示关键引用</option></select></div><button class="primary-button" data-action="save-settings">保存设置</button></div></article><article class="panel"><div class="panel-header"><div><div class="panel-title">大语言模型</div><div class="panel-subtitle">${escapeHtml(statusLabel)}</div></div><span class="table-pill ${tested ? 'ready' : 'beta'}">${statusText}</span></div><div class="modal-body"><div class="field"><label>服务商</label><select id="llmProvider">${providers.map(item => `<option value="${escapeHtml(item.id)}" ${item.id === providerId ? 'selected' : ''}>${escapeHtml(item.label)}</option>`).join('')}</select></div><div class="field"><label>API 地址</label><input id="llmBaseUrl" value="${escapeHtml(baseUrl)}" ${provider.custom_base_url ? '' : 'readonly'} placeholder="https://api.example.com/v1" /></div><div class="field"><label>模型名</label><input id="llmModel" value="${escapeHtml(model)}" placeholder="${escapeHtml(provider.model_placeholder)}" autocomplete="off" /></div><div class="field"><label>API Key</label><input id="llmApiKey" type="password" value="" placeholder="${config.has_api_key ? '已安全保存，留空表示不修改' : '输入服务商提供的 API Key'}" autocomplete="new-password" /></div><p class="secret-note">API Key 加密保存在当前账号中，页面不会再次显示密钥内容。</p><div class="settings-actions"><button class="primary-button" data-action="save-llm">保存模型配置</button><button class="secondary-button" data-action="test-llm" ${config.configured ? '' : 'disabled'}>测试连接</button>${config.source === 'user' ? '<button class="text-button danger-text" data-action="remove-llm">移除配置</button>' : ''}</div></div></article></div>`;
}

function renderOutput() {
  const result = getResult();
  const skillCount = result.skill_executions?.length || 8;
  const qualityLabel = !result.quality ? '尚无质量评估' : result.quality.passed
    ? `结构检查通过 · ${result.quality.score} 分` : `待改进 · ${result.quality.score} 分`;
  const generationLabel = `${result.generation_mode === 'llm' ? '大语言模型生成' : '本地原文抽取'} · ${qualityLabel}`;
  return `<section class="page-heading"><div><h1>学习成果</h1><p>${escapeHtml(result.title)} · 由 ${skillCount} 个 Agent Skill 协作生成</p></div><div class="heading-actions"><button class="secondary-button" data-action="export"><span class="button-icon">↓</span>导出 Markdown</button><button class="primary-button" data-action="open-upload"><span class="button-icon">＋</span>继续添加资料</button></div></section>${renderPipelineStrip()}<article class="output-shell"><div class="output-toolbar"><div class="output-title"><span class="file-icon audio">♫</span><div><h2>${escapeHtml(result.title)}</h2><small>刚刚生成 · ${generationLabel} · ${result.sources || state.materials.length} 个资料来源</small></div></div><div class="output-actions"><button class="compact-button" data-action="edit-output">✎ 编辑</button><button class="compact-button" data-action="rerun">↻ 重新生成</button></div></div><div class="tabs">${[['notes','课堂笔记'],['knowledge','知识点总结'],['difficulty','重点难点'],['outline','复习提纲'],['exercises','课后习题']].map(([id,label]) => `<button class="tab ${state.activeTab === id ? 'active' : ''}" data-tab="${id}">${label}</button>`).join('')}</div><div class="output-body">${outputTabContent()}</div></article>`;
}

function outputTabContent() {
  const dynamic = renderDynamicTab();
  if (dynamic) return dynamic;
  if (state.activeTab === 'knowledge') return `<div class="note-document"><h1>知识点总结</h1><p class="lead">本节围绕进程管理展开，核心是理解进程的生命周期、线程与进程的关系，以及操作系统如何通过调度实现资源共享。</p><div class="keypoint-grid"><div class="keypoint"><strong>进程（Process）</strong><small>程序的一次执行过程，是操作系统进行资源分配和调度的基本单位。</small><span class="source-ref">录音 08:42</span></div><div class="keypoint"><strong>线程（Thread）</strong><small>进程中的执行单元，同一进程内的线程共享地址空间和资源。</small><span class="source-ref">课件 P12</span></div><div class="keypoint"><strong>进程状态</strong><small>新建、就绪、运行、阻塞和终止五种基本状态，以及它们之间的转换。</small><span class="source-ref">录音 19:06</span></div><div class="keypoint"><strong>上下文切换</strong><small>保存当前进程状态并恢复另一个进程状态的过程，会带来额外开销。</small><span class="source-ref">课件 P18</span></div><div class="keypoint"><strong>调度算法</strong><small>先来先服务、短作业优先和时间片轮转各有适用场景。</small><span class="source-ref">录音 31:20</span></div><div class="keypoint"><strong>临界区</strong><small>访问共享资源的代码片段，需要互斥机制保证数据一致性。</small><span class="source-ref">教材 §3.4</span></div></div></div>`;
  if (state.activeTab === 'difficulty') return `<div class="note-document"><h1>重点难点分析</h1><p class="lead">Agent 综合教师强调语气、课件标题层级和知识点依赖关系，标记以下内容为本节复习重点。</p><div class="difficulty-list"><div class="difficulty-row"><span class="difficulty-label">重点 01</span><p><strong>进程五状态模型</strong><br>需要能解释每次状态转换的触发条件，并区分阻塞和就绪。</p><span class="level high">高优先级</span></div><div class="difficulty-row"><span class="difficulty-label">重点 02</span><p><strong>进程与线程的区别</strong><br>从资源拥有、调度单位和通信成本三个维度进行比较。</p><span class="level high">高优先级</span></div><div class="difficulty-row"><span class="difficulty-label">难点 03</span><p><strong>时间片轮转调度</strong><br>结合示例计算平均周转时间，注意时间片大小对上下文切换的影响。</p><span class="level medium">中等难度</span></div><div class="difficulty-row"><span class="difficulty-label">前置知识</span><p><strong>地址空间与中断</strong><br>复习内存分区和中断处理流程，有助于理解上下文切换。</p><span class="level low">建议回顾</span></div></div></div>`;
  if (state.activeTab === 'outline') return `<div class="note-document"><h1>复习提纲</h1><p class="lead">建议按照“概念 → 状态转换 → 调度算法 → 同步问题”的顺序复习，预计用时 35 分钟。</p><div class="outline-list"><div class="outline-item"><div><strong>掌握进程的定义与基本特征</strong><small>能够说出进程与程序的区别，并举出一个生活中的类比。</small></div><span class="level high">8 分钟</span><span class="check-box"></span></div><div class="outline-item"><div><strong>画出并解释进程状态转换图</strong><small>重点检查“运行 → 阻塞”和“阻塞 → 就绪”的条件。</small></div><span class="level high">10 分钟</span><span class="check-box"></span></div><div class="outline-item"><div><strong>比较三种经典调度算法</strong><small>完成一个时间片轮转的计算示例，记录平均周转时间。</small></div><span class="level medium">12 分钟</span><span class="check-box"></span></div><div class="outline-item"><div><strong>回顾线程与临界区</strong><small>理解共享资源、互斥和同步之间的关系。</small></div><span class="level low">5 分钟</span><span class="check-box"></span></div></div></div>`;
  if (state.activeTab === 'exercises') return `<div class="note-document"><h1>课后习题</h1><p class="lead">共 4 题 · 中等难度 · 覆盖本节 6 个核心知识点</p><div class="exercise-list"><div class="exercise"><div class="exercise-top"><strong>1. 下列关于进程和线程的说法，正确的是？</strong><span class="exercise-type">单选题</span></div><div class="exercise-options"><span>A. 线程拥有独立的地址空间</span><span>B. 进程是资源分配的基本单位</span><span>C. 线程切换的开销一定大于进程切换</span><span>D. 不同进程的线程不能并发执行</span></div><div class="answer"><strong>答案：B</strong> · 进程拥有独立的地址空间，是系统进行资源分配和调度的基本单位。</div></div><div class="exercise"><div class="exercise-top"><strong>2. 当进程等待 I/O 操作完成时，它通常会从运行状态转为哪种状态？</strong><span class="exercise-type">单选题</span></div><div class="exercise-options"><span>A. 新建</span><span>B. 就绪</span><span>C. 阻塞</span><span>D. 终止</span></div><div class="answer"><strong>答案：C</strong> · 等待外部事件完成时，进程暂时无法继续执行，进入阻塞状态。</div></div><div class="exercise"><div class="exercise-top"><strong>3. 简述时间片轮转调度算法的基本思想，并说明时间片过大或过小的影响。</strong><span class="exercise-type">简答题</span></div><div class="answer"><strong>参考要点：</strong>按时间片轮流分配 CPU；过大会降低交互性，过小会增加上下文切换开销。</div></div></div></div>`;
  return `<div class="note-document"><h1>第 04 讲 · 操作系统基础</h1><p class="lead">本节课介绍操作系统中的进程管理机制，重点讨论进程状态、线程模型、CPU 调度与临界区。以下内容由课堂录音、课件和教材文本融合生成。</p><div class="note-section"><h3>一、进程是程序的动态执行</h3><p>程序是静态的指令集合，进程则是程序在处理器上执行时的动态实体。操作系统为每个进程维护进程控制块（PCB），记录其状态、程序计数器、寄存器和资源使用情况。</p><span class="source-ref">录音 08:42</span><span class="source-ref">课件 P6</span></div><div class="note-section"><h3>二、进程的五种基本状态</h3><ul><li><strong>新建：</strong>进程正在被创建，尚未进入就绪队列。</li><li><strong>就绪：</strong>已具备运行条件，等待调度器分配 CPU。</li><li><strong>运行：</strong>进程正在占用 CPU 执行指令。</li><li><strong>阻塞：</strong>等待 I/O 或其他事件，暂时无法继续执行。</li><li><strong>终止：</strong>进程完成任务或因异常退出。</li></ul><span class="source-ref">录音 19:06</span><span class="source-ref">课件 P10–P11</span></div><div class="note-section"><h3>三、线程与进程的关系</h3><p>线程是进程内部的执行单元。同一进程中的线程共享代码段、数据段和打开的文件，但拥有独立的栈和程序计数器。多线程可以提升并发性，但访问共享数据时必须进行同步。</p><span class="source-ref">课件 P12</span><span class="source-ref">教材 §3.2</span></div><div class="note-section"><h3>四、课堂小结</h3><ul><li>进程负责资源隔离，线程负责执行与并发。</li><li>状态转换体现了进程与 CPU、I/O 设备之间的协作。</li><li>调度算法需要在响应速度、吞吐量和切换开销之间权衡。</li></ul></div></div>`;
}

function bindViewEvents() {
  addTranscriptionActions();
  document.querySelectorAll('[data-view-link]').forEach(btn => btn.addEventListener('click', () => setView(btn.dataset.viewLink)));
  document.querySelectorAll('[data-tab]').forEach(btn => btn.addEventListener('click', () => { state.activeTab = btn.dataset.tab; saveState(); if (currentView !== 'output') { currentView = 'output'; document.getElementById('pageTitle').textContent = '学习成果'; } render(); }));
  document.querySelectorAll('[data-action]').forEach(btn => btn.addEventListener('click', () => handleAction(btn.dataset.action, btn.dataset.skill)));
  document.querySelectorAll('[data-remove-material]').forEach(btn => btn.addEventListener('click', () => removeMaterial(Number(btn.dataset.removeMaterial))));
  document.querySelectorAll('[data-select-material]').forEach(input => input.addEventListener('change', () => {
    const id = Number(input.dataset.selectMaterial);
    const selected = new Set(state.selectedMaterialIds || []);
    if (input.checked) selected.add(id); else selected.delete(id);
    state.selectedMaterialIds = Array.from(selected);
    saveState();
    render();
  }));
  const search = document.getElementById('materialSearch');
  const filter = document.getElementById('materialFilter');
  if (search) { const apply = () => { const query = search.value.toLowerCase(); const type = filter.value; document.querySelectorAll('.material-card').forEach(card => card.classList.toggle('hidden', (query && !card.dataset.name.includes(query)) || (type !== 'all' && card.dataset.type !== type))); }; search.addEventListener('input', apply); filter.addEventListener('change', apply); }
  const providerSelect = document.getElementById('llmProvider');
  if (providerSelect) providerSelect.addEventListener('change', () => {
    const provider = (llmStatus?.providers || []).find(item => item.id === providerSelect.value);
    const baseUrl = document.getElementById('llmBaseUrl');
    const model = document.getElementById('llmModel');
    if (provider && baseUrl) { baseUrl.value = provider.base_url || ''; baseUrl.readOnly = !provider.custom_base_url; }
    if (provider && model) model.placeholder = provider.model_placeholder;
    const apiKey = document.getElementById('llmApiKey');
    if (apiKey && providerSelect.value !== llmStatus?.provider) apiKey.placeholder = '切换服务商需要输入新的 API Key';
  });
}

function handleAction(action, skill) {
  if (action === 'open-upload') return openUploadModal();
  if (action === 'open-text') return openTextModal();
  if (action === 'generate' || action === 'rerun') return runGeneration(action === 'rerun');
  if (action === 'open-output') return openExistingOutput();
  if (action === 'export') return exportMarkdown();
  if (action === 'edit-output') return openEditModal();
  if (action === 'clear-history') { state.history = []; saveState(); render(); return showToast('生成记录已清空'); }
  if (action === 'show-skill-spec') return openSkillModal(skill || '课堂笔记生成');
  if (action === 'open-course') return showToast('课程设置已准备好，首版将课程固定在当前工作区');
  if (action === 'save-settings') return showToast('生成偏好已保存');
}

function openModal(inner) { document.getElementById('modalRoot').innerHTML = `<div class="modal-backdrop" data-close-modal><div class="modal" role="dialog">${inner}</div></div>`; document.querySelector('[data-close-modal]').addEventListener('click', e => { if (e.target.dataset.closeModal !== undefined) closeModal(); }); document.querySelector('.close-button')?.addEventListener('click', closeModal); }
function closeModal() { document.getElementById('modalRoot').innerHTML = ''; }

function openUploadModal() {
  openModal(`<div class="modal-header"><h2>添加课堂资料</h2><button class="close-button" type="button">×</button></div><div class="modal-body"><div class="drop-zone" id="dropZone"><div class="drop-icon">⇧</div><strong>拖拽文件到这里，或点击选择</strong><small>支持 MP3、WAV、PDF、PPTX、DOCX、TXT</small><input id="fileInput" type="file" multiple accept=".mp3,.wav,.pdf,.pptx,.docx,.txt" /></div><div class="progress-note" id="uploadProgress">正在解析资料并准备 Agent 上下文…</div><div class="modal-footer"><button class="secondary-button" data-modal-cancel>取消</button><button class="primary-button" data-confirm-upload>开始解析</button></div></div>`);
  const zone = document.getElementById('dropZone'); const input = document.getElementById('fileInput'); zone.addEventListener('click', () => input.click()); input.addEventListener('change', () => { if (input.files.length) { zone.querySelector('strong').textContent = `已选择 ${input.files.length} 个文件`; zone.querySelector('small').textContent = Array.from(input.files).map(f => f.name).join('、'); } }); document.querySelector('[data-modal-cancel]').addEventListener('click', closeModal); document.querySelector('[data-confirm-upload]').addEventListener('click', () => { if (!input.files.length) { showToast('请先选择文件'); return; } const progress = document.getElementById('uploadProgress'); progress.style.display = 'block'; setTimeout(() => { Array.from(input.files).forEach((file, i) => { const ext = file.name.split('.').pop().toLowerCase(); const type = ['mp3','wav'].includes(ext) ? 'audio' : ext === 'pdf' ? 'pdf' : ext === 'pptx' ? 'ppt' : 'text'; state.materials.unshift({ id: Date.now() + i, name: file.name, type, size: formatSize(file.size), date: '刚刚', tag: type === 'audio' ? '课堂录音' : type === 'text' ? '教材文本' : '课件', status: 'ready' }); }); saveState(); closeModal(); setView('materials'); showToast('资料解析完成，已加入当前课程'); }, 900); });
}

function openTextModal() { openModal(`<div class="modal-header"><h2>粘贴课堂文本</h2><button class="close-button" type="button">×</button></div><div class="modal-body"><div class="field"><label>内容标题</label><input id="textTitle" placeholder="例如：第 04 讲课堂补充" /></div><div class="field"><label>课堂内容</label><textarea id="textContent" placeholder="粘贴课堂板书、教材摘录或自己的速记…"></textarea></div><div class="modal-footer"><button class="secondary-button" data-modal-cancel>取消</button><button class="primary-button" data-confirm-text>保存文本</button></div></div>`); document.querySelector('[data-modal-cancel]').addEventListener('click', closeModal); document.querySelector('[data-confirm-text]').addEventListener('click', () => { const title = document.getElementById('textTitle').value.trim() || '课堂补充文本'; const content = document.getElementById('textContent').value.trim(); if (!content) return showToast('请填写课堂内容'); state.materials.unshift({ id: Date.now(), name: `${title}.txt`, type: 'text', size: formatSize(new Blob([content]).size), date: '刚刚', tag: '学生输入', status: 'ready' }); saveState(); closeModal(); setView('materials'); showToast('文本已保存到课堂资料'); }); }

function openSkillModal(skill) { openModal(`<div class="modal-header"><h2>${skill} · 配置</h2><button class="close-button" type="button">×</button></div><div class="modal-body"><div class="field"><label>系统提示词</label><textarea>你是一名严谨的大学课程助教。只根据已提供的课堂资料生成结果，保留关键来源引用，避免补写资料中没有的事实。</textarea></div><div class="field"><label>输出粒度</label><select><option>标准详尽</option><option>快速复习</option><option>深度讲解</option></select></div><div class="field"><label>来源引用策略</label><select><option>录音时间戳 + 课件页码</option><option>只引用课件页码</option></select></div><div class="modal-footer"><button class="secondary-button" data-modal-cancel>取消</button><button class="primary-button" data-save-skill>保存配置</button></div></div>`); document.querySelector('[data-modal-cancel]').addEventListener('click', closeModal); document.querySelector('[data-save-skill]').addEventListener('click', () => { closeModal(); showToast(`${skill} 配置已更新`); }); }

function openEditModal() { openModal(`<div class="modal-header"><h2>编辑课堂笔记</h2><button class="close-button" type="button">×</button></div><div class="modal-body"><div class="field"><label>笔记内容</label><textarea id="noteEditor" style="min-height:260px">第 04 讲 · 操作系统基础\n\n本节课介绍操作系统中的进程管理机制，重点讨论进程状态、线程模型、CPU 调度与临界区。\n\n一、进程是程序的动态执行\n程序是静态的指令集合，进程则是程序在处理器上执行时的动态实体。</textarea></div><div class="modal-footer"><button class="secondary-button" data-modal-cancel>取消</button><button class="primary-button" data-save-note>保存修改</button></div></div>`); document.querySelector('[data-modal-cancel]').addEventListener('click', closeModal); document.querySelector('[data-save-note]').addEventListener('click', () => { closeModal(); showToast('笔记修改已保存'); }); }

function runGeneration(isRerun = false) { currentView = 'output'; document.getElementById('pageTitle').textContent = '学习成果'; document.getElementById('viewRoot').innerHTML = `<div class="output-shell"><div class="loading-row"><span class="spinner"></span>${isRerun ? '正在重新运行 Agent Skill…' : 'Agent 正在理解任务并编排 Skill…'}</div></div>`; setTimeout(() => { state.generated = true; state.history.unshift({ id: Date.now(), title: '第 04 讲 · 操作系统基础', kind: '课堂笔记 + 重点难点', date: '刚刚', status: '已完成', icon: '▤', color: 'blue' }); state.history = state.history.slice(0, 8); saveState(); renderOutputView(); showToast(isRerun ? '已重新生成学习成果' : '学习成果生成完成'); }, 1350); }
function openExistingOutput() { currentView = 'output'; document.getElementById('pageTitle').textContent = '学习成果'; renderOutputView(); }
function renderOutputView() { document.getElementById('viewRoot').innerHTML = renderOutput(); bindViewEvents(); }

function exportMarkdown() { const markdown = `# 第 04 讲 · 操作系统基础\n\n> 本节课介绍操作系统中的进程管理机制，重点讨论进程状态、线程模型、CPU 调度与临界区。\n\n## 一、进程是程序的动态执行\n\n程序是静态的指令集合，进程则是程序在处理器上执行时的动态实体。\n\n## 二、进程的五种基本状态\n\n- 新建\n- 就绪\n- 运行\n- 阻塞\n- 终止\n\n## 复习重点\n\n- 进程五状态模型\n- 进程与线程的区别\n- 时间片轮转调度\n`; const blob = new Blob([markdown], { type: 'text/markdown;charset=utf-8' }); const url = URL.createObjectURL(blob); const a = document.createElement('a'); a.href = url; a.download = '第04讲-操作系统基础.md'; a.click(); URL.revokeObjectURL(url); showToast('Markdown 文件已导出'); }
function formatSize(bytes) { if (bytes < 1024) return `${bytes} B`; if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} KB`; return `${(bytes / 1024 / 1024).toFixed(1)} MB`; }
function removeMaterial(id) { state.materials = state.materials.filter(item => item.id !== id); saveState(); render(); showToast('资料已删除'); }

document.querySelectorAll('.nav-item').forEach(btn => btn.addEventListener('click', () => setView(btn.dataset.view)));
async function openCourseSwitcher() {
  if (!apiOnline) return showToast('后端未连接，无法切换课程');
  try {
    const payload = await apiRequest('/api/courses');
    const choice = window.prompt(`输入课程 ID 切换，输入 new 创建课程：\n${(payload.items || []).map(item => `${item.id}: ${item.name}`).join('\n')}`);
    if (!choice) return;
    if (choice.trim().toLowerCase() === 'new') {
      const name = window.prompt('请输入新课程名称');
      if (!name) return;
      await apiRequest('/api/courses', { method: 'POST', body: JSON.stringify({ name, term: '未设置学期', chapter_count: 12 }) });
    } else {
      await apiRequest(`/api/courses/${Number(choice)}/active`, { method: 'PUT' });
    }
    state.selectedMaterialIds = [];
    latestResult = null;
    saveState();
    await bootstrapApp();
    showToast('课程已切换');
  } catch (error) { showToast(`课程切换失败：${error.message}`); }
}

function addTranscriptionActions() {
  document.querySelectorAll('.material-card[data-type="audio"]').forEach(card => {
    if (card.querySelector('[data-transcribe-material]')) return;
    const checkbox = card.querySelector('[data-select-material]');
    const materialId = Number(checkbox?.dataset.selectMaterial);
    if (!materialId || !apiOnline) return;
    const button = document.createElement('button');
    button.className = 'material-action';
    button.type = 'button';
    button.dataset.transcribeMaterial = String(materialId);
    button.textContent = '开始转写';
    button.addEventListener('click', () => transcribeMaterial(materialId, button));
    card.appendChild(button);
    const material = state.materials.find(item => Number(item.id) === materialId);
    if (material?.has_transcript) {
      const viewButton = document.createElement('button');
      viewButton.className = 'material-action material-action-secondary';
      viewButton.type = 'button';
      viewButton.textContent = '查看转写文本';
      viewButton.addEventListener('click', () => viewTranscript(materialId));
      card.appendChild(viewButton);
    }
  });
}

async function viewTranscript(materialId) {
  try {
    const payload = await apiRequest(`/api/materials/${materialId}/transcript`);
    openModal(`<div class="modal-header"><h2>${escapeHtml(payload.name)} · 转写文本</h2><button class="close-button" type="button">×</button></div><div class="modal-body"><pre class="transcript-content">${escapeHtml(payload.content)}</pre><div class="modal-footer"><button class="primary-button" data-modal-cancel>关闭</button></div></div>`);
    document.querySelector('[data-modal-cancel]')?.addEventListener('click', closeModal);
  } catch (error) { showToast(`读取转写文本失败：${error.message}`); }
}

function showFullTranscript(materialId, name, text) {
  // The API stores the complete transcript; this view keeps all recognized text visible.
  openModal(`<div class="modal-header"><h2>${escapeHtml(name || `录音 ${materialId}`)} · 转写文本</h2><button class="close-button" type="button">×</button></div><div class="modal-body"><pre class="transcript-content">${escapeHtml(text || '')}</pre><div class="modal-footer"><button class="primary-button" data-modal-cancel>关闭</button></div></div>`);
  document.querySelector('[data-modal-cancel]')?.addEventListener('click', closeModal);
}

async function transcribeMaterial(materialId, button) {
  button.disabled = true;
  button.textContent = '正在转写…';
  try {
    const payload = await apiRequest(`/api/materials/${materialId}/transcribe`, { method: 'POST' });
    const index = state.materials.findIndex(item => Number(item.id) === materialId);
    if (index >= 0) state.materials[index] = { ...state.materials[index], ...payload.item, transcribed: true, status: 'ready' };
    saveState();
    render();
    // Render first, then open the modal; render() replaces the view but keeps no modal DOM.
    try {
      const full = await apiRequest(`/api/materials/${materialId}/transcript`);
      showFullTranscript(materialId, full.name, full.content);
    } catch (_) {
      if (payload.transcript?.text) showFullTranscript(materialId, payload.item?.name, payload.transcript.text);
    }
    showToast('录音转写完成，已保留时间戳');
  } catch (error) {
    button.disabled = false;
    button.textContent = '重试转写';
    showToast(`录音转写失败：${error.message}`);
  }
}
// The workspace picker is rendered as a real menu so switching does not rely on IDs typed into a prompt.
async function openCourseSwitcher() {
  if (!apiOnline) return showToast('后端未连接，无法切换课程');
  const currentMenu = document.getElementById('courseMenu');
  if (currentMenu) {
    closeCourseMenu();
    return;
  }
  try {
    const payload = await apiRequest('/api/courses');
    const currentId = Number(document.getElementById('workspaceButton')?.dataset.courseId || payload.current_id);
    const menu = document.createElement('div');
    menu.id = 'courseMenu';
    menu.className = 'course-menu';
    menu.innerHTML = `<div class="course-menu-header"><span>我的课程</span><small>${(payload.items || []).length} 门课程</small></div><div class="course-menu-list">${(payload.items || []).map(item => `<button class="course-option ${Number(item.id) === currentId ? 'active' : ''}" type="button" data-course-id="${item.id}"><span class="course-option-mark">${Number(item.id) === currentId ? '✓' : ''}</span><span class="course-option-copy"><strong>${escapeHtml(item.name)}</strong><small>${escapeHtml(item.term || '未设置学期')} · ${item.chapter_count || 0} 个章节</small></span></button>`).join('')}</div><button class="course-create" type="button" data-create-course><span>＋</span>新建课程</button>`;
    document.querySelector('.workspace-switcher').appendChild(menu);
    document.getElementById('workspaceButton')?.classList.add('expanded');
    menu.querySelectorAll('[data-course-id]').forEach(option => option.addEventListener('click', () => switchCourse(Number(option.dataset.courseId))));
    menu.querySelector('[data-create-course]')?.addEventListener('click', openNewCourseModal);
  } catch (error) { showToast(`课程切换失败：${error.message}`); }
}

async function switchCourse(courseId) {
  try {
    await apiRequest(`/api/courses/${courseId}/active`, { method: 'PUT' });
    closeCourseMenu();
    state.selectedMaterialIds = [];
    latestResult = null;
    saveState();
    await bootstrapApp();
    showToast('课程已切换');
  } catch (error) { showToast(`课程切换失败：${error.message}`); }
}

function openNewCourseModal() {
  closeCourseMenu();
  openModal(`<div class="modal-header"><h2>新建课程</h2><button class="close-button" type="button">×</button></div><div class="modal-body"><div class="field"><label>课程名称</label><input id="newCourseName" maxlength="120" placeholder="例如：数据结构与算法" /></div><div class="field"><label>学期</label><input id="newCourseTerm" maxlength="60" placeholder="例如：2026 秋" /></div><div class="field"><label>章节数</label><input id="newCourseChapters" type="number" min="1" max="100" value="12" /></div><div class="modal-footer"><button class="secondary-button" data-modal-cancel>取消</button><button class="primary-button" data-confirm-course>创建课程</button></div></div>`);
  document.querySelector('[data-modal-cancel]')?.addEventListener('click', closeModal);
  document.querySelector('[data-confirm-course]')?.addEventListener('click', async () => {
    const name = document.getElementById('newCourseName')?.value.trim();
    const term = document.getElementById('newCourseTerm')?.value.trim() || '未设置学期';
    const chapterCount = Number(document.getElementById('newCourseChapters')?.value || 12);
    if (!name) return showToast('请输入课程名称');
    try {
      await apiRequest('/api/courses', { method: 'POST', body: JSON.stringify({ name, term, chapter_count: chapterCount }) });
      closeModal();
      state.selectedMaterialIds = [];
      latestResult = null;
      await bootstrapApp();
      showToast('课程已创建并切换');
    } catch (error) { showToast(`创建课程失败：${error.message}`); }
  });
}

function closeCourseMenu() {
  document.getElementById('courseMenu')?.remove();
  document.getElementById('workspaceButton')?.classList.remove('expanded');
}

document.getElementById('workspaceButton').addEventListener('click', openCourseSwitcher);
document.addEventListener('click', event => {
  if (!event.target.closest('.workspace-switcher')) closeCourseMenu();
});
function escapeHtml(value) {
  return String(value ?? '').replace(/[&<>'\"]/g, char => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', "'": '&#39;', '\"': '&quot;' }[char]));
}

function getResult() {
  return latestResult || { title: '第 04 讲 · 操作系统基础', summary: '本节围绕进程管理展开，核心是理解进程的生命周期、线程与进程的关系，以及操作系统如何通过调度实现资源共享。', sources: state.materials.length, knowledge: [], difficulty: [], outline: [], exercises: [], skill_executions: [] };
}

function renderPipelineStrip() {
  const result = getResult();
  const names = (result.skill_executions || []).map(item => item.skill || item).slice(0, 8);
  const labels = { DocumentParsingSkill: '解析课件', ContentFusionSkill: '融合资料', NoteGenerationSkill: '生成笔记', KnowledgeExtractionSkill: '提取知识点', DifficultyAnalysisSkill: '分析重点难点', ReviewOutlineSkill: '规划复习提纲', ExerciseGenerationSkill: '生成习题', QualityCheckSkill: '质量检查' };
  const items = names.length ? names : Object.values(labels);
  return `<div class="pipeline-strip"><div class="pipeline-strip-header"><strong>Agent 执行轨迹</strong><span>全部完成</span></div><div class="pipeline-steps">${items.map(item => `<span class="pipeline-step">${escapeHtml(labels[item] || item)}</span>`).join('')}</div></div>`;
}

function renderDynamicTab() {
  if (!latestResult) return null;
  const result = latestResult;
  if (state.activeTab === 'notes') return renderDynamicNotes(result);
  if (state.activeTab === 'knowledge') return `<div class="note-document"><h1>知识点总结</h1><p class="lead">${escapeHtml(result.summary)}</p><div class="keypoint-grid">${(result.knowledge || []).map(item => `<div class="keypoint"><strong>${escapeHtml(item.title)}</strong><small>${escapeHtml(item.summary)}</small><span class="source-ref">${escapeHtml(item.source)}</span></div>`).join('')}</div></div>`;
  if (state.activeTab === 'difficulty') return `<div class="note-document"><h1>重点难点分析</h1><p class="lead">Agent 根据资料中的强调、知识依赖、抽象程度和应用复杂度标记复习关注项。</p><div class="difficulty-list">${(result.difficulty || []).map(item => `<div class="difficulty-row"><span class="difficulty-label">${escapeHtml(item.label)}</span><p><strong>${escapeHtml(item.title)}</strong><br>${escapeHtml(item.detail)}${item.source ? `<br><span class="source-ref">${escapeHtml(item.source)}</span>` : ''}</p><span class="level ${String(item.level).includes('高') ? 'high' : String(item.level).includes('中') ? 'medium' : 'low'}">${escapeHtml(item.level)}</span></div>`).join('')}</div></div>`;
  if (state.activeTab === 'outline') return `<div class="note-document"><h1>复习提纲</h1><p class="lead">以下顺序根据本次资料中的知识关系生成。</p><div class="outline-list">${(result.outline || []).map(item => `<div class="outline-item"><div><strong>${escapeHtml(item.title)}</strong><small>${escapeHtml(item.detail)}</small>${item.source ? `<span class="source-ref">${escapeHtml(item.source)}</span>` : ''}</div><span class="level medium">${escapeHtml(item.time)}</span><span class="check-box"></span></div>`).join('')}</div></div>`;
  if (state.activeTab === 'exercises') return `<div class="note-document"><h1>课后习题</h1><p class="lead">共 ${(result.exercises || []).length} 题 · 题目与答案均依据当前资料生成</p><div class="exercise-list">${(result.exercises || []).map((item, index) => `<div class="exercise"><div class="exercise-top"><strong>${index + 1}. ${escapeHtml(item.question)}</strong><span class="exercise-type">${escapeHtml(item.type)}</span></div>${item.options?.length ? `<div class="exercise-options">${item.options.map((option, optionIndex) => `<span>${String.fromCharCode(65 + optionIndex)}. ${escapeHtml(option)}</span>`).join('')}</div>` : ''}<div class="answer"><strong>答案：${escapeHtml(item.answer)}</strong> · ${escapeHtml(item.explanation)}</div>${item.source ? `<span class="source-ref">${escapeHtml(item.source)}</span>` : ''}</div>`).join('')}</div></div>`;
  return `<div class="note-document"><h1>${escapeHtml(result.title)}</h1><p class="lead">${escapeHtml(result.summary)} 以下内容由课堂录音、课件和教材文本融合生成。</p><div class="note-section"><h3>一、进程是程序的动态执行</h3><p>程序是静态的指令集合，进程则是程序在处理器上执行时的动态实体。操作系统为每个进程维护进程控制块，记录状态、程序计数器、寄存器和资源使用情况。</p><span class="source-ref">录音 08:42</span><span class="source-ref">课件 P6</span></div><div class="note-section"><h3>二、进程的五种基本状态</h3><ul><li><strong>新建：</strong>进程正在被创建，尚未进入就绪队列。</li><li><strong>就绪：</strong>已具备运行条件，等待调度器分配 CPU。</li><li><strong>运行：</strong>进程正在占用 CPU 执行指令。</li><li><strong>阻塞：</strong>等待 I/O 或其他事件，暂时无法继续执行。</li><li><strong>终止：</strong>进程完成任务或因异常退出。</li></ul><span class="source-ref">录音 19:06</span><span class="source-ref">课件 P10–P11</span></div><div class="note-section"><h3>三、线程与进程的关系</h3><p>线程是进程内部的执行单元。同一进程中的线程共享代码段、数据段和打开的文件，但拥有独立的栈和程序计数器。多线程可以提升并发性，但访问共享数据时必须进行同步。</p><span class="source-ref">课件 P12</span></div></div>`;
}

function renderDynamicNotes(result) {
  const evidence = (result.source_materials || []).map(item => `<div class="keypoint"><strong>${escapeHtml(item.name)}</strong><small>${escapeHtml(item.preview || '文件已接收，等待解析器提取文本。')}</small><span class="source-ref">${escapeHtml(item.tag || '课堂资料')}</span></div>`).join('');
  const transcripts = (result.source_materials || []).filter(item => item.type === 'audio' && item.content).map(item => `<section class="transcript-output"><h3>${escapeHtml(item.name)} · 完整录音转写</h3><pre>${escapeHtml(item.content)}</pre></section>`).join('');
  const notes = (result.notes || []).map((item, index) => `<div class="note-section"><h3>${index + 1}、${escapeHtml(item.title)}</h3><p>${escapeHtml(item.content)}</p>${item.bullet_points?.length ? `<ul>${item.bullet_points.map(point => `<li>${escapeHtml(point)}</li>`).join('')}</ul>` : ''}<span class="source-ref">${escapeHtml(item.source)}</span></div>`).join('');
  const fallbackDetail = result.llm?.fallback_detail || (result.llm?.configured ? '模型请求失败，系统已自动降级。' : '尚未配置可用的大语言模型。');
  const qualityWarnings = result.quality?.warnings || [];
  const fallbackNotice = result.generation_mode === 'local_fallback'
    ? `<div class="note-section"><h3>生成内容待改进</h3><p>当前结果仅为原文抽取，不是完整的语义整理。${escapeHtml(fallbackDetail)} 请在设置页测试连接后重新生成。</p></div>`
    : qualityWarnings.length ? `<div class="note-section"><h3>质量检查提示</h3><ul>${qualityWarnings.map(text => `<li>${escapeHtml(text)}</li>`).join('')}</ul></div>` : '';
  return `<div class="note-document"><h1>${escapeHtml(result.title)}</h1><p class="lead">${escapeHtml(result.summary)} ${result.generated_from_upload ? '已使用你上传的资料内容生成。' : '当前使用课程默认资料生成。'}</p>${notes || '<div class="empty-state">没有生成笔记章节。</div>'}${fallbackNotice}${transcripts}<div class="note-section"><h3>本次生成依据 · ${result.sources || 0} 份资料</h3><div class="keypoint-grid">${evidence || '<div class="empty-state">没有可用的资料文本。</div>'}</div></div></div>`;
}

function setBackendStatus(mode, label) {
  const node = document.getElementById('backendStatus');
  if (!node) return;
  node.className = `backend-status ${mode}`;
  node.querySelector('span').textContent = label;
}

async function apiRequest(path, options = {}) {
  const response = await fetch(path, { ...options, headers: { ...(options.body instanceof FormData ? {} : { 'Content-Type': 'application/json' }), ...(options.headers || {}) } });
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(payload.error || `HTTP ${response.status}`);
  return payload;
}

async function bootstrapApp() {
  render();
  setBackendStatus('checking', '正在连接后端');
  try {
    const payload = await apiRequest('/api/bootstrap');
    apiOnline = true;
    state.materials = payload.materials || state.materials;
    state.history = payload.history || state.history;
    latestResult = payload.latest_result || latestResult;
    updateWorkspace(payload.course);
    saveState();
    setBackendStatus('online', '后端已连接');
    render();
  } catch (error) {
    apiOnline = false;
    setBackendStatus('offline', '离线演示模式');
  }
}

function updateWorkspace(course) {
  if (!course) return;
  const button = document.getElementById('workspaceButton');
  if (!button) return;
  const copy = button.querySelector('.workspace-copy');
  if (!copy) return;
  const title = copy.querySelector('strong');
  const subtitle = copy.querySelector('small');
  if (title) title.textContent = course.name || '未命名课程';
  if (subtitle) subtitle.textContent = `${course.term || '未设置学期'} · ${course.chapter_count || 0} 个章节`;
  button.dataset.courseId = String(course.id || '');
  const courseSetting = document.querySelector('[data-action="open-course"]');
  if (courseSetting) courseSetting.setAttribute('title', `当前工作区：${course.name || '未命名课程'}`);
}

function showGenerationLoading(isRerun) {
  currentView = 'output';
  document.getElementById('pageTitle').textContent = '学习成果';
  document.getElementById('viewRoot').innerHTML = `<div class="generation-card"><h2>${isRerun ? '正在重新生成学习成果' : 'Agent 正在编排学习任务'}</h2><p>系统会按顺序执行资料解析、内容融合、笔记生成和质量检查。</p><div class="generation-live-list"><div class="generation-live-step done">✓ 读取当前课程资料</div><div class="generation-live-step done">✓ 规划 Agent Skill 调用顺序</div><div class="generation-live-step active"><span class="spinner"></span> 正在生成结构化笔记与复习内容</div><div class="generation-live-step">○ 等待质量检查完成</div></div></div>`;
}

async function runGeneration(isRerun = false) {
  showGenerationLoading(isRerun);
  if (!apiOnline) {
    setView('materials');
    showToast('后端尚未连接，无法生成学习成果，请确认服务运行后刷新页面');
    return;
  }
  try {
    const selectedIds = (state.selectedMaterialIds || []).filter(id => state.materials.some(item => item.id === id));
    const selectedItems = state.materials.filter(item => selectedIds.includes(item.id));
    const title = selectedItems.length === 1 ? selectedItems[0].name.replace(/\.[^.]+$/, '') : '课堂学习成果';
    const payload = await apiRequest('/api/tasks/generate', { method: 'POST', body: JSON.stringify({ title, kind: '课堂笔记 + 重点难点', rerun: isRerun, material_ids: selectedIds.length ? selectedIds : undefined }) });
    activeTaskId = payload.id;
    latestResult = payload.result;
    state.generated = true;
    const historyPayload = await apiRequest('/api/history');
    state.history = historyPayload.items || state.history;
    saveState();
    renderOutputView();
    showToast(payload.result.generation_mode === 'llm'
      ? (isRerun ? '大语言模型已重新生成学习成果' : '大语言模型生成完成')
      : `模型未完成生成，当前为原文抽取：${payload.result.llm?.fallback_detail || '请检查模型连接后重新生成'}`);
  } catch (error) {
    showToast(`后端任务失败：${error.message}`);
    if (/无效 ID|部分资料不存在|不属于当前课程/.test(error.message || '')) {
      state.selectedMaterialIds = [];
      saveState();
      showToast('已清理失效资料选择，请重新勾选当前课程资料后生成');
    }
    state.selectedMaterialIds = [];
    saveState();
    setTimeout(() => renderOutputView(), 500);
  }
}

function openUploadModal() {
  openModal(`<div class="modal-header"><h2>添加课堂资料</h2><button class="close-button" type="button">×</button></div><div class="modal-body"><div class="drop-zone" id="dropZone"><div class="drop-icon">⇧</div><strong>拖拽文件到这里，或点击选择</strong><small>支持 MP3、WAV、PDF、PPTX、DOCX、TXT</small><input id="fileInput" type="file" multiple accept=".mp3,.wav,.pdf,.pptx,.docx,.txt" /></div><div class="progress-note" id="uploadProgress">正在上传并解析资料…</div><div class="modal-footer"><button class="secondary-button" data-modal-cancel>取消</button><button class="primary-button" data-confirm-upload>开始解析</button></div></div>`);
  const zone = document.getElementById('dropZone');
  const input = document.getElementById('fileInput');
  zone.addEventListener('click', () => input.click());
  input.addEventListener('change', () => { if (input.files.length) { zone.querySelector('strong').textContent = `已选择 ${input.files.length} 个文件`; zone.querySelector('small').textContent = Array.from(input.files).map(file => file.name).join('、'); } });
  document.querySelector('[data-modal-cancel]').addEventListener('click', closeModal);
  document.querySelector('[data-confirm-upload]').addEventListener('click', async () => {
    if (!input.files.length) return showToast('请先选择文件');
    const progress = document.getElementById('uploadProgress'); progress.style.display = 'block';
    try {
      const addedIds = [];
      if (apiOnline) {
        for (const file of input.files) { const form = new FormData(); form.append('file', file); const added = await apiRequest('/api/materials', { method: 'POST', body: form }); addedIds.push(added.item.id); }
        const payload = await apiRequest('/api/materials'); state.materials = payload.items || state.materials; saveState();
      } else {
        Array.from(input.files).forEach((file, index) => { const id = Date.now() + index; const ext = file.name.split('.').pop().toLowerCase(); const type = ['mp3', 'wav'].includes(ext) ? 'audio' : ext === 'pdf' ? 'pdf' : ext === 'pptx' ? 'ppt' : 'text'; state.materials.unshift({ id, name: file.name, type, size: formatSize(file.size), date: '刚刚', tag: type === 'audio' ? '课堂录音' : type === 'text' ? '教材文本' : '课件', status: 'ready' }); addedIds.push(id); }); saveState();
      }
      state.selectedMaterialIds = addedIds; saveState(); closeModal(); setView('materials'); showToast('资料解析完成，已自动选为本次生成来源');
    } catch (error) { showToast(`上传失败：${error.message}`); }
  });
}

function openTextModal() {
  openModal(`<div class="modal-header"><h2>粘贴课堂文本</h2><button class="close-button" type="button">×</button></div><div class="modal-body"><div class="field"><label>内容标题</label><input id="textTitle" placeholder="例如：第 04 讲课堂补充" /></div><div class="field"><label>课堂内容</label><textarea id="textContent" placeholder="粘贴课堂板书、教材摘录或自己的速记…"></textarea></div><div class="modal-footer"><button class="secondary-button" data-modal-cancel>取消</button><button class="primary-button" data-confirm-text>保存文本</button></div></div>`);
  document.querySelector('[data-modal-cancel]').addEventListener('click', closeModal);
  document.querySelector('[data-confirm-text]').addEventListener('click', async () => {
    const title = document.getElementById('textTitle').value.trim() || '课堂补充文本'; const content = document.getElementById('textContent').value.trim();
    if (!content) return showToast('请填写课堂内容');
    try {
      let addedId;
      if (apiOnline) { const payload = await apiRequest('/api/materials', { method: 'POST', body: JSON.stringify({ name: title, content, tag: '学生输入' }) }); state.materials.unshift(payload.item); addedId = payload.item.id; }
      else { addedId = Date.now(); state.materials.unshift({ id: addedId, name: `${title}.txt`, type: 'text', size: formatSize(new Blob([content]).size), date: '刚刚', tag: '学生输入', status: 'ready' }); }
      state.selectedMaterialIds = [addedId];
      saveState(); closeModal(); setView('materials'); showToast('文本已保存到课堂资料');
    } catch (error) { showToast(`保存失败：${error.message}`); }
  });
}

function openSkillModal(skill) {
  const skillName = ({ '课堂笔记生成': 'NoteGenerationSkill', '知识点提取': 'KnowledgeExtractionSkill', '重点难点分析': 'DifficultyAnalysisSkill', '课后习题生成': 'ExerciseGenerationSkill' })[skill] || skill;
  openModal(`<div class="modal-header"><h2>${escapeHtml(skill)} · 配置</h2><button class="close-button" type="button">×</button></div><div class="modal-body"><div class="field"><label>系统提示词</label><textarea id="skillPrompt">你是一名严谨的大学课程助教。只根据已提供的课堂资料生成结果，保留关键来源引用，避免补写资料中没有的事实。</textarea></div><div class="field"><label>输出粒度</label><select id="skillGranularity"><option value="standard">标准详尽</option><option value="quick">快速复习</option><option value="deep">深度讲解</option></select></div><div class="field"><label>来源引用策略</label><select id="skillSource"><option value="timestamp_and_page">录音时间戳 + 课件页码</option><option value="page_only">只引用课件页码</option></select></div><div class="modal-footer"><button class="secondary-button" data-modal-cancel>取消</button><button class="primary-button" data-save-skill>保存配置</button></div></div>`);
  document.querySelector('[data-modal-cancel]').addEventListener('click', closeModal);
  document.querySelector('[data-save-skill]').addEventListener('click', async () => { const config = { system_prompt: document.getElementById('skillPrompt').value, granularity: document.getElementById('skillGranularity').value, source_policy: document.getElementById('skillSource').value }; try { if (apiOnline) await apiRequest(`/api/skills/${skillName}`, { method: 'PUT', body: JSON.stringify(config) }); closeModal(); showToast(`${skill} 配置已保存`); } catch (error) { showToast(`保存失败：${error.message}`); } });
}

function removeMaterial(id) {
  const finish = () => { state.materials = state.materials.filter(item => item.id !== id); state.selectedMaterialIds = (state.selectedMaterialIds || []).filter(value => value !== id); saveState(); render(); showToast('资料已删除'); };
  if (apiOnline) apiRequest(`/api/materials/${id}`, { method: 'DELETE' }).then(finish).catch(error => showToast(`删除失败：${error.message}`)); else finish();
}

function exportMarkdown() {
  const result = getResult();
  const markdown = `# ${result.title}\n\n> ${result.summary}\n\n## 课堂笔记\n\n${(result.notes || []).map(item => `### ${item.title}\n\n${item.content}\n\n来源：${item.source}`).join('\n\n')}\n\n## 核心知识点\n\n${(result.knowledge || []).map(item => `- **${item.title}**：${item.summary}（${item.source}）`).join('\n')}\n\n## 复习重点\n\n${(result.difficulty || []).map(item => `- ${item.title}：${item.detail}（${item.source || ''}）`).join('\n')}\n`;
  const blob = new Blob([markdown], { type: 'text/markdown;charset=utf-8' }); const url = URL.createObjectURL(blob); const anchor = document.createElement('a'); anchor.href = url; anchor.download = `${String(result.title || '课堂学习成果').replace(/[\\/:*?"<>|]/g, '-')}.md`; anchor.click(); URL.revokeObjectURL(url); showToast('Markdown 文件已导出');
}

function handleAction(action, skill) {
  if (action === 'open-upload') return openUploadModal();
  if (action === 'open-text') return openTextModal();
  if (action === 'generate' || action === 'rerun') return runGeneration(action === 'rerun');
  if (action === 'open-output') return openExistingOutput();
  if (action === 'export') return exportMarkdown();
  if (action === 'edit-output') return openEditModal();
  if (action === 'clear-history') { const done = () => { state.history = []; saveState(); render(); showToast('生成记录已清空'); }; if (apiOnline) apiRequest('/api/history', { method: 'DELETE' }).then(done).catch(error => showToast(`清空失败：${error.message}`)); else done(); return; }
  if (action === 'show-skill-spec') return openSkillModal(skill || '课堂笔记生成');
  if (action === 'open-course') {
    return showToast(`当前工作区：${document.querySelector('#workspaceButton .workspace-copy strong')?.textContent || '未命名课程'}`);
  }
  if (action === 'save-settings') return showToast('生成偏好已保存');
  if (action === 'save-llm') return saveLlmConfig();
  if (action === 'test-llm') return testLlmConnection();
  if (action === 'remove-llm') return removeLlmConfig();
}

async function saveLlmConfig() {
  const provider = document.getElementById('llmProvider')?.value || 'openai';
  const model = document.getElementById('llmModel')?.value.trim() || '';
  const apiKey = document.getElementById('llmApiKey')?.value.trim() || '';
  const baseUrl = document.getElementById('llmBaseUrl')?.value.trim() || '';
  if (!model) return showToast('请填写模型名');
  if (!apiKey && (!llmStatus?.has_api_key || provider !== llmStatus?.provider)) return showToast('首次配置或切换服务商时必须填写新的 API Key');
  try {
    const payload = await apiRequest('/api/llm/config', { method: 'PUT', body: JSON.stringify({ provider, model, api_key: apiKey, base_url: baseUrl }) });
    llmStatus = { ...payload.config, connection_status: 'untested' };
    setBackendStatus('online', '模型配置已保存 · 尚未测试');
    render();
    showToast('模型配置已加密保存');
  } catch (error) { showToast(`保存失败：${error.message}`); }
}

async function testLlmConnection() {
  try {
    await apiRequest('/api/llm/test', { method: 'POST' });
    llmStatus = { ...(llmStatus || {}), connection_status: 'success' };
    setBackendStatus('online', '后端与模型已连接');
    render();
    showToast('模型连接测试成功');
  } catch (error) {
    llmStatus = { ...(llmStatus || {}), connection_status: 'failed' };
    setBackendStatus('online', '模型连接测试失败');
    render();
    showToast(`连接失败：${error.message}`);
  }
}

async function removeLlmConfig() {
  if (!window.confirm('确定移除当前账号保存的模型配置吗？')) return;
  try {
    const payload = await apiRequest('/api/llm/config', { method: 'DELETE' });
    llmStatus = payload.config;
    setBackendStatus('online', '后端已连接 · 模型未配置');
    render();
    showToast('模型配置已移除');
  } catch (error) { showToast(`移除失败：${error.message}`); }
}

async function apiRequest(path, options = {}) {
  const headers = { ...(options.headers || {}) };
  if (!(options.body instanceof FormData) && options.body !== undefined) headers['Content-Type'] = 'application/json';
  const token = localStorage.getItem(AUTH_TOKEN_KEY);
  if (token) headers.Authorization = `Bearer ${token}`;
  const response = await fetch(`${API_BASE}${path}`, { ...options, headers });
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) {
    if (response.status === 401) { localStorage.removeItem(AUTH_TOKEN_KEY); currentUser = null; apiOnline = false; renderAuthScreen('login', payload.detail || '请重新登录'); }
    const detail = payload.detail;
    const message = typeof detail === 'string' ? detail
      : Array.isArray(detail) ? detail.map(item => {
        if (typeof item === 'string') return item;
        if (!item || typeof item !== 'object') return String(item);
        const field = Array.isArray(item.loc) ? item.loc.filter(part => part !== 'body').join('.') : '';
        const text = item.msg || item.message || JSON.stringify(item);
        return field ? `${field}：${text}` : text;
      }).join('；')
      : detail && typeof detail === 'object' ? (detail.message || detail.msg || JSON.stringify(detail))
      : payload.error || `HTTP ${response.status}`;
    throw new Error(message);
  }
  return payload;
}

function renderAuthScreen(mode = 'login', message = '') {
  const isLogin = mode === 'login';
  const root = document.getElementById('authRoot');
  root.innerHTML = `<div class="auth-backdrop"><section class="auth-brand-panel"><div class="auth-brand"><div class="brand-mark">课</div><div><strong>课序</strong><small>Agent learning studio</small></div></div><div class="auth-message"><span class="eyebrow">FOCUS YOUR LEARNING</span><h1>让每一次课堂记录，都成为下一次进步。</h1><p>上传录音、课件或教材内容，交给 Agent Skill 整理成清晰、可复习的学习成果。</p></div><div class="auth-points"><span>多来源资料融合</span><span>可追溯来源引用</span></div></section><section class="auth-form-panel"><div class="auth-card"><h2>${isLogin ? '欢迎回来' : '创建你的工作区'}</h2><p>${isLogin ? '登录后继续整理你的课堂内容。' : '注册一个账号，开始建立个人学习档案。'}</p><div class="auth-tabs"><button class="auth-tab ${isLogin ? 'active' : ''}" data-auth-mode="login">登录</button><button class="auth-tab ${!isLogin ? 'active' : ''}" data-auth-mode="register">注册</button></div><form id="authForm"><div class="field ${isLogin ? '' : 'hidden'}"><label>用户名或邮箱</label><input id="authIdentifier" autocomplete="username" placeholder="输入用户名或邮箱" /></div><div class="field ${isLogin ? 'hidden' : ''}"><label>用户名</label><input id="authUsername" autocomplete="username" placeholder="2-30 个字符" /></div><div class="field ${isLogin ? 'hidden' : ''}"><label>邮箱</label><input id="authEmail" type="email" autocomplete="email" placeholder="name@example.com" /></div><div class="field ${isLogin ? 'hidden' : ''}"><label>显示名称</label><input id="authDisplayName" placeholder="例如：林晓同学" /></div><div class="field"><label>密码</label><input id="authPassword" type="password" autocomplete="${isLogin ? 'current-password' : 'new-password'}" placeholder="至少 6 位字符" /></div><div class="auth-error" id="authError">${escapeHtml(message)}</div><button class="primary-button auth-submit" type="submit">${isLogin ? '登录课序' : '创建账号'}</button></form><div class="auth-demo">登录后可以使用课程资料、Agent Skill 和生成记录等完整功能。密码只以哈希形式保存在本地数据库中。</div></div></section></div>`;
  root.querySelectorAll('[data-auth-mode]').forEach(button => button.addEventListener('click', () => renderAuthScreen(button.dataset.authMode)));
  root.querySelector('#authForm').addEventListener('submit', event => submitAuth(event, mode));
}

async function submitAuth(event, mode) {
  event.preventDefault();
  const form = event.currentTarget;
  const submit = form.querySelector('button[type="submit"]');
  const errorNode = document.getElementById('authError');
  submit.disabled = true;
  submit.textContent = mode === 'login' ? '正在登录…' : '正在创建…';
  errorNode.textContent = '';
  try {
    const body = mode === 'login'
      ? { identifier: document.getElementById('authIdentifier').value.trim(), password: document.getElementById('authPassword').value }
      : { username: document.getElementById('authUsername').value.trim(), email: document.getElementById('authEmail').value.trim(), display_name: document.getElementById('authDisplayName').value.trim(), password: document.getElementById('authPassword').value };
    const payload = await apiRequest(`/api/auth/${mode}`, { method: 'POST', body: JSON.stringify(body) });
    localStorage.setItem(AUTH_TOKEN_KEY, payload.token);
    currentUser = payload.user;
    document.getElementById('authRoot').innerHTML = '';
    await bootstrapApp();
    showToast(mode === 'login' ? '登录成功' : '注册成功，欢迎使用课序');
  } catch (error) {
    errorNode.textContent = error.message;
    submit.disabled = false;
    submit.textContent = mode === 'login' ? '登录课序' : '创建账号';
  }
}

async function bootstrapApp() {
  render();
  if (!localStorage.getItem(AUTH_TOKEN_KEY)) {
    setBackendStatus('offline', '请先登录');
    renderAuthScreen('login');
    return;
  }
  setBackendStatus('checking', '正在验证登录');
  try {
    const mePayload = await apiRequest('/api/auth/me');
    currentUser = mePayload.user;
    const payload = await apiRequest('/api/bootstrap');
    apiOnline = true;
    llmStatus = payload.llm || null;
    coursePermissions = payload.permissions || {};
    state.materials = payload.materials || state.materials;
    state.selectedMaterialIds = (state.selectedMaterialIds || []).filter(id => state.materials.some(item => item.id === id));
    state.history = payload.history || state.history;
    latestResult = payload.latest_result || latestResult;
    updateWorkspace(payload.course);
    saveState();
    updateUserChip();
    setBackendStatus('online', llmStatus?.configured ? '后端与模型已连接' : '后端已连接 · 模型未配置');
    render();
    if (['homework', 'classroom'].includes(currentView)) await loadRolePortal();
  } catch (error) {
    if (localStorage.getItem(AUTH_TOKEN_KEY)) {
      setBackendStatus('offline', '后端不可用');
      showToast('后端暂时不可用，请检查服务是否启动');
    }
  }
}

function updateUserChip() {
  if (!currentUser) return;
  const name = document.getElementById('userDisplayName');
  const account = document.getElementById('userAccount');
  if (name) name.textContent = currentUser.display_name || currentUser.username;
  if (account) account.textContent = currentUser.email || currentUser.username;
  document.querySelector('[data-view="classroom"]').hidden = currentUser.role !== 'admin';
  document.getElementById('assistantLauncher').hidden = false;
}

async function logoutUser() {
  try { if (localStorage.getItem(AUTH_TOKEN_KEY)) await apiRequest('/api/auth/logout', { method: 'POST' }); } catch (_) { /* token cleanup continues */ }
  localStorage.removeItem(AUTH_TOKEN_KEY);
  currentUser = null;
  latestResult = null;
  assistantMessages = [];
  document.getElementById('assistantPanel').hidden = true;
  document.getElementById('assistantLauncher').hidden = true;
  renderAuthScreen('login', '你已退出登录');
  setBackendStatus('offline', '请先登录');
}

function currentCourseId() { return Number(document.getElementById('workspaceButton')?.dataset.courseId || 0); }

async function loadRolePortal() {
  const requestId = ++portalRequestId;
  const view = currentView;
  const courseId = currentCourseId();
  rolePortal = { loading: true, error: '', questions: [], reports: null, members: [], users: [] };
  render();
  try {
    if (!apiOnline || !courseId) throw new Error('请先登录并选择课程');
    let data;
    if (view === 'classroom') {
      if (currentUser?.role !== 'admin') throw new Error('只有管理员可以管理班级成员');
      const [members, users] = await Promise.all([apiRequest(`/api/courses/${courseId}/members`), apiRequest('/api/admin/users')]);
      data = { members: members.items || [], users: users.items || [] };
    } else {
      const manager = !!coursePermissions.manage_course;
      const [questions, reports] = await Promise.all([
        apiRequest(`/api/courses/${courseId}/questions?include_answers=${manager}`),
        manager ? apiRequest(`/api/courses/${courseId}/quiz/analysis`) : apiRequest(`/api/courses/${courseId}/wrong-answers`)
      ]);
      data = { questions: questions.items || [], reports };
    }
    if (requestId === portalRequestId && view === currentView) rolePortal = { ...rolePortal, ...data, loading: false };
  } catch (error) {
    if (requestId === portalRequestId) rolePortal = { ...rolePortal, loading: false, error: error.message };
  }
  if (requestId === portalRequestId && view === currentView) render();
}

function renderHomework() {
  const manager = !!coursePermissions.manage_course;
  const head = `<section class="page-heading"><div><h1>${manager ? '课后习题与学情' : '课后习题'}</h1><p>${manager ? '发布习题，查看学生提交、薄弱知识点和复习建议。' : '完成老师发布的练习，提交后查看结果与错题。'}</p></div><button class="secondary-button" data-portal-refresh>刷新</button></section>`;
  if (rolePortal.loading) return head + '<div class="empty-state">正在读取课后习题…</div>';
  if (rolePortal.error) return head + `<div class="empty-state">${escapeHtml(rolePortal.error)}</div>`;
  const questions = rolePortal.questions;
  const questionCards = questions.map((q, index) => `<article class="exercise"><div class="exercise-top"><strong>${index + 1}. ${escapeHtml(q.question)}</strong><span class="exercise-type">${escapeHtml(q.knowledge_point || '综合练习')}</span></div>${q.options.length ? `<div class="exercise-options">${q.options.map((text, i) => `<span>${String.fromCharCode(65 + i)}. ${escapeHtml(text)}</span>`).join('')}</div>` : ''}${manager ? `<div class="answer">答案：${escapeHtml(q.answer)} · ${escapeHtml(q.explanation || '')}</div>` : `<div class="field"><label>你的答案${q.question_type === 'short' ? '（简答题需老师复核）' : '（选择题填写字母，多选例如 AC）'}</label><input data-quiz-answer="${q.id}" maxlength="3000" autocomplete="off" /></div>`}</article>`).join('');
  const editor = manager ? `<article class="panel portal-panel"><h3>发布新习题</h3><form id="publishQuestionForm"><div class="portal-form-grid"><div class="field"><label>知识点</label><input name="knowledge_point" required maxlength="160" /></div><div class="field"><label>题型</label><select name="question_type"><option value="single">单选题</option><option value="multiple">多选题</option><option value="true_false">判断题</option><option value="short">简答题</option></select></div></div><div class="field"><label>题目</label><textarea name="question" required maxlength="2000"></textarea></div><div class="field"><label>选项（选择题每行一个，不需要填写字母前缀）</label><textarea name="options"></textarea></div><div class="field"><label>正确答案（选择题填字母，判断题填写“正确”或“错误”）</label><input name="answer" required maxlength="1000" /></div><div class="field"><label>答案解析</label><textarea name="explanation" required maxlength="3000"></textarea></div><button class="primary-button" type="submit">发布课后习题</button></form></article>` : '';
  let analysis = '';
  if (manager && rolePortal.reports) {
    const r = rolePortal.reports;
    analysis = `<article class="panel portal-panel"><h3>学生具体分析</h3><p>${escapeHtml(r.basis)}</p><div class="portal-summary">班级学生 ${r.student_count} 人 · 已提交 ${r.submitted_count} 人 · 未提交 ${r.pending_count} 人 · 客观题平均正确率 ${r.average_accuracy ?? '暂无'}${r.average_accuracy === null ? '' : '%'}</div>${r.students.map(s => `<details class="student-report"><summary><strong>${escapeHtml(s.display_name || s.username)}</strong> · ${s.submission_count ? `已提交 ${s.submission_count} 次 · 最近作答 ${s.answered}/${s.question_count} 题 · 客观题正确率 ${s.accuracy === null ? '暂无' : s.accuracy + '%'}` : '尚未提交'}</summary><ul>${s.suggestions.map(t => `<li>${escapeHtml(t)}</li>`).join('')}</ul>${s.answers.map(a => `<div class="portal-answer"><strong>${escapeHtml(a.question)}</strong><p>学生答案：${escapeHtml(a.submitted_answer || '未作答')} · ${a.question_type === 'short' ? '待教师复核' : a.is_correct ? '正确' : '错误'}</p><small>参考答案：${escapeHtml(a.reference_answer)}；${escapeHtml(a.explanation || '')}</small></div>`).join('')}</details>`).join('') || '<div class="empty-state">请联系管理员将学生加入本课程。</div>'}</article>`;
  } else if (rolePortal.reports?.items?.length) {
    analysis = `<article class="panel portal-panel"><h3>我的错题回顾</h3>${rolePortal.reports.items.map(q => `<div class="portal-answer"><strong>${escapeHtml(q.question)}</strong><p>我的答案：${escapeHtml(q.submitted_answer || '未作答')}；参考答案：${escapeHtml(q.answer)}</p><small>${escapeHtml(q.explanation || '')}</small></div>`).join('')}</article>`;
  }
  return head + `<div class="portal-layout"><article class="panel portal-panel"><h3>已发布习题</h3>${questionCards || '<div class="empty-state">老师还没有发布习题。</div>'}${!manager && questions.length ? '<button class="primary-button" data-submit-quiz>提交本次练习</button><div id="quizFeedback" class="portal-summary" role="status"></div>' : ''}</article>${editor}${analysis}</div>`;
}

function renderClassroom() {
  if (currentUser?.role !== 'admin') return '<div class="empty-state">只有管理员可以管理班级成员。</div>';
  const head = '<section class="page-heading"><div><h1>班级成员管理</h1><p>为当前课程增加、移除学生，或安排课程教师；移除成员不会删除账号和历史答题记录。</p></div><button class="secondary-button" data-portal-refresh>刷新</button></section>';
  if (rolePortal.loading) return head + '<div class="empty-state">正在读取班级成员…</div>';
  if (rolePortal.error) return head + `<div class="empty-state">${escapeHtml(rolePortal.error)}</div>`;
  const available = rolePortal.users.filter(u => !rolePortal.members.some(m => m.id === u.id));
  return head + `<div class="portal-layout"><article class="panel portal-panel"><h3>当前课程成员</h3>${rolePortal.members.map(m => `<div class="portal-member"><div><strong>${escapeHtml(m.display_name || m.username)}</strong><small>${escapeHtml(m.email)} · ${m.course_role === 'teacher' ? '课程教师' : '学生'}</small></div>${m.course_role === 'student' ? `<button class="text-button" data-remove-member="${m.id}">移出班级</button>` : ''}</div>`).join('') || '<div class="empty-state">当前没有班级成员。</div>'}</article><article class="panel portal-panel"><h3>添加已注册人员</h3><form id="addMemberForm"><div class="field"><label>选择账号</label><select name="user_id" required>${available.map(u => `<option value="${u.id}" data-system-role="${escapeHtml(u.role)}">${escapeHtml(u.display_name || u.username)} · ${escapeHtml(u.email)}（${u.role === 'teacher' ? '教师' : u.role === 'admin' ? '管理员' : '学生'}）</option>`).join('')}</select></div><div class="field"><label>班级身份</label><select name="role"><option value="student">学生</option><option value="teacher">课程教师</option></select></div><button class="primary-button" type="submit" ${available.length ? '' : 'disabled'}>加入当前课程</button></form><h3>账号角色设置</h3><form id="accountRoleForm"><div class="field"><label>账号</label><select name="user_id">${rolePortal.users.filter(u => u.id !== currentUser.id).map(u => `<option value="${u.id}">${escapeHtml(u.display_name || u.username)} · ${escapeHtml(u.role)}</option>`).join('')}</select></div><div class="field"><label>设置身份</label><select name="role"><option value="student">学生</option><option value="teacher">教师</option></select></div><button class="secondary-button" type="submit">更新账号身份</button></form></article></div>`;
}

function bindRolePortal() {
  document.querySelector('[data-portal-refresh]')?.addEventListener('click', loadRolePortal);
  document.getElementById('publishQuestionForm')?.addEventListener('submit', async event => {
    event.preventDefault();
    const form = event.currentTarget;
    const button = form.querySelector('button[type="submit"]');
    const data = new FormData(form);
    button.disabled = true;
    try {
      await apiRequest(`/api/courses/${currentCourseId()}/questions`, { method: 'POST', body: JSON.stringify({ knowledge_point: data.get('knowledge_point'), question_type: data.get('question_type'), question: data.get('question'), options: String(data.get('options') || '').split('\n').map(s => s.trim()).filter(Boolean), answer: data.get('answer'), explanation: data.get('explanation'), difficulty: 'medium' }) });
      showToast('课后习题已发布，学生可以开始作答'); await loadRolePortal();
    } catch (error) { showToast(error.message); button.disabled = false; }
  });
  document.querySelector('[data-submit-quiz]')?.addEventListener('click', async event => {
    const button = event.currentTarget; button.disabled = true;
    const answers = Object.fromEntries(Array.from(document.querySelectorAll('[data-quiz-answer]')).map(i => [i.dataset.quizAnswer, i.value.trim()]));
    try {
      const result = await apiRequest(`/api/courses/${currentCourseId()}/quiz/submit`, { method: 'POST', body: JSON.stringify({ answers }) });
      const objectiveCount = rolePortal.questions.filter(q => q.question_type !== 'short').length;
      document.getElementById('quizFeedback').textContent = `提交成功，记录编号 ${result.attempt_id}。${objectiveCount === rolePortal.questions.length ? `本次答对 ${result.score}/${result.total} 题（${result.percentage}%）。` : '包含简答题，请老师结合答案复核。'} 可点击刷新查看错题回顾。`;
    } catch (error) { showToast(error.message); } finally { button.disabled = false; }
  });
  document.getElementById('addMemberForm')?.addEventListener('submit', async event => {
    event.preventDefault(); const data = new FormData(event.currentTarget);
    try { await apiRequest(`/api/courses/${currentCourseId()}/members`, { method: 'POST', body: JSON.stringify({ user_id: Number(data.get('user_id')), role: data.get('role') }) }); showToast('成员已加入班级'); await loadRolePortal(); } catch (error) { showToast(error.message); }
  });
  document.getElementById('accountRoleForm')?.addEventListener('submit', async event => {
    event.preventDefault(); const data = new FormData(event.currentTarget);
    try { await apiRequest(`/api/admin/users/${Number(data.get('user_id'))}/role`, { method: 'PUT', body: JSON.stringify({ role: data.get('role') }) }); showToast('账号身份已更新'); await loadRolePortal(); } catch (error) { showToast(error.message); }
  });
  document.querySelectorAll('[data-remove-member]').forEach(button => button.addEventListener('click', async () => {
    if (!window.confirm('确认将该学生移出当前班级？其账号及历史答题记录将保留。')) return;
    try { await apiRequest(`/api/courses/${currentCourseId()}/members/${Number(button.dataset.removeMember)}`, { method: 'DELETE' }); showToast('学生已移出班级'); await loadRolePortal(); } catch (error) { showToast(error.message); }
  }));
}

function renderAssistantMessages() {
  const root = document.getElementById('assistantMessages');
  root.replaceChildren();
  if (!assistantMessages.length) {
    const welcome = document.createElement('div');
    welcome.className = 'assistant-welcome';
    welcome.textContent = '你好！我是“课序”的智能学习与产品设计助手。';
    root.append(welcome);
  }
  assistantMessages.forEach(message => {
    const bubble = document.createElement('div');
    bubble.className = `assistant-bubble ${message.role === 'user' ? 'user' : 'assistant'}`;
    bubble.textContent = message.content;
    root.append(bubble);
  });
  root.scrollTop = root.scrollHeight;
}

function setAssistantOpen(open) {
  const panel = document.getElementById('assistantPanel');
  const launcher = document.getElementById('assistantLauncher');
  panel.hidden = !open;
  launcher.setAttribute('aria-expanded', String(open));
  if (open) {
    renderAssistantMessages();
    document.getElementById('assistantInput').focus();
  }
}

async function sendAssistantMessage(text) {
  const content = String(text || '').trim();
  if (!content || assistantBusy) return;
  assistantMessages.push({ role: 'user', content });
  assistantBusy = true;
  document.getElementById('assistantInput').value = '';
  document.getElementById('assistantSend').disabled = true;
  document.getElementById('assistantSuggestions').hidden = true;
  renderAssistantMessages();
  const pending = document.createElement('div');
  pending.className = 'assistant-bubble assistant pending';
  pending.textContent = '正在思考…';
  document.getElementById('assistantMessages').append(pending);
  try {
    const response = await apiRequest('/api/assistant/chat', {
      method: 'POST',
      body: JSON.stringify({ messages: assistantMessages.slice(-10) })
    });
    assistantMessages.push({ role: 'assistant', content: response.reply });
  } catch (error) {
    assistantMessages.push({ role: 'assistant', content: `暂时无法回答：${error.message}${/配置|模型/.test(error.message) ? ' 请先到“设置”配置并测试大语言模型。' : ''}` });
  } finally {
    assistantBusy = false;
    document.getElementById('assistantSend').disabled = false;
    renderAssistantMessages();
  }
}

document.getElementById('assistantLauncher').addEventListener('click', () => setAssistantOpen(true));
document.getElementById('assistantClose').addEventListener('click', () => setAssistantOpen(false));
document.getElementById('assistantForm').addEventListener('submit', event => {
  event.preventDefault();
  sendAssistantMessage(document.getElementById('assistantInput').value);
});
document.getElementById('assistantInput').addEventListener('keydown', event => {
  if (event.key === 'Enter' && !event.shiftKey) {
    event.preventDefault();
    document.getElementById('assistantForm').requestSubmit();
  }
});
document.querySelectorAll('[data-assistant-prompt]').forEach(button => button.addEventListener('click', () => {
  sendAssistantMessage(button.dataset.assistantPrompt);
}));

document.getElementById('userChip').addEventListener('click', logoutUser);
bootstrapApp();
