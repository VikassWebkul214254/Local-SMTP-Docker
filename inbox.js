// Only the sandboxed preview displays markup. Never insert email HTML into the inbox DOM.
const byId = id => document.getElementById(id);
const views = document.querySelectorAll('[data-view]');
let messages = [], current = null, wanted = null;

async function fetchJSON(path) {
  const response = await fetch('/api/messages' + path);
  if (!response.ok) throw new Error('Inbox request failed');
  return response.json();
}

function expandPreview(enabled) {
  document.body.classList.toggle('expanded', enabled);
  const button = byId('expand');
  button.setAttribute('aria-pressed', enabled);
  button.setAttribute('aria-label', enabled ? 'Close expanded preview' : 'Expand preview');
  button.querySelector('span').textContent = enabled ? 'Collapse' : 'Expand';
  document.querySelector('aside').inert = enabled;
}
byId('expand').onclick = () => expandPreview(!document.body.classList.contains('expanded'));
document.addEventListener('keydown', event => {
  if (event.key === 'Escape') expandPreview(false);
});

function showView(view) {
  for (const tab of views) {
    const key = tab.dataset.view;
    tab.setAttribute('aria-pressed', key === view);
    tab.hidden = key !== 'headers' && !current[key === 'preview' ? 'html' : key];
  }
  const preview = byId('preview');
  const showing = view === 'preview';
  byId('expand').hidden = preview.hidden = !showing;
  byId('body').hidden = showing;
  if (showing) {
    const url = '/api/messages/' + current.id + '/preview';
    if (preview.getAttribute('src') !== url) preview.src = url;
    byId('body').textContent = '';
  } else {
    expandPreview(false);
    preview.removeAttribute('src');
    byId('body').classList.toggle('source', view !== 'text');
    byId('body').textContent = current[view] || '(empty)';
  }
}
for (const tab of views) tab.onclick = () => showView(tab.dataset.view);

function renderList() {
  const query = byId('search').value.toLowerCase().trim();
  const list = byId('list');
  list.replaceChildren();
  byId('count').textContent = messages.length;
  for (const m of messages) {
    if (![m.subject, m.sender, ...m.recipients].join(' ').toLowerCase().includes(query)) continue;
    const item = document.createElement('button');
    item.setAttribute('aria-current', m.id === current?.id);
    const subject = document.createElement('strong');
    subject.textContent = m.subject;
    const recipient = document.createElement('small');
    recipient.textContent = 'To ' + m.recipients.join(', ');
    const time = document.createElement('time');
    time.textContent = new Date(m.received_at).toLocaleTimeString([], {hour:'2-digit', minute:'2-digit'});
    const line = document.createElement('div');
    line.className = 'row';
    line.append(subject, time);
    item.append(line, recipient);
    item.onclick = () => openMessage(m.id);
    list.append(item);
  }
  if (!list.children.length) {
    const note = document.createElement('p');
    note.textContent = messages.length ? 'No matching messages.' : 'No messages yet.';
    list.append(note);
  }
}
byId('search').oninput = renderList;

async function openMessage(id) {
  wanted = id;
  try {
    const m = await fetchJSON('/' + id);
    if (wanted !== id) return;
    current = m;
    byId('subject').textContent = m.subject;
    byId('sender').textContent = m.sender || '<>';
    byId('recipients').textContent = m.recipients.join(', ');
    byId('received').textContent = new Date(m.received_at).toLocaleString();
    byId('files').textContent = m.attachments.join(', ');
    byId('files').hidden = byId('fileLabel').hidden = !m.attachments.length;
    byId('download').href = '/api/messages/' + id + '/raw';
    byId('warning').hidden = !m.warning;
    byId('warning').textContent = m.warning || '';
    showView(m.html ? 'preview' : m.text ? 'text' : 'headers');
    byId('empty').hidden = true;
    byId('detail').hidden = false;
    renderList();
    document.querySelector('article').scrollTop = 0;
  } catch {
    if (wanted !== id) return;
    expandPreview(false);
    byId('empty').textContent = 'Could not load this message. Try again.';
    byId('empty').hidden = false;
    byId('detail').hidden = true;
    current = null;
  }
}

async function refresh() {
  try {
    const latest = await fetchJSON('');
    const changed = messages[0]?.id !== latest[0]?.id;
    messages = latest;
    if (changed || !current) renderList();
    if (latest.length && !latest.some(m => m.id === current?.id)) await openMessage(latest[0].id);
    byId('status').classList.remove('off');
    byId('status').textContent = 'Live';
  } catch {
    byId('status').classList.add('off');
    byId('status').textContent = 'Reconnecting';
  }
  setTimeout(refresh, 2000);
}
refresh();
