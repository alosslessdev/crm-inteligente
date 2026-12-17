const state = { token: '', user: null, view: 'dashboard', contacts: [], chatContacts: [],
  chatContactId: null,
  conversationId: null, wsTicket: null, ws: null, seenIds: new Set(),
  notifications: [], queue: [], queueDeadlines: new Map(), ticketStatus: new Map(),
  notifOpen: false, notifTimer: null, statusFetching: false,
  staffWs: null, staffReconnectTimer: null };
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
  const loaders = { dashboard: loadDashboard, contacts: loadContacts, chat: loadChat,
    tickets: loadTickets, knowledge: loadKnowledge, audit: loadAudit };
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
  loadJevPrompt();
}

function renderJevPrompt(data) {
  $('jev-prompt-meta').textContent = `Motor activo: ${data.engine} · Modelo: ${data.model}`;
  const notes = (data.notes || []).map((note) => `<p class="muted">${esc(note)}</p>`).join('');
  $('jev-prompt-body').innerHTML = `
    <h3>Prompt de sistema</h3>
    <pre class="prompt-block" id="jev-system-prompt">${esc(data.system_prompt)}</pre>
    <h3>Plantilla del prompt de usuario</h3>
    <pre class="prompt-block" id="jev-user-template">${esc(data.user_prompt_template)}</pre>
    <h3>Ejemplo renderizado</h3>
    <pre class="prompt-block" id="jev-user-example">${esc(data.example_user_prompt)}</pre>
    ${notes ? `<div class="jev-prompt-notes">${notes}</div>` : ''}`;
}

