const state = { token: '', user: null, view: 'dashboard', contacts: [], tickets: [],
  conversationId: null, wsTicket: null, ws: null, seenIds: new Set() };
const $ = (id) => document.getElementById(id);
const esc = (value) => String(value ?? '').replace(/[&<>"']/g, (c) =>
  ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

async function api(path, options = {}) {
  const headers = { ...(options.body ? { 'Content-Type': 'application/json' } : {}), ...(options.headers || {}) };
  if (state.token) headers.Authorization = `Bearer ${state.token}`;
  const response = await fetch(path, { ...options, headers, body: options.body ? JSON.stringify(options.body) : undefined });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.detail || `HTTP ${response.status}`);
  return data;
}

const TITLES = {
  dashboard: ['Dashboard', 'Visión integral de clientes, atención y automatización'],
  contacts: ['Contactos', 'Directorio centralizado con historial por cliente'],
  tickets: ['Bandeja humana', 'Casos donde el agente pidió intervención'],
  chat: ['Chat del cliente', 'Conversación en tiempo real con clasificación y agentes'],
  knowledge: ['Conocimiento', 'Documentos indexados que usan los agentes (RAG)'],
  audit: ['Auditoría IA', 'Registro de clasificaciones, decisiones y acciones'],
};

function setView(view) {
  state.view = view;
  document.querySelectorAll('.view').forEach((el) => el.classList.toggle('active', el.id === `view-${view}`));
  document.querySelectorAll('#nav button').forEach((btn) => btn.classList.toggle('active', btn.dataset.view === view));
  $('view-title').textContent = TITLES[view][0];
  $('view-subtitle').textContent = TITLES[view][1];
  const loaders = { dashboard: loadDashboard, contacts: loadContacts, tickets: loadTickets,
    knowledge: loadKnowledge, audit: loadAudit };
  if (loaders[view]) loaders[view]().catch(showError);
}

function showError(error) { console.error(error); $('knowledge-result').textContent = `Error: ${error.message}`; }

// ---------- Gráficos SVG ----------
function svgBars(series, colorA, colorB) {
  const items = series.length ? series : [{ day: 'sin datos', entrantes: 0, salientes: 0 }];
  const width = 620, height = 190, pad = 30, step = (width - pad * 2) / items.length;
  const max = Math.max(1, ...items.flatMap((d) => [d.entrantes, d.salientes]));
  let bars = '';
  items.forEach((d, i) => {
    const x = pad + i * step;
    const hA = (d.entrantes / max) * 120, hB = (d.salientes / max) * 120;
    bars += `<rect x="${x + 4}" y="${150 - hA}" width="${step * 0.34}" height="${hA}" fill="${colorA}" rx="3"/>`;
    bars += `<rect x="${x + step * 0.42}" y="${150 - hB}" width="${step * 0.34}" height="${hB}" fill="${colorB}" rx="3"/>`;
    bars += `<text x="${x + step / 2}" y="172" fill="#8b98a8" font-size="10" text-anchor="middle">${esc(String(d.day).slice(5))}</text>`;
  });
  return `<svg viewBox="0 0 ${width} ${height}" role="img" aria-label="Mensajes por día">
    <line x1="${pad}" y1="150" x2="${width - pad}" y2="150" stroke="#2a3441"/>
    ${bars}<rect x="${pad}" y="8" width="9" height="9" fill="${colorA}"/><text x="${pad + 14}" y="16" fill="#8b98a8" font-size="10">entrantes</text>
    <rect x="${pad + 80}" y="8" width="9" height="9" fill="${colorB}"/><text x="${pad + 94}" y="16" fill="#8b98a8" font-size="10">salientes</text></svg>`;
}

function svgDonut(items) {
  const data = items.length ? items : [{ label: 'sin datos', value: 1 }];
  const colors = ['#5b9dff', '#a371f7', '#3fb950', '#d29922', '#f85149', '#58a6ff'];
  const total = data.reduce((sum, d) => sum + d.value, 0) || 1;
  const radius = 52, circumference = 2 * Math.PI * radius;
  let offset = 0, slices = '';
  data.forEach((d, i) => {
    const portion = (d.value / total) * circumference;
    slices += `<circle cx="80" cy="80" r="${radius}" fill="none" stroke="${colors[i % colors.length]}" stroke-width="18"
      stroke-dasharray="${portion} ${circumference - portion}" stroke-dashoffset="${-offset}" transform="rotate(-90 80 80)"/>`;
    offset += portion;
  });
  const legend = data.map((d, i) => `<rect x="172" y="${18 + i * 22}" width="9" height="9" fill="${colors[i % colors.length]}"/>
    <text x="188" y="${27 + i * 22}" fill="#e6edf3" font-size="11">${esc(d.label)} · ${d.value}</text>`).join('');
  return `<svg viewBox="0 0 360 165" role="img" aria-label="Distribución">${slices}
    <text x="80" y="85" fill="#e6edf3" font-size="18" text-anchor="middle">${total}</text>${legend}</svg>`;
}

function svgHBars(items) {
  const data = items.slice(0, 7);
  if (!data.length) return '<p class="muted">Sin datos.</p>';
  const max = Math.max(...data.map((d) => d.value), 1);
  return data.map((d, i) => `<div class="hbar" style="margin:8px 0">
    <div style="display:flex;justify-content:space-between;font-size:12px"><span>${esc(d.label)}</span><span class="muted">${d.value}</span></div>
    <div style="background:#0f141b;border-radius:5px;height:9px;margin-top:3px">
      <div style="height:9px;width:${Math.round(100 * d.value / max)}%;background:${['#5b9dff','#a371f7','#3fb950','#d29922'][i % 4]};border-radius:5px"></div></div></div>`).join('');
}

async function loadDashboard() {
  const data = await api('/api/analytics/summary');
  $('kpis').innerHTML = data.kpis.map((k) => `<div class="kpi"><div class="label">${esc(k.label)}</div>
    <div class="value">${esc(k.value)}${k.unit ? `<small style="font-size:13px"> ${esc(k.unit)}</small>` : ''}</div>
    <div class="hint">${esc(k.hint)}</div></div>`).join('');
  $('chart-daily').innerHTML = svgBars(data.series.mensajes_diarios, '#5b9dff', '#3fb950');
  $('chart-channels').innerHTML = svgDonut(data.series.canales);
  $('chart-intents').innerHTML = svgHBars(data.series.intenciones);
  $('chart-actions').innerHTML = svgHBars(data.series.acciones);
  $('chart-tickets').innerHTML = svgDonut(data.series.tickets);
}

// ---------- Contactos ----------
async function loadContacts(q = '') {
  state.contacts = await api(`/api/contacts?q=${encodeURIComponent(q)}`);
  $('contact-count').textContent = `${state.contacts.length} contactos`;
  $('contacts-table').innerHTML = state.contacts.map((c) => `<tr data-id="${c.id}">
    <td><strong>${esc(c.name)}</strong><br><span class="muted">${esc(c.company)} · ${esc(c.email)}</span></td>
    <td>${(c.channels || []).map((ch) => `<span class="tag">${esc(ch)}</span>`).join('')}</td>
    <td>${c.conversations}</td></tr>`).join('');
  document.querySelectorAll('#contacts-table tr').forEach((row) => row.onclick = () => openContact(Number(row.dataset.id)));
}

async function openContact(id) {
  const c = await api(`/api/contacts/${id}`);
  $('contact-detail').innerHTML = `<h3>${esc(c.name)}</h3><p class="muted">${esc(c.company)}</p>
    <p>✉ ${esc(c.email)}<br>☎ ${esc(c.phone)}<br>▣ WhatsApp: ${esc(c.whatsapp)}</p>
    <div>${(c.channels || []).map((ch) => `<span class="tag">${esc(ch)}</span>`).join('')}
    ${(c.tags || []).map((tag) => `<span class="tag">${esc(tag)}</span>`).join('')}</div>
    <h2 style="margin-top:18px">Pedidos</h2>${c.orders.map((o) => `<p class="muted">${esc(o.code)} · ${esc(o.product)} · ${esc(o.status)}</p>`).join('') || '<p class="muted">Sin pedidos</p>'}
    <h2 style="margin-top:18px">Historial (${c.conversations.length})</h2>
    ${c.conversations.map((conv) => `<div class="ticket-item" style="cursor:default">
      <strong>${esc(conv.channel)} · <span class="badge ${esc(conv.status)}">${esc(conv.status)}</span></strong>
      ${conv.messages.map((m) => `<p class="msg ${esc(m.sender)}" style="max-width:100%">${esc(m.text)}<small>${esc(m.intent || '')} · ${esc(m.created_at.slice(0, 16))}</small></p>`).join('')}</div>`).join('')}`;
}

// ---------- Bandeja ----------
async function loadTickets() {
  state.tickets = await api('/api/tickets');
  $('ticket-list').innerHTML = state.tickets.map((t) => `<div class="ticket-item" data-id="${t.id}">
    <strong>${esc(t.contact_name)} <span class="badge ${esc(t.priority || 'baja')}">${esc(t.priority || 'baja')}</span></strong>
    <p>${esc(t.reason)}</p><small class="muted">#${t.id} · ${esc(t.channel)} · ${esc(t.status)}</small></div>`).join('') || '<p class="muted">No hay casos escalados.</p>';
  document.querySelectorAll('#ticket-list .ticket-item').forEach((item) => item.onclick = () => openTicket(Number(item.dataset.id)));
}

async function openTicket(id) {
  const ticket = state.tickets.find((t) => t.id === id) || (await api('/api/tickets')).find((t) => t.id === id);
  $('ticket-detail').innerHTML = `<h3>Caso #${ticket.id} · ${esc(ticket.contact_name)}</h3>
    <p class="muted">${esc(ticket.reason)} · <span class="badge ${esc(ticket.status)}">${esc(ticket.status)}</span></p>
    <div class="thread">${ticket.messages.map((m) => `<div class="msg ${esc(m.sender)}">${esc(m.text)}<small>${esc(m.sender)} · ${esc(m.created_at.slice(0, 16))}</small></div>`).join('')}</div>
    <textarea id="reply-text" rows="3" placeholder="Escribe la respuesta para el cliente…"></textarea>
    <div class="row"><button id="assign-btn" class="ghost">Tomar caso</button>
      <button id="reply-btn" class="primary">Responder</button>
      <select id="csat" style="width:90px"><option value="5">CSAT 5</option><option value="4">CSAT 4</option><option value="3">CSAT 3</option><option value="2">CSAT 2</option><option value="1">CSAT 1</option></select>
      <button id="resolve-btn" class="ghost">Resolver</button></div>
    <p id="ticket-result" class="muted"></p>`;
  $('assign-btn').onclick = async () => {
    try { await api(`/api/tickets/${id}/assign`, { method: 'POST' }); $('ticket-result').textContent = 'Caso asignado.'; await loadTickets(); }
    catch (e) { $('ticket-result').textContent = e.message; }
  };
  $('reply-btn').onclick = async () => {
    const text = $('reply-text').value.trim();
    if (!text) return;
    try { await api(`/api/tickets/${id}/reply`, { method: 'POST', body: { text } }); $('ticket-result').textContent = 'Respuesta enviada al cliente.'; $('reply-text').value = ''; await loadTickets(); await openTicket(id); }
    catch (e) { $('ticket-result').textContent = e.message; }
  };
  $('resolve-btn').onclick = async () => {
    try { await api(`/api/tickets/${id}/resolve`, { method: 'POST', body: { satisfaction: Number($('csat').value) } });
      $('ticket-result').textContent = 'Caso resuelto.'; await loadTickets(); }
    catch (e) { $('ticket-result').textContent = e.message; }
  };
}

// ---------- Chat ----------
function addBubble(text, sender, id) {
  if (id) { if (state.seenIds.has(id)) return; state.seenIds.add(id); }
  const bubble = document.createElement('div');
  bubble.className = `bubble ${sender}`;
  bubble.textContent = text;
  $('chat-messages').appendChild(bubble);
  $('chat-messages').scrollTop = $('chat-messages').scrollHeight;
}

function connectWS(ticket) {
  if (state.ws) state.ws.close();
  state.wsTicket = ticket;
  const scheme = location.protocol === 'https:' ? 'wss' : 'ws';
  state.ws = new WebSocket(`${scheme}://${location.host}/ws?ticket=${encodeURIComponent(ticket)}`);
  state.ws.onmessage = (event) => {
    const data = JSON.parse(event.data);
    if (data.reply) addBubble(data.reply.text, data.reply.sender === 'humano' ? 'humano' : 'ai', data.reply.id);
    if (data.type === 'mensaje') $('chat-state').textContent = 'Respondido por el agente';
    if (data.type === 'escalado') $('chat-state').textContent = 'Agente humano en camino';
    if (data.type === 'resuelto') $('chat-state').textContent = 'Caso resuelto';
  };
}

// Modo cola: la respuesta llega por WebSocket; se sincroniza el historial por si el evento
// se publicó antes de que el cliente abriera la conexión.
async function syncHistory() {
  if (!state.conversationId || !state.wsTicket) return;
  try {
    const data = await api(`/api/conversations/${state.conversationId}?ticket=${encodeURIComponent(state.wsTicket)}`);
    for (const message of data.messages) {
      if (message.direction === 'saliente') {
        addBubble(message.text, message.sender === 'humano' ? 'humano' : 'ai', message.id);
      }
    }
    if (data.status === 'escalada') $('chat-state').textContent = 'Agente humano en camino';
    if (data.status === 'cerrada') $('chat-state').textContent = 'Caso resuelto';
  } catch (e) { /* el historial aún no existe */ }
}

function startSync() {
  stopSync();
  let elapsed = 0;
  state.syncTimer = setInterval(async () => {
    elapsed += 2500;
    await syncHistory();
    const replies = document.querySelectorAll('#chat-messages .bubble.ai, #chat-messages .bubble.humano').length;
    if (replies > 1 || elapsed >= 120000) stopSync();
  }, 2500);
}

function stopSync() {
  if (state.syncTimer) { clearInterval(state.syncTimer); state.syncTimer = null; }
}

async function sendChat() {
  const input = $('chat-input'), text = input.value.trim();
  if (!text) return;
  input.value = '';
  addBubble(text, 'cliente');
  try {
    const result = await api('/api/chat', { method: 'POST', body: {
      text, name: $('chat-name').value, email: $('chat-email').value,
      channel: 'web', conversation_id: state.conversationId,
    } });
    state.conversationId = result.conversation_id;
    if (result.ws_ticket) connectWS(result.ws_ticket);
    if (result.queued) {
      $('chat-state').textContent = 'En cola…';
      startSync();
      return;
    }
    const intent = result.classification?.intent || 'sin clasificar';
    $('chat-state').textContent = result.escalated
      ? `JEV: ${intent} → humano`
      : `JEV: ${intent} → ${result.route}`;
    if (result.reply) addBubble(result.reply, 'ai', result.reply_id);
  } catch (e) { addBubble(`Error: ${e.message}`, 'ai'); }
}

// ---------- Conocimiento y auditoría ----------
async function loadKnowledge() {
  const docs = await api('/api/knowledge');
  $('knowledge-list').innerHTML = docs.map((d) => `<div class="knowledge-item"><strong>${esc(d.title)}</strong>
    <span class="tag">${esc(d.category)}</span><p>${esc(d.content)}…</p></div>`).join('');
}

async function loadAudit() {
  const logs = await api('/api/audit');
  $('audit-table').innerHTML = logs.map((a) => `<tr><td>${esc(a.agent)}</td><td>${esc(a.action)}</td>
    <td>#${a.conversation_id}</td><td class="muted">${esc(a.created_at.slice(0, 16))}</td></tr>`).join('');
}

// ---------- Sesión ----------
async function login(email, password) {
  const result = await api('/api/auth/login', { method: 'POST', body: { email, password } });
  state.token = result.token; state.user = result.user;
  localStorage.setItem('crm-token', state.token);
  $('login-overlay').classList.add('hidden');
  $('user-chip').textContent = `${result.user.name} · ${result.user.role}`;
  setView('dashboard');
}

function init() {
  document.querySelectorAll('#nav button').forEach((btn) => btn.onclick = () => setView(btn.dataset.view));
  $('logout').onclick = () => { state.token = ''; state.user = null; localStorage.removeItem('crm-token'); location.reload(); };
  $('contact-search').oninput = (e) => loadContacts(e.target.value);
  $('chat-send').onclick = sendChat;
  $('chat-input').onkeydown = (e) => { if (e.key === 'Enter') sendChat(); };
  $('login-form').onsubmit = (e) => { e.preventDefault(); login($('login-email').value, $('login-password').value).catch((err) => $('login-error').textContent = err.message); };
  document.querySelectorAll('.demo-users button').forEach((b) => b.onclick = () => { $('login-email').value = b.dataset.email; $('login-password').value = 'demo1234'; });
  $('knowledge-form').onsubmit = async (e) => {
    e.preventDefault(); const form = new FormData(e.target); const body = Object.fromEntries(form.entries());
    try { await api('/api/knowledge', { method: 'POST', body }); $('knowledge-result').textContent = 'Documento indexado.'; e.target.reset(); await loadKnowledge(); }
    catch (err) { $('knowledge-result').textContent = err.message; }
  };
  api('/api/health').then((h) => {
    const jev = h.jev || {};
    $('mode').textContent = `JEV: ${jev.motor || '?'} · ${jev.modelo || 'sin modelo'}${jev.disponible === false ? ' (no disponible)' : ''}`;
  }).catch(() => {});
  const saved = localStorage.getItem('crm-token');
  if (saved) {
    state.token = saved;
    api('/api/me').then((user) => { state.user = user; $('login-overlay').classList.add('hidden');
      $('user-chip').textContent = `${user.name} · ${user.role}`; setView('dashboard'); })
      .catch(() => { state.token = ''; localStorage.removeItem('crm-token'); });
  }
}

init();
