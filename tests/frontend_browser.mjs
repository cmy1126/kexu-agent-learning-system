import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { existsSync, mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { chromium } from 'playwright-core';
import { formatMathText } from '../frontend/src/mathText.mjs';

assert.equal(formatMathText(String.raw`\(\lim_{x\to 0}\frac{\sin 3x}{x}\)`), 'lim(x→0) (sin 3x)/(x)');
assert.equal(formatMathText(String.raw`\lim_{x\to \infty}(1+2/x)^x`), 'lim(x→∞) (1+2/x)ˣ');
assert.equal(formatMathText(String.raw`\int_0^1 x^2 dx`), '∫(from 0 to 1) x² dx');
assert.equal(formatMathText(String.raw`\frac{dy}{dx}=2x`), '(dy)/(dx)=2x');
assert.equal(formatMathText(String.raw`\*\*一、极限\*\*`), '一、极限');

const project = fileURLToPath(new URL('../', import.meta.url));
const pythonCandidates = [
  process.env.KEXU_PYTHON,
  path.join(project, '.venv312', 'Scripts', 'python.exe'),
  path.join(project, '.venv', 'Scripts', 'python.exe'),
  'python',
].filter(Boolean);
const python = pythonCandidates.find(candidate => candidate === 'python' || existsSync(candidate));
const browserCandidates = [
  process.env.KEXU_BROWSER,
  process.env.PROGRAMFILES && path.join(process.env.PROGRAMFILES, 'Google', 'Chrome', 'Application', 'chrome.exe'),
  process.env['PROGRAMFILES(X86)'] && path.join(process.env['PROGRAMFILES(X86)'], 'Microsoft', 'Edge', 'Application', 'msedge.exe'),
  '/usr/bin/chromium', '/usr/bin/google-chrome', '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
].filter(Boolean);
const browserPath = browserCandidates.find(existsSync);
assert.ok(python, 'Install Python or set KEXU_PYTHON to run the frontend browser check');
assert.ok(browserPath, 'Install Chrome/Edge or set KEXU_BROWSER to run the frontend browser check');

const temp = mkdtempSync(path.join(tmpdir(), 'kexu-vue-browser-'));
const database = path.join(temp, 'frontend.sqlite3').replaceAll('\\', '/');
const port = 4181;
const frontendPort = 5173;
const bootstrap = 'import sys, uvicorn; sys.path.insert(0, sys.argv[1]); from app.main import app, init_auth_db; init_auth_db(); uvicorn.run(app, host="127.0.0.1", port=4181, log_level="error")';
const server = spawn(python, ['-c', bootstrap, project], {
  cwd: project,
  env: { ...process.env, KEXU_DATABASE_URL: `sqlite:///${database}` },
  stdio: ['ignore', 'pipe', 'pipe'],
  windowsHide: true,
});
let serverErrors = '';
server.stderr.setEncoding('utf8').on('data', chunk => { serverErrors += chunk; });
const vite = spawn(process.execPath, [path.join(project, 'node_modules', 'vite', 'bin', 'vite.js'), '--host', '127.0.0.1', '--port', String(frontendPort), '--strictPort'], {
  cwd: project, stdio: 'ignore', windowsHide: true,
});
let browser;

async function waitForServer() {
  for (let attempt = 0; attempt < 80; attempt += 1) {
    if (server.exitCode !== null) throw new Error(`FastAPI test server exited with ${server.exitCode}`);
    try {
      const response = await fetch(`http://127.0.0.1:${port}/api/health`);
      if (response.ok) return;
    } catch {}
    await new Promise(resolve => setTimeout(resolve, 250));
  }
  throw new Error('FastAPI test server did not become ready');
}
async function waitForFrontend() {
  for (let attempt = 0; attempt < 80; attempt += 1) {
    if (vite.exitCode !== null) throw new Error(`Vite test server exited with ${vite.exitCode}`);
    try { const response = await fetch(`http://127.0.0.1:${frontendPort}/`); if (response.ok) return; } catch {}
    await new Promise(resolve => setTimeout(resolve, 250));
  }
  throw new Error('Vite test server did not become ready');
}

try {
  await waitForServer();
  await waitForFrontend();
  browser = await chromium.launch({ headless: true, executablePath: browserPath });
  const page = await browser.newPage();
  const consoleErrors = [];
  const assistantRequests = [];
  page.on('pageerror', error => consoleErrors.push(error.message));
  page.on('console', message => { if (message.type() === 'error' && !message.location().url.includes('/api/assistant/chat')) consoleErrors.push(`${message.text()} ${JSON.stringify(message.location())}`); });
  page.on('request', request => { if (request.url().includes('/api/assistant/chat')) assistantRequests.push(request); });
  page.on('response', response => { if (response.status() >= 400) console.log(`HTTP ${response.status()} ${response.url()}`); });
  await page.goto(`http://127.0.0.1:${frontendPort}/`, { waitUntil: 'networkidle' });
  await page.locator('#authForm').waitFor();
  assert.equal(await page.locator('#authForm').count(), 1);

  await page.locator('[data-auth-mode="register"]').click();
  await page.locator('#authUsername').fill(`vue_${Date.now()}`);
  await page.locator('#authEmail').fill(`vue_${Date.now()}@example.com`);
  await page.locator('#authDisplayName').fill('Vue 浏览器验收');
  await page.locator('#authPassword').fill('acceptance123');
  await page.locator('#authForm button[type="submit"]').click();
  try { await page.locator('#userDisplayName').getByText('Vue 浏览器验收').waitFor({ timeout: 7000 }); }
  catch { assert.fail(`Registration did not complete: ${await page.locator('#authError').innerText()}; browser errors: ${consoleErrors.join(' | ')}`); }

  await page.locator('[data-stat-link="materials"]').click();
  await page.locator('#viewRoot h1').getByText('课堂资料', { exact: true }).waitFor();
  await page.locator('[data-view="overview"]').click();
  await page.locator('[data-stat-link="history"]').click();
  await page.locator('#viewRoot h1').getByText('生成记录', { exact: true }).waitFor();
  await page.locator('[data-view="overview"]').click();
  await page.locator('[data-stat-link="skills"]').click();
  await page.locator('#viewRoot .skills-table').waitFor();
  await page.locator('[data-view="overview"]').click();
  await page.locator('[data-view="materials"]').click();
  await page.locator('[data-action="open-text"]').click();
  try { await page.locator('#textTitle').waitFor({ timeout: 5000 }); }
  catch { assert.fail(`Text modal did not open: ${await page.locator('body').innerText()}`); }
  await page.locator('#textTitle').fill('浏览器回归资料');
  await page.locator('#textContent').fill('进程是程序的一次执行过程，调度器负责分配处理器时间。');
  await page.locator('[data-confirm-text]').click();
  await page.getByText('浏览器回归资料.txt').waitFor();
  await page.locator('[data-select-material]').first().check();

  await page.locator('[data-action="generate"]').click();
  await page.getByText('学习成果', { exact: true }).waitFor();
  await page.getByText('质量检查', { exact: false }).first().waitFor();
  await page.locator('[data-tab="knowledge"]').click();
  await page.locator('.output-body h1').getByText('知识点总结', { exact: true }).waitFor();
  await page.locator('[data-view="overview"]').click();
  await page.locator('[data-stat-link="review"]').click();
  await page.locator('#viewRoot h1').getByText('学习成果', { exact: true }).waitFor();

  await page.locator('[data-view="homework"]').click();
  await page.getByText('老师还没有发布课后习题。').waitFor();
  await page.locator('[data-view="settings"]').click();
  await page.locator('#llmProvider').waitFor();
  assert.ok((await page.locator('#viewRoot').innerText()).includes('大语言模型'));
  await page.locator('#assistantLauncher').click();
  await page.locator('#assistantMessages p').getByText('你好！我是“课序”的智能学习与产品设计助手。', { exact: true }).waitFor();
  await page.locator('#assistantInput').fill('你好！');
  await page.locator('#assistantForm').evaluate(form => form.requestSubmit());
  await page.locator('#assistantMessages').getByText('你好，需要什么帮助？', { exact: true }).waitFor();
  assert.equal(assistantRequests.length, 0, 'Greetings should be answered without calling the model');
  await page.locator('#assistantInput').fill('如何复习进程状态？');
  await page.locator('#assistantForm').evaluate(form => form.requestSubmit());
  await page.getByText(/暂时无法回答/).waitFor();
  assert.equal(assistantRequests.length, 1, 'Non-greeting requests should continue through the model API');
  assert.deepEqual(consoleErrors, []);
  console.log('FRONTEND_BROWSER_OK: overview shortcuts, registration, materials, async generation, knowledge, homework, settings, assistant');
} catch (error) {
  if (serverErrors) console.error(`FastAPI test server output:\n${serverErrors.slice(-12000)}`);
  throw error;
} finally {
  await browser?.close();
  server.kill();
  vite.kill();
  await new Promise(resolve => setTimeout(resolve, 250));
  try { rmSync(temp, { recursive: true, force: true, maxRetries: 5, retryDelay: 200 }); }
  catch { console.warn(`Temporary browser regression data remains at ${temp}`); }
}
