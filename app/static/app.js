const $ = (selector) => document.querySelector(selector);
const state = { user: null, servers: [], dashboard: null, resourcePage: 0, resourceTotal: 0, resourcePageSize: 100 };

async function api(path, options = {}) {
  const response = await fetch(path, { credentials: 'same-origin', ...options, headers: { ...(options.body ? { 'Content-Type': 'application/json' } : {}), ...(options.headers || {}) } });
  if (response.status === 401 && path !== '/api/auth/login') { showLogin(); throw new Error('로그인이 필요합니다.'); }
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.detail || `요청에 실패했습니다 (${response.status})`);
  return data;
}

function roleLabel(role) { return ({ admin: '관리자', operator: '운영자', viewer: '조회자' })[role] || role; }
function showLogin() { $('#app-shell').classList.add('hidden'); $('#login-screen').classList.remove('hidden'); }
function showApp(user) {
  state.user = user;
  $('#login-screen').classList.add('hidden'); $('#app-shell').classList.remove('hidden');
  $('#welcome-name').textContent = user.username;
  $('#sidebar-username').textContent = user.username;
  $('#sidebar-role').textContent = roleLabel(user.role);
  $('#sidebar-avatar').textContent = user.username.slice(0, 1).toUpperCase();
  $('#top-avatar').textContent = user.username.slice(0, 1).toUpperCase();
  const date = new Intl.DateTimeFormat('ko-KR', { year: 'numeric', month: 'long', day: 'numeric', weekday: 'long' }).format(new Date());
  $('#today-line').textContent = `${date.toUpperCase()}  ·  CLOUD OVERVIEW`;
  loadDashboard();
}

function setPage(page) {
  const dashboard = page !== 'servers';
  $('#dashboard-page').classList.toggle('hidden', !dashboard);
  $('#servers-page').classList.toggle('hidden', dashboard);
  document.querySelectorAll('.nav-item[data-page]').forEach((el) => el.classList.toggle('active', el.dataset.page === (dashboard ? 'dashboard' : 'servers')));
  $('#breadcrumb-current').textContent = dashboard ? '대시보드' : '서버 인스턴스';
  if (!dashboard && state.servers.length === 0) loadServers();
}