async function loadJevPrompt() {
  const card = $('jev-prompt-card');
  if (!card) return;
  if (!state.user || state.user.role !== 'admin') {
    card.classList.add('hidden');
    return;
  }
  card.classList.remove('hidden');
  $('jev-prompt-meta').textContent = 'Cargando…';
  $('jev-prompt-body').innerHTML = '<p class="muted">Cargando prompt…</p>';
  try {
    const data = await api('/api/admin/jev-prompt');
    if (!state.user || state.user.role !== 'admin') return;
    renderJevPrompt(data);
  } catch (err) {
    if (!state.user || state.user.role !== 'admin') return;
    $('jev-prompt-meta').textContent = 'No disponible';
    $('jev-prompt-body').innerHTML = `<p class="error">No se pudo cargar el prompt de JEV: ${esc(err.message)}</p>`;
  }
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
function formatRemaining(totalSeconds) {
  const seconds = Math.max(0, Math.floor(Number(totalSeconds) || 0));
  const hours = Math.floor(seconds / 3600);
  const minutes = Math.floor((seconds % 3600) / 60);
  const secs = seconds % 60;
  const pad = (n) => String(n).padStart(2, '0');
  return hours > 0 ? `${pad(hours)}:${pad(minutes)}:${pad(secs)}` : `${pad(minutes)}:${pad(secs)}`;
}

function slaSummary(sla) {
  if (!sla) return 'SLA —';
  const seconds = sla.vence_en_segundos;
  if (seconds === null || seconds === undefined) return sla.cumplido ? 'SLA cumplido' : 'SLA —';
  return (sla.infringido || seconds <= 0) ? 'SLA incumplido' : `SLA ${formatRemaining(seconds)}`;
}

function renderTicketList() {
  const list = $('ticket-list');
  if (!list) return;
  list.innerHTML = state.tickets.map((t) => {
    const prio = t.priority || (t.sla && t.sla.prioridad) || 'baja';
    const sla = t.sla || {};
    const overdue = !!sla.infringido || (typeof sla.vence_en_segundos === 'number' && sla.vence_en_segundos <= 0);
    return `<div class="ticket-item" data-id="${t.id}">
      <strong>${esc(t.contact_name)} <span class="badge ${esc(prio)} priority-${esc(prio)}">${esc(prio)}</span></strong>
      <p>${esc(t.reason)}</p>
      <small class="muted">#${t.id} · ${esc(t.channel)} · ${esc(t.status)} ·
        <span class="${overdue ? 'sla-overdue' : ''}">${esc(slaSummary(sla))}</span></small></div>`;
  }).join('') || '<p class="muted">No hay casos escalados.</p>';
  list.querySelectorAll('.ticket-item').forEach((item) => {
    item.onclick = () => openTicket(Number(item.dataset.id)).catch(showError);
  });
}

async function loadTicketList() {
  const tickets = await api('/api/tickets');
  state.tickets = Array.isArray(tickets) ? tickets : [];
  state.tickets.forEach((t) => state.ticketStatus.set(t.id, t.status));
  renderTicketList();
  renderNotifications();
}

function renderQueue() {
  const list = $('queue-list');
  if (!list) return;
  if (state.queueError) {
    state.queueDeadlines = new Map();
    list.innerHTML = `<p class="muted">No se pudo cargar la cola priorizada: ${esc(state.queueError)}</p>`;
    return;
  }
  if (!state.queue.length) {
    state.queueDeadlines = new Map();
    list.innerHTML = '<p class="muted">No hay casos pendientes en la cola.</p>';
    return;
  }
  const now = Date.now();
  state.queueDeadlines = new Map();
  list.innerHTML = state.queue.map((t) => {
    const sla = t.sla || {};
    const prio = sla.prioridad || t.priority || 'baja';
    const seconds = sla.vence_en_segundos;
    const hasSla = seconds !== null && seconds !== undefined;
    const deadline = hasSla ? now + Number(seconds) * 1000 : null;
    state.queueDeadlines.set(Number(t.id), { deadline, infringed: !!sla.infringido });
    const overdue = !!sla.infringido || (hasSla && Number(seconds) <= 0);
    const countdown = hasSla ? formatRemaining(overdue ? 0 : seconds) : '—';
    return `<div class="queue-item${overdue ? ' overdue' : ''}" data-id="${t.id}">
      <div class="queue-main">
        <div class="queue-title">
          <span class="badge ${esc(prio)} priority-${esc(prio)}">${esc(prio)}</span>
          <strong>${esc(t.contact_name)}</strong>
          <span class="tag">${esc(t.channel)}</span>
          <span class="badge">${esc(t.status)}</span>
        </div>
        <p class="queue-reason">${esc(t.reason)}</p>
        <div class="queue-meta">
          <span class="queue-sla${overdue ? ' sla-overdue' : ''}" data-sla-id="${t.id}">SLA: ${countdown}</span>
          <span class="sla-broken${overdue ? '' : ' hidden'}" data-sla-broken="${t.id}">SLA incumplido</span>
        </div>
      </div>
      <button type="button" class="ghost queue-open" data-queue-open="${t.id}">Atender</button>
    </div>`;
  }).join('');
  list.querySelectorAll('.queue-item').forEach((item) => {
    const open = () => openTicket(Number(item.dataset.id)).catch(showError);
    item.onclick = open;
    const btn = item.querySelector('.queue-open');
    if (btn) btn.onclick = (e) => { e.stopPropagation(); open(); };
  });
  tickQueueCountdowns();
}

function tickQueueCountdowns() {
  if (!state.queueDeadlines || !state.queueDeadlines.size) return;
  const now = Date.now();
  for (const [id, info] of state.queueDeadlines) {
    const countdownEl = document.querySelector(`[data-sla-id="${id}"]`);
    if (!countdownEl) continue;
    const brokenEl = document.querySelector(`[data-sla-broken="${id}"]`);
    const itemEl = countdownEl.closest('.queue-item');
    if (!info || info.deadline === null) {
      countdownEl.textContent = 'SLA: —';
      countdownEl.classList.remove('sla-overdue');
      if (brokenEl) brokenEl.classList.add('hidden');
      if (itemEl) itemEl.classList.remove('overdue');
      continue;
    }
    const remaining = Math.max(0, Math.ceil((info.deadline - now) / 1000));
    const overdue = info.infringed || remaining <= 0;
    countdownEl.textContent = `SLA: ${formatRemaining(remaining)}`;
    countdownEl.classList.toggle('sla-overdue', overdue);
    if (brokenEl) brokenEl.classList.toggle('hidden', !overdue);
    if (itemEl) itemEl.classList.toggle('overdue', overdue);
  }
}

async function loadQueue() {
  if (!state.token) return;
  try {
    const items = await api('/api/tickets/queue');
    state.queue = Array.isArray(items) ? items : [];
    state.queueError = '';
    state.queue.forEach((t) => state.ticketStatus.set(t.id, t.status));
    renderQueue();
  } catch (e) {
    state.queueError = e.message;
    state.queue = [];
    renderQueue();
  }
}

async function loadTickets() {
  const [ticketsResult] = await Promise.allSettled([loadTicketList(), loadQueue()]);
  if (ticketsResult.status === 'rejected') throw ticketsResult.reason;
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
async function loadChatContacts() {
  const contacts = await api('/api/contacts');
  state.chatContacts = contacts;
  const select = $('chat-contact');
  const selected = state.chatContactId ? String(state.chatContactId) : select.value;
  select.innerHTML = '<option value="">Selecciona un contacto…</option>' +
    contacts.map((c) => {
      const detail = c.email || c.whatsapp || c.phone || c.company || 'sin datos';
      return `<option value="${c.id}">${esc(c.name)} · ${esc(detail)}</option>`;
    }).join('');
  if (selected && contacts.some((c) => String(c.id) === selected)) {
    select.value = selected;
    state.chatContactId = Number(selected);
  } else {
    select.value = '';
    state.chatContactId = null;
  }
  updateChatContactState();
}

function selectedChatContact() {
  if (!state.chatContactId) return null;
  return state.chatContacts.find((c) => c.id === state.chatContactId) || null;
}

function selectedChatChannel() {
  const select = $('chat-channel');
  return (select && select.value) || 'whatsapp';
}

function selectedChatChannelLabel() {
  const select = $('chat-channel');
  return select?.selectedOptions?.[0]?.textContent?.trim() || 'WhatsApp';
}

function updateChatContactState() {
  const contact = selectedChatContact();
  const input = $('chat-input');
  const button = $('chat-send');
  if (input) {
    input.disabled = !contact;
    input.placeholder = contact ? 'Escribe tu mensaje…' : 'Selecciona un cliente para escribir…';
  }
  if (button) button.disabled = !contact;
  if (!contact) $('chat-state').textContent = 'Selecciona un contacto';
}

function resetChatForContact(contact) {
  stopSync();
  if (state.ws) { state.ws.close(); state.ws = null; }
  state.conversationId = null;
  state.wsTicket = null;
  state.seenIds = new Set();
  $('chat-messages').innerHTML = contact
    ? `<div class="bubble ai">Hola ${esc(contact.name)}. Soy el asistente del CRM. ¿En qué puedo ayudarte?</div>`
    : '<div class="bubble ai">Selecciona un contacto para iniciar la conversación.</div>';
  $('chat-state').textContent = contact
    ? `Contacto: ${contact.name} · ${selectedChatChannelLabel()}`
    : 'Selecciona un contacto';
  updateChatContactState();
  if (contact) $('chat-input').focus();
}

function changeChatContact() {
  const id = Number($('chat-contact').value);
  state.chatContactId = id || null;
  resetChatForContact(selectedChatContact());
}

function changeChatChannel() {
  const contact = selectedChatContact();
  if (contact) resetChatForContact(contact);
  else updateChatContactState();
}

async function loadChat() {
  const select = $('chat-contact');
  if (!select) return;
  try {
    await loadChatContacts();
  } catch (error) {
    $('chat-state').textContent = `No se pudieron cargar contactos: ${error.message}`;
    throw error;
  }
  const channelSelect = $('chat-channel');
  if (channelSelect && !channelSelect.value) channelSelect.value = 'whatsapp';
  if (!selectedChatContact() && state.conversationId) resetChatForContact(null);
}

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
  const contact = selectedChatContact();
  if (!contact) { $('chat-state').textContent = 'Selecciona un contacto'; return; }
  const input = $('chat-input'), text = input.value.trim();
  if (!text) return;
  input.value = '';
  addBubble(text, 'cliente');
  try {
    const result = await api('/api/chat', { method: 'POST', body: {
      text, contact_id: contact.id, channel: selectedChatChannel(),
      conversation_id: state.conversationId,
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

// ---------- Avisos y tiempo real ----------
function relativeTime(iso) {
  const ts = new Date(iso).getTime();
  if (!Number.isFinite(ts)) return '';
  const diff = Math.max(0, Math.floor((Date.now() - ts) / 1000));
  if (diff < 10) return 'ahora';
  if (diff < 60) return `hace ${diff} s`;
  if (diff < 3600) return `hace ${Math.floor(diff / 60)} min`;
  if (diff < 86400) return `hace ${Math.floor(diff / 3600)} h`;
  return `hace ${Math.floor(diff / 86400)} d`;
}

function renderNotifications() {
  const countEl = $('notif-count');
  const listEl = $('notif-list');
  if (!countEl || !listEl) return;
  const unread = state.notifications.filter((n) => !n.leida).length;
  countEl.textContent = unread > 99 ? '99+' : String(unread);
  countEl.classList.toggle('hidden', unread === 0);
  if (!state.token) {
    listEl.innerHTML = '<p class="muted notif-empty">Inicia sesión para ver tus avisos.</p>';
    return;
  }
  if (!state.notifications.length) {
    listEl.innerHTML = '<p class="muted notif-empty">No tienes avisos.</p>';
    return;
  }
  listEl.innerHTML = state.notifications.map((n) => {
    const ticketId = n.ticket_id ? Number(n.ticket_id) : null;
    const resolved = ticketId && state.ticketStatus.get(ticketId) === 'resuelto';
    return `<button type="button" class="notif-item${n.leida ? ' read' : ''}" data-notif-id="${n.id}">
      <div class="notif-item-head">
        <strong>${esc(n.title)}</strong>
        ${resolved ? '<span class="badge cerrada">Resuelto</span>' : ''}
        <span class="notif-time">${esc(relativeTime(n.created_at))}</span>
      </div>
      <p>${esc(n.body)}</p>
    </button>`;
  }).join('');
  listEl.querySelectorAll('.notif-item').forEach((el) => {
    el.onclick = () => openNotification(Number(el.dataset.notifId));
  });
}

async function refreshNotificationTicketStatuses(force = false) {
  if (state.statusFetching || !state.token) return;
  if (!force && !state.notifOpen) {
    const missing = state.notifications.some((n) => n.ticket_id && !state.ticketStatus.has(Number(n.ticket_id)));
    if (!missing) return;
  }
  state.statusFetching = true;
  try {
    const tickets = await api('/api/tickets');
    state.ticketStatus.clear();
    for (const t of tickets) state.ticketStatus.set(t.id, t.status);
    renderNotifications();
  } catch (e) { /* la bandeja puede no estar disponible para este rol */ }
  finally { state.statusFetching = false; }
}

async function loadNotifications(forceStatus = false) {
  if (!state.token) return;
  const items = await api('/api/notifications');
  state.notifications = Array.isArray(items) ? items : [];
  renderNotifications();
  await refreshNotificationTicketStatuses(forceStatus);
}

function toggleNotifPanel(force) {
  const panel = $('notif-panel');
  const bell = $('notif-bell');
  if (!panel || !bell) return;
  const open = typeof force === 'boolean' ? force : panel.classList.contains('hidden');
  panel.classList.toggle('hidden', !open);
  bell.setAttribute('aria-expanded', String(open));
  state.notifOpen = open;
  if (open) {
    renderNotifications();
    loadNotifications(true).catch(() => {});
  }
}

async function markAllNotificationsRead() {
  if (!state.token) return;
  try {
    await api('/api/notifications/read-all', { method: 'POST' });
    state.notifications.forEach((n) => { n.leida = true; });
    renderNotifications();
  } catch (e) { console.error(e); }
}

async function openNotification(id) {
  const n = state.notifications.find((item) => item.id === id);
  if (!n) return;
  if (!n.leida) {
    n.leida = true;
    renderNotifications();
    api(`/api/notifications/${n.id}/read`, { method: 'POST' }).catch(() => {
      n.leida = false;
      renderNotifications();
    });
  }
  toggleNotifPanel(false);
  if (n.ticket_id) {
    try {
      if (state.view !== 'tickets') setView('tickets');
      await openTicket(Number(n.ticket_id));
    } catch (e) { showError(e); }
  }
}

function connectStaffWS() {
  if (!state.token || typeof WebSocket === 'undefined') return;
  if (state.staffWs && (state.staffWs.readyState === WebSocket.OPEN || state.staffWs.readyState === WebSocket.CONNECTING)) return;
  const scheme = location.protocol === 'https:' ? 'wss' : 'ws';
  let ws;
  try {
    ws = new WebSocket(`${scheme}://${location.host}/ws/staff?token=${encodeURIComponent(state.token)}`);
  } catch (e) {
    scheduleStaffReconnect();
    return;
  }
  state.staffWs = ws;
  ws.onmessage = (event) => {
    let data;
    try { data = JSON.parse(event.data); } catch (e) { return; }
    if (!data || data.type !== 'notificacion') return;
    loadQueue().catch(() => {});
    loadNotifications().catch(() => {});
    if (state.view === 'tickets') loadTicketList().catch(() => {});
  };
  ws.onerror = () => { /* la reconexión se gestiona en onclose */ };
  ws.onclose = () => {
    if (state.staffWs !== ws) return;
    state.staffWs = null;
    scheduleStaffReconnect();
  };
}

function scheduleStaffReconnect() {
  if (!state.token || state.staffReconnectTimer) return;
  state.staffReconnectTimer = setTimeout(() => {
    state.staffReconnectTimer = null;
    if (state.token) connectStaffWS();
  }, 3000);
}

function stopStaffRealtime() {
  if (state.notifTimer) { clearInterval(state.notifTimer); state.notifTimer = null; }
  if (state.staffReconnectTimer) { clearTimeout(state.staffReconnectTimer); state.staffReconnectTimer = null; }
  if (state.staffWs) {
    const ws = state.staffWs;
    state.staffWs = null;
    try { ws.close(); } catch (e) { /* ignorar */ }
  }
}

function startStaffRealtime() {
  if (!state.token) return;
  connectStaffWS();
  loadNotifications().catch(() => {});
  if (!state.notifTimer) {
    state.notifTimer = setInterval(() => {
      if (!state.token) return;
      loadNotifications().catch(() => {});
      if (state.view === 'tickets') loadTickets().catch(() => {});
    }, 20000);
  }
}

// ---------- Sesión ----------
async function login(email, password) {
  const result = await api('/api/auth/login', { method: 'POST', body: { email, password } });
  state.token = result.token; state.user = result.user;
  localStorage.setItem('crm-token', state.token);
  $('login-overlay').classList.add('hidden');
  $('user-chip').textContent = `${result.user.name} · ${result.user.role}`;
  setView('dashboard');
  startStaffRealtime();
}

function init() {
  document.querySelectorAll('#nav button').forEach((btn) => btn.onclick = () => setView(btn.dataset.view));
  $('logout').onclick = () => { state.token = ''; state.user = null; stopStaffRealtime(); localStorage.removeItem('crm-token'); location.reload(); };
  $('notif-bell').onclick = () => toggleNotifPanel();
  $('notif-read-all').onclick = markAllNotificationsRead;
  document.addEventListener('click', (e) => {
    if (!state.notifOpen) return;
    const wrap = $('notif-wrap');
    if (wrap && !wrap.contains(e.target)) toggleNotifPanel(false);
  });
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape' && state.notifOpen) toggleNotifPanel(false);
  });
  setInterval(tickQueueCountdowns, 1000);
  $('contact-search').oninput = (e) => loadContacts(e.target.value);
  $('chat-contact').onchange = changeChatContact;
  $('chat-channel').onchange = changeChatChannel;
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
      $('user-chip').textContent = `${user.name} · ${user.role}`; setView('dashboard'); startStaffRealtime(); })
      .catch(() => { state.token = ''; localStorage.removeItem('crm-token'); });
  }
}

init();