function displayStatus(code, label) {
  const running = code === 'RUN'; const stopped = code === 'NSTOP';
  const text = running ? '운영 중' : stopped ? '정지' : (label || '상태 확인');
  const cls = running ? 'status-running' : stopped ? 'status-stopped' : 'status-other';
  return `<span class="status-pill ${cls}">${escapeHtml(text)}</span>`;
}
function escapeHtml(value) { return String(value ?? '').replace(/[&<>"']/g, (char) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[char]); }
function serverRows(servers, compact = false) {
  if (!servers.length) return `<div class="empty-state">표시할 서버가 없습니다.</div>`;
  const rows = servers.map((server) => `<tr>
    <td><span class="server-name"><span class="server-glyph">▣</span>${escapeHtml(server.name)}</span></td>
    ${compact ? '' : `<td>${escapeHtml(server.id || '-')}</td>`}
    <td>${displayStatus(server.statusCode, server.status)}</td>
    <td class="ip-cell">${escapeHtml(server.privateIp || '-')}</td>
    ${compact ? '' : `<td>${escapeHtml(server.region || 'KR')}</td><td>${server.cpu ? `${server.cpu} vCPU` : '-'}</td>`}
  </tr>`).join('');
  return `<table class="data-table"><thead><tr><th>서버 이름</th>${compact ? '' : '<th>인스턴스 번호</th>'}<th>상태</th><th>사설 IP</th>${compact ? '' : '<th>리전</th><th>사양</th>'}</tr></thead><tbody>${rows}</tbody></table>`;
}
function connectionError(message, banner = '#connection-banner') {
  $(banner).classList.remove('hidden');
  const target = banner === '#connection-banner' ? '#connection-message' : '#resource-error-text';
  $(target).textContent = message;
  $('#api-connection-state').textContent = '연결 확인 필요';
  $('#api-state-icon').textContent = '!'; $('#api-state-icon').style.color = '#c5903e';
}
function clearError(banner = '#connection-banner') { $(banner).classList.add('hidden'); }
function updateSync() { $('#last-sync').textContent = new Intl.DateTimeFormat('ko-KR', { hour: '2-digit', minute: '2-digit', second: '2-digit' }).format(new Date()); }

async function loadDashboard() {
  clearError(); $('#recent-table').innerHTML = '<div class="table-loading"><span class="spinner"></span> 서버 정보를 불러오는 중...</div>';
  try {
    const data = await api('/api/dashboard'); state.dashboard = data; state.servers = data.servers || [];
    $('#stat-total').textContent = data.total.toLocaleString(); $('#stat-running').textContent = data.running.toLocaleString(); $('#stat-stopped').textContent = data.stopped.toLocaleString();
    $('#nav-server-count').textContent = data.total; $('#recent-table').innerHTML = serverRows(data.servers || [], true);
    $('#api-connection-state').textContent = '연결됨'; $('#api-state-icon').textContent = '✓'; $('#api-state-icon').style.color = '#36a77c'; updateSync();
  } catch (error) {
    $('#stat-total').textContent = '—'; $('#stat-running').textContent = '—'; $('#stat-stopped').textContent = '—';
    $('#recent-table').innerHTML = `<div class="empty-state">${escapeHtml(error.message)}</div>`;
    connectionError(error.message);
  }
}
async function loadServers(page = state.resourcePage) {
  clearError('#resource-error'); $('#servers-table').innerHTML = '<div class="table-loading"><span class="spinner"></span> 서버 정보를 불러오는 중...</div>';
  try {
    const data = await api(`/api/resources/servers?page=${page}&page_size=${state.resourcePageSize}`);
    state.servers = data.items; state.resourcePage = data.page; state.resourceTotal = data.total;
    $('#nav-server-count').textContent = data.total; $('#table-foot-note').textContent = `총 ${data.total}개 · NCP API 서버 목록`;
    renderFilteredServers(); updateSync();
  } catch (error) {
    $('#servers-table').innerHTML = '<div class="empty-state">서버 목록을 표시할 수 없습니다.</div>';
    connectionError(error.message, '#resource-error');
  }
}
function renderFilteredServers() {
  const search = $('#server-search').value.trim().toLowerCase(); const status = $('#status-filter').value;
  const filtered = state.servers.filter((server) => {
    const matchesSearch = !search || [server.name, server.id, server.publicIp, server.privateIp].some((value) => String(value || '').toLowerCase().includes(search));
    return matchesSearch && (status === 'all' || server.statusCode === status);
  });
  $('#servers-table').innerHTML = serverRows(filtered, false);
  $('#resource-count').textContent = filtered.length === state.servers.length ? state.resourceTotal.toLocaleString() : filtered.length.toLocaleString();
  const pages = Math.max(1, Math.ceil(state.resourceTotal / state.resourcePageSize));
  $('#page-indicator').textContent = `${state.resourcePage + 1} / ${pages}`;
  $('#page-prev').disabled = state.resourcePage <= 0;
  $('#page-next').disabled = state.resourcePage + 1 >= pages;
}
function toast(message) { const el = $('#toast'); el.textContent = message; el.classList.add('show'); window.setTimeout(() => el.classList.remove('show'), 2400); }

$('#login-form').addEventListener('submit', async (event) => {
  event.preventDefault(); $('#login-error').textContent = '';
  const form = new FormData(event.currentTarget);
  try { const user = await api('/api/auth/login', { method: 'POST', body: JSON.stringify({ username: form.get('username'), password: form.get('password') }) }); showApp(user); }
  catch (error) { $('#login-error').textContent = error.message; }
});
$('#logout-button').addEventListener('click', async () => { try { await api('/api/auth/logout', { method: 'POST' }); } finally { showLogin(); toast('로그아웃되었습니다.'); } });
$('#refresh-dashboard').addEventListener('click', () => loadDashboard());
$('#refresh-servers').addEventListener('click', () => loadServers());
$('#server-search').addEventListener('input', renderFilteredServers);
$('#status-filter').addEventListener('change', renderFilteredServers);
$('#page-prev').addEventListener('click', () => loadServers(Math.max(0, state.resourcePage - 1)));
$('#page-next').addEventListener('click', () => loadServers(state.resourcePage + 1));
document.querySelectorAll('[data-page]').forEach((el) => el.addEventListener('click', (event) => { event.preventDefault(); setPage(el.dataset.page); }));
document.querySelectorAll('[data-go]').forEach((el) => el.addEventListener('click', (event) => { event.preventDefault(); location.hash = 'servers'; setPage('servers'); }));
window.addEventListener('hashchange', () => setPage(location.hash.slice(1) === 'servers' ? 'servers' : 'dashboard'));

(async function init() {
  try { const user = await api('/api/auth/me'); showApp(user); }
  catch { showLogin(); }
})();
