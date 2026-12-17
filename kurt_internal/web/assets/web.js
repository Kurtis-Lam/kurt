const TOKEN = '__TOKEN__'; const HINT = 'Kurt can read any file your account can access. File changes, deletions, and commands ask for approval. Link a folder to work directly in it.'; let state = { models: [], routes: [], providers: [], keys: [], apiGroups: [], mcpServers: [], mcpTools: [], skills: [], chats: [], chatId: null, projectRoot: '', workingRoot: '', selectedFiles: [], selectedFolders: [], pendingUploads: [], uploadedFiles: [], composerFiles: [], sentPaths: new Set(), uploadPromise: null, contextCount: 0, busy: false, abort: null, run: 0, settings: {}, sort: 'newest', keySort: 'name', editingGroup: null, selectingChats: false, selectedChatIds: [], linkedFolder: '', activeArtifactContent: '', activeArtifact: null };
const $ = id => document.getElementById(id); const api = async (path, body) => { const res = await fetch(path, { method: body ? 'POST' : 'GET', headers: { 'Content-Type': 'application/json', 'X-Kurt-Token': TOKEN }, body: body ? JSON.stringify(body) : undefined }); const data = await res.json().catch(() => ({ error: 'Invalid server response' })); if (!res.ok) throw new Error(data.error || res.statusText); return data };
function toast(msg) { const el = $('toast'); el.textContent = msg; el.classList.add('show'); setTimeout(() => el.classList.remove('show'), 2600) }

function inAppDialog(options = {}) {
  return new Promise(resolve => {
    const backdrop = $('appDialogBackdrop'), form = $('appDialogForm'), fieldsRoot = $('appDialogFields');
    $('appDialogTitle').textContent = options.title || 'Confirm'; $('appDialogMessage').textContent = options.message || ''; fieldsRoot.replaceChildren();
    $('appDialogConfirm').textContent = options.confirmText || 'Save'; $('appDialogConfirm').classList.toggle('danger', !!options.danger);
    const controls = [];
    (options.fields || []).forEach(field => { const label = document.createElement('label'); label.className = 'dialog-field'; label.textContent = field.label || field.name; const control = document.createElement(field.multiline ? 'textarea' : 'input'); if (!field.multiline) control.type = field.type || 'text'; control.value = field.value ?? ''; control.placeholder = field.placeholder || ''; control.autocomplete = field.autocomplete || 'off'; control.required = !!field.required; if (field.maxLength) control.maxLength = field.maxLength; label.appendChild(control); fieldsRoot.appendChild(label); controls.push({ name: field.name, control }) });
    let settled = false; const finish = value => { if (settled) return; settled = true; backdrop.classList.remove('show'); form.onsubmit = null; $('appDialogCancel').onclick = null; backdrop.onclick = null; document.removeEventListener('keydown', onKey); resolve(value) };
    const onKey = e => { if (e.key === 'Escape') { e.preventDefault(); finish(null) } };
    form.onsubmit = e => { e.preventDefault(); if (!form.reportValidity()) return; finish(controls.length ? Object.fromEntries(controls.map(x => [x.name, x.control.value])) : true) };
    $('appDialogCancel').onclick = () => finish(null); backdrop.onclick = e => { if (e.target === backdrop) finish(null) }; document.addEventListener('keydown', onKey); backdrop.classList.add('show'); setTimeout(() => { (controls[0]?.control || $('appDialogConfirm')).focus() }, 30);
  });
}
async function confirmInApp(title, message, confirmText = 'Confirm', danger = false) { return (await inAppDialog({ title, message, confirmText, danger })) !== null }
function closeCustomSelects(except) { document.querySelectorAll('.custom-select.open').forEach(w => { if (w !== except) { w.classList.remove('open'); w.querySelector('.custom-select-trigger')?.setAttribute('aria-expanded', 'false') } }) }
function syncSelect(select) { const wrap = select?._customWrap; if (!wrap) return; const option = select.options[select.selectedIndex]; wrap.querySelector('.custom-select-trigger').textContent = option?.textContent || 'Choose…'; wrap.querySelectorAll('.custom-select-option').forEach(b => b.setAttribute('aria-selected', String(b.dataset.value === select.value))) }
function enhanceSelect(select) {
  if (!select || select.id === 'topModel' || select._customWrap) return; const wrap = document.createElement('div'); wrap.className = 'custom-select ' + Array.from(select.classList).join(' '); const trigger = document.createElement('button'); trigger.type = 'button'; trigger.className = 'custom-select-trigger'; trigger.setAttribute('aria-haspopup', 'listbox'); trigger.setAttribute('aria-expanded', 'false'); trigger.setAttribute('aria-label', select.getAttribute('aria-label') || select.title || 'Choose an option'); const menu = document.createElement('div'); menu.className = 'custom-select-menu'; menu.setAttribute('role', 'listbox'); select.parentNode.insertBefore(wrap, select); wrap.append(select, trigger, menu); select.classList.add('custom-select-native'); select._customWrap = wrap;
  let dirty = true; const build = () => { dirty = false; menu.replaceChildren(); let group = ''; Array.from(select.options).forEach(option => { const groupName = option.parentElement?.tagName === 'OPTGROUP' ? option.parentElement.label : ''; if (groupName && groupName !== group) { group = groupName; const heading = document.createElement('div'); heading.className = 'custom-select-group'; heading.textContent = groupName; menu.appendChild(heading) } const button = document.createElement('button'); button.type = 'button'; button.className = 'custom-select-option'; button.textContent = option.textContent; button.dataset.value = option.value; button.disabled = option.disabled; button.setAttribute('role', 'option'); button.setAttribute('aria-selected', String(option.value === select.value)); button.onclick = () => { select.value = option.value; select.dispatchEvent(new Event('change', { bubbles: true })); wrap.classList.remove('open'); trigger.setAttribute('aria-expanded', 'false'); trigger.focus() }; menu.appendChild(button) }); syncSelect(select) };
  const ensure = () => { if (dirty) build() }; const refresh = () => { dirty = true; syncSelect(select); if (wrap.classList.contains('open')) build() };
  trigger.onclick = () => { const open = !wrap.classList.contains('open'); closeCustomSelects(wrap); if (open) { ensure(); const r = trigger.getBoundingClientRect(); const pane = wrap.closest('.settings-panel-area'); const limitBottom = Math.min(window.innerHeight, pane ? pane.getBoundingClientRect().bottom : window.innerHeight); const limitTop = Math.max(0, pane ? pane.getBoundingClientRect().top : 0); const below = limitBottom - r.bottom - 14, above = r.top - limitTop - 14; const up = !!wrap.closest('.compose-bottom') || (below < 180 && above > below); wrap.classList.toggle('drop-up', up); menu.style.setProperty('--menu-max', Math.max(120, Math.min(320, up ? above : below)) + 'px') } wrap.classList.toggle('open', open); trigger.setAttribute('aria-expanded', String(open)) }; trigger.onkeydown = e => { if (['ArrowDown', 'Enter', ' '].includes(e.key)) { e.preventDefault(); wrap.classList.add('open'); trigger.setAttribute('aria-expanded', 'true'); ensure(); menu.querySelector('.custom-select-option:not(:disabled)')?.focus() } else if (e.key === 'Escape') { wrap.classList.remove('open'); trigger.setAttribute('aria-expanded', 'false') } }; select.addEventListener('change', () => syncSelect(select)); const observer = new MutationObserver(refresh); observer.observe(select, { childList: true, subtree: true, attributes: true, characterData: true }); select._customObserver = observer; syncSelect(select);
}
function enhanceAllSelects(root = document) { root.querySelectorAll('select').forEach(enhanceSelect) }
function setSelectOptions(select, items, placeholder = '') { if (!select) return; const current = select.value; select.innerHTML = ''; if (placeholder) { const option = document.createElement('option'); option.value = ''; option.textContent = placeholder; option.disabled = true; select.appendChild(option) } items.forEach(item => { const option = document.createElement('option'); option.value = item.value; option.textContent = item.label; select.appendChild(option) }); if (items.some(item => item.value === current)) select.value = current; else if (items.length) select.value = items[0].value; syncSelect(select) }

function modelLabel(m) { return `${m.label || m.name || m.model} · ${m.provider}${m.current ? ' · active' : ''}` }
function fillModels() {
  const routes = (state.routes || []).map(route => ({ value: route.value, label: route.label }));
  const fallback = state.models.filter(model => model.type === 'local').map(model => ({ value: 'model|' + model.ref, label: 'Local · ' + modelLabel(model) }));
  const options = routes.length ? routes : fallback;
  setSelectOptions($('topModel'), options, 'No routes configured');
  setSelectOptions($('settingsModel'), options, 'No routes configured');
  const preferred = state.settings.default_route || '';
  let selected = options.find(item => item.value === preferred)?.value || '';
  if (!selected && state.settings.model) {
    const saved = String(state.settings.model);
    selected = options.find(item => item.value === 'model|' + saved)?.value ||
      options.find(item => item.value.startsWith('keymodel|' + saved + '|'))?.value || '';
  }
  if (!selected) selected = options[0]?.value || '';
  if (selected) { $('topModel').value = selected; $('settingsModel').value = selected }
  syncSelect($('settingsModel')); renderRoutePicker(); renderLocalModels(); renderApiModels();
}
function routeCategoryForValue(value) {
  const route = (state.routes || []).find(item => item.value === value);
  if (route?.kind) return route.kind;
  if (String(value || '').startsWith('model|')) return 'local';
  if (String(value || '').startsWith('key')) return 'key';
  return 'group';
}
function routeChoiceLabel(value) {
  const route = (state.routes || []).find(item => item.value === value);
  if (route) return String(route.label || '').replace(/^(?:Local|Key|API|Group)\s*·\s*/, '') || route.label;
  return routeLabel(value);
}
function routeLabel(value) {
  const route = (state.routes || []).find(item => item.value === value);
  const parts = String(value || '').split('|');
  if (parts[0] === 'model' || parts[0] === 'keymodel') {
    const model = state.models.find(item => item.ref === parts[1]);
    if (model) return model.label || model.name || 'Choose model';
  }
  if (route) return String(route.label || '').replace(/^(?:Local|Key|API|Group)\s*·\s*/, '').replace(/\s*·\s*key pool$/i, '') || route.label;
  return 'Choose model';
}
const ROUTE_SECTIONS = [['local', 'On this device'], ['key', 'API models'], ['group', 'Fallback groups']];
function routeParts(route) {
  const parts = String(route.label || '').split(' · ').map(x => x.trim()).filter(Boolean);
  const kind = route.kind || 'group';
  const known = /^(Local|API|Key|Group)$/.test(parts[0] || '');
  const name = known ? (parts[1] || parts[0]) : (parts.join(' · ') || route.value);
  let sub = '';
  if (kind === 'local') sub = 'Runs on this device';
  else if (kind === 'group') sub = 'Fallback group, tries each model in order';
  else { const extra = parts.slice(2).join(' · '); sub = /key pool/i.test(extra) ? 'Rotates between your keys' : extra || 'API model' }
  return { name, sub };
}
function renderRoutePicker() {
  const trigger = $('routeCurrent'); if (!trigger) return;
  let selected = String($('topModel').value || '');
  if (selected && !state.routes.some(route => route.value === selected)) selected = '';
  if (!selected) { const preferred = state.settings.default_route || ''; selected = state.routes.find(route => route.value === preferred)?.value || state.routes[0]?.value || '' }
  if (selected !== $('topModel').value) $('topModel').value = selected;
  const route = (state.routes || []).find(item => item.value === selected);
  trigger.querySelector('.route-name').textContent = routeLabel(selected);
  trigger.title = route?.label || routeLabel(selected);
  trigger.setAttribute('aria-label', 'Model: ' + trigger.title + '. Choose another model');
  trigger.onclick = event => { event.stopPropagation(); if ($('routeFlyout').hidden) openRouteFlyout(); else closeRouteFlyout() };
  if (!$('routeFlyout').hidden) buildRouteMenu();
}
function positionRouteFlyout() {
  const menu = $('routeFlyout'), trigger = $('routeCurrent'); if (!menu || menu.hidden || !trigger) return;
  const rect = trigger.getBoundingClientRect(), width = menu.offsetWidth;
  const above = rect.top - 16, below = innerHeight - rect.bottom - 16, up = above >= Math.min(320, below);
  menu.style.maxHeight = Math.max(200, Math.min(460, up ? above : below)) + 'px';
  menu.style.left = Math.max(10, Math.min(innerWidth - width - 10, rect.left)) + 'px';
  if (up) { menu.style.top = 'auto'; menu.style.bottom = (innerHeight - rect.top + 8) + 'px'; menu.style.transformOrigin = 'bottom left' }
  else { menu.style.bottom = 'auto'; menu.style.top = (rect.bottom + 8) + 'px'; menu.style.transformOrigin = 'top left' }
}
function closeRouteFlyout() { const menu = $('routeFlyout'); if (menu && !menu.hidden) { menu.hidden = true; menu.setAttribute('aria-hidden', 'true'); $('routeCurrent')?.setAttribute('aria-expanded', 'false') } }
function routeMenuItems(menu) { return Array.from(menu.querySelectorAll('.rf-item')) }
function fillRouteList(menu, query) {
  const list = menu.querySelector('.rf-list'); if (!list) return; list.replaceChildren();
  const q = String(query || '').trim().toLowerCase(), current = $('topModel').value; let shown = 0;
  ROUTE_SECTIONS.forEach(([kind, heading]) => {
    const routes = (state.routes || []).filter(route => (route.kind || 'group') === kind && (!q || String(route.label || '').toLowerCase().includes(q)));
    if (!routes.length) return;
    const title = document.createElement('div'); title.className = 'rf-head'; title.textContent = heading; list.appendChild(title);
    routes.forEach(route => {
      const parts = routeParts(route), item = document.createElement('button');
      item.type = 'button'; item.className = 'rf-item'; item.setAttribute('role', 'option'); item.setAttribute('aria-selected', String(route.value === current)); item.title = route.label || '';
      const main = document.createElement('span'); main.className = 'rf-main'; const name = document.createElement('b'); name.textContent = parts.name; const sub = document.createElement('small'); sub.textContent = parts.sub; main.append(name, sub);
      const check = document.createElementNS('http://www.w3.org/2000/svg', 'svg'); check.setAttribute('class', 'ic rf-check'); check.setAttribute('aria-hidden', 'true'); check.innerHTML = '<use href="#i-check"/>';
      item.append(main, check);
      item.onclick = event => { event.stopPropagation(); $('topModel').value = route.value; $('topModel').dispatchEvent(new Event('change', { bubbles: true })); closeRouteFlyout(); $('routeCurrent').focus() };
      list.appendChild(item); shown++;
    });
  });
  if (!shown) { const empty = document.createElement('div'); empty.className = 'rf-empty'; empty.textContent = q ? 'No models match “' + query.trim() + '”.' : 'No models are set up yet.'; list.appendChild(empty) }
}
function buildRouteMenu() {
  const menu = $('routeFlyout'); menu.replaceChildren();
  const routes = state.routes || [];
  let search = null;
  if (routes.length > 7) {
    const box = document.createElement('div'); box.className = 'rf-search';
    box.innerHTML = '<svg class="ic" aria-hidden="true"><use href="#i-search"/></svg>';
    search = document.createElement('input'); search.type = 'search'; search.placeholder = 'Search models'; search.setAttribute('aria-label', 'Search models'); search.autocomplete = 'off';
    search.oninput = () => { fillRouteList(menu, search.value); positionRouteFlyout() };
    box.appendChild(search); menu.appendChild(box);
  }
  const list = document.createElement('div'); list.className = 'rf-list'; list.setAttribute('role', 'listbox'); menu.appendChild(list);
  fillRouteList(menu, '');
  const foot = document.createElement('div'); foot.className = 'rf-foot';
  const manage = document.createElement('button'); manage.type = 'button';
  manage.innerHTML = '<svg class="ic" aria-hidden="true"><use href="#i-sliders"/></svg><span></span>'; manage.querySelector('span').textContent = routes.length ? 'Manage models' : 'Set up a model';
  manage.onclick = event => { event.stopPropagation(); closeRouteFlyout(); openSettings(); activateSettingsTab(routes.length ? 'api-routes' : 'local-models') };
  foot.appendChild(manage); menu.appendChild(foot);
  menu.onkeydown = event => {
    const items = routeMenuItems(menu); if (!items.length) return;
    const index = items.indexOf(document.activeElement);
    if (event.key === 'ArrowDown') { event.preventDefault(); items[Math.min(items.length - 1, index + 1)].focus() }
    else if (event.key === 'ArrowUp') { event.preventDefault(); if (index <= 0 && search) search.focus(); else items[Math.max(0, index - 1)].focus() }
    else if (event.key === 'Home' && document.activeElement !== search) { event.preventDefault(); items[0].focus() }
    else if (event.key === 'End' && document.activeElement !== search) { event.preventDefault(); items[items.length - 1].focus() }
    else if (event.key === 'Enter' && document.activeElement === search) { event.preventDefault(); items[0].click() }
  };
  return search;
}
function openRouteFlyout() {
  const menu = $('routeFlyout'), trigger = $('routeCurrent'); if (!menu || !trigger) return;
  closePlusMenu();
  const search = buildRouteMenu();
  menu.hidden = false; menu.setAttribute('aria-hidden', 'false'); trigger.setAttribute('aria-expanded', 'true');
  positionRouteFlyout();
  const selected = menu.querySelector('.rf-item[aria-selected=true]') || menu.querySelector('.rf-item');
  if (search && routeMenuItems(menu).length > 7) search.focus({ preventScroll: true }); else if (selected) selected.focus({ preventScroll: true });
  selected?.scrollIntoView({ block: 'nearest' });
}
window.addEventListener('resize', positionRouteFlyout);
window.addEventListener('scroll', positionRouteFlyout, true);

/* Composer + menu: files, folder link, tools and skills */
function closePlusMenu() { const menu = $('plusMenu'); if (menu && !menu.hidden) { menu.hidden = true; $('contextBtn')?.setAttribute('aria-expanded', 'false') } }
function openPlusMenu() {
  const menu = $('plusMenu'), button = $('contextBtn'); if (!menu || !button) return;
  closeRouteFlyout();
  $('plusFolderLabel').textContent = state.linkedFolder ? 'Change or unlink folder' : 'Link a folder';
  menu.hidden = false; button.setAttribute('aria-expanded', 'true');
  const rect = button.getBoundingClientRect(), width = menu.offsetWidth, height = menu.offsetHeight, up = rect.top - height - 8 >= 12;
  menu.style.left = Math.max(10, Math.min(innerWidth - width - 10, rect.left)) + 'px';
  menu.style.top = (up ? rect.top - height - 8 : rect.bottom + 8) + 'px'; menu.style.transformOrigin = up ? 'bottom left' : 'top left';
  menu.querySelector('.menu-item')?.focus({ preventScroll: true });
}
function insertSlashTrigger() {
  const input = $('prompt'); input.focus();
  const pos = input.selectionStart || 0, before = input.value.slice(0, pos), after = input.value.slice(pos);
  const token = (before && !/\s$/.test(before) ? ' ' : '') + '/';
  input.value = before + token + after; const caret = pos + token.length; input.setSelectionRange(caret, caret);
  input.dispatchEvent(new Event('input', { bubbles: true }));
}
function wirePlusMenu() {
  const menu = $('plusMenu'), button = $('contextBtn');
  button.onclick = event => { event.stopPropagation(); if (menu.hidden) openPlusMenu(); else closePlusMenu() };
  menu.addEventListener('click', event => {
    const item = event.target.closest('[data-act]'); if (!item) return;
    const act = item.dataset.act; closePlusMenu();
    if (act === 'files') openComposerFilePicker();
    else if (act === 'folder') linkSessionFolder();
    else if (act === 'tools') insertSlashTrigger();
  });
  menu.addEventListener('keydown', event => {
    const items = Array.from(menu.querySelectorAll('.menu-item')), index = items.indexOf(document.activeElement);
    if (event.key === 'ArrowDown') { event.preventDefault(); items[(index + 1) % items.length].focus() }
    else if (event.key === 'ArrowUp') { event.preventDefault(); items[(index - 1 + items.length) % items.length].focus() }
    else if (event.key === 'Escape') { event.stopPropagation(); closePlusMenu(); button.focus() }
  });
}
function esc(s) { return String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c])) }
function stripUnsupportedActions(src) {
  let text = String(src || ''); const opener = /<think(?:ing)?>/i.exec(text), closer = /<\/think(?:ing)?>/i.exec(text); if (closer && (!opener || closer.index < opener.index)) text = text.slice(closer.index + closer[0].length); return text
    .replace(/@\s*@\s*@\s*(?:RUN|SEARCH|READ|LIST|WRITE|EDIT|SYSTEM_PROMPT|AGENT_RUN|AGENT_READ|AGENT_LIST|AGENT_WRITE|SUBAGENT|NOTE|EXEC|BASH|SHELL)\b[\s\S]*?(?:@\s*@\s*@\s*END\b|$)/gi, '')
    .replace(/<think(?:ing)?>[\s\S]*?(?:<\/think(?:ing)?>|$)/gi, '')
    .replace(/<\/think(?:ing)?>/gi, '')
    .replace(/<\|tool_call_(?:start|begin)\|>[\s\S]*?(?:<\|tool_call_end\|>|$)/gi, '')
    .replace(/<((?:[A-Za-z0-9]+_)?(?:function_call|tool_call|tool_use|tool_code))\s*>[\s\S]*?(?:<\/\1\s*>|$)/gi, '')
    .replace(/<\|[^|<>\n]{1,48}\|>/g, '')
    .replace(/<[\u200b\s]*[\uff5c|]\s*DSML\s*[\uff5c|][\s\S]*?(?:<[\u200b\s]*\/[\u200b\s]*[\uff5c|]\s*DSML\s*[\uff5c|][^>]*>|$)/gi, '')
    .replace(/<\/?\s*(?:[A-Za-z0-9]+_)?(?:function_calls?|tool_calls?|tool_use|tool_code)\s*\/?>/gi, '')
    .trim()
}
const ACTION_START_RE = /@\s*@\s*@\s*(?:RUN|SEARCH|READ|LIST|WRITE|EDIT|SYSTEM_PROMPT|AGENT_RUN|AGENT_READ|AGENT_LIST|AGENT_WRITE|SUBAGENT|EXEC|BASH|SHELL)\b/i;
function safeLiveDraft(src) { const text = String(src || ''); const action = ACTION_START_RE.exec(text); const head = action ? text.slice(0, action.index) : text.replace(/\s*@{1,3}[ \t]*[A-Za-z_]{0,12}$/, ''); return stripUnsupportedActions(head) }
function inline(s) { const spans = []; s = s.replace(/`([^`\n]+)`/g, (_, c) => { spans.push('<code>' + c + '</code>'); return '\u0001' + (spans.length - 1) + '\u0001' }); s = s.replace(/\*\*([^*\n]+?)\*\*/g, '<strong>$1</strong>').replace(/(^|[^*\w])\*([^*\n]+?)\*(?![*\w])/g, '$1<em>$2</em>').replace(/\[([^\]\n]+)\]\((https?:\/\/[^\s)]+)\)/g, '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>'); return s.replace(/\u0001(\d+)\u0001/g, (_, i) => spans[+i]) }
function mdTableCells(line) {
  let value = String(line || '').trim(); if (value.startsWith('|')) value = value.slice(1); if (value.endsWith('|')) value = value.slice(0, -1);
  const cells = []; let cell = '', escaped = false, code = false;
  for (let i = 0; i < value.length; i++) { const ch = value[i]; if (escaped) { cell += ch; escaped = false; continue } if (ch === '\\') { escaped = true; continue } if (ch === '`') code = !code; if (ch === '|' && !code) { cells.push(cell.trim()); cell = ''; continue } cell += ch }
  if (escaped) cell += '\\'; cells.push(cell.trim()); return cells
}
function mdTableSeparator(line) { const cells = mdTableCells(line); return cells.length > 1 && cells.every(cell => /^:?-{3,}:?$/.test(cell)) }
function mdBlocks(text) {
  const math = [];
  const mathToken = tex => { const index = math.push(String(tex || '').trim()) - 1; return '\n\u0002KURTMATH' + index + '\u0002\n' };
  text = String(text || '')
    .replace(/\\begin\{(equation\*?|align\*?|gather\*?|multline\*?|displaymath)\}([\s\S]*?)\\end\{\1\}/g, (_, environment, tex) => mathToken('\\begin{' + environment + '}' + tex + '\\end{' + environment + '}'))
    .replace(/\\\[([\s\S]*?)\\\]/g, (_, tex) => mathToken(tex))
    .replace(/\$\$([\s\S]*?)\$\$/g, (_, tex) => mathToken(tex))
    .replace(/\\\(([\s\S]*?)\\\)/g, (_, tex) => mathToken(tex))
    .replace(/(^|[^\$])\$([^\$\n]+)\$(?!\$)/g, (_, prefix, tex) => prefix + mathToken(tex));
  const lines = esc(text).split('\n'); let html = '', para = [], list = null, quote = [];
  const flushP = () => { if (para.length) { html += '<p>' + inline(para.join('\n')).replace(/\n/g, '<br>') + '</p>'; para = [] } };
  const flushL = () => { if (list) { html += '<' + list.t + '>' + list.items.map(i => '<li>' + inline(i) + '</li>').join('') + '</' + list.t + '>'; list = null } };
  const flushQ = () => { if (quote.length) { html += '<blockquote>' + inline(quote.join('<br>')) + '</blockquote>'; quote = [] } };
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i]; let m;
    if (i + 1 < lines.length && line.includes('|') && mdTableSeparator(lines[i + 1])) {
      flushP(); flushL(); flushQ();
      const headers = mdTableCells(line), separators = mdTableCells(lines[i + 1]);
      const count = Math.max(headers.length, separators.length), align = Array.from({ length: count }, (_, index) => { const cell = separators[index] || '---'; return cell.startsWith(':') && cell.endsWith(':') ? 'center' : cell.endsWith(':') ? 'right' : 'left' });
      const cellHtml = (value, index, tag) => '<' + tag + ' style="text-align:' + align[index] + '">' + inline(value || '') + '</' + tag + '>';
      html += '<div class="md-table-wrap"><table class="md-table"><thead><tr>' + Array.from({ length: count }, (_, index) => cellHtml(headers[index], index, 'th')).join('') + '</tr></thead><tbody>';
      i += 2;
      while (i < lines.length && lines[i].includes('|') && lines[i].trim()) {
        const values = mdTableCells(lines[i]); html += '<tr>' + Array.from({ length: count }, (_, index) => cellHtml(values[index] || '', index, 'td')).join('') + '</tr>'; i++;
      }
      html += '</tbody></table></div>'; i--; continue;
    }
    if (m = /^\u0002KURTMATH(\d+)\u0002$/.exec(line)) { flushP(); flushL(); flushQ(); html += '<div class="math-display"><strong>\\[' + esc(math[Number(m[1])]) + '\\]</strong></div>'; continue }
    if (!line.trim()) { flushP(); flushL(); flushQ(); continue }
    if (m = /^(#{1,6})\s+(.*)$/.exec(line)) { flushP(); flushL(); flushQ(); const n = Math.min(m[1].length, 3); html += '<h' + n + '>' + inline(m[2]) + '</h' + n + '>'; continue }
    if (/^\s*([-*_])(\s*\1){2,}\s*$/.test(line)) { flushP(); flushL(); flushQ(); html += '<hr>'; continue }
    if (m = /^&gt;\s?(.*)$/.exec(line)) { flushP(); flushL(); quote.push(m[1]); continue }
    if (m = /^\s*[-*+]\s+(.*)$/.exec(line)) { flushP(); flushQ(); if (!list || list.t !== 'ul') { flushL(); list = { t: 'ul', items: [] } } list.items.push(m[1]); continue }
    if (m = /^\s*\d+[.)]\s+(.*)$/.exec(line)) { flushP(); flushQ(); if (!list || list.t !== 'ol') { flushL(); list = { t: 'ol', items: [] } } list.items.push(m[1]); continue }
    flushL(); flushQ(); para.push(line)
  }
  flushP(); flushL(); flushQ(); return html
}
function hasMathMarkup(value) { return /\\begin\{(?:equation\*?|align\*?|gather\*?|multline\*?|displaymath)\}|\\\[[\s\S]*?\\\]|\$\$[\s\S]*?\$\$|\\\([\s\S]*?\\\)|(^|[^\$])\$[^\$\n]+\$(?!\$)/.test(String(value || '')) }
window.MathJax = { tex: { inlineMath: [], displayMath: [['\\[', '\\]']], processEscapes: true, packages: { '[+]': ['ams'] } }, options: { skipHtmlTags: ['script', 'noscript', 'style', 'textarea', 'pre', 'code'] }, startup: { typeset: false } };
function typesetMath(root) { if (!root || !window.MathJax?.typesetPromise) return; try { window.MathJax.typesetClear?.([root]); window.MathJax.typesetPromise([root]).catch(error => console.warn('Math rendering failed:', error)) } catch (error) { console.warn('Math rendering failed:', error) } }
const mathJaxScript = document.createElement('script'); mathJaxScript.src = 'https://cdn.jsdelivr.net/npm/mathjax@3.2.2/es5/tex-chtml.js'; mathJaxScript.async = true; mathJaxScript.onload = () => document.querySelectorAll('.content').forEach(typesetMath); mathJaxScript.onerror = () => console.warn('MathJax could not be loaded; equations will remain centered as TeX text.'); document.head.appendChild(mathJaxScript);
function splitResponseRationale(src, allowOpen = false) { src = String(src || ''); const marker = /@{2,3}\s*(?:RATIONALE|SUMMARY)\s*\r?\n/i.exec(src); if (!marker) return { rationale: '', answer: src }; const start = marker.index, bodyStart = start + marker[0].length, tail = src.slice(bodyStart), end = /\r?\n?@{2,3}\s*END\b/i.exec(tail); if (!end) return allowOpen ? { rationale: tail.trim(), answer: src.slice(0, start).trim() } : { rationale: '', answer: src }; const rationale = tail.slice(0, end.index).trim(), after = tail.slice(end.index + end[0].length); return { rationale, answer: (src.slice(0, start) + '\n' + after).replace(/\n{3,}/g, '\n\n').trim() } }
function renderMarkdown(src) { src = String(src || ''); return src.split(/((?:```|~~~)[^\n]*\n[\s\S]*?(?:```|~~~)|(?:```|~~~)[^\n]*\n[\s\S]*$|(?:```|~~~)[^\n]*$)/).map((seg, i) => { if (i % 2 === 0) return mdBlocks(seg); const fence = seg.slice(0, 3), nl = seg.indexOf('\n'); const lang = (nl < 0 ? seg.slice(3) : seg.slice(3, nl)).trim().split(/\s+/)[0] || ''; let code = nl < 0 ? '' : seg.slice(nl + 1); if (nl >= 0 && seg.endsWith(fence)) code = code.slice(0, -fence.length).replace(/\n$/, ''); return '<div class="codebox"><div class="codehead"><span>' + esc(lang || 'code') + '</span><span>' + codeAction(lang) + '<button class="copy-mini" data-copy-code>Copy code</button></span></div><pre><code>' + esc(code.replace(/\n$/, '')) + '</code></pre></div>' }).join('') }
function splitThink(raw, streaming) { return { think: '', answer: stripUnsupportedActions(raw), open: false } }
function fmtSecs(s) { s = Math.max(1, Math.round(s)); return s < 60 ? s + 's' : Math.floor(s / 60) + 'm ' + (s % 60) + 's' }
function bindCopy(root) { root.querySelectorAll('[data-copy-code]').forEach(b => b.onclick = () => { const code = b.closest('.codebox').querySelector('code'); navigator.clipboard.writeText(code ? code.textContent : '').then(() => toast('Code copied')) }); root.querySelectorAll('[data-open-code]').forEach(b => b.onclick = () => { const code = b.closest('.codebox').querySelector('code'); openCodeSnippet(b.dataset.openCode, code ? code.textContent : '') }) }
function formatThought(seconds) { const s = Number(seconds); if (!Number.isFinite(s) || s <= 0) return ''; if (s < 60) { const n = Math.max(1, Math.round(s)); return n + (n === 1 ? ' second' : ' seconds') } const m = Math.floor(s / 60), r = Math.round(s % 60); return r ? m + 'm ' + r + 's' : m + 'm' }
function setReasoningOpen(panel, open) { panel.classList.toggle('open', open); if (panel._head) { panel._head.classList.toggle('open', open); panel._head.setAttribute('aria-expanded', String(open)) } }
function reasoningBlock() { return null }
function thinkBlock() { const d = document.createElement('div'); d.className = 'think work-log'; d.innerHTML = '<div class="work-log-body"></div>'; return d }
function collapseThink(node) { const entries = node.__worklog || []; const waiting = entries.some(x => x && x.kind === 'approval' && (x.approved === null || x.approved === undefined)); if (!waiting) setThinkOpen(node, false) }
function setThinkOpen(node, open) { const panel = node.querySelector('.work-log'), head = node.querySelector('.think-head'); if (!panel || !head) return; panel.classList.toggle('open', open); head.classList.toggle('open', open); head.setAttribute('aria-expanded', String(open)) }
function setThinkLabel(node, live, seconds) { const head = node.querySelector('.think-head'); const label = head && head.querySelector('.think-label'); if (!label) return; head.classList.toggle('live', !!live); if (live) { label.textContent = 'Thinking…'; return } const t = formatThought(seconds); label.textContent = t ? 'Thought for ' + t : 'Thought' }
function setReasoning(node, text, live = false) {
  const value = String(text || '').trim(); if (!value) return;
  const entries = node.__worklog || (node.__worklog = []);
  let item = node.__thinkingEntry;
  if (!item || !entries.includes(item)) { item = { kind: 'thinking', text: 'Thinking', ok: null, detail: value }; entries.push(item); node.__thinkingEntry = item }
  else item.detail = value;
  setThink(node, entries);
}
function setThink(node, entries) {
  const panel = node.querySelector('.work-log'), head = node.querySelector('.think-head'); if (!panel) return;
  const items = Array.isArray(entries) ? entries.slice(-200) : [];
  panel.hidden = !items.length; if (head) head.hidden = !items.length;
  const body = panel.querySelector('.work-log-body'); if (!body) return;
  const nearBottom = body.scrollHeight - body.scrollTop - body.clientHeight < 40;
  body.replaceChildren();
  items.forEach(item => {
    const data = typeof item === 'string' ? { text: item } : item || {};
    if (data.kind === 'approval' && data.approval) { body.appendChild(createApprovalRow(node, data)); return }
    if (data.kind === 'thinking') { const block = document.createElement('div'); block.className = 'think-text'; block.textContent = String(data.detail || ''); body.appendChild(block); return }
    if (data.say && data.text) { const say = document.createElement('div'); say.className = 'say-text'; say.textContent = String(data.text); body.appendChild(say); return }
    const PAUSE = 'Paused for your approval: ';
    if (typeof data.text === 'string' && data.text.startsWith(PAUSE) && items.some(x => x && x.kind === 'approval' && x.approval && String(x.text || x.approval.title || '') === data.text.slice(PAUSE.length))) return;
    const label = String(data.text || 'Step'), detail = String(data.detail || '');
    const row = document.createElement(detail && detail !== label ? 'details' : 'div');
    row.className = 'work-step' + (data.ok === true ? ' ok' : data.ok === false ? ' fail' : '');
    if (row.tagName === 'DETAILS') { row.open = node.classList.contains('live'); const summary = document.createElement('summary'); summary.textContent = label; const content = document.createElement('div'); content.className = 'work-detail'; content.textContent = detail; row.append(summary, content) } else row.textContent = label;
    body.appendChild(row);
  });
  if (nearBottom) body.scrollTop = body.scrollHeight;
  if (node.classList.contains('live')) {
    setThinkLabel(node, true, 0);
    const waiting = items.some(x => x && x.kind === 'approval' && (x.approved === null || x.approved === undefined));
    if (waiting || !node.__userToggled) setThinkOpen(node, true);
    scrollEnd();
  }
}
function fenceBlock(lang, text) {
  const value = String(text || '');
  const box = document.createElement('div'); box.className = 'codebox approval-fence';
  const head = document.createElement('div'); head.className = 'codehead';
  const label = document.createElement('span'); label.textContent = lang;
  const copy = document.createElement('button'); copy.type = 'button'; copy.className = 'copy-mini'; copy.textContent = 'Copy';
  copy.onclick = () => navigator.clipboard.writeText(value).then(() => { copy.textContent = 'Copied'; clearTimeout(copy._t); copy._t = setTimeout(() => { copy.textContent = 'Copy' }, 1400) }).catch(() => toast('Could not copy'));
  head.append(label, copy);
  const pre = document.createElement('pre'); const code = document.createElement('code'); code.textContent = value; pre.appendChild(code);
  box.append(head, pre); return box;
}
function createApprovalRow(node, item) {
  const approval = item.approval || {}; const pending = item.approved === null || item.approved === undefined;
  const box = document.createElement('div'); box.className = 'approval-pause ' + (pending ? 'waiting' : 'resolved'); box.dataset.approvalId = approval.id || '';
  const head = document.createElement('div'); head.className = 'approval-head';
  const dot = document.createElement('span'); dot.className = 'approval-dot' + (item.approved === true ? ' ok' : item.approved === false ? ' no' : '');
  const title = document.createElement('div'); title.className = 'approval-title';
  const base = approval.title || 'Approval required';
  title.textContent = item.approved === true ? 'Approved · ' + base : item.approved === false ? 'Declined · ' + base : base;
  head.append(dot, title); box.appendChild(head);
  const kind = approval.kind;
  const question = document.createElement('div'); question.className = 'approval-question';
  question.textContent = kind === 'command' ? 'Run this command?' : kind === 'file' ? 'Save this file change?' : kind === 'delete_file' ? 'Delete this file?' : kind === 'link_folder' ? 'Link this folder to the current session?' : String(approval.detail || 'Review this action.');
  box.appendChild(question);
  let note = '';
  if (kind === 'command') { box.appendChild(fenceBlock('bash', approval.command || '')); note = String(approval.detail || '') }
  else if (kind === 'file' || kind === 'delete_file') { box.appendChild(fenceBlock('path', approval.path || '')); note = String(approval.detail || '') }
  else if (kind === 'link_folder') { box.appendChild(fenceBlock('path', approval.path || '')) }
  if (note) { const noteEl = document.createElement('div'); noteEl.className = 'approval-note'; noteEl.textContent = note; box.appendChild(noteEl) }
  if (pending) {
    const actions = document.createElement('div'); actions.className = 'approval-actions';
    const yes = document.createElement('button'); yes.type = 'button'; yes.className = 'approval-allow'; yes.textContent = 'Approve';
    const no = document.createElement('button'); no.type = 'button'; no.className = 'approval-deny'; no.textContent = 'Decline';
    const result = document.createElement('span'); result.className = 'approval-result'; result.textContent = 'Waiting for your decision…';
    const always = document.createElement('button'); always.type = 'button'; always.className = 'approval-always'; always.textContent = 'Always allow'; always.title = 'Approve this and stop asking. Kurt will write, modify, and delete files and run commands without approval until you turn this off in Settings.';
    const decide = async (approved, alwaysAllow) => {
      yes.disabled = true; no.disabled = true; always.disabled = true; result.textContent = approved ? 'Sending approval…' : 'Sending decline…';
      try { await api('/api/approval/respond', { chat_id: state.chatId, approval_id: approval.id, approved, always: !!alwaysAllow }); if (alwaysAllow) { state.settings.always_allow = true; syncAlwaysAllow(); hint() } item.approved = approved; item.ok = approved; setThink(node, node.__worklog || []) }
      catch (error) { yes.disabled = false; no.disabled = false; always.disabled = false; result.textContent = 'Could not submit decision: ' + error.message; toast(error.message) }
    };
    yes.onclick = () => decide(true); no.onclick = () => decide(false); always.onclick = () => decide(true, true);
    actions.append(yes, always, no);
    if (approval.artifactPath) { const open = document.createElement('button'); open.type = 'button'; open.className = 'ghost'; open.textContent = 'Open file preview'; open.onclick = () => { const t = Array.from(document.querySelectorAll('.artifact-trigger')).find(b => b.dataset.path === approval.artifactPath); if (t) t.click() }; actions.appendChild(open) }
    actions.appendChild(result); box.appendChild(actions);
  }
  const group = document.createDocumentFragment(); group.appendChild(box); if (item.output) group.appendChild(outputBlock(item.output));
  return group;
}
function outputBlock(output) {
  const text = String((output && output.text) || ''); const bad = !!output && output.ok === false;
  const wrap = document.createElement('div'); wrap.className = 'approval-output' + (bad ? ' bad' : '');
  wrap.appendChild(fenceBlock(bad ? 'output · exit code ' + output.returncode : 'output', text || '(No terminal output.)'));
  return wrap;
}
function appendApprovalPause(node, event) {
  const approval = event.approval || {}; const entries = node.__worklog || (node.__worklog = []);
  if (!entries.some(item => item && item.kind === 'approval' && item.approval?.id === approval.id)) entries.push({ kind: 'approval', text: approval.title || 'Approval required', ok: null, detail: approval.detail || approval.command || approval.path || '', approval, approved: null });
  setThink(node, entries);
}
function resolveApprovalPause(node, event) {
  const entries = node.__worklog || []; const item = entries.find(value => value && value.kind === 'approval' && value.approval?.id === event.approval_id);
  if (item) { item.approved = !!event.approved; item.ok = !!event.approved; setThink(node, entries) }
}



function endThink(node) { const status = node.querySelector('.assistant-status'); if (status) status.textContent = ''; const seconds = node.__thinkSeconds || (node.__t0 ? (performance.now() - node.__t0) / 1000 : 0); setThinkLabel(node, false, seconds); collapseThink(node) }
function setApprovalOutput(node, event) { const entries = node.__worklog || []; const item = entries.find(value => value && value.kind === 'approval' && value.approval && value.approval.id === event.approval_id); if (item) { item.output = event.output; setThink(node, entries) } }


function pushWorkStep(node, text, ok, detail) { const entries = node.__worklog || (node.__worklog = []); const last = entries[entries.length - 1]; if (last && last.text === text && last.ok === ok && last.detail === detail) return; entries.push({ text, ok, detail: detail || '' }); if (entries.length > 120) entries.shift(); setThink(node, entries) }

let follow = true;
function scrollEnd(force) { if (!force && !follow) return; const m = $('messages'); m.scrollTop = m.scrollHeight }
function setEmpty(on) { $('main').classList.toggle('empty', on); if (on) $('toBottom').classList.remove('show') }
function setTitle(title, meta, path) { $('chatTitle').textContent = title || 'New chat'; $('chatMeta').textContent = meta || ''; const parent = path !== undefined ? String(path || '') : String(state.workingRoot || state.linkedFolder || ''); const el = $('chatPath'); if (el) { el.textContent = parent; el.title = parent; el.hidden = !parent } }
async function downloadChatHistory() {
  const id = state.chatId, button = $('exportChatBtn');
  if (!id) { toast('Nothing to download yet. Send a message first.'); return }
  if (button.disabled) return;
  button.disabled = true;
  try {
    const response = await fetch('/api/chat/export?chat_id=' + encodeURIComponent(id), { headers: { 'X-Kurt-Token': TOKEN } });
    if (!response.ok) { const failure = await response.json().catch(() => ({})); throw new Error(failure.error || response.statusText) }
    const blob = await response.blob();
    const named = /filename="([^"]+)"/.exec(response.headers.get('Content-Disposition') || '');
    const url = URL.createObjectURL(blob), link = document.createElement('a');
    link.href = url; link.download = named ? named[1] : 'kurt-chat-' + id.slice(0, 8) + '.json';
    document.body.appendChild(link); link.click(); link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 15000);
    toast('Chat history downloaded');
  } catch (error) { toast('Could not download chat history: ' + error.message) }
  finally { button.disabled = false }
}
function autosize() { const t = $('prompt'); t.style.height = 'auto'; t.style.height = Math.min(t.scrollHeight, 220) + 'px' }
function updateSend() { $('sendBtn').disabled = !!state.busy || !$('prompt').value.trim() }
function syncAlwaysAllow() { const box = $('alwaysAllow'); if (box) box.checked = !!(state.settings && state.settings.always_allow); const loc = $('shareLocation'); if (loc) loc.checked = !state.settings || state.settings.share_location !== false }
function hint() {
  const count = state.contextCount ? state.contextCount + ' uploaded item(s). ' : '';
  const folder = state.linkedFolder ? (String(state.linkedFolder).replace(/[\\/]+$/, '').split(/[\\/]/).pop() || String(state.linkedFolder)) : '';
  const access = state.settings && state.settings.always_allow ? '' : 'Kurt can read files your account can access. File changes, deletions and commands ask for approval.';
  $('composeHint').textContent = count + access;
  $('linkFolderBtn').classList.toggle('linked', !!state.linkedFolder);
  $('linkFolderBtn').querySelector('span').textContent = folder || 'Link folder';
  $('linkFolderBtn').title = state.linkedFolder ? 'Linked folder: ' + state.linkedFolder + '. Click to change or unlink it' : 'Link a folder';
  const sources = document.querySelectorAll('#filesModal .file-source'); if (sources[1]) sources[1].hidden = true;
  $('chooseLocalFiles').disabled = false; $('chooseLocalFolder').disabled = false;
}


function setBusy(b) { state.busy = b; const btn = $('sendBtn'); btn.classList.toggle('busy', b); btn.title = b ? 'Kurt is working. You can send again when it finishes.' : 'Send message'; btn.setAttribute('aria-label', btn.title); updateSend() }
function cancelRun() { if (state.abort) state.abort.abort(); state.abort = null; state.run++; setBusy(false) }
function responseModelLabel(ref) { if (!ref) return ''; const item = state.models.find(m => m.ref === ref); return item ? `${item.label || item.name || item.model} · ${item.provider}` : String(ref) }
function setResponseMeta(node, stats, model) { const el = node?.querySelector('.response-metrics'); if (!el) return; const parts = []; const label = responseModelLabel(model); if (label) parts.push(label); const speed = Number(stats?.tokens_per_second); if (Number.isFinite(speed) && speed > 0) parts.push(`${stats?.tokens_estimated ? '~' : ''}${speed.toFixed(speed < 10 ? 1 : 0)} tok/s`); el.textContent = parts.join(' · '); if (stats?.tokens_estimated) el.title = 'Token rate is estimated from generated text length because the provider did not report output-token usage.' }
function renderAgentBoard(node) {
  const agents = node.__agents || []; let board = node.querySelector('.agent-board');
  if (!board) { board = document.createElement('div'); board.className = 'agent-board'; const head = document.createElement('div'); head.className = 'agent-board-head'; head.textContent = 'Agent team'; const list = document.createElement('div'); list.className = 'agent-board-list'; board.append(head, list); const bubble = node.querySelector('.bubble'); bubble.insertBefore(board, bubble.querySelector('.content')) }
  const list = board.querySelector('.agent-board-list'); list.replaceChildren();
  const running = agents.filter(agent => String(agent.status || '').toLowerCase() === 'running').length; board.querySelector('.agent-board-head').textContent = 'Agent team · ' + running + ' running / ' + agents.length + ' total';
  agents.forEach(agent => { const item = document.createElement('details'); item.className = 'agent-worker'; const summary = document.createElement('summary'); summary.textContent = agent.name + ' · ' + (agent.status || 'Queued'); const body = document.createElement('div'); body.className = 'agent-worker-detail'; if (agent.task) { const task = document.createElement('p'); task.textContent = 'Task: ' + agent.task; body.appendChild(task) } if (agent.detail) { const detail = document.createElement('p'); detail.textContent = agent.detail; body.appendChild(detail) } item.append(summary, body); list.appendChild(item) })
}
async function linkSessionFolder() {
  await ensureChat();
  if (state.linkedFolder) {
    const unlink = await confirmInApp('Unlink this session folder?', `Stop working directly in ${state.linkedFolder} and return to this chat’s private workspace? No files will be moved or deleted.`, 'Unlink folder', true);
    if (!unlink) return;
    try { await api('/api/workspace/unlink-folder', { chat_id: state.chatId, approved: true }); state.linkedFolder = ''; const info = await api('/api/chats/' + encodeURIComponent(state.chatId)); state.workingRoot = info.working_root || ''; setTitle($('chatTitle').textContent, $('chatMeta').textContent); hint(); toast('Session returned to its private workspace') } catch (error) { toast(error.message) }
    return;
  }
  let chosen = '';
  try { const picker = await api('/api/workspace/pick-folder', { chat_id: state.chatId }); if (picker.cancelled) return; chosen = picker.path || '' } catch (error) { console.warn('Native folder picker unavailable:', error) }
  if (!chosen) { const current = state.linkedFolder || ''; const values = await inAppDialog({ title: 'Link a folder to this session', message: 'Enter an absolute folder path. Kurt will use it as this session’s working root. Reads follow your OS permissions; each command and file change still requires separate approval.', confirmText: 'Continue', fields: [{ name: 'path', label: 'Absolute folder path', value: current, placeholder: '/Users/you/Projects/my-project', required: true }] }); if (!values) return; chosen = String(values.path || '').trim() }
  const approved = await confirmInApp('Approve linked folder', `Link this session to:\n\n${chosen}\n\nKurt can read files your OS account can access. File changes and commands still require individual approval.`, 'Link folder', true);
  if (!approved) return;
  try { const result = await api('/api/workspace/link-folder', { chat_id: state.chatId, path: chosen, approved: true }); state.linkedFolder = result.linked_folder || ''; state.workingRoot = state.linkedFolder; setTitle($('chatTitle').textContent, $('chatMeta').textContent); hint(); toast('Session linked to ' + state.linkedFolder); }
  catch (error) { toast(error.message) }
}

function renderMessage(role, content, artifacts, extra) {
  const wrap = document.createElement('div'); wrap.className = 'message ' + role;
  let safeContent = role === 'assistant' ? stripUnsupportedActions(content) : String(content || '');
  if (role === 'assistant' && !safeContent && /(?:@@@\s*(?:RUN|READ|EXEC|AGENT_RUN|AGENT_READ|AGENT_WRITE|SUBAGENT)|tool_call|<\/?think)/i.test(String(content || ''))) safeContent = 'This earlier response contained an unsupported tool action. Kurt did not execute it.';
  wrap.dataset.raw = safeContent; const bubble = document.createElement('div'); bubble.className = 'bubble'; wrap.appendChild(bubble);
  if (role === 'user') {
    if (hasMathMarkup(safeContent)) { const userContent = document.createElement('div'); userContent.className = 'content user-content'; userContent.innerHTML = renderMarkdown(safeContent); bubble.appendChild(userContent); typesetMath(userContent) } else bubble.textContent = content;
    if (extra?.attachments?.length) { const files = document.createElement('div'); files.className = 'user-attachment-list'; extra.attachments.forEach(path => { const chip = document.createElement('button'); chip.type = 'button'; chip.className = 'attach-open'; chip.textContent = '📎 ' + String(path).split('/').pop(); chip.title = 'Open ' + path + ' in the file card'; chip.onclick = () => openWorkspaceFile(path, 'private').catch(error => toast(error.message)); files.appendChild(chip) }); bubble.appendChild(files) }
  } else {
    bubble.insertAdjacentHTML('beforeend', '<div class="assistant-heading"><svg class="mark" viewBox="0 0 20 16" aria-hidden="true"><use href="#kurt-k"/></svg><span>Kurt</span><button type="button" class="think-head" hidden aria-expanded="false"><svg class="ic chev" aria-hidden="true"><use href="#i-chev"/></svg><span class="think-label">Thinking</span></button><span class="assistant-status"></span></div>');
    bubble.appendChild(thinkBlock()); bubble.querySelector('.think-head').onclick = () => { wrap.__userToggled = true; setThinkOpen(wrap, !bubble.querySelector('.work-log').classList.contains('open')) };
    bubble.insertAdjacentHTML('beforeend', '<div class="content"></div><div class="message-artifacts"></div><div class="msg-foot"><button class="icon-btn copy-msg" title="Copy" aria-label="Copy message"><svg class="ic"><use href="#i-copy"/></svg></button><span class="response-metrics"></span></div>');
    const contentNode = bubble.querySelector('.content'); contentNode.innerHTML = renderMarkdown(safeContent); typesetMath(contentNode); bindFileLinks(contentNode); renderMcpMedia(contentNode, extra?.media || []); bindCopy(wrap);
    wrap.__worklog = Array.isArray(extra?.worklog) ? extra.worklog.slice() : [];
    if (extra?.reasoning && !wrap.__worklog.some(entry => entry && entry.kind === 'thinking')) wrap.__worklog.unshift({ kind: 'thinking', text: 'Thinking', ok: null, detail: extra.reasoning });
    setThink(wrap, wrap.__worklog); setThinkLabel(wrap, false, extra?.thinkingSeconds || (extra?.stats && extra.stats.thought_seconds) || 0); setThinkOpen(wrap, false);
    setResponseMeta(wrap, extra?.stats, extra?.model); renderArtifactTriggers(bubble.querySelector('.message-artifacts'), artifacts || []);
    wrap.__artifacts = Array.isArray(artifacts) ? artifacts.slice() : [];
    bubble.querySelector('.copy-msg').onclick = () => navigator.clipboard.writeText(wrap.dataset.raw || '').then(() => toast('Message copied'));
  }
  if (role === 'user') { const copyPrompt = document.createElement('button'); copyPrompt.type = 'button'; copyPrompt.className = 'icon-btn user-copy'; copyPrompt.title = 'Copy prompt'; copyPrompt.setAttribute('aria-label', 'Copy prompt'); copyPrompt.innerHTML = '<svg class="ic" aria-hidden="true"><use href="#i-copy"/></svg>'; copyPrompt.onclick = () => navigator.clipboard.writeText(String(content || '')).then(() => toast('Prompt copied')).catch(() => toast('Could not copy')); wrap.insertBefore(copyPrompt, bubble) }
  $('messages').appendChild(wrap); return wrap
}
function clearArtifactPane() { state.activeArtifactContent = ''; state.activeArtifact = null; const pane = $('artifactPaneContent'); if (pane) pane.innerHTML = ''; const promptActions = $('artifactPanePromptActions'); if (promptActions) promptActions.hidden = true; const main = $('main'); if (main) main.classList.remove('has-artifacts'); document.querySelectorAll('.artifact-trigger').forEach(button => { button.classList.remove('selected'); button.setAttribute('aria-expanded', 'false') }); const title = $('artifactPaneTitle'); if (title) title.textContent = 'File preview'; const count = $('artifactCount'); if (count) count.textContent = 'Select a file card to preview' }
function closeArtifactPane() { state.activeArtifactContent = ''; state.activeArtifact = null; const promptActions = $('artifactPanePromptActions'); if (promptActions) promptActions.hidden = true; const main = $('main'); if (main) main.classList.remove('has-artifacts'); const pane = $('artifactPaneContent'); if (pane) pane.innerHTML = ''; document.querySelectorAll('.artifact-trigger.selected').forEach(button => { button.classList.remove('selected'); button.setAttribute('aria-expanded', 'false') }); const title = $('artifactPaneTitle'); if (title) title.textContent = 'File preview'; const count = $('artifactCount'); if (count) count.textContent = 'Select a file card to preview' }
function renderArtifactTriggers(container, artifacts) {
  if (!container) return;
  const selectedPath = container.querySelector('.artifact-trigger.selected')?.dataset.path || '';
  container.innerHTML = '';
  (artifacts || []).forEach(a => {
    const promptCard = a.kind === 'system_prompt', commandCard = a.kind === 'command', agentCommandCard = a.kind === 'agent_command', agentFileCard = a.kind === 'agent_file', terminalCard = a.kind === 'terminal_output';
    const button = document.createElement('button'); button.type = 'button'; button.className = 'artifact-trigger';
    button.dataset.path = String(a.target_path || a.path || ''); button.setAttribute('aria-controls', 'artifactPane'); button.setAttribute('aria-expanded', 'false');
    button.innerHTML = '<span class="artifact-trigger-icon"><svg class="ic" aria-hidden="true"><use href="#i-file"/></svg></span><span class="artifact-trigger-text"><span class="artifact-trigger-name"></span><span class="artifact-trigger-status"></span></span><span class="artifact-trigger-open" aria-hidden="true"><svg class="ic"><use href="#i-chev"/></svg></span>';
    button.querySelector('.artifact-trigger-name').textContent = promptCard ? 'System prompt proposal' : commandCard ? 'Code command approval' : agentCommandCard ? 'Agent command approval' : agentFileCard ? 'Agent file change' : terminalCard ? 'Terminal output' : String(a.path || 'Generated file');
    button.querySelector('.artifact-trigger-status').textContent = artifactLang(a) + ' · ' + (a.workspace_written ? (a.kind === 'linked_file' ? 'Saved in linked folder after approval' : a.kind === 'local_file' ? 'Saved after approval' : 'Saved to private workspace after approval') : (a.validation?.message || (a.approval_required ? 'Ready for approval · not saved' : 'Preview')));
    button.setAttribute('aria-label', 'Review ' + (a.path || 'generated file')); button.onclick = () => openArtifactPreview(a, button); container.appendChild(button);
  });
  if (selectedPath) { const selected = Array.from(container.querySelectorAll('.artifact-trigger')).find(button => button.dataset.path === selectedPath); if (selected) selected.click() }
}
const LANG_BY_EXT = { py: 'Python', pyw: 'Python', js: 'JavaScript', mjs: 'JavaScript', cjs: 'JavaScript', jsx: 'JSX', ts: 'TypeScript', tsx: 'TSX', json: 'JSON', html: 'HTML', htm: 'HTML', xml: 'XML', svg: 'SVG', css: 'CSS', scss: 'SCSS', md: 'Markdown', sh: 'Shell', bash: 'Shell', zsh: 'Shell', yml: 'YAML', yaml: 'YAML', toml: 'TOML', ini: 'INI', cfg: 'Config', sql: 'SQL', java: 'Java', c: 'C', h: 'C', cpp: 'C++', cc: 'C++', hpp: 'C++', cs: 'C#', go: 'Go', rs: 'Rust', rb: 'Ruby', php: 'PHP', swift: 'Swift', kt: 'Kotlin', txt: 'Text', csv: 'CSV' };
const HL_FAMILY = { py: 'py', pyw: 'py', js: 'js', mjs: 'js', cjs: 'js', jsx: 'js', ts: 'js', tsx: 'js', java: 'js', c: 'js', h: 'js', cpp: 'js', cc: 'js', hpp: 'js', cs: 'js', go: 'js', rs: 'js', swift: 'js', kt: 'js', php: 'js', sh: 'sh', bash: 'sh', zsh: 'sh', yml: 'conf', yaml: 'conf', toml: 'conf', ini: 'conf', cfg: 'conf', json: 'json', html: 'html', htm: 'html', xml: 'html', svg: 'html', css: 'css', scss: 'css' };
const HL_CFG = (() => {
  const set = text => new Set(text.split(/\s+/).filter(Boolean));
  const NUM = /\b0[xX][\da-fA-F]+\b|\b\d[\d_]*(?:\.\d+)?(?:[eE][+-]?\d+)?\b/.source;
  const CSS_NUM = /#[\da-fA-F]{3,8}\b|\d+(?:\.\d+)?(?:px|rem|em|vh|vw|ms|s|deg|%)?/.source;
  const DQ = /"(?:\\.|[^"\\\n])*"/.source;
  const SQ = /'(?:\\.|[^'\\\n])*'/.source;
  const BT = /`(?:\\[\s\S]|[^`\\])*`/.source;
  const TRI = /"{3}[\s\S]*?"{3}|'{3}[\s\S]*?'{3}/.source;
  const HASH = /#[^\n]*/.source;
  const SLASH = /\/\/[^\n]*|\/\*[\s\S]*?\*\//.source;
  const BLOCK = /\/\*[\s\S]*?\*\//.source;
  const MARKUP = /<!--[\s\S]*?-->/.source;
  const mk = (com, str, num, word) => new RegExp('(' + com + ')|(' + str + ')|(' + num + ')|(' + word + ')', 'g');
  return {
    py: { re: mk(HASH, TRI + '|' + DQ + '|' + SQ, NUM, /[A-Za-z_]\w*/.source), kw: set('and as assert async await break class continue def del elif else except finally for from global if import in is lambda nonlocal not or pass raise return try while with yield match case'), lit: set('True False None'), types: true },
    js: { re: mk(SLASH, DQ + '|' + SQ + '|' + BT, NUM, /[A-Za-z_$][\w$]*/.source), kw: set('abstract as async await break case catch class const continue debugger default defer delete do else enum export extends final finally for from fn func function go goto if impl implements import in instanceof interface let match mod mut namespace new of override package private protected pub public readonly return static struct super switch this throw trait try type typeof use using var virtual void volatile where while with yield'), lit: set('true false null undefined nil NULL'), types: true },
    sh: { re: mk(HASH, DQ + '|' + SQ, NUM, /\$\{?[A-Za-z_]\w*\}?|[A-Za-z_][\w-]*/.source), kw: set('if then else elif fi for while until do done case esac in function select return exit break continue export local readonly declare unset shift source alias cd echo printf test eval exec set trap'), lit: set('true false') },
    conf: { re: mk(HASH, DQ + '|' + SQ, NUM, /[A-Za-z_][\w.-]*/.source), kw: set(''), lit: set('true false null yes no on off True False'), keys: true },
    json: { re: mk('(?!)', DQ, NUM, /[A-Za-z_]\w*/.source), kw: set(''), lit: set('true false null'), keys: true },
    html: { re: mk(MARKUP, DQ + '|' + SQ, '(?!)', /<\/?[A-Za-z][\w:-]*|[A-Za-z_:@][\w:.-]*(?=\s*=)/.source), kw: set(''), lit: set(''), html: true },
    css: { re: mk(BLOCK, DQ + '|' + SQ, CSS_NUM, /@?[A-Za-z_-][\w-]*/.source), kw: set(''), lit: set(''), css: true }
  };
})();
function hlFamily(a) {
  if (a.kind === 'command' || a.kind === 'agent_command') return 'sh';
  const name = String(a.path || ''), ext = name.includes('.') ? name.split('.').pop().toLowerCase() : '';
  return HL_FAMILY[ext] || '';
}
function highlightToLines(code, cfg) {
  const re = new RegExp(cfg.re.source, 'g');
  const wrap = (cls, text) => esc(text).split('\n').map(part => '<span class="tk-' + cls + '">' + part + '</span>').join('\n');
  let out = '', last = 0, m;
  while ((m = re.exec(code))) {
    if (m[0] === '') { re.lastIndex++; continue }
    out += esc(code.slice(last, m.index));
    const t = m[0]; let cls = '';
    if (m[1] !== undefined) cls = 'com';
    else if (m[2] !== undefined) cls = (cfg.keys && /^\s*:/.test(code.slice(re.lastIndex, re.lastIndex + 40))) ? 'fn' : 'str';
    else if (m[3] !== undefined) cls = 'num';
    else if (m[4] !== undefined) {
      if (cfg.html) cls = t.charAt(0) === '<' ? 'kw' : 'ty';
      else if (cfg.css) cls = t.charAt(0) === '@' ? 'kw' : (/^\s*:/.test(code.slice(re.lastIndex, re.lastIndex + 40)) ? 'fn' : '');
      else if (t.charAt(0) === '$') cls = 'ty';
      else if (cfg.kw.has(t)) cls = 'kw';
      else if (cfg.lit.has(t)) cls = 'num';
      else if (cfg.keys && /^[ \t]*:/.test(code.slice(re.lastIndex, re.lastIndex + 40))) cls = 'fn';
      else if (code.charAt(re.lastIndex) === '(') cls = 'fn';
      else if (cfg.types && /^[A-Z][a-z]/.test(t)) cls = 'ty';
    }
    out += cls ? wrap(cls, t) : esc(t);
    last = re.lastIndex;
  }
  out += esc(code.slice(last));
  return out.split('\n');
}
function artifactLang(a) {
  if (a.kind === 'terminal_output') return 'Terminal';
  if (a.kind === 'command' || a.kind === 'agent_command') return 'Shell';
  const name = String(a.path || ''), ext = name.includes('.') ? name.split('.').pop().toLowerCase() : '';
  return LANG_BY_EXT[ext] || (ext && ext.length <= 5 ? ext.toUpperCase() : 'Text');
}
function artifactState(a) {
  const message = String((a.validation && a.validation.message) || '');
  if (a.live) return { cls: 'wait', text: message || 'Writing…' };
  if (a.kind === 'file_ref') return { cls: '', text: message || 'Workspace file' };
  if (a.kind === 'terminal_output') return { cls: (a.validation && a.validation.ok === false) ? 'bad' : 'ok', text: message || 'Terminal output' };
  if (a.workspace_written) return { cls: 'ok', text: 'Saved after approval' };
  if (/declined/i.test(message)) return { cls: '', text: message };
  if (a.validation && a.validation.ok === false) return { cls: 'bad', text: message || 'Needs attention' };
  if (a.approval_required) return { cls: 'wait', text: 'Awaiting approval · not saved' };
  return { cls: '', text: message || 'Preview' };
}
function openArtifactPreview(a, trigger) {
  const pane = $('artifactPaneContent'); if (!pane) return; pane.replaceChildren(artifactCard(a)); $('main').classList.add('has-artifacts');
  document.querySelectorAll('.artifact-trigger').forEach(button => { const selected = button === trigger; button.classList.toggle('selected', selected); button.setAttribute('aria-expanded', String(selected)) });
  const full = String(a.path || 'File preview'), base = full.split('/').pop() || full;
  const title = $('artifactPaneTitle'); if (title) { title.textContent = base; title.title = full }
  const content = String(a.content || ''), lines = content ? content.replace(/\n$/, '').split('\n').length : 0;
  const count = $('artifactCount'); if (count) count.textContent = artifactLang(a) + (a.kind === 'terminal_output' ? '' : (content ? ' · ' + lines + ' line' + (lines === 1 ? '' : 's') : (a.size ? ' · ' + pvSize(a.size) : '')));
  state.activeArtifactContent = content; state.activeArtifactName = pvName(a); state.activeArtifact = a;
  const copyBtn = $('artifactPaneCopy'); if (copyBtn) copyBtn.style.display = content ? '' : 'none';
  const promptActions = $('artifactPanePromptActions'); if (promptActions) promptActions.hidden = a.kind !== 'system_prompt';
  const applyButton = $('applySystemPromptProposal'); if (applyButton) { applyButton.disabled = false; applyButton.textContent = 'Apply prompt to Kurt' }
  pane.scrollTop = 0; const outer = $('artifactPane'); if (outer) outer.scrollTop = 0;
}
async function applySystemPromptProposal() {
  const artifact = state.activeArtifact;
  if (!artifact || artifact.kind !== 'system_prompt') { toast('Select a system prompt proposal first'); return }
  if (!state.chatId) { toast('Open the conversation containing this prompt proposal first'); return }
  const prompt = String(artifact.content || '');
  if (!prompt.trim() || prompt.length > 40000) { toast('The proposed system prompt is empty or exceeds 40,000 characters'); return }
  const approved = await confirmInApp('Apply system prompt to Kurt?', 'This replaces Kurt’s user-editable base system prompt for future requests. The current application-enforced approval and safety rules remain active. Review the full text in the preview before applying.', 'Apply prompt', false);
  if (!approved) return;
  const button = $('applySystemPromptProposal'); if (button) { button.disabled = true; button.textContent = 'Applying…' }
  try {
    const result = await api('/api/settings', { system_prompt: prompt, prompt_proposal: true, chat_id: state.chatId, approved: true });
    state.settings = result.settings || state.settings;
    $('systemPrompt').value = (result.settings && result.settings.system_prompt) || prompt;
    delete $('systemPrompt').dataset.dirty;
    if (button) { button.textContent = 'Prompt applied'; button.disabled = true }
    const actions = $('artifactPanePromptActions'); if (actions) actions.hidden = true;
    toast('Kurt’s system prompt has been updated. New requests will use it.');
  } catch (error) { if (button) { button.disabled = false; button.textContent = 'Apply prompt to Kurt' } toast('Could not apply system prompt: ' + error.message) }
}
Object.assign(LANG_BY_EXT, { png: 'PNG image', jpg: 'JPEG image', jpeg: 'JPEG image', gif: 'GIF image', webp: 'WebP image', bmp: 'BMP image', ico: 'Icon', avif: 'AVIF image', mp3: 'MP3 audio', wav: 'WAV audio', ogg: 'Ogg audio', oga: 'Ogg audio', m4a: 'M4A audio', aac: 'AAC audio', flac: 'FLAC audio', opus: 'Opus audio', weba: 'WebM audio', mp4: 'MP4 video', m4v: 'MP4 video', webm: 'WebM video', mov: 'QuickTime video', ogv: 'Ogg video', mkv: 'MKV video', pdf: 'PDF', tsv: 'TSV', xhtml: 'XHTML', markdown: 'Markdown', log: 'Log' });
const PV_TYPES = { py: 'python', pyw: 'python', html: 'html', htm: 'html', xhtml: 'html', svg: 'svg', md: 'markdown', markdown: 'markdown', csv: 'csv', tsv: 'csv', pdf: 'pdf', png: 'image', jpg: 'image', jpeg: 'image', gif: 'image', webp: 'image', bmp: 'image', ico: 'image', avif: 'image', mp3: 'audio', wav: 'audio', ogg: 'audio', oga: 'audio', m4a: 'audio', aac: 'audio', flac: 'audio', opus: 'audio', weba: 'audio', mp4: 'video', webm: 'video', mov: 'video', m4v: 'video', ogv: 'video', mkv: 'video' };
const PV_BINARY = new Set('zip gz tar 7z rar exe dll so bin pyc class jar db sqlite ttf otf woff woff2 docx xlsx pptx npy npz pkl'.split(' '));
const PV_RUNS = new WeakMap(), PV_UI = new WeakMap(), PV_URLS = new WeakMap();
function pvExt(a) { const n = String(a.path || a.name || ''); return n.includes('.') ? n.split('.').pop().toLowerCase() : '' }
function pvName(a) { return String(a.name || a.path || 'file').split('/').pop() || 'file' }
function pvSize(n) { n = Number(n) || 0; if (n < 1024) return n + ' B'; if (n < 1048576) return (n / 1024).toFixed(1) + ' KB'; if (n < 1073741824) return (n / 1048576).toFixed(1) + ' MB'; return (n / 1073741824).toFixed(2) + ' GB' }
function artifactType(a) {
  if (!a || ['terminal_output', 'command', 'agent_command', 'system_prompt', 'agent_file', 'live_file'].includes(a.kind)) return 'text';
  const type = PV_TYPES[pvExt(a)]; if (type) return type;
  return (a.kind === 'file_ref' && PV_BINARY.has(pvExt(a))) ? 'binary' : 'text';
}
function ensurePreviewUrl(a) {
  if (a.url) return Promise.resolve(a.url);
  let pending = PV_URLS.get(a);
  if (!pending) {
    pending = (async () => {
      if (!state.chatId) throw new Error('Open a conversation first');
      if (a.workspace_written && a.path) { try { return (await api('/api/artifact/open', { chat_id: state.chatId, area: a.area || 'work', path: a.path, include_text: false })).url } catch (error) { } }
      if (typeof a.content !== 'string') throw new Error('The file is no longer available');
      return (await api('/api/artifact/preview', { chat_id: state.chatId, name: pvName(a), content: a.content })).url;
    })();
    PV_URLS.set(a, pending); pending.catch(() => PV_URLS.delete(a));
  }
  return pending;
}
async function openWorkspaceFile(path, area) {
  if (!state.chatId) throw new Error('Open a conversation first');
  const r = await api('/api/artifact/open', { chat_id: state.chatId, area: area || 'work', path });
  const a = { kind: 'file_ref', path: r.path, name: r.name, area: r.area, mime: r.mime, size: r.size, url: r.url, workspace_written: true, validation: { ok: true, checked: true, message: 'Workspace file · ' + pvSize(r.size) } };
  if (typeof r.content === 'string') a.content = r.content;
  openArtifactPreview(a, null); return a;
}
function openCodeSnippet(kind, text) {
  const names = { py: 'snippet.py', html: 'snippet.html', svg: 'snippet.svg', md: 'snippet.md' };
  openArtifactPreview({ kind: 'code', path: names[kind] || 'snippet.txt', content: String(text || ''), approval_required: false, validation: { ok: true, checked: false, message: 'Code snippet · not saved' } }, null);
}
function codeAction(lang) {
  const kind = { python: 'py', py: 'py', html: 'html', htm: 'html', svg: 'svg', markdown: 'md', md: 'md' }[String(lang || '').toLowerCase()];
  return kind ? '<button class="copy-mini" data-open-code="' + kind + '">' + (kind === 'py' ? 'Run' : 'Preview') + '</button>' : '';
}
function bindFileLinks(root) {
  if (!root) return;
  const known = new Set([...Object.keys(PV_TYPES), ...Object.keys(LANG_BY_EXT)]);
  root.querySelectorAll('code').forEach(code => {
    if (code.closest('pre') || code.closest('.codebox') || code.dataset.fileLink) return;
    const text = (code.textContent || '').trim();
    if (!text || text.length > 180 || /[\s<>"|?*\\]/.test(text) || text.includes('..') || text.includes('://')) return;
    const match = text.match(/\.([A-Za-z0-9]{1,5})$/); if (!match || !known.has(match[1].toLowerCase())) return;
    code.dataset.fileLink = '1'; code.classList.add('file-link'); code.title = 'Open in the file card'; code.setAttribute('role', 'button'); code.tabIndex = 0;
    const open = async () => { try { await openWorkspaceFile(text, 'work') } catch (error) { if (state.linkedFolder) { try { await openWorkspaceFile(text, 'private'); return } catch (inner) { } } toast('Could not open ' + text + ': ' + error.message) } };
    code.onclick = open; code.onkeydown = event => { if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); open() } };
  });
}
function pvNote(text) { const n = document.createElement('div'); n.className = 'ap-note'; n.textContent = text; return n }
function pvInfo(a, message) {
  const box = document.createElement('div'); box.className = 'ap-empty';
  const title = document.createElement('strong'); title.textContent = pvName(a);
  const detail = document.createElement('span'); detail.textContent = message || ((a.mime || artifactLang(a)) + (a.size ? ' · ' + pvSize(a.size) : '') + ' · No inline preview is available for this file type.');
  box.append(title, detail);
  if (a.url) { const link = document.createElement('a'); link.className = 'ap-btn'; link.href = a.url; link.download = pvName(a); link.textContent = 'Download file'; box.appendChild(link) }
  return box;
}
function pvTerm(text, ok) {
  const pre = document.createElement('pre'); pre.className = 'ap-pre term'; const code = document.createElement('code');
  const rows = String(text).replace(/\r\n?/g, '\n').replace(/\n$/, '').split('\n');
  code.innerHTML = rows.map((line, index) => {
    const safe = esc(line) || ' '; let out = safe;
    if (index === 0 && line.startsWith('$ ')) out = '<span class="term-cmd">' + safe + '</span>';
    else if (/^Exit code:/.test(line)) out = '<span class="term-exit ' + (ok ? 'ok' : 'bad') + '">' + safe + '</span>';
    return '<span class="cl">' + out + '\n</span>';
  }).join('');
  pre.appendChild(code); return pre;
}
function pvCode(a, info) {
  if (typeof a.content !== 'string') return pvInfo(a, 'This file is too large to show as text.');
  const pre = document.createElement('pre'), code = document.createElement('code');
  const content = String(a.content || '').replace(/\r\n?/g, '\n');
  let lines;
  if (a.kind === 'terminal_output') {
    pre.className = 'ap-pre term';
    lines = content.replace(/\n$/, '').split('\n').map((line, index) => {
      const safe = esc(line) || ' ';
      if (index === 0 && line.startsWith('$ ')) return '<span class="term-cmd">' + safe + '</span>';
      if (/^Exit code:/.test(line)) return '<span class="term-exit ' + (info.cls === 'bad' ? 'bad' : 'ok') + '">' + safe + '</span>';
      return safe;
    });
  } else {
    pre.className = 'ap-pre numbered';
    const cfg = HL_CFG[hlFamily(a)];
    lines = (cfg && content.length < 300000) ? highlightToLines(content, cfg) : esc(content).split('\n');
    if (lines.length > 1 && lines[lines.length - 1] === '') lines.pop();
  }
  code.innerHTML = lines.map(line => '<span class="cl">' + line + '\n</span>').join('');
  pre.appendChild(code); return pre;
}
function pvFrame(a, plain) {
  const wrap = document.createElement('div'); wrap.className = 'ap-frame-wrap';
  const frame = document.createElement('iframe'); frame.className = 'ap-frame'; frame.title = 'Preview of ' + pvName(a); frame.referrerPolicy = 'no-referrer';
  if (!plain) frame.setAttribute('sandbox', 'allow-scripts allow-forms allow-modals allow-popups allow-downloads');
  ensurePreviewUrl(a).then(url => { frame.src = url }).catch(error => wrap.replaceChildren(pvInfo(a, 'Preview unavailable: ' + error.message)));
  wrap.appendChild(frame); return wrap;
}
function pvMedia(a, type) {
  const box = document.createElement('div'); box.className = 'ap-media ' + type;
  ensurePreviewUrl(a).then(url => {
    let el;
    if (type === 'audio') { el = document.createElement('audio'); el.controls = true; el.preload = 'metadata' }
    else if (type === 'video') { el = document.createElement('video'); el.controls = true; el.preload = 'metadata'; el.setAttribute('playsinline', '') }
    else { el = document.createElement('img'); el.alt = pvName(a) }
    el.onerror = () => { const fail = pvInfo(a, 'Your browser could not play or display this ' + type + ' format. You can download it instead.'); box.replaceChildren(fail) };
    el.src = url; box.prepend(el);
  }).catch(error => box.replaceChildren(pvInfo(a, 'Preview unavailable: ' + error.message)));
  const caption = document.createElement('div'); caption.className = 'ap-cap'; caption.textContent = pvName(a) + (a.size ? ' · ' + pvSize(a.size) : ''); box.appendChild(caption);
  return box;
}
function pvMarkdown(a) { const d = document.createElement('div'); d.className = 'content ap-md'; d.innerHTML = renderMarkdown(String(a.content || '')); bindCopy(d); typesetMath(d); return d }
function pvParseCsv(text, delim) {
  const rows = []; let row = [], cell = '', quoted = false;
  for (let i = 0; i < text.length && rows.length < 1001; i++) {
    const c = text[i];
    if (quoted) { if (c === '"') { if (text[i + 1] === '"') { cell += '"'; i++ } else quoted = false } else cell += c }
    else if (c === '"') quoted = true;
    else if (c === delim) { row.push(cell); cell = '' }
    else if (c === '\n' || c === '\r') { if (c === '\r' && text[i + 1] === '\n') i++; row.push(cell); rows.push(row); row = []; cell = '' }
    else cell += c;
  }
  if (cell !== '' || row.length) { row.push(cell); rows.push(row) }
  return rows;
}
function pvCsv(a) {
  const rows = pvParseCsv(String(a.content || ''), pvExt(a) === 'tsv' ? '\t' : ',');
  if (!rows.length) return pvNote('This file is empty.');
  const wrap = document.createElement('div'); wrap.className = 'ap-table-wrap';
  const table = document.createElement('table'); table.className = 'ap-table';
  const head = document.createElement('thead'), body = document.createElement('tbody');
  const hr = document.createElement('tr'); rows[0].forEach(cell => { const th = document.createElement('th'); th.textContent = cell; hr.appendChild(th) }); head.appendChild(hr);
  rows.slice(1, 1001).forEach(r => { const tr = document.createElement('tr'); r.forEach(cell => { const td = document.createElement('td'); td.textContent = cell; td.title = cell; tr.appendChild(td) }); body.appendChild(tr) });
  table.append(head, body); wrap.appendChild(table);
  if (rows.length > 1000) wrap.appendChild(pvNote('Showing the first 1,000 rows.'));
  return wrap;
}
function pvTabs(tools, panel, tabs, start) {
  const cache = {}, buttons = {};
  const api2 = {
    show(key) {
      Object.entries(buttons).forEach(([k, b]) => { b.classList.toggle('active', k === key); b.setAttribute('aria-selected', String(k === key)) });
      if (!cache[key]) cache[key] = tabs.find(t => t.key === key).render();
      panel.replaceChildren(cache[key]);
    }
  };
  if (tabs.length > 1) tabs.forEach(t => { const b = document.createElement('button'); b.type = 'button'; b.className = 'ap-tab'; b.textContent = t.label; b.setAttribute('role', 'tab'); b.onclick = () => api2.show(t.key); buttons[t.key] = b; tools.appendChild(b) });
  api2.show(start || tabs[0].key); return api2;
}
async function pvRun(a) {
  const ui = PV_UI.get(a); if (!ui) return;
  const prior = PV_RUNS.get(a) || {}; if (prior.running) return;
  if (!state.chatId) { toast('Open a conversation first'); return }
  if (!prior.approved) {
    const where = state.linkedFolder ? 'the linked folder' : 'this conversation’s private workspace';
    const ok = await confirmInApp('Run ' + pvName(a) + '?', 'Kurt will run this Python file with the private Python environment of this conversation, using ' + where + ' as the working folder. Only run code you have reviewed.', 'Run', false);
    if (!ok) return;
  }
  PV_RUNS.set(a, { approved: true, running: true }); ui.fill(); ui.tabs.show('output');
  let result;
  try { result = await api('/api/artifact/run', { chat_id: state.chatId, name: pvName(a), path: (a.workspace_written && a.path) ? a.path : '', area: a.area || 'work', content: typeof a.content === 'string' ? a.content : undefined, approved: true }) }
  catch (error) { result = { ok: false, returncode: -1, output: error.message, files: [], command: 'python ' + pvName(a) } }
  PV_RUNS.set(a, { approved: true, result });
  const latest = PV_UI.get(a); if (latest) latest.fill();
}
function pvPython(a, tools, panel, info) {
  const holder = document.createElement('div'); holder.className = 'ap-output';
  const run = document.createElement('button'); run.type = 'button'; run.className = 'ap-run primary';
  run.innerHTML = '<svg class="ic" aria-hidden="true"><use href="#i-play"/></svg><span>Run</span>';
  const label = run.querySelector('span');
  const fill = () => {
    const st = PV_RUNS.get(a) || {}; holder.replaceChildren();
    if (st.running) { run.disabled = true; label.textContent = 'Running…'; holder.appendChild(pvNote('Running… this can take up to two minutes.')); return }
    run.disabled = false; label.textContent = st.result ? 'Run again' : 'Run';
    if (!st.result) { holder.appendChild(pvNote('Press Run to execute this file. Its output appears here.')); return }
    const r = st.result, secs = (r.elapsed !== null && r.elapsed !== undefined) ? ' (' + r.elapsed + 's)' : '';
    holder.appendChild(pvTerm('$ ' + r.command + '\n' + r.output + '\nExit code: ' + r.returncode + secs, !!r.ok));
    const files = Array.isArray(r.files) ? r.files : [];
    if (files.length) {
      const title = document.createElement('div'); title.className = 'ap-files-label'; title.textContent = 'Files created or changed'; holder.appendChild(title);
      files.filter(f => String(f.mime).startsWith('image/')).slice(0, 4).forEach(f => { const img = document.createElement('img'); img.className = 'ap-run-img'; img.src = f.url; img.alt = f.name; holder.appendChild(img) });
      const row = document.createElement('div'); row.className = 'ap-files';
      files.forEach(f => { const chip = document.createElement('button'); chip.type = 'button'; chip.className = 'ap-file-chip'; chip.textContent = f.path + ' · ' + pvSize(f.size); chip.onclick = () => openWorkspaceFile(f.path, f.area || 'work').catch(error => toast(error.message)); row.appendChild(chip) });
      holder.appendChild(row);
    }
  };
  const tabs = pvTabs(tools, panel, [{ key: 'code', label: 'Code', render: () => pvCode(a, info) }, { key: 'output', label: 'Output', render: () => holder }], (PV_RUNS.get(a) || {}).result || (PV_RUNS.get(a) || {}).running ? 'output' : 'code');
  tools.appendChild(run); run.onclick = () => pvRun(a);
  PV_UI.set(a, { fill, tabs }); fill();
}
function pvLiveAppend(a, delta) {
  const code = a.__code; if (!code || !delta) return;
  String(delta).replace(/\r\n?/g, '\n').split('\n').forEach((part, index) => {
    if (index > 0 || !a.__last) { if (a.__last) a.__last.textContent += '\n'; a.__last = document.createElement('span'); a.__last.className = 'cl'; code.appendChild(a.__last) }
    a.__last.textContent += part;
  });
}
function pvLive(a) {
  const view = document.createElement('div'); view.className = 'ap-view';
  const status = document.createElement('div'); status.className = 'ap-status wait live';
  const dot = document.createElement('span'); dot.className = 'dot';
  const label = document.createElement('span'); label.className = 'ap-status-text'; label.textContent = a.validation.message;
  status.append(dot, label);
  const pre = document.createElement('pre'); pre.className = 'ap-pre numbered live';
  const code = document.createElement('code'); pre.appendChild(code);
  a.__code = code; a.__last = null; a.__label = label; a.__status = status; a.__pre = pre;
  pvLiveAppend(a, a.content);
  if (a.liveDone) { status.classList.remove('live'); pre.classList.remove('live') }
  view.append(status, pre); return view;
}
function liveRefresh(a, ev) {
  if (state.activeArtifact !== a || !a.__code) return;
  const pane = $('artifactPaneContent');
  const stick = pane ? pane.scrollHeight - pane.scrollTop - pane.clientHeight < 64 : false;
  if (ev.reset) { a.__code.replaceChildren(); a.__last = null; pvLiveAppend(a, a.content) } else pvLiveAppend(a, ev.delta);
  if (a.__label) a.__label.textContent = a.validation.message;
  if (ev.done) { if (a.__status) a.__status.classList.remove('live'); if (a.__pre) a.__pre.classList.remove('live') }
  const total = a.content ? a.content.split('\n').length : 0;
  const count = $('artifactCount'); if (count) count.textContent = artifactLang(a) + ' · ' + total + ' line' + (total === 1 ? '' : 's');
  if (stick && pane) pane.scrollTop = pane.scrollHeight;
}
function normalTerminalEvent(node, event) {
  const store = node.__terminals || (node.__terminals = new Map());
  let item = store.get(event.id);
  if (!item) { item = { kind: 'terminal_output', path: 'Terminal output', name: 'Terminal output', content: '', live: true, liveDone: false, approval_required: false, validation: { ok: true, checked: false, message: 'Running…' } }; store.set(event.id, item); node.__artifacts = node.__artifacts || []; node.__artifacts.push(item) }
  if (event.type === 'terminal_start') { item.path = 'Terminal · ' + String(event.command || 'command').split('\n')[0].slice(0, 70); item.command = event.command || ''; item.content = '$ ' + item.command + '\n'; item.live = true; item.liveDone = false; item.validation.message = 'Running…' }
  else if (event.type === 'terminal_chunk') { if (event.reset) item.content = String(event.text || ''); else item.content += String(event.text || ''); if (item.content.length > 24000) item.content = item.content.slice(-24000); item.validation.message = 'Live terminal output' }
  else if (event.type === 'terminal_done') { item.live = false; item.liveDone = true; item.returncode = Number(event.returncode); item.ok = !!event.ok; item.elapsed = event.elapsed; item.content += '\n[Exit ' + item.returncode + ' · ' + (item.elapsed ?? '?') + 's]'; item.validation.message = 'Exit ' + item.returncode + ' · ' + (item.elapsed ?? '?') + 's' }
  const preview = $('artifactPaneContent'), priorScroll = preview ? preview.scrollTop : 0, priorMax = preview ? preview.scrollHeight - preview.clientHeight : 0, stickToBottom = priorMax - priorScroll < 72;
  renderArtifactTriggers(node.querySelector('.message-artifacts'), node.__artifacts);
  const trigger = Array.from(node.querySelectorAll('.artifact-trigger')).find(button => button.dataset.path === item.path);
  if (trigger) {
    trigger.click(); const status = trigger.querySelector('.artifact-trigger-status'); if (status) status.textContent = 'Terminal · ' + item.validation.message;
    const refreshed = $('artifactPaneContent'); if (refreshed) refreshed.scrollTop = stickToBottom ? refreshed.scrollHeight : Math.min(priorScroll, refreshed.scrollHeight)
  }
  if (state.activeArtifact === item && item.__code) { liveRefresh(item, { reset: true }); }
}

function liveFileEvent(node, ev) {
  const store = node.__live || (node.__live = {});
  let a = store[ev.id]; const created = !a;
  if (created) {
    a = { kind: 'live_file', live: true, path: ev.path || ('new-file-' + ev.id), content: '', liveDone: false, approval_required: true, validation: { ok: true, checked: false, message: 'Writing…' } };
    store[ev.id] = a; node.__artifacts = node.__artifacts || []; node.__artifacts.push(a);
  }
  if (ev.path && a.path !== ev.path) a.path = ev.path;
  if (ev.reset) a.content = '';
  a.content += String(ev.delta || '');
  a.liveDone = !!ev.done;
  const verb = ev.kind === 'EDIT' ? 'Editing ' : 'Writing ';
  a.validation.message = ev.done ? (ev.incomplete ? 'The block ended before it was closed' : 'Finished writing · preparing approval') : verb + pvName(a) + '…';
  const status = node.querySelector('.assistant-status'); if (status) status.textContent = ev.done ? 'Preparing approval…' : verb + pvName(a) + '…';
  if (created) {
    renderArtifactTriggers(node.querySelector('.message-artifacts'), node.__artifacts);
    const trigger = Array.from(node.querySelectorAll('.artifact-trigger')).at(-1);
    if (trigger) trigger.click();
    const pane = $('artifactPaneContent'); if (pane) pane.scrollTop = pane.scrollHeight;
  } else {
    liveRefresh(a, ev);
    if (ev.done) { const trigger = Array.from(node.querySelectorAll('.artifact-trigger')).find(b => b.dataset.path === String(a.path)); const text = trigger && trigger.querySelector('.artifact-trigger-status'); if (text) text.textContent = artifactLang(a) + ' · ' + a.validation.message }
  }
}
function dropLiveFiles(node, match) {
  if (!node.__artifacts) return false;
  const before = node.__artifacts.length;
  node.__artifacts = node.__artifacts.filter(item => !(item.live && (!match || pvName(item) === pvName(match))));
  if (node.__live) Object.keys(node.__live).forEach(key => { if (!node.__artifacts.includes(node.__live[key])) delete node.__live[key] });
  return node.__artifacts.length !== before;
}
function artifactCard(a) {
  if (a.live) return pvLive(a);
  const info = artifactState(a), type = artifactType(a), hasText = typeof a.content === 'string';
  const view = document.createElement('div'); view.className = 'ap-view';
  const status = document.createElement('div'); status.className = 'ap-status' + (info.cls ? ' ' + info.cls : '');
  const dot = document.createElement('span'); dot.className = 'dot';
  const label = document.createElement('span'); label.className = 'ap-status-text'; label.textContent = info.text;
  const tools = document.createElement('span'); tools.className = 'ap-tools';
  status.append(dot, label, tools);
  const panel = document.createElement('div'); panel.className = 'ap-panel'; view.append(status, panel);
  const codeTab = { key: 'code', label: 'Code', render: () => pvCode(a, info) };
  const withCode = tabs => hasText ? tabs.concat([codeTab]) : tabs;
  if (['html', 'pdf', 'svg', 'image', 'audio', 'video'].includes(type)) {
    const open = document.createElement('a'); open.className = 'ap-tab'; open.target = '_blank'; open.rel = 'noopener'; open.textContent = 'Open'; open.style.display = 'none';
    ensurePreviewUrl(a).then(url => { open.href = url; open.style.display = '' }).catch(() => { }); tools.appendChild(open);
  }
  if (type === 'python' && hasText) pvPython(a, tools, panel, info);
  else if (type === 'html') pvTabs(tools, panel, withCode([{ key: 'preview', label: 'Preview', render: () => pvFrame(a) }]), 'preview');
  else if (type === 'svg') pvTabs(tools, panel, withCode([{ key: 'preview', label: 'Preview', render: () => pvMedia(a, 'image') }]), 'preview');
  else if (type === 'markdown' && hasText) pvTabs(tools, panel, [{ key: 'preview', label: 'Preview', render: () => pvMarkdown(a) }, codeTab], 'preview');
  else if (type === 'csv' && hasText) pvTabs(tools, panel, [{ key: 'table', label: 'Table', render: () => pvCsv(a) }, codeTab], 'table');
  else if (type === 'pdf') pvTabs(tools, panel, [{ key: 'preview', label: 'Preview', render: () => pvFrame(a, true) }], 'preview');
  else if (type === 'image' || type === 'audio' || type === 'video') pvTabs(tools, panel, [{ key: 'preview', label: 'Preview', render: () => pvMedia(a, type) }], 'preview');
  else if (type === 'binary') panel.appendChild(pvInfo(a));
  else panel.appendChild(pvCode(a, info));
  return view;
}
function copyActiveArtifact() {
  const button = $('artifactPaneCopy');
  navigator.clipboard.writeText(state.activeArtifactContent || '').then(() => {
    toast('File contents copied'); if (!button) return;
    const label = button.querySelector('span'); button.classList.add('done'); if (label) label.textContent = 'Copied';
    clearTimeout(button._t); button._t = setTimeout(() => { button.classList.remove('done'); if (label) label.textContent = 'Copy' }, 1600);
  }).catch(() => toast('Could not copy'));
}
function downloadActiveArtifact() {
  const current = state.activeArtifact;
  if (current && current.url && !state.activeArtifactContent) { const anchor = document.createElement('a'); anchor.href = current.url; anchor.download = pvName(current); document.body.appendChild(anchor); anchor.click(); anchor.remove(); return }
  const text = state.activeArtifactContent || ''; if (!text) { toast('Nothing to download'); return }
  let name = String(state.activeArtifactName || 'kurt-file').replace(/[^\w.\-]+/g, '_'); if (!name.includes('.')) name += '.txt';
  const url = URL.createObjectURL(new Blob([text], { type: 'text/plain;charset=utf-8' }));
  const link = document.createElement('a'); link.href = url; link.download = name; document.body.appendChild(link); link.click(); link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}


const SUGGESTIONS = [['Understand my project', 'Inspect the current project structure and explain its architecture.', 'i-search'], ['Build a feature', 'Help me plan and implement a new feature. Ask for any missing requirements first.', 'i-code'], ['Generate a file', 'Write a small utility script and return it as a file card.', 'i-file'], ['Debug code', 'Help me debug this issue. Start by asking for the relevant error and files.', 'i-bug']];
const GREETINGS = {
  late: ['Still up{n}? Let’s build something.', 'Working late{n}. What’s on the list?', 'The quiet hours are the best ones{n}. What are we making?', 'Night owl mode{n}. What are we building?'],
  morning: ['Good morning{n}. What are we building?', 'Morning{n}. Ready when you are.', 'Rise and ship{n}. What’s first today?', 'Fresh start, fresh code{n}. Where do we begin?', 'Coffee in hand{n}? Let’s get going.', 'Hello{n}. Big plans this morning?'],
  afternoon: ['Good afternoon{n}. What are we building?', 'Afternoon{n}. What’s next on the list?', 'Back at it{n}. What are we tackling?', 'Hope the day’s going well{n}. What can I help with?', 'Midday momentum{n}. Where should we pick up?'],
  evening: ['Good evening{n}. What are we building?', 'Evening{n}. One more thing before the day ends?', 'Winding down or ramping up{n}? Either way, I’m here.', 'Welcome back{n}. What’s the plan tonight?', 'Golden hour for good ideas{n}. What shall we make?'],
  night: ['Late night session{n}? Let’s make it count.', 'Quiet night{n}. Perfect for focused work.', 'Evening shift{n}. What are we working on?', 'Night falls, ideas rise{n}. What are we building?'],
  any: ['Hey{n}. What are we building?', 'Hi{n}. What’s on your mind?', 'Welcome back{n}. What are we working on?', 'Ready when you are{n}.', 'What are we building{n}?', 'Let’s make something{n}.', 'Good to see you{n}. Where do we start?', 'What’s the next big thing{n}?', 'Let’s get to work{n}.']
};
let lastGreeting = '';
function greetingName() { const name = String((state.settings && state.settings.user_name) || '').trim(); return name ? ', ' + name : '' }
function greeting() {
  const hour = new Date().getHours();
  const period = hour < 5 ? 'late' : hour < 12 ? 'morning' : hour < 17 ? 'afternoon' : hour < 21 ? 'evening' : 'night';
  const pool = GREETINGS[period].concat(GREETINGS.any).filter(text => text !== lastGreeting);
  lastGreeting = pool[Math.floor(Math.random() * pool.length)];
  return lastGreeting.split('{n}').join(greetingName());
}
function showWelcome() { clearArtifactPane(); setEmpty(true); follow = true; if (isNotebookChat()) { $('messages').innerHTML = '<div class="welcome"><svg class="mark xl" viewBox="0 0 20 16" aria-hidden="true"><use href="#kurt-k"/></svg><h1>' + esc(notebookTitle()) + '</h1><p class="inline-note">Tell me what to jot down, or ask me about what is already in this notebook.</p></div>'; $('chips').innerHTML = ''; return } $('messages').innerHTML = '<div class="welcome"><svg class="mark xl" viewBox="0 0 20 16" aria-hidden="true"><use href="#kurt-k"/></svg><h1>' + esc(greeting()) + '</h1></div>'; $('chips').innerHTML = SUGGESTIONS.map(s => '<button class="chip" data-prompt="' + esc(s[1]) + '"><svg class="ic" aria-hidden="true"><use href="#' + s[2] + '"/></svg>' + esc(s[0]) + '</button>').join(''); document.querySelectorAll('#chips [data-prompt]').forEach(b => b.onclick = () => { $('prompt').value = b.dataset.prompt; autosize(); updateSend(); $('prompt').focus() }) }
const systemLight = matchMedia('(prefers-color-scheme: light)');
let themePref = 'system'; try { themePref = localStorage.getItem('kurt-theme') || 'system' } catch (error) { }
function applyTheme() { document.documentElement.dataset.theme = themePref === 'system' ? (systemLight.matches ? 'light' : 'dark') : themePref; document.querySelectorAll('[data-theme-pref]').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.themePref === themePref))) }
function setThemePref(pref) { const root = document.documentElement; root.classList.add('theme-fade'); setTimeout(() => root.classList.remove('theme-fade'), 420); themePref = pref; try { localStorage.setItem('kurt-theme', pref) } catch (error) { } applyTheme() }
function closeChatMenu() { const menu = $('chatContextMenu'); if (!menu.classList.contains('open') && !menu.childElementCount) return; menu.classList.remove('open'); clearTimeout(menu._t); menu._t = setTimeout(() => { if (!menu.classList.contains('open')) { menu.replaceChildren(); menu.removeAttribute('data-chat-id') } }, 220) }
function openChatMenu(chatId, x, y) { const chat = state.chats.find(item => item.id === chatId); if (!chat) return; const menu = $('chatContextMenu'); menu.replaceChildren(); menu.dataset.chatId = chatId; const add = (label, action, cls = '') => { const button = document.createElement('button'); button.type = 'button'; button.className = cls; button.textContent = label; button.onclick = () => { closeChatMenu(); action() }; menu.appendChild(button) }; if (!chat.notebook) add(chat.pinned ? 'Unpin chat' : 'Pin chat', () => togglePinChat(chatId, !chat.pinned)); add(chat.notebook ? 'Rename notebook' : 'Rename chat', () => renameChat(chatId, chat.title || '')); const divider = document.createElement('div'); divider.className = 'menu-divider'; menu.appendChild(divider); add(chat.notebook ? 'Delete notebook' : 'Delete chat', () => deleteChat(chatId), 'danger'); clearTimeout(menu._t); menu.classList.add('open'); const rect = { width: menu.offsetWidth, height: menu.offsetHeight }; menu.style.left = Math.max(8, Math.min(x, innerWidth - rect.width - 8)) + 'px'; menu.style.top = Math.max(8, Math.min(y, innerHeight - rect.height - 8)) + 'px' }
function updateChatSelectionToolbar() {
  const bar = $('chatSelectBar'); if (!bar) return;
  bar.hidden = !state.selectingChats;
  const selected = state.selectedChatIds.length;
  $('selectedChatCount').textContent = selected + ' selected';
  $('deleteSelectedChats').disabled = !selected;
  const all = state.chats.length > 0 && selected === state.chats.length;
  $('selectAllChats').checked = all;
  $('selectAllChats').indeterminate = selected > 0 && !all;
  const selBtn = $('selectChats');
  if (selBtn) { selBtn.setAttribute('aria-pressed', String(state.selectingChats)); selBtn.title = state.selectingChats ? 'Cancel selection' : 'Select chats' }
}
function setChatSelectionMode(enabled) {
  state.selectingChats = !!enabled;
  if (!state.selectingChats) state.selectedChatIds = [];
  updateChatSelectionToolbar(); renderChats();
}
function toggleChatSelection(id, checked) {
  const selected = new Set(state.selectedChatIds);
  if (checked) selected.add(id); else selected.delete(id);
  state.selectedChatIds = state.chats.filter(chat => !chat.notebook).map(chat => chat.id).filter(chatId => selected.has(chatId));
  updateChatSelectionToolbar(); renderChats();
}
function selectAllChats(checked) {
  state.selectedChatIds = checked ? state.chats.filter(chat => !chat.notebook).map(chat => chat.id) : [];
  updateChatSelectionToolbar(); renderChats();
}
async function deleteSelectedChats() {
  const ids = state.selectedChatIds.slice(); if (!ids.length) return;
  if (!await confirmInApp('Delete selected chats', `Delete ${ids.length} selected conversation${ids.length === 1 ? '' : 's'} and their temporary workspaces? This cannot be undone.`, 'Delete chats', true)) return;
  if (ids.includes(state.chatId)) cancelRun();
  try {
    await api('/api/chats/bulk-delete', { ids });
    if (ids.includes(state.chatId)) { state.chatId = null; state.workingRoot = ''; state.linkedFolder = ''; resetComposer(); showWelcome(); setTitle('New chat', '') }
    state.selectedChatIds = []; state.selectingChats = false; await refreshChats(); updateChatSelectionToolbar(); toast('Selected chats deleted');
  } catch (error) { toast(error.message) }
}

function chatDateBucket(ts) {
  const t = Number(ts) || 0; if (!t) return { key: 'older', label: 'Older', order: 9999 };
  const d = new Date(t * 1000), now = new Date(), day = 86400000;
  const startToday = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime(), ms = d.getTime();
  if (ms >= startToday) return { key: 'today', label: 'Today', order: 0 };
  if (ms >= startToday - day) return { key: 'yesterday', label: 'Yesterday', order: 1 };
  if (ms >= startToday - 7 * day) return { key: '7d', label: 'Previous 7 days', order: 2 };
  if (ms >= startToday - 30 * day) return { key: '30d', label: 'Previous 30 days', order: 3 };
  const sameYear = d.getFullYear() === now.getFullYear();
  const label = d.toLocaleDateString(undefined, sameYear ? { month: 'long' } : { month: 'long', year: 'numeric' });
  return { key: 'm' + d.getFullYear() + '-' + d.getMonth(), label, order: 4 + (now.getFullYear() - d.getFullYear()) * 12 + (now.getMonth() - d.getMonth()) };
}
function buildChatRow(chat) {
  const row = document.createElement('div'); row.className = 'chat-row' + (chat.id === state.chatId ? ' active' : '') + (state.selectedChatIds.includes(chat.id) ? ' selected' : ''); row.dataset.chatId = chat.id;
  if (state.selectingChats) { const check = document.createElement('input'); check.type = 'checkbox'; check.className = 'chat-row-select'; check.checked = state.selectedChatIds.includes(chat.id); check.setAttribute('aria-label', 'Select ' + (chat.title || 'conversation')); check.onchange = () => toggleChatSelection(chat.id, check.checked); row.append(check) }
  const title = document.createElement('button'); title.type = 'button'; title.className = 'chat-item'; title.title = chat.title || 'New conversation'; title.textContent = chat.title || 'New conversation'; title.onclick = () => state.selectingChats ? toggleChatSelection(chat.id, !state.selectedChatIds.includes(chat.id)) : loadChat(chat.id);
  row.append(title);
  if (!state.selectingChats) { const actions = document.createElement('div'); actions.className = 'chat-actions'; const more = document.createElement('button'); more.type = 'button'; more.className = 'chat-more'; more.title = 'Chat options'; more.setAttribute('aria-label', 'Chat options'); more.textContent = '···'; more.onclick = event => { event.stopPropagation(); const rect = more.getBoundingClientRect(); openChatMenu(chat.id, rect.right - 176, rect.bottom + 4) }; actions.append(more); row.append(actions) }
  row.addEventListener('contextmenu', event => { event.preventDefault(); openChatMenu(chat.id, event.clientX, event.clientY) });
  return row;
}
let collapsedGroups = new Set(); try { collapsedGroups = new Set(JSON.parse(localStorage.getItem('kurt-collapsed-groups') || '[]')) } catch (error) { }
let chatListPainted = false;
function saveCollapsedGroups() { try { localStorage.setItem('kurt-collapsed-groups', JSON.stringify(Array.from(collapsedGroups))) } catch (error) { } }
function buildHeadingActions() {
  const box = document.createElement('div'); box.className = 'heading-actions';
  const sort = document.createElement('button'); sort.type = 'button'; sort.className = 'heading-btn sort-btn' + (state.sort === 'oldest' ? ' flipped' : '');
  sort.title = state.sort === 'oldest' ? 'Oldest first' : 'Newest first'; sort.setAttribute('aria-label', 'Sort chats');
  sort.innerHTML = '<svg class="ic" viewBox="0 0 24 24" aria-hidden="true"><path d="M8 20V5M4 9l4-4 4 4M16 4v15M12 15l4 4 4-4"/></svg>';
  sort.onclick = () => { const list = $('chatList'); list.classList.add('swapping'); state.sort = state.sort === 'oldest' ? 'newest' : 'oldest'; setTimeout(() => { renderChats(); list.classList.remove('swapping') }, 150) };
  const select = document.createElement('button'); select.type = 'button'; select.id = 'selectChats'; select.className = 'heading-btn';
  select.setAttribute('aria-label', 'Select chats'); select.setAttribute('aria-pressed', String(state.selectingChats));
  select.innerHTML = '<svg class="ic" viewBox="0 0 24 24" aria-hidden="true"><path d="M9 11l3 3 8-8M20 12v6a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h9"/></svg>';
  select.onclick = () => setChatSelectionMode(!state.selectingChats);
  box.append(sort, select); return box;
}
function renderNotebookSidebar(query) {
  const root = $('notebookSidebar'); if (!root) return; root.replaceChildren();
  const books = state.chats.filter(chat => chat.notebook && (!query || String(chat.title || '').toLowerCase().includes(query))).sort((a, b) => (b.updated || 0) - (a.updated || 0));
  root.hidden = !books.length; if (!books.length) return;
  const group = document.createElement('section'); group.className = 'chat-group' + (collapsedGroups.has('notebooks') ? ' collapsed' : '');
  const heading = document.createElement('div'); heading.className = 'chat-date-heading';
  const toggle = document.createElement('button'); toggle.type = 'button'; toggle.className = 'heading-toggle'; toggle.setAttribute('aria-expanded', String(!group.classList.contains('collapsed')));
  const label = document.createElement('span'); label.className = 'heading-label'; label.textContent = 'Notebooks';
  const chev = document.createElementNS('http://www.w3.org/2000/svg', 'svg'); chev.setAttribute('class', 'ic chev'); chev.setAttribute('aria-hidden', 'true'); chev.innerHTML = '<use href="#i-chev"/>';
  toggle.append(label, chev);
  toggle.onclick = () => { const collapsed = group.classList.toggle('collapsed'); toggle.setAttribute('aria-expanded', String(!collapsed)); if (collapsed) collapsedGroups.add('notebooks'); else collapsedGroups.delete('notebooks'); saveCollapsedGroups() };
  heading.append(toggle);
  const body = document.createElement('div'); body.className = 'chat-group-body';
  const inner = document.createElement('div'); inner.className = 'chat-group-inner';
  books.forEach(chat => inner.append(buildChatRow(chat)));
  body.append(inner); group.append(heading, body); root.append(group);
}
function renderChats() {
  const el = $('chatList'); el.replaceChildren();
  const oldest = state.sort === 'oldest';
  const query = ($('chatSearch')?.value || '').trim().toLowerCase();
  renderNotebookSidebar(query);
  const chats = state.chats.filter(chat => !chat.notebook && (!query || String(chat.title || '').toLowerCase().includes(query))).sort((a, b) => oldest ? (a.updated || 0) - (b.updated || 0) : (b.updated || 0) - (a.updated || 0));
  const sections = [];
  const pinned = chats.filter(chat => chat.pinned);
  if (pinned.length) sections.push({ key: 'pinned', label: 'Pinned', chats: pinned });
  const buckets = new Map();
  chats.filter(chat => !chat.pinned).forEach(chat => { const bucket = chatDateBucket(chat.updated); let section = buckets.get(bucket.key); if (!section) { section = { key: bucket.key, label: bucket.label, order: bucket.order, chats: [] }; buckets.set(bucket.key, section) } section.chats.push(chat) });
  Array.from(buckets.values()).sort((a, b) => oldest ? b.order - a.order : a.order - b.order).forEach(section => sections.push(section));
  const animate = !chatListPainted && sections.length > 0; let rowIndex = 0;
  sections.forEach((section, index) => {
    const group = document.createElement('section'); group.className = 'chat-group' + (collapsedGroups.has(section.key) ? ' collapsed' : '');
    const heading = document.createElement('div'); heading.className = 'chat-date-heading';
    const toggle = document.createElement('button'); toggle.type = 'button'; toggle.className = 'heading-toggle'; toggle.setAttribute('aria-expanded', String(!group.classList.contains('collapsed')));
    const label = document.createElement('span'); label.className = 'heading-label'; label.textContent = section.label;
    const chev = document.createElementNS('http://www.w3.org/2000/svg', 'svg'); chev.setAttribute('class', 'ic chev'); chev.setAttribute('aria-hidden', 'true'); chev.innerHTML = '<use href="#i-chev"/>';
    toggle.append(label, chev);
    toggle.onclick = () => { const collapsed = group.classList.toggle('collapsed'); toggle.setAttribute('aria-expanded', String(!collapsed)); if (collapsed) collapsedGroups.add(section.key); else collapsedGroups.delete(section.key); saveCollapsedGroups() };
    heading.append(toggle);
    if (index === 0) heading.append(buildHeadingActions());
    const body = document.createElement('div'); body.className = 'chat-group-body';
    const inner = document.createElement('div'); inner.className = 'chat-group-inner';
    section.chats.forEach(chat => { const row = buildChatRow(chat); if (animate) { row.classList.add('enter'); row.style.animationDelay = Math.min(rowIndex, 14) * 30 + 'ms' } rowIndex++; inner.append(row) });
    body.append(inner); group.append(heading, body); el.append(group);
  });
  if (sections.length) chatListPainted = true;
  else if (!(query ? state.chats.some(chat => chat.notebook && String(chat.title || '').toLowerCase().includes(query)) : state.chats.some(chat => chat.notebook))) { const empty = document.createElement('div'); empty.className = 'chat-empty'; empty.textContent = query ? 'No chats match “' + $('chatSearch').value.trim() + '”.' : 'Your chats will appear here.'; el.append(empty) }
  applyNotebookUi();
  updateChatSelectionToolbar();
}
async function renameChat(id, current) { const isNb = !!state.chats.find(item => item.id === id)?.notebook; const result = await inAppDialog({ title: isNb ? 'Rename notebook' : 'Rename conversation', message: isNb ? 'Choose a new name for this notebook.' : 'Choose a clear title for this chat.', confirmText: 'Rename', fields: [{ name: 'title', label: 'Chat title', value: current, required: true, maxLength: 100 }] }); if (!result) return; const title = result.title.trim(); if (!title) { toast('Chat title cannot be empty'); return } try { await api('/api/chats/' + encodeURIComponent(id), { rename: title }); await refreshChats(); if (id === state.chatId) setTitle(title, $('chatMeta').textContent) } catch (error) { toast(error.message) } }
async function togglePinChat(id, pinned) { try { await api('/api/chats/' + encodeURIComponent(id), { pin: !!pinned }); await refreshChats() } catch (error) { toast(error.message) } }
async function deleteChat(id) { const chat = state.chats.find(item => item.id === id); const isNb = !!chat?.notebook; if (!await confirmInApp(isNb ? 'Delete notebook' : 'Delete conversation', isNb ? `Delete the notebook “${chat.title}”, its chat and all its notes? This cannot be undone.` : `Delete “${chat?.title || 'this chat'}” and its temporary workspace? This cannot be undone.`, isNb ? 'Delete notebook' : 'Delete chat', true)) return; if (state.chatId === id) cancelRun(); try { await api('/api/chats/' + encodeURIComponent(id), { delete: true }); if (state.chatId === id) { state.chatId = null; state.workingRoot = ''; state.linkedFolder = ''; resetComposer(); showWelcome(); setTitle('New chat', '') } await refreshChats(); toast(isNb ? 'Notebook deleted' : 'Chat deleted') } catch (error) { toast(error.message) } }
let bootstrapSig = '';
async function refreshBootstrap(force) { const data = await api('/api/bootstrap'); const sig = JSON.stringify(data); if (force === true) { delete $('systemPrompt').dataset.dirty } else if (sig === bootstrapSig) return false; bootstrapSig = sig; state.models = data.models || []; state.routes = data.routes || []; state.providers = data.providers || []; state.keys = data.keys || []; state.apiGroups = data.api_groups || []; state.mcpServers = data.mcp_servers || []; state.mcpTools = data.mcp_tools || []; state.skills = data.skills || []; state.settings = data.settings || {}; syncAlwaysAllow(); applyProfile(); state.projectRoot = data.project_root || ''; if (!$('systemPrompt').dataset.dirty) $('systemPrompt').value = state.settings.system_prompt || ''; fillProviders(); fillModels(); renderKeys(); renderApiKeyChecks(currentApiKeySelection()); renderApiModels(); renderApiGroups(); renderMcpServers(); renderSkills(); refreshFailoverMemberOptions(); enhanceAllSelects(); return true }
function renderMcpServers() {
  const root = $('mcpServerList'); if (!root) return; root.replaceChildren();
  if (!state.mcpServers.length) { const empty = document.createElement('div'); empty.className = 'empty'; empty.textContent = 'No MCP servers connected yet.'; root.append(empty); return }
  state.mcpServers.forEach(server => {
    const row = document.createElement('div'); row.className = 'mcp-server-row';
    const copy = document.createElement('div'); copy.className = 'mcp-server-copy';
    const title = document.createElement('b'); title.textContent = server.name + (server.enabled ? '' : ' · disabled');
    const isHttp = server.transport === 'streamable-http';
    const detail = document.createElement('small'); detail.textContent = (server.tools_count || 0) + ' tools · ' + (isHttp ? 'Remote HTTP · ' + (server.url_display || 'URL saved') : 'Local stdio · ' + server.command + (server.args_count ? ' · ' + server.args_count + ' args' : '')) + (server.env_names?.length ? ' · env: ' + server.env_names.join(', ') : '') + (server.header_names?.length ? ' · headers: ' + server.header_names.join(', ') : '');
    copy.append(title, detail);
    if (server.last_error) { const error = document.createElement('small'); error.textContent = 'Connection issue: ' + server.last_error; error.style.color = 'var(--danger)'; copy.append(error) }
    const actions = document.createElement('div'); actions.className = 'mcp-server-actions';
    const edit = document.createElement('button'); edit.type = 'button'; edit.textContent = 'Edit'; edit.onclick = () => editMcpServer(server);
    const refresh = document.createElement('button'); refresh.type = 'button'; refresh.textContent = 'Refresh tools'; refresh.onclick = async () => { refresh.disabled = true; try { await api('/api/mcp/refresh', { server_id: server.id }); await refreshBootstrap(true); toast('MCP tools refreshed') } catch (error) { toast(error.message) } finally { refresh.disabled = false } };
    const toggle = document.createElement('button'); toggle.type = 'button'; toggle.textContent = server.enabled ? 'Disable' : 'Enable'; toggle.onclick = async () => { try { await api('/api/mcp/toggle', { server_id: server.id, enabled: !server.enabled }); await refreshBootstrap(true); toast(server.enabled ? 'MCP server disabled' : 'MCP server enabled') } catch (error) { toast(error.message) } };
    const remove = document.createElement('button'); remove.type = 'button'; remove.className = 'danger'; remove.textContent = 'Remove'; remove.onclick = async () => { if (!await confirmInApp('Remove MCP server', 'Remove ' + server.name + ' and its saved credentials from Kurt?', 'Remove', true)) return; try { await api('/api/mcp/remove', { server_id: server.id }); await refreshBootstrap(true); toast('MCP server removed') } catch (error) { toast(error.message) } };
    actions.append(edit, refresh, toggle, remove); row.append(copy, actions); root.append(row);
  });
}
function toggleMcpTransportFields() { const http = $('mcpServerTransport').value === 'streamable-http'; $('mcpCommandField').hidden = http; $('mcpArgsField').hidden = http; $('mcpEnvField').hidden = http; $('mcpUrlField').hidden = !http; $('mcpHeadersField').hidden = !http }
function resetMcpForm() { state.editingMcpServer = null; $('mcpServerId').value = ''; $('mcpFormTitle').textContent = 'Connect an MCP server'; $('mcpServerName').value = ''; $('mcpServerTransport').value = 'stdio'; $('mcpServerCommand').value = ''; $('mcpServerUrl').value = ''; $('mcpServerUrl').placeholder = 'https://your-mcp-server.example/mcp'; $('mcpServerArgs').value = '[]'; $('mcpServerArgs').placeholder = '[]'; $('mcpServerEnv').value = ''; $('mcpServerHeaders').value = ''; $('mcpServerEnv').placeholder = '{"COMFY_BIN":"/path/to/comfy"}'; $('mcpServerHeaders').placeholder = '{"X-API-Key":"paste-api-key-here"}'; $('connectMcpServer').textContent = 'Save and connect'; $('cancelMcpEdit').hidden = true; toggleMcpTransportFields() }
function editMcpServer(server) { state.editingMcpServer = server.id; $('mcpServerId').value = server.id; $('mcpFormTitle').textContent = 'Edit ' + server.name; $('mcpServerName').value = server.name; $('mcpServerTransport').value = server.transport || 'stdio'; $('mcpServerCommand').value = server.command || ''; $('mcpServerUrl').value = ''; $('mcpServerUrl').placeholder = 'Leave blank to keep saved URL; enter a new URL to replace it'; $('mcpServerArgs').value = ''; $('mcpServerArgs').placeholder = 'Leave blank to keep saved arguments; enter a JSON array to replace them'; $('mcpServerEnv').value = ''; $('mcpServerHeaders').value = ''; $('mcpServerEnv').placeholder = 'Leave blank to keep saved values; add or replace as JSON'; $('mcpServerHeaders').placeholder = 'Leave blank to keep saved values; add or replace as JSON'; $('connectMcpServer').textContent = 'Save and reconnect'; $('cancelMcpEdit').hidden = false; toggleMcpTransportFields(); activateSettingsTab('mcp'); $('mcpServerName').focus() }
async function saveMcpServer() {
  const transport = $('mcpServerTransport').value, name = $('mcpServerName').value.trim(), command = $('mcpServerCommand').value.trim(), url = $('mcpServerUrl').value.trim();
  const argsText = $('mcpServerArgs').value.trim(), envText = $('mcpServerEnv').value.trim(), headersText = $('mcpServerHeaders').value.trim(); let args, env, headers;
  if (argsText) { try { args = JSON.parse(argsText); if (!Array.isArray(args)) throw new Error('Arguments must be a JSON array.') } catch (error) { if (transport === 'stdio') { toast('Arguments: ' + error.message); return } } }
  if (envText) { try { env = JSON.parse(envText); if (!env || typeof env !== 'object' || Array.isArray(env)) throw new Error('Environment variables must be a JSON object.') } catch (error) { toast('Environment variables: ' + error.message); return } }
  if (headersText) { try { headers = JSON.parse(headersText); if (!headers || typeof headers !== 'object' || Array.isArray(headers)) throw new Error('HTTP headers must be a JSON object.') } catch (error) { toast('HTTP headers: ' + error.message); return } }
  const button = $('connectMcpServer'); button.disabled = true; button.textContent = 'Connecting…';
  try { await api('/api/mcp/connect', { id: $('mcpServerId').value || undefined, name, transport, command, url, args, env, headers }); resetMcpForm(); await refreshBootstrap(true); toast('MCP server connected') } catch (error) { await refreshBootstrap(true).catch(() => { }); toast(error.message) } finally { button.disabled = false; button.textContent = state.editingMcpServer ? 'Save and reconnect' : 'Save and connect' }
}
function renderSkills() {
  const root = $('skillsList'); if (!root) return; root.replaceChildren();
  (state.skills || []).forEach(skill => {
    const row = document.createElement('div'); row.className = 'skill-row'; const copy = document.createElement('div'); copy.className = 'skill-copy';
    const title = document.createElement('b'); title.textContent = skill.name + (skill.builtin ? ' · built-in' : ''); const detail = document.createElement('small'); detail.textContent = skill.description + ' · /' + skill.id; copy.append(title, detail);
    const actions = document.createElement('div'); actions.className = 'mcp-server-actions skill-actions';
    const use = document.createElement('button'); use.type = 'button'; use.textContent = 'Use'; use.onclick = () => { closeSettings(); $('prompt').value = '/' + skill.id + ' '; autosize(); updateSend(); $('prompt').focus() }; actions.append(use);
    if (!skill.builtin) {
      const edit = document.createElement('button'); edit.type = 'button'; edit.textContent = 'Edit'; edit.onclick = async () => { try { const data = await api('/api/skills/read', { id: skill.id }); const item = data.skill; state.editingSkill = skill.id; $('skillId').value = skill.id; $('skillName').value = item.name; $('skillDescription').value = item.description; $('skillInstructions').value = item.instructions; $('skillFormTitle').textContent = 'Edit skill'; $('saveSkill').textContent = 'Save changes'; $('cancelSkillEdit').hidden = false; $('skillName').focus() } catch (error) { toast(error.message) } };
      const remove = document.createElement('button'); remove.type = 'button'; remove.className = 'danger'; remove.textContent = 'Delete'; remove.onclick = async () => { if (!await confirmInApp('Delete skill', 'Delete the local skill “' + skill.name + '”?', 'Delete', true)) return; try { await api('/api/skills/delete', { id: skill.id }); await refreshBootstrap(true); toast('Skill deleted') } catch (error) { toast(error.message) } }; actions.append(edit, remove)
    }
    row.append(copy, actions); root.append(row);
  });
}
function resetSkillForm() { state.editingSkill = null; $('skillId').value = ''; $('skillName').value = ''; $('skillDescription').value = ''; $('skillInstructions').value = ''; $('skillFormTitle').textContent = 'Create a skill'; $('saveSkill').textContent = 'Save skill'; $('cancelSkillEdit').hidden = true }
async function saveSkillForm() { const payload = { id: $('skillId').value || undefined, name: $('skillName').value, description: $('skillDescription').value, instructions: $('skillInstructions').value }; const button = $('saveSkill'); button.disabled = true; try { await api('/api/skills/save', payload); resetSkillForm(); await refreshBootstrap(true); toast('Skill saved') } catch (error) { toast(error.message) } finally { button.disabled = false } }
function closeSettings() { $('settingsModal').classList.remove('show') }

function slashItems() {
  const tools = (state.mcpTools || []).map(item => ({ kind: 'mcp', command: item.command, title: item.tool_name, description: item.server_name + ' · ' + (item.description || 'MCP tool'), server: item.server_name, record: item }));
  const skills = (state.skills || []).map(item => ({ kind: 'skill', command: item.id, title: item.name, description: item.description, record: item }));
  const commands = [{ kind: 'command', command: 'usage', title: 'Token usage', description: 'View your token usage in Settings', record: null }];
  return [{ label: 'Commands', items: commands }, { label: 'Skills', items: skills }, { label: 'MCP tools', items: tools }];
}
let slashActiveIndex = 0, slashVisibleItems = [];
function hideSlashMenu() { const menu = $('slashMenu'); if (menu) { menu.hidden = true; menu.replaceChildren() } slashVisibleItems = [] }
function slashQuery() { const input = $('prompt'), before = input.value.slice(0, input.selectionStart || 0), match = before.match(/(?:^|\s)\/([^\s]*)$/); if (!match) return null; return { query: match[1], start: before.length - match[1].length - 1, caret: input.selectionStart || 0 } }
function renderSlashMenu() {
  const target = slashQuery(); const menu = $('slashMenu'); if (!target) { hideSlashMenu(); return }
  const groups = slashItems().map(group => ({ ...group, items: group.items.filter(item => (item.command + ' ' + item.title + ' ' + item.description).toLowerCase().includes(target.query.toLowerCase())) })).filter(group => group.items.length);
  const all = groups.flatMap(group => group.items); if (!all.length) { hideSlashMenu(); return }
  slashVisibleItems = all; slashActiveIndex = Math.min(slashActiveIndex, all.length - 1); menu.replaceChildren(); let offset = 0;
  groups.forEach(group => { const heading = document.createElement('div'); heading.className = 'slash-menu-heading'; heading.textContent = group.label; menu.append(heading); group.items.forEach(item => { const index = offset++; const button = document.createElement('button'); button.type = 'button'; button.className = 'slash-option' + (index === slashActiveIndex ? ' active' : ''); button.setAttribute('role', 'option'); button.setAttribute('aria-selected', String(index === slashActiveIndex)); const icon = document.createElement('span'); icon.className = 'slash-option-icon'; icon.textContent = item.kind === 'skill' ? '✦' : '⌘'; const copy = document.createElement('span'); copy.className = 'slash-option-copy'; const title = document.createElement('b'); title.textContent = item.title; const desc = document.createElement('small'); desc.textContent = item.description; copy.append(title, desc); const command = document.createElement('span'); command.className = 'slash-option-command'; command.textContent = '/' + item.command; button.append(icon, copy, command); button.onmousedown = e => e.preventDefault(); button.onclick = () => chooseSlashItem(item); menu.append(button) }) }); menu.hidden = false;
}
function chooseSlashItem(item) { const input = $('prompt'), target = slashQuery(); if (!target) return; const before = input.value.slice(0, target.start), after = input.value.slice(target.caret); input.value = before + '/' + item.command + ' ' + after; const pos = (before + '/' + item.command + ' ').length; input.setSelectionRange(pos, pos); autosize(); updateSend(); hideSlashMenu(); input.focus() }
function handleSlashKeydown(event) { const menu = $('slashMenu'); if (menu.hidden) return false; if (event.key === 'ArrowDown' || event.key === 'ArrowUp') { event.preventDefault(); slashActiveIndex = (slashActiveIndex + (event.key === 'ArrowDown' ? 1 : -1) + slashVisibleItems.length) % slashVisibleItems.length; renderSlashMenu(); return true } if (event.key === 'Enter' && !event.shiftKey) { event.preventDefault(); chooseSlashItem(slashVisibleItems[slashActiveIndex]); return true } if (event.key === 'Escape') { hideSlashMenu(); return true } return false }
function parseSlashInvocation(text) { const match = String(text || '').match(/^\/([a-zA-Z0-9._-]+)(?:\s+([\s\S]*))?$/); if (!match) return null; const command = match[1], rest = String(match[2] || '').trim(); const tool = (state.mcpTools || []).find(item => item.command === command); if (tool) return { kind: 'mcp', tool, args: rest }; const skill = (state.skills || []).find(item => item.id === command); if (skill) return { kind: 'skill', skill, args: rest }; return null }
function mcpToolArguments(tool, raw) {
  if (raw) { try { const parsed = JSON.parse(raw); if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) throw new Error('The JSON arguments must be an object.'); return parsed } catch (error) { if (raw.startsWith('{') || raw.startsWith('[')) throw new Error('MCP arguments: ' + error.message) } }
  const schema = tool.input_schema || {}, properties = schema.properties || {}, required = Array.isArray(schema.required) ? schema.required : [];
  if (!raw) { if (required.length) throw new Error('This tool needs ' + required.join(', ') + '. Enter a JSON object after the command.'); return {} }
  const first = required[0] || ['prompt', 'instruction', 'text', 'query', 'description'].find(key => properties[key]) || Object.keys(properties)[0];
  if (required.length > 1) throw new Error('This tool needs multiple fields. Pass them as JSON, for example: /' + tool.command + ' {"' + required[0] + '":"..."}.');
  if (!first) throw new Error('This tool does not accept plain text. Pass a JSON object after the command.'); return { [first]: raw };
}
function renderMcpMedia(container, items) { if (!container || !Array.isArray(items) || !items.length) return; const wrap = document.createElement('div'); wrap.className = 'mcp-media'; items.forEach(item => { if (!item || !item.path) return; const src = '/api/mcp/media?' + new URLSearchParams({ token: TOKEN, path: item.path }).toString(); if (String(item.kind) === 'video') { const video = document.createElement('video'); video.controls = true; video.preload = 'metadata'; video.src = src; video.setAttribute('playsinline', ''); wrap.append(video) } else if (String(item.kind) === 'image') { const image = document.createElement('img'); image.src = src; image.alt = item.name || 'Generated image'; image.loading = 'lazy'; wrap.append(image) } const caption = document.createElement('a'); caption.href = src; caption.target = '_blank'; caption.rel = 'noopener'; caption.textContent = item.name || 'Open generated media'; wrap.append(caption) }); container.append(wrap) }
async function sendMcpTool(originalText, tool, rawArgs) {
  let args; try { args = mcpToolArguments(tool, rawArgs) } catch (error) { toast(error.message); return }
  const run = ++state.run, messageId = crypto.randomUUID ? crypto.randomUUID() : Date.now().toString(36); setBusy(true);
  try { if (state.pendingUploads.length) { const uploaded = await attachFiles(); if (!uploaded) { setBusy(false); return } } await ensureChat({ id: messageId, content: originalText, route: $('topModel').value }) } catch (error) { setBusy(false); toast(error.message); return }
  $('prompt').value = ''; autosize(); hideSlashMenu(); hint(); if ($('main').classList.contains('empty')) { setEmpty(false); $('messages').replaceChildren() }; follow = true; renderMessage('user', originalText, null, { attachments: takeSentAttachments() }); const node = renderMessage('assistant', ''); node.classList.add('live'); node.querySelector('.assistant-status').textContent = 'Calling ' + tool.server_name + '…'; $('chatMeta').textContent = 'MCP · Running…'; scrollEnd(true);
  try { const response = await api('/api/mcp/call', { chat_id: state.chatId, server_id: tool.server_id, tool_name: tool.tool_name, arguments: args }); if (run !== state.run) return; const content = node.querySelector('.content'); content.innerHTML = response.content ? renderMarkdown(response.content) : ''; renderMcpMedia(content, response.media || []); bindCopy(node); node.dataset.raw = response.content || ''; node.querySelector('.assistant-status').textContent = 'Completed · ' + response.server + ' / ' + response.tool_name; setTitle($('chatTitle').textContent || 'Conversation', 'MCP · ' + response.server); await refreshChats().catch(() => { }); scrollEnd(true) } catch (error) { if (run === state.run) { node.querySelector('.content').classList.add('err'); node.querySelector('.content').textContent = 'MCP error: ' + error.message; node.querySelector('.assistant-status').textContent = 'MCP call failed'; toast(error.message) } } finally { node.classList.remove('live'); if (run === state.run) { setBusy(false); const meta = $('chatMeta'); if (meta.textContent.includes('Running…')) meta.textContent = 'MCP · Ready' } }
}

function fillProviders() { const providers = state.providers.map(item => ({ value: item.id, label: item.label })); setSelectOptions($('keyProvider'), providers, 'Choose provider') }
function renderLocalModels() {
  const root = $('localModelList'); if (!root) return; root.replaceChildren();
  const models = state.models.filter(item => item.type === 'local').sort((a, b) => (a.label || a.name).localeCompare(b.label || b.name));
  if (!models.length) { root.innerHTML = '<div class="empty">No local models are installed yet. Download one below.</div>'; return }
  models.forEach(model => {
    const row = document.createElement('div'); row.className = 'local-model-row';
    const grow = document.createElement('div'); grow.className = 'grow';
    const type = model.type === 'local' ? 'Ollama local model' : (model.provider || 'API model');
    grow.innerHTML = `<b>${esc(model.label || model.name)}</b><small>${esc(model.size ? String(model.size) : type)}${model.current ? ' · currently active' : ''}</small>`;
    const actions = document.createElement('div'); actions.className = 'model-actions';
    const route = state.routes.find(item => item.value === 'model|' + model.ref) || state.routes.find(item => item.value.startsWith('keymodel|' + model.ref + '|'));
    const use = document.createElement('button'); use.textContent = 'Use in chat'; use.disabled = !route; use.onclick = () => { if (!route) return; $('topModel').value = route.value; $('topModel').dispatchEvent(new Event('change', { bubbles: true })); activateSettingsTab('general'); toast('Model selected for new chats') };
    const remove = document.createElement('button'); remove.type = 'button'; remove.className = 'danger'; remove.textContent = 'Delete'; remove.onclick = async () => {
      const local = model.type === 'local';
      const message = local ? `Uninstall “${model.label || model.name}” from Ollama? Its downloaded model weights will be deleted.` : `Remove “${model.label || model.name}” from Kurt? Its saved API keys will remain.`;
      if (!await confirmInApp(local ? 'Uninstall local model' : 'Remove API model', message, local ? 'Uninstall model' : 'Remove model', true)) return;
      try { await api('/api/models/delete', { model_ref: model.ref }); await refreshBootstrap(); toast(local ? 'Local model uninstalled' : 'API model removed') } catch (error) { toast(error.message) }
    };
    actions.append(use, remove); row.append(grow, actions); root.append(row);
  });
}
function renderKeys() {
  const root = $('keysList'); if (!root) return; root.replaceChildren();
  if (!state.keys.length) { root.innerHTML = '<div class="empty">No API keys saved yet.</div>'; return }
  const sortMode = $('keySort')?.value || state.keySort || 'name';
  const keys = state.keys.slice().sort((a, b) => sortMode === 'date' ? (Number(b.created_at) || 0) - (Number(a.created_at) || 0) : (a.label || '').localeCompare(b.label || ''));
  keys.forEach(key => {
    const row = document.createElement('div'); row.className = 'key-row';
    const added = Number(key.created_at) ? new Date(Number(key.created_at) * 1000).toLocaleDateString() : 'Date unavailable';
    row.innerHTML = `<div class="grow"><b>${esc(key.label)}</b><small><span class="key-provider">${esc(key.provider || 'Provider')}</span> · ${esc(key.masked)} · Added ${esc(added)}</small></div><button class="edit-key">Edit</button><button class="danger remove-key">Remove</button>`;
    row.querySelector('.edit-key').onclick = async () => {
      const result = await inAppDialog({ title: 'Edit API key', message: 'The stored key is never shown. Leave the replacement blank to keep it unchanged.', confirmText: 'Save key', fields: [{ name: 'label', label: 'Account label', value: key.label, required: true, maxLength: 80 }, { name: 'value', label: 'Replacement API key', type: 'password', value: '', placeholder: 'Leave blank to keep current' }] });
      if (!result) return;
      try { await api('/api/settings', { key_action: 'edit', id: key.id, label: result.label, value: result.value }); await refreshBootstrap(); toast('API key updated') } catch (error) { toast(error.message) }
    };
    row.querySelector('.remove-key').onclick = async () => {
      if (!await confirmInApp('Remove API key', `Remove “${key.label}” from local storage?`, 'Remove', true)) return;
      try { await api('/api/settings', { key_action: 'remove', id: key.id }); await refreshBootstrap(); toast('API key removed') } catch (error) { toast(error.message) }
    };
    root.append(row);
  });
}
function providerName(id) { const p = (state.providers || []).find(item => item.id === String(id || '').toLowerCase()); return p ? p.label : (id || 'Provider') }
function currentApiKeySelection() { return Array.from(document.querySelectorAll('#apiModelKeys input:checked')).map(input => input.value) }
function syncApiKeyChecks() {
  const boxes = Array.from(document.querySelectorAll('#apiModelKeys input'));
  const chosen = boxes.find(box => box.checked); const provider = chosen ? chosen.dataset.provider : '';
  boxes.forEach(box => { box.disabled = !!provider && box.dataset.provider !== provider; box.parentElement.classList.toggle('disabled', box.disabled) });
}
function renderApiKeyChecks(selected = []) {
  const root = $('apiModelKeys'); if (!root) return; root.replaceChildren();
  if (!state.keys.length) { root.innerHTML = '<div class="empty">Add an API key first under API keys.</div>'; return }
  state.keys.slice().sort((a, b) => (a.label || '').localeCompare(b.label || '')).forEach(key => {
    const label = document.createElement('label'); label.className = 'key-check';
    const input = document.createElement('input'); input.type = 'checkbox'; input.value = key.id; input.dataset.provider = String(key.provider || '').toLowerCase(); input.checked = selected.includes(key.id); input.onchange = syncApiKeyChecks;
    const text = document.createElement('span'); text.innerHTML = '<b>' + esc(key.label) + '</b> <small>' + esc(providerName(key.provider)) + ' · ' + esc(key.masked) + '</small>';
    label.append(input, text); root.append(label);
  });
  syncApiKeyChecks();
}
function openApiModelForm(group) {
  state.editingApiModel = group ? group.id : null;
  $('apiModelFormTitle').textContent = group ? 'Edit model' : 'Add model';
  $('addApiModel').textContent = group ? 'Save changes' : 'Save model';
  $('apiModelId').value = group ? (group.model || '') : ''; $('apiModelLabel').value = group && group.label && group.label !== group.model ? group.label : '';
  let selected = [];
  if (group) { selected = Array.isArray(group.key_ids) ? group.key_ids.slice() : (group.key_id && group.key_id !== 'pool' ? [group.key_id] : state.keys.filter(k => String(k.provider || '').toLowerCase() === String(group.provider || '').toLowerCase()).map(k => k.id)) }
  renderApiKeyChecks(selected); $('apiModelCard').hidden = false; $('apiModelId').focus();
}
function closeApiModelForm() { state.editingApiModel = null; $('apiModelCard').hidden = true; $('apiModelId').value = ''; $('apiModelLabel').value = ''; renderApiKeyChecks([]) }
function renderApiModels() {
  const root = $('apiModelList'); if (!root) return; root.replaceChildren();
  const groups = (state.apiGroups || []).filter(item => item.source === 'api').sort((a, b) => String(a.label || a.model || '').localeCompare(String(b.label || b.model || '')));
  if (!groups.length) { root.innerHTML = '<div class="empty">No API models yet. Press Add model, select keys, and enter a model name or ID.</div>'; return }
  groups.forEach(group => {
    const row = document.createElement('div'); row.className = 'local-model-row';
    const ids = Array.isArray(group.key_ids) ? group.key_ids : (group.key_id && group.key_id !== 'pool' ? [group.key_id] : null);
    const names = ids === null ? ['all ' + providerName(group.provider) + ' keys'] : ids.map(id => (state.keys.find(k => k.id === id) || {}).label).filter(Boolean);
    const grow = document.createElement('div'); grow.className = 'grow';
    grow.innerHTML = '<b>' + esc(group.label || group.model) + '</b><small>' + esc(group.model) + ' · ' + esc(providerName(group.provider)) + ' · ' + esc(names.length ? names.join(', ') : 'no key selected') + '</small>';
    const actions = document.createElement('div'); actions.className = 'model-actions';
    const route = state.routes.find(item => item.value === 'model|' + group.model_ref) || state.routes.find(item => item.value.startsWith('keymodel|' + group.model_ref + '|'));
    const use = document.createElement('button'); use.type = 'button'; use.textContent = 'Use in chat'; use.disabled = !route; use.onclick = () => { if (!route) return; $('topModel').value = route.value; $('topModel').dispatchEvent(new Event('change', { bubbles: true })); activateSettingsTab('general'); toast('Model selected for new chats') };
    const edit = document.createElement('button'); edit.type = 'button'; edit.textContent = 'Edit'; edit.onclick = () => openApiModelForm(group);
    const remove = document.createElement('button'); remove.type = 'button'; remove.className = 'danger'; remove.textContent = 'Delete'; remove.onclick = async () => {
      if (!await confirmInApp('Remove API model', 'Remove “' + (group.label || group.model) + '” from Kurt? Your saved keys will remain.', 'Remove model', true)) return;
      try { await api('/api/models/delete', { model_ref: group.model_ref }); await refreshBootstrap(); toast('API model removed') } catch (error) { toast(error.message) }
    };
    actions.append(use, edit, remove); row.append(grow, actions); root.append(row);
  });
}
async function saveApiModel() {
  const model = $('apiModelId').value.trim(), label = $('apiModelLabel').value.trim(), key_ids = currentApiKeySelection();
  if (!key_ids.length) { toast('Select at least one key'); return }
  if (!model) { toast('Enter the model name or ID'); return }
  const editing = state.editingApiModel ? (state.apiGroups || []).find(item => item.id === state.editingApiModel) : null;
  const body = { api_group_action: editing ? 'edit' : 'add', source: 'api', name: (label || model).slice(0, 60), label: label || model, model, key_ids, key_group: 'default' };
  if (editing) { body.id = editing.id; if (editing.base_url) body.base_url = editing.base_url }
  try { await api('/api/settings', body); closeApiModelForm(); await refreshBootstrap(); toast(editing ? 'API model updated' : 'API model added') } catch (error) { toast(error.message) }
}
function priorityText(index) { return index === 0 ? '1 · Priority' : (index + 1) + ' · Fallback' }
function applyPriorityBadges(container) { Array.from(container.querySelectorAll('.priority-badge')).forEach((badge, index) => { badge.textContent = priorityText(index); badge.classList.toggle('first', index === 0) }) }
function makeSortable(container, itemSelector, onDrop) {
  let dragged = null;
  container.addEventListener('dragstart', event => { const item = event.target.closest(itemSelector); if (!item || !container.contains(item)) return; dragged = item; item.classList.add('dragging'); event.dataTransfer.effectAllowed = 'move'; try { event.dataTransfer.setData('text/plain', 'kurt-model') } catch (error) { } });
  container.addEventListener('dragover', event => { if (!dragged) return; event.preventDefault(); const target = event.target.closest(itemSelector); if (!target || target === dragged || !container.contains(target)) return; const rect = target.getBoundingClientRect(); container.insertBefore(dragged, event.clientY > rect.top + rect.height / 2 ? target.nextSibling : target) });
  container.addEventListener('drop', event => { if (dragged) event.preventDefault() });
  container.addEventListener('dragend', () => { if (!dragged) return; dragged.classList.remove('dragging'); if (dragged.dataset.handleDrag) dragged.draggable = false; dragged = null; applyPriorityBadges(container); if (onDrop) onDrop() });
}
function memberRouteValue(member) {
  const model = String(member?.model || ''); if (!model) return '';
  const key = String(member?.key_id || 'pool');
  if (key === 'pool' && (state.routes || []).some(route => route.value === 'model|' + model)) return 'model|' + model;
  return 'keymodel|' + model + '|' + key;
}
function memberFromRouteValue(value) {
  const parts = String(value || '').split('|');
  if (parts[0] === 'model' && parts[1]) return { model: parts[1], key_id: 'pool' };
  if (parts[0] === 'keymodel' && parts[1] && parts[2]) return { model: parts[1], key_id: parts[2] };
  return null;
}
function moveFailoverMember(row, delta) {
  const root = $('failoverMembers'); const rows = Array.from(root.children); const index = rows.indexOf(row); const target = index + delta;
  if (index < 0 || target < 0 || target >= rows.length) return;
  root.insertBefore(row, delta < 0 ? rows[target] : rows[target].nextSibling); applyPriorityBadges(root);
}
function addFailoverMember(member = {}) {
  const root = $('failoverMembers'); if (!root) return;
  if (root.children.length >= 12) { toast('A group can contain at most 12 models'); return }
  const row = document.createElement('div'); row.className = 'failover-member-row';
  const handle = document.createElement('span'); handle.className = 'drag-handle'; handle.textContent = '⋮⋮'; handle.title = 'Drag to change priority';
  handle.addEventListener('mousedown', () => { row.draggable = true; row.dataset.handleDrag = '1' }); handle.addEventListener('mouseup', () => { row.draggable = false });
  const badge = document.createElement('span'); badge.className = 'priority-badge';
  const select = document.createElement('select'); select.className = 'member-route'; select.setAttribute('aria-label', 'Local or API model');
  const locals = (state.routes || []).filter(route => String(route.value).startsWith('model|'));
  const keyed = (state.routes || []).filter(route => String(route.value).startsWith('keymodel|'));
  const placeholder = document.createElement('option'); placeholder.value = ''; placeholder.disabled = true; placeholder.textContent = (locals.length || keyed.length) ? 'Choose a local or API model' : 'No local or API models available'; select.appendChild(placeholder);
  const addGroup = (label, routes) => { if (!routes.length) return; const group = document.createElement('optgroup'); group.label = label; routes.forEach(route => { const option = document.createElement('option'); option.value = route.value; option.textContent = routeChoiceLabel(route.value); option.title = route.label; group.appendChild(option) }); select.appendChild(group) };
  addGroup('Local models', locals); addGroup('API models', keyed);
  const current = memberRouteValue(member);
  if (current && !Array.from(select.options).some(option => option.value === current)) {
    const model = state.models.find(item => item.ref === member.model); const name = model?.label || model?.name || member.model;
    const option = document.createElement('option'); option.value = current; option.textContent = name + (String(member.key_id || 'pool') === 'pool' ? ' · all keys' : ' · unavailable'); select.appendChild(option);
  }
  select.value = current || '';
  const move = document.createElement('div'); move.className = 'member-move';
  const up = document.createElement('button'); up.type = 'button'; up.textContent = '▲'; up.title = 'Raise priority'; up.onclick = () => moveFailoverMember(row, -1);
  const down = document.createElement('button'); down.type = 'button'; down.textContent = '▼'; down.title = 'Lower priority'; down.onclick = () => moveFailoverMember(row, 1);
  move.append(up, down);
  const remove = document.createElement('button'); remove.type = 'button'; remove.className = 'remove-member'; remove.textContent = '×'; remove.title = 'Remove model'; remove.onclick = () => { row.remove(); applyPriorityBadges(root) };
  row.append(handle, badge, select, move, remove); root.appendChild(row);
  enhanceSelect(select); applyPriorityBadges(root);
}
function refreshFailoverMemberOptions() {
  const root = $('failoverMembers'); if (!root || !root.children.length) return;
  const members = Array.from(root.querySelectorAll('.member-route')).map(select => memberFromRouteValue(select.value)).filter(Boolean);
  root.replaceChildren(); members.forEach(member => addFailoverMember(member));
  if (!root.children.length) addFailoverMember();
}
function resetFailoverForm() {
  state.editingGroup = null; $('failoverGroupName').value = ''; $('failoverMembers').replaceChildren();
  addFailoverMember();
  $('saveFailoverGroup').textContent = 'Create group'; $('cancelFailoverGroup').hidden = true;
}
function editFailoverGroup(id) {
  const group = state.apiGroups.find(item => item.id === id && item.source === 'failover'); if (!group) return;
  state.editingGroup = id; $('failoverGroupName').value = group.name || ''; $('failoverMembers').replaceChildren();
  (group.members || []).forEach(member => addFailoverMember(member));
  if (!$('failoverMembers').children.length) addFailoverMember();
  $('saveFailoverGroup').textContent = 'Save changes'; $('cancelFailoverGroup').hidden = false;
  activateSettingsTab('groups'); $('failoverGroupName').focus();
}
function renderApiGroups() {
  const root = $('apiGroupsList'); if (!root) return; root.replaceChildren();
  const groups = state.apiGroups.filter(item => item.source === 'failover').slice().sort((a, b) => (a.name || '').localeCompare(b.name || ''));
  if (!groups.length) { root.innerHTML = '<div class="empty">No groups yet. Create one above and add local or API models.</div>'; return }
  groups.forEach(group => {
    const card = document.createElement('div'); card.className = 'pool-card';
    const head = document.createElement('div'); head.className = 'pool-head';
    const info = document.createElement('div'); info.className = 'grow';
    const descriptions = (group.members || []).map(member => {
      const model = state.models.find(item => item.ref === member.model); const name = model?.label || model?.name || member.model;
      if (!model) return name + ' (unavailable)';
      if (model.type === 'local') return name + ' · local';
      const key = state.keys.find(item => item.id === member.key_id);
      return name + ' · ' + (member.key_id && member.key_id !== 'pool' ? (key?.label || 'selected key') : 'key pool');
    });
    info.innerHTML = '<b>' + esc(group.name) + '</b><small>' + esc((group.members || []).length + ' model(s) · first is the priority, the rest are fallbacks') + '</small>';
    const actions = document.createElement('div'); actions.className = 'pool-actions';
    const edit = document.createElement('button'); edit.textContent = 'Edit'; edit.onclick = () => editFailoverGroup(group.id);
    const remove = document.createElement('button'); remove.className = 'danger'; remove.textContent = 'Remove'; remove.onclick = async () => {
      if (!await confirmInApp('Remove group', 'Remove “' + group.name + '”? Its models and API keys will remain available.', 'Remove', true)) return;
      try { await api('/api/settings', { failover_action: 'remove', id: group.id }); await refreshBootstrap(); resetFailoverForm(); toast('Group removed') } catch (error) { toast(error.message) }
    };
    actions.append(edit, remove); head.append(info, actions); card.append(head);
    const list = document.createElement('div'); list.className = 'group-members';
    (group.members || []).forEach((member, index) => {
      const chip = document.createElement('div'); chip.className = 'group-member'; chip.draggable = true; chip.dataset.model = member.model; chip.dataset.key = member.key_id || 'pool';
      chip.innerHTML = '<span class="drag-handle" aria-hidden="true">⋮⋮</span><span class="priority-badge"></span><span class="grow">' + esc(descriptions[index] || member.model) + '</span>';
      list.append(chip);
    });
    applyPriorityBadges(list);
    makeSortable(list, '.group-member', async () => {
      const members = Array.from(list.children).map(chip => ({ model: chip.dataset.model, key_id: chip.dataset.key }));
      try { await api('/api/settings', { failover_action: 'edit', id: group.id, name: group.name, members }); await refreshBootstrap(); toast('Priority order saved') } catch (error) { toast(error.message); await refreshBootstrap() }
    });
    card.append(list); root.append(card);
  });
}
async function saveFailoverGroup() {
  const name = $('failoverGroupName').value.trim();
  const members = Array.from($('failoverMembers').querySelectorAll('.member-route')).map(select => memberFromRouteValue(select.value)).filter(Boolean);
  if (!name) { toast('Enter a group name'); return }
  if (members.length < 1) { toast('Add at least one model'); return }
  try {
    await api('/api/settings', { failover_action: state.editingGroup ? 'edit' : 'add', id: state.editingGroup, name, members });
    await refreshBootstrap(); resetFailoverForm(); toast('Failover group saved');
  } catch (error) { toast(error.message) }
}
async function refreshChats() { const d = await api('/api/chats'); state.chats = d.chats || []; renderChats() }
function resetComposer() { $('prompt').value = ''; autosize(); state.selectedFiles = []; state.selectedFolders = []; state.pendingUploads.forEach(item => { if (item.previewUrl) URL.revokeObjectURL(item.previewUrl) }); state.uploadedFiles.forEach(item => { if (item.previewUrl) URL.revokeObjectURL(item.previewUrl) }); state.pendingUploads = []; state.uploadedFiles = []; state.composerFiles = []; state.sentPaths = new Set(); state.contextCount = 0; renderPendingUploads(); hint(); updateSend() }
async function ensureChat(initialMessage) {
  if (!state.chatId) { const body = { create: true }; if (initialMessage) body.initial_message = initialMessage; const d = await api('/api/chats', body); state.chatId = d.id; try { const info = await api('/api/chats/' + encodeURIComponent(state.chatId)); state.workingRoot = info.working_root || info.linked_folder || ''; setTitle($('chatTitle').textContent, $('chatMeta').textContent) } catch (error) { } }
  else if (initialMessage) { await api('/api/chats/' + encodeURIComponent(state.chatId), { append_user_message: initialMessage }) }
  return state.chatId;
}
async function newChat() { cancelRun(); agentReset(); state.chatId = null; state.linkedFolder = ''; state.workingRoot = ''; hint(); state.selectingChats = false; state.selectedChatIds = []; updateChatSelectionToolbar(); resetComposer(); const preferred = state.settings.default_route || ''; if (preferred && Array.from($('topModel').options).some(option => option.value === preferred)) { $('topModel').value = preferred } renderRoutePicker(); showWelcome(); setTitle('New chat', ''); renderChats(); follow = true; $('messages').scrollTop = 0; document.body.classList.remove('nav-open'); $('prompt').focus() }
async function loadChat(id) { cancelRun(); agentReset(); clearArtifactPane(); closeChatMenu(); state.uploadedFiles.forEach(item => { if (item.previewUrl) URL.revokeObjectURL(item.previewUrl) }); state.uploadedFiles = []; state.pendingUploads.forEach(item => { if (item.previewUrl) URL.revokeObjectURL(item.previewUrl) }); state.pendingUploads = []; state.composerFiles = []; state.sentPaths = new Set(); state.selectedFiles = []; state.selectedFolders = []; const data = await api('/api/chats/' + encodeURIComponent(id)); state.chatId = id; notebookNotes = Array.isArray(data.notes) ? data.notes : []; state.contextCount = 0; state.linkedFolder = data.linked_folder || ''; state.workingRoot = data.working_root || state.linkedFolder || ''; if (data.route) { $('topModel').value = data.route } renderRoutePicker(); try { const context = await api('/api/context/status?chat_id=' + encodeURIComponent(id)); state.contextCount = context.files || 0; const ctxItems = context.items || []; state.sentPaths = new Set(ctxItems.map(item => item.path)); state.uploadedFiles = (data.agent_mode || data.agent) ? [] : ctxItems } catch (error) { } renderPendingUploads(); hint(); $('messages').replaceChildren(); const messages = data.messages || []; if (messages.length) { setEmpty(false); messages.forEach(message => agentLabelMessage(renderMessage(message.role, message.content, message.artifacts || [], { worklog: message.worklog || [], reasoning: message.reasoning || '', thinkingSeconds: message.thinking_seconds || 0, stats: message.stats || null, model: message.model || data.model || null, attachments: message.attachments || [], media: message.media || [] }), message)); follow = true; scrollEnd(true) } else showWelcome(); loadUploadedImagePreviews(); agentOnChatLoaded(data); setTitle(data.title || 'Conversation', [data.model || ''].filter(Boolean).join(' · '), state.workingRoot); renderChats(); document.body.classList.remove('nav-open') }
async function linkFolderFromMessage(text) {
  const intent = /\b(?:link|connect)\s+(?:this\s+)?(?:session|chat|workspace)\s+to\b/i.test(text);
  if (!intent) return false;
  await ensureChat();
  const quoted = text.match(/["“]([^"”]+)["”]/);
  const absolute = text.match(/(?:~\/|\/Users\/|\/Volumes\/|\/tmp\/)[^\s,;]+/);
  let chosen = (quoted && quoted[1]) || (absolute && absolute[0]) || '';
  if (!chosen) { const values = await inAppDialog({ title: 'Link a folder to this session', message: 'Enter the absolute folder path to use as this session’s working root. The folder will not be linked until you approve the next confirmation.', confirmText: 'Continue', fields: [{ name: 'path', label: 'Absolute folder path', placeholder: '/Users/you/Projects/my-project', required: true }] }); if (!values) return true; chosen = String(values.path || '').trim() }
  const approved = await confirmInApp('Approve linked folder', `Link this session to:\n\n${chosen}\n\nKurt can read files your OS account can access. File changes and commands still follow your approval settings.`, 'Link folder', true);
  if (!approved) return true;
  try { const result = await api('/api/workspace/link-folder', { chat_id: state.chatId, path: chosen, approved: true }); state.linkedFolder = result.linked_folder || ''; state.workingRoot = state.linkedFolder; setTitle($('chatTitle').textContent, $('chatMeta').textContent); hint(); toast('Session linked to ' + state.linkedFolder); return false }
  catch (error) { toast(error.message); return true }
}
async function send() {
  const text = $('prompt').value.trim(); if (!text || state.busy) return;
  if (/^\/usage\s*$/i.test(text)) {
    $('prompt').value = ''; autosize(); hideSlashMenu(); updateSend(); await openUsage(); return;
  }
  if (/^\/edit-system-prompt\s*$/i.test(text)) {
    $('prompt').value = ''; autosize(); hideSlashMenu(); await openSettings(); activateSettingsTab('general'); $('systemPrompt').focus(); toast('Edit Kurt’s system prompt in Settings, then save it'); return;
  }
  if (state.mode === 'agent' && !isNotebookChat()) { await sendAgent(text); return }
  const slash = parseSlashInvocation(text); if (slash?.kind === 'mcp') { await sendMcpTool(text, slash.tool, slash.args); return }
  let requestText = text, skillId = ''; if (slash?.kind === 'skill') { if (!slash.args) { toast('Add a request after /' + slash.skill.id); return } requestText = slash.args; skillId = slash.skill.id }
  if (await linkFolderFromMessage(text)) { return }
  const retryExisting = !!state.retryExistingTurn; state.retryExistingTurn = false;
  const run = ++state.run; const route = $('topModel').value;
  const messageId = state.retryMessageId || (crypto.randomUUID ? crypto.randomUUID() : Date.now().toString(36) + Math.random().toString(36).slice(2)); state.retryMessageId = null;
  setBusy(true);
  try { if (state.pendingUploads.length) { const uploaded = await attachFiles(); if (!uploaded) { setBusy(false); return } } await ensureChat({ id: messageId, content: text, route }) } catch (error) { if (run === state.run) setBusy(false); toast(error.message); return }
  if (run !== state.run) return;
  $('prompt').value = ''; autosize(); hint();
  if ($('main').classList.contains('empty')) { setEmpty(false); $('messages').replaceChildren() }
  follow = true; const sentAttachments = takeSentAttachments(); if (!retryExisting) renderMessage('user', text, null, { attachments: sentAttachments }); const node = renderMessage('assistant', ''); node.classList.add('live'); node.__t0 = performance.now(); node.querySelector('.assistant-status').textContent = 'Connecting…'; scrollEnd(true);
  $('chatMeta').textContent = 'Generating…';
  await refreshChats().catch(error => console.warn('Could not refresh the chat list before generation:', error));
  const contentEl = node.querySelector('.content'); let raw = '', reasoning = '', modelRationale = '', blockRationale = '', pending = false, thinkStart = 0; node.__artifacts = []; node.__terminals = new Map(); const showReasoning = live => { reasoning = [modelRationale, blockRationale].filter(Boolean).join('\n\n'); setReasoning(node, reasoning, live) };
  const controller = new AbortController(); state.abort = controller;
  const paint = () => { pending = false; if (run !== state.run) return; const hasAction = ACTION_START_RE.test(raw); const parsed = splitResponseRationale(safeLiveDraft(raw), true); let rationale = parsed.rationale, answer = parsed.answer; if (hasAction) { const narration = stripUnsupportedActions(parsed.answer); rationale = [parsed.rationale, narration].filter(Boolean).join('\n\n'); answer = '' } if (rationale) { if (!thinkStart) thinkStart = performance.now(); blockRationale = rationale; showReasoning(true) } const safe = stripUnsupportedActions(answer); contentEl.innerHTML = safe ? renderMarkdown(safe) : ''; if (safe) bindCopy(node); node.dataset.raw = safe; scrollEnd() };
  const queue = () => { if (!pending) { pending = true; requestAnimationFrame(paint) } };
  try {
    const response = await fetch('/api/chat', { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Kurt-Token': TOKEN }, body: JSON.stringify({ chat_id: state.chatId, text: requestText, skill_id: skillId, route, message_id: messageId, attachments: sentAttachments }), signal: controller.signal });
    if (!response.ok) { const result = await response.json().catch(() => ({})); throw new Error(result.error || response.statusText) }
    node.querySelector('.assistant-status').textContent = 'Thinking…'; const reader = response.body.getReader(), decoder = new TextDecoder(); let buffer = '';
    while (true) {
      const packet = await reader.read(); if (packet.done) break; if (run !== state.run) return; buffer += decoder.decode(packet.value, { stream: true }); let separator;
      while ((separator = buffer.indexOf('\n\n')) >= 0) {
        const frame = buffer.slice(0, separator); buffer = buffer.slice(separator + 2); const line = frame.split('\n').find(value => value.startsWith('data:')); if (!line) continue; const event = JSON.parse(line.slice(5).trim());
        if (event.type === 'phase') { pushWorkStep(node, event.text, event.ok, event.detail); node.querySelector('.assistant-status').textContent = event.status || 'Working…' }
        else if (event.type === 'approval_required') { appendApprovalPause(node, event); node.querySelector('.assistant-status').textContent = 'Waiting for your approval…' }
        else if (event.type === 'artifact') { node.__artifacts = node.__artifacts || []; dropLiveFiles(node, event.artifact); node.__artifacts.push(event.artifact); renderArtifactTriggers(node.querySelector('.message-artifacts'), node.__artifacts); const trigger = Array.from(node.querySelectorAll('.artifact-trigger')).at(-1); if (trigger && (event.artifact?.content !== undefined || event.artifact?.kind === 'file_ref')) trigger.click() }
        else if (event.type === 'terminal_start' || event.type === 'terminal_chunk' || event.type === 'terminal_done') { normalTerminalEvent(node, event) }
        else if (event.type === 'artifact_update') { const selectedPath = node.querySelector('.artifact-trigger.selected')?.dataset.path; node.__artifacts = (node.__artifacts || []).map(item => item.path === event.artifact.path ? event.artifact : item); renderArtifactTriggers(node.querySelector('.message-artifacts'), node.__artifacts); const trigger = Array.from(node.querySelectorAll('.artifact-trigger')).find(b => b.dataset.path === (selectedPath || event.artifact.target_path || event.artifact.path)); if (trigger) trigger.click() }
        else if (event.type === 'approval_resolved') { resolveApprovalPause(node, event); node.querySelector('.assistant-status').textContent = event.approved ? 'Running…' : 'Continuing…' }
        else if (event.type === 'approval_output') { setApprovalOutput(node, event) }
        else if (event.type === 'agents') { node.__agents = event.agents || []; node.querySelector('.assistant-status').textContent = (event.running || 0) + ' subagent(s) running'; renderAgentBoard(node) }
        else if (event.type === 'agent_event') { const agent = (node.__agents || []).find(item => item.id === event.id); if (agent) { agent.status = event.status; agent.detail = event.detail || '' } node.querySelector('.assistant-status').textContent = (event.running || 0) + ' subagent(s) running'; renderAgentBoard(node) }
        else if (event.type === 'draft_reset') { if (dropLiveFiles(node)) { renderArtifactTriggers(node.querySelector('.message-artifacts'), node.__artifacts); if (state.activeArtifact && state.activeArtifact.live) clearArtifactPane() } raw = ''; blockRationale = ''; modelRationale = ''; node.__thinkingEntry = null; contentEl.replaceChildren(); node.dataset.raw = ''; queue() }
        else if (event.type === 'file_stream') { liveFileEvent(node, event) }
        else if (event.type === 'draft') { raw += event.text || ''; if (!node.__live || !Object.keys(node.__live).length) node.querySelector('.assistant-status').textContent = 'Writing…'; queue() }
        else if (event.type === 'reasoning') { if (!thinkStart) thinkStart = performance.now(); modelRationale += event.text || ''; node.querySelector('.assistant-status').textContent = 'Thinking…'; showReasoning(true) }
        else if (event.type === 'reasoning_reset') { const entries = node.__worklog || []; const entry = node.__thinkingEntry; if (entry) { const at = entries.indexOf(entry); if (at >= 0) entries.splice(at, 1); node.__thinkingEntry = null; setThink(node, entries) } modelRationale = ''; blockRationale = '' }
        else if (event.type === 'done') { refreshNotes(); pending = false; raw = event.content || ''; const parsed = splitResponseRationale(raw, false); reasoning = event.reasoning || modelRationale || parsed.rationale || ''; const safe = stripUnsupportedActions(parsed.answer); contentEl.innerHTML = safe ? renderMarkdown(safe) : ''; bindCopy(node); typesetMath(contentEl); bindFileLinks(contentEl); node.dataset.raw = safe; node.__worklog = Array.isArray(event.worklog) ? event.worklog.slice() : (node.__worklog || []); node.__thinkingEntry = null; setThink(node, node.__worklog); node.__thinkSeconds = Number(event.thinking_seconds) || Number(event.stats && event.stats.thought_seconds) || 0; setResponseMeta(node, event.stats, event.model); node.__live = {}; const streamedTerminals = [...(node.__terminals?.values() || [])]; node.__artifacts = [...(event.artifacts || []), ...streamedTerminals.filter(item => !(event.artifacts || []).some(a => a.path === item.path))]; renderArtifactTriggers(node.querySelector('.message-artifacts'), node.__artifacts); setTitle(event.title || 'Conversation', [event.model || ''].filter(Boolean).join(' · ')); scrollEnd(); await refreshChats().catch(error => console.warn('Could not refresh the chat list after generation:', error)) }
        else if (event.type === 'error') throw new Error(event.message || 'The model request failed');
      }
    }
  } catch (error) {
    if (run === state.run) { if (error.name === 'AbortError') { paint(); refreshChats().catch(() => { }) } else { contentEl.classList.add('err'); contentEl.textContent = 'Error: ' + error.message; toast(error.message) } }
  } finally {
    node.classList.remove('live'); endThink(node);
    if (run === state.run) { setBusy(false); state.abort = null; const meta = $('chatMeta'); if (meta.textContent.includes('Generating…')) meta.textContent = 'Ready' }
  }
}

state.mode = 'normal'; state.agent = null; state.agentSeen = new Set(); state.agentTimer = null; state.agentTick = null;

/* ---------- small helpers ---------- */
const AG_PATHS = {
  image: '<rect x="3" y="3" width="18" height="18" rx="2"/><circle cx="8.5" cy="8.5" r="1.5"/><path d="m21 15-5-5L5 21"/>',
  write: '<path d="M12 20h9"/><path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4z"/>',
  read: '<path d="M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/>',
  list: '<path d="M8 6h13M8 12h13M8 18h13M3 6h.01M3 12h.01M3 18h.01"/>',
  run: '<path d="m4 17 6-6-6-6M12 19h8"/>',
  search: '<circle cx="11" cy="11" r="7"/><path d="m21 21-4.3-4.3"/>',
  note: '<path d="M6 3h12v18l-6-4-6 4z"/>',
  plan: '<path d="m4 7 2 2 3-3M4 16l2 2 3-3M13 8h8M13 17h8"/>',
  spawn: '<circle cx="9" cy="8" r="3.5"/><path d="M3 20c0-3.3 2.7-6 6-6s6 2.7 6 6M19 8v6M16 11h6"/>',
  assign: '<path d="m22 2-11 11M22 2l-7 20-4-9-9-4z"/>',
  retire: '<path d="M18 6 6 18M6 6l12 12"/>',
  done: '<circle cx="12" cy="12" r="9"/><path d="m8 12 3 3 5-6"/>',
  blocked: '<circle cx="12" cy="12" r="9"/><path d="m5.6 5.6 12.8 12.8"/>',
  alert: '<path d="M12 3 2 21h20z"/><path d="M12 10v5M12 18h.01"/>',
  finish: '<path d="M5 21V4M5 4h11l-2 4 2 4H5"/>',
  mode: '<path d="M17 2l4 4-4 4"/><path d="M3 11V9a3 3 0 0 1 3-3h15"/><path d="m7 22-4-4 4-4"/><path d="M21 13v2a3 3 0 0 1-3 3H3"/>',
  msg: '<path d="M21 12a8 8 0 0 1-11.7 7L3 21l2-5.3A8 8 0 1 1 21 12z"/>',
  file: '<path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z"/><path d="M14 3v5h5"/>',
  user: '<circle cx="12" cy="8" r="4"/><path d="M4 21c0-4.4 3.6-8 8-8s8 3.6 8 8"/>',
  recover: '<path d="M21 12a9 9 0 1 1-3-6.7"/><path d="M21 4v5h-5"/>',
  lock: '<rect x="4" y="11" width="16" height="10" rx="2"/><path d="M8 11V7a4 4 0 0 1 8 0v4"/>'
};
function agIcon(kind) { return '<svg class="ic" viewBox="0 0 24 24" aria-hidden="true">' + (AG_PATHS[kind] || AG_PATHS.note) + '</svg>' }
function agEl(tag, cls, text) { const el = document.createElement(tag); if (cls) el.className = cls; if (text !== undefined && text !== null) el.textContent = text; return el }
function agHue(name) { if (name === 'lead') return 150; let h = 7; for (const c of String(name)) h = (h * 33 + c.charCodeAt(0)) % 360; return h }
function agTint(el, name) { el.style.setProperty('--h', String(agHue(name))) }
function agNow() { const a = state.agent; return Date.now() / 1000 + (a ? a.skew : 0) }
function agClock(ts) { return new Date(ts * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' }) }
function agDur(sec) { sec = Math.max(0, Math.round(sec)); const h = Math.floor(sec / 3600), m = Math.floor(sec % 3600 / 60), s = sec % 60; return h ? h + 'h ' + m + 'm' : m ? m + 'm ' + String(s).padStart(2, '0') + 's' : s + 's' }
function agAgo(ts) { if (!ts) return ''; const d = agNow() - ts; return d < 5 ? 'just now' : d < 90 ? Math.round(d) + 's ago' : d < 5400 ? Math.round(d / 60) + 'm ago' : Math.round(d / 3600) + 'h ago' }
function agSize(n) { n = Number(n) || 0; return n < 1024 ? n + ' B' : n < 1048576 ? (n / 1024).toFixed(1) + ' KB' : (n / 1048576).toFixed(1) + ' MB' }
const AG_STATUS = { queued: 'Queued', working: 'Working', orchestrating: 'Coordinating', watching: 'Monitoring', idle: 'Idle', done: 'Done', blocked: 'Stuck', waiting: 'Needs approval', retrying: 'Retrying', retired: 'Retired', stopped: 'Stopped', finished: 'Finished' };
const AG_ACTIVE = ['working', 'waiting', 'retrying'];

/* ---------- state ---------- */
const AG_TABS = ['team', 'messages', 'files', 'terminal'];
function agentNewState(old) {
  return {
    seq: -1, epoch: '', exists: false, running: false, finished: false, finishSummary: '', continuous: false, prefSet: false, idlePaused: false,
    goal: '', plan: '', decision: null, showActions: false, startedAt: 0, skew: 0, agents: new Map(), entries: new Map(), cards: new Map(), timeline: [], timelineIds: new Set(), msgs: [], files: new Map(), terminals: new Map(),
    approvals: new Map(), cooldown: 0, reason: '', busyPoll: false, selected: '', tab: old && AG_TABS.includes(old.tab) ? old.tab : 'team', goalOpen: false, open: false,
    thoughtOpen: new Set(), taskOpen: new Set(), cardOpen: new Set(), dirty: {}, raf: 0, feedQueue: [], cdNode: null, liveNode: null, liveItems: new Map(), liveSeen: new Set(), liveStart: 0
  }
}
function agentReset() {
  if (state.agentTimer) { clearInterval(state.agentTimer); state.agentTimer = null }
  if (state.agentTick) { clearInterval(state.agentTick); state.agentTick = null }
  const old = state.agent; if (old && old.raf) cancelAnimationFrame(old.raf);
  state.agent = agentNewState(old); state.agentSeen = new Set();
  ['adRoster', 'adBanners', 'adFeed', 'adChips', 'adFiles', 'adTerminal', 'adWhy'].forEach(id => { const el = $(id); if (el) el.replaceChildren() });
  agentSetTab(state.agent.tab); agentSyncPanel(); agentDirty('head', 'banners', 'roster', 'chips', 'feed', 'files', 'strip');
}
function agentSelect(name) { const a = state.agent; a.selected = name; a.dirty.feedFull = true; agentDirty('chips', 'feed') }
function agentDirty() { const a = state.agent; if (!a) return; for (const part of arguments) a.dirty[part] = true; if (!a.raf) a.raf = requestAnimationFrame(agentRender) }

/* ---------- mode + visibility ---------- */
function agentVisible() { const a = state.agent; return !!(a && a.exists && (state.mode === 'agent' || a.running)) }
function agentSyncPanel() {
  const a = state.agent, dock = $('agentDock'), main = $('main'); if (!a || !dock) return;
  const show = agentVisible(); dock.hidden = !show; main.classList.toggle('has-agents', show); main.classList.toggle('agents-open', show && a.open);
  $('agentStrip').hidden = !show;
}
function setMode(mode, silent) {
  state.mode = mode === 'agent' ? 'agent' : 'normal';
  try { localStorage.setItem('kurt_mode', state.mode) } catch (error) { }
  document.querySelectorAll('#modeToggle button').forEach(button => { const on = button.dataset.mode === state.mode; button.classList.toggle('on', on); button.setAttribute('aria-pressed', on ? 'true' : 'false') });
  $('prompt').placeholder = state.mode === 'agent' ? 'Give the lead a goal, or message it while the team works' : 'How can I help you today?';
  hint(); agentSyncPanel();
}

/* ---------- derived values ---------- */
function agentWorkers() { return [...state.agent.agents.values()].filter(x => !x.lead && x.status !== 'retired') }
function agentCounts() {
  const w = agentWorkers();
  return {
    done: w.filter(x => x.status === 'done' || x.status === 'finished').length, work: w.filter(x => AG_ACTIVE.includes(x.status)).length, block: w.filter(x => x.status === 'blocked').length,
    queued: w.filter(x => x.status === 'queued').length, idle: w.filter(x => ['idle', 'stopped'].includes(x.status)).length, total: w.length
  }
}
function agentOverall() {
  const a = state.agent, c = agentCounts();
  if (a.finished) return { tone: 'done', text: 'Finished · the lead completed the project' };
  if (!a.running) return { tone: 'off', text: a.exists ? 'Stopped' : 'Not running' };
  if (a.approvals.size) return { tone: 'warn', text: 'Waiting for your approval' };
  const wait = Math.ceil(a.cooldown - agNow());
  if (wait > 0) return { tone: 'warn', text: (a.reason === 'rate limit' ? 'Rate limited' : 'Model unreachable') + ' · retrying in ' + wait + 's' };
  if (a.idlePaused) return { tone: 'info', text: 'Paused · waiting for your message' };
  const parts = [];
  if (c.work) parts.push(c.work === 1 ? '1 agent working' : c.work + ' agents working in parallel');
  else if (c.block) parts.push(c.block + ' stuck, lead is fixing it');
  else if (c.queued) parts.push('Starting the next agents');
  else parts.push(a.continuous ? 'Running continuously' : 'Running');
  if (c.queued && c.work) parts.push(c.queued + ' queued');
  if (c.total) parts.push(c.done + ' of ' + c.total + ' done');
  if (a.startedAt) parts.push(agDur(agNow() - a.startedAt));
  return { tone: 'live', text: parts.join(' · ') };
}
function agentNowText(ag) {
  if (ag.status === 'queued') return { text: 'Waiting for ' + ((ag.needs || []).join(', ') || 'a teammate') + ' to finish', quiet: true };
  if (ag.status === 'blocked') return { text: 'Stuck: the lead is working on a fix', quiet: false };
  if (ag.status === 'done') return { text: ag.current || 'Finished: waiting for the lead', quiet: true };
  if (['idle', 'stopped', 'finished', 'retired'].includes(ag.status)) return { text: ag.current || ({ idle: 'Waiting for work', stopped: 'Stopped', finished: 'Finished', retired: 'Retired' })[ag.status], quiet: true };
  return { text: ag.current || 'Working…', quiet: false };
}
function agentIsActive(ag) { return AG_ACTIVE.includes(ag.status) || ag.status === 'orchestrating' }

/* ---------- render: header + banners ---------- */
function renderStatusLine() { const o = agentOverall(); $('adPulse').className = 'ad-pulse ' + o.tone; $('adStatus').textContent = o.text }
function renderWhy() {
  const a = state.agent, box = $('adWhy'), d = a.decision;
  if (!d || d.mode !== 'team' || !(d.agents || []).length) { box.hidden = true; box.replaceChildren(); return }
  box.hidden = false; box.replaceChildren();
  box.append(agEl('b', '', 'Why a team'), agEl('p', '', d.reason || 'The work splits into parts that can run at the same time.'));
  const row = agEl('div', 'ad-why-row');
  d.agents.forEach(x => { const chip = agEl('span', 'ad-why-chip'); agTint(chip, x.name); chip.append(agEl('i'), agEl('span', '', x.name), agEl('small', '', (x.needs && x.needs.length) ? 'after ' + x.needs.join(', ') : 'starts now')); row.appendChild(chip) });
  box.appendChild(row);
}
function renderHead() {
  const a = state.agent; renderStatusLine(); renderWhy(); $('agentStop').disabled = !a.running;
  const box = $('adContinuous'); if (box.checked !== a.continuous) box.checked = a.continuous;
  const help = a.continuous ? 'On: the team keeps improving the work until you press Stop.' : 'Off: the lead ends the run once the project is finished and verified.'; $('adModeHelp').textContent = help; $('adModeBox').title = help;
  const goal = $('adGoal'); goal.hidden = !a.goal; if (a.goal) { $('adGoalText').textContent = a.goal; goal.classList.toggle('open', a.goalOpen) }
  const c = agentCounts(), prog = $('adProgress'); prog.hidden = !c.total;
  if (c.total) {
    const bar = $('adBar'), segs = [['s-done', c.done], ['s-work', c.work], ['s-queue', c.queued], ['s-block', c.block], ['s-idle', c.idle]];
    bar.replaceChildren(); segs.forEach(([cls, n]) => { if (n) { const seg = agEl('i', cls); seg.style.flexGrow = String(n); seg.style.flexBasis = '0'; bar.appendChild(seg) } });
    const legend = $('adLegend'); legend.replaceChildren();
    [['l-done', c.done, 'done'], ['l-work', c.work, 'working'], ['l-queue', c.queued, 'queued'], ['l-block', c.block, 'stuck'], ['l-idle', c.idle, 'idle']].forEach(([cls, n, label]) => { if (n) legend.appendChild(agEl('span', cls, n + ' ' + label)) });
  }
}
function agentBanner(tone, title, body) { const box = agEl('div', 'ad-banner ' + tone); box.appendChild(agEl('b', '', title)); if (body) box.appendChild(agEl('p', '', body)); return box }
function agentLastAlert() { const a = state.agent; for (let i = a.timeline.length - 1; i >= 0; i--) { const it = a.timeline[i]; if (it.t === 'act' && it.d.kind === 'alert' && it.d.detail) return it.d } return null }
function renderBanners() {
  const a = state.agent, host = $('adBanners'); host.replaceChildren(); a.cdNode = null;
  a.approvals.forEach(approval => {
    const box = agEl('div', 'ad-banner warn'); box.appendChild(agEl('b', '', (approval.agent ? approval.agent + ': ' : '') + (approval.title || 'Approval needed')));
    const detail = approval.command || approval.detail || approval.path || ''; if (detail) box.appendChild(agEl('pre', '', detail));
    const row = agEl('div', 'row');
    const decide = async (approved, always) => { row.querySelectorAll('button').forEach(b => b.disabled = true); try { await api('/api/approval/respond', { chat_id: state.chatId, approval_id: approval.id, approved, always: !!always }); if (always) { state.settings.always_allow = true; syncAlwaysAllow(); hint() } } catch (error) { toast(error.message) } };
    [['Approve', () => decide(true, false)], ['Always allow', () => decide(true, true)], ['Decline', () => decide(false, false)]].forEach(([label, fn]) => { const b = agEl('button', 'ad-btn small' + (label === 'Approve' ? ' primary' : ''), label); b.type = 'button'; b.onclick = fn; row.appendChild(b) });
    box.appendChild(row); host.appendChild(box);
  });
  if (a.running && a.cooldown - agNow() > 0) {
    const box = agentBanner('warn', 'The model could not be reached (' + (a.reason || 'error') + ')', ''); const p = agEl('p', ''); box.appendChild(p); a.cdNode = p; p.textContent = 'All agents pause and retry automatically.';
    const last = agentLastAlert(); if (last && last.detail) box.appendChild(agEl('pre', '', String(last.detail).slice(0, 400)));
    host.appendChild(box);
  }
  if (a.running && a.idlePaused) host.appendChild(agentBanner('info', 'The team is idle', 'The lead has neither finished nor given anyone new work. Tell it what to do next, or turn on Run continuously.'));
  if (a.finished) host.appendChild(agentBanner('ok', 'Project finished', 'The lead verified the goal is met and the team stopped on its own. Send a message to start another round.'));
  else if (a.exists && !a.running) host.appendChild(agentBanner('off', 'Stopped', 'Send a message in Agent mode to resume the team where it left off.'));
}

/* ---------- render: agents ---------- */
function agentCard(name) {
  const a = state.agent; let c = a.cards.get(name); if (c) return c;
  const root = agEl('article', 'ac'); agTint(root, name);
  const head = agEl('button', 'ac-head'), av = agEl('span', 'ac-av'), id = agEl('div', 'ac-id'), nm = agEl('span', 'ac-name'), role = agEl('span', 'ac-role'), pill = agEl('span', 'ac-pill'), chev = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  head.type = 'button'; chev.setAttribute('class', 'ic ac-chev'); chev.setAttribute('aria-hidden', 'true'); chev.innerHTML = '<use href="#i-chev"/>';
  id.append(nm, role); head.append(av, id, pill, chev);
  head.onclick = () => { const open = !a.cardOpen.has(name); if (open) a.cardOpen.add(name); else a.cardOpen.delete(name); root.classList.toggle('open', open); head.setAttribute('aria-expanded', String(open)) };
  const now = agEl('div', 'ac-now'), nowText = agEl('span'); now.append(agEl('i'), nowText);
  const alert = agEl('div', 'ac-alert'), alertP = agEl('p'); alert.append(agEl('b', '', 'Stuck. The lead is working on a fix.'), alertP); alert.hidden = true;
  const taskSec = agEl('div', 'ac-sec'), task = agEl('p', 'ac-task'); taskSec.append(agEl('h4', '', 'Assignment from the lead'), task);
  task.onclick = () => { if (a.taskOpen.has(name)) a.taskOpen.delete(name); else a.taskOpen.add(name); task.classList.toggle('open', a.taskOpen.has(name)) };
  const planSec = agEl('div', 'ac-sec'), planBox = agEl('div', 'ac-planbox'); planSec.append(agEl('h4', '', 'Plan (only the lead sees it)'), planBox);
  const memSec = agEl('div', 'ac-sec ac-mem'), memH = agEl('h4'), memWho = agEl('small');
  memH.innerHTML = agIcon('lock'); memH.append(agEl('span', '', 'Private memory'), memWho);
  const memNotes = agEl('div'), memTalk = agEl('div', 'mem-row'), memFiles = agEl('div', 'mem-row');
  memSec.append(memH, agEl('div', 'mem-lbl', 'NOTES'), memNotes, agEl('div', 'mem-lbl', 'HAS CHATTED WITH'), memTalk, agEl('div', 'mem-lbl', 'FILES IT TOUCHED'), memFiles);
  const hint = agEl('div', 'ac-hint', 'The lead thinks and replies in the chat on the left. Its actions are listed below.'); hint.hidden = true;
  const thSec = agEl('div', 'ac-sec'), th = agEl('div', 'th'), thHead = agEl('button', 'th-head'), thLabel = agEl('span', 'th-label'), thTime = agEl('time', 'th-time'), thText = agEl('pre', 'th-text');
  thHead.type = 'button'; thHead.append(agEl('span', 'th-dot'), thLabel, agEl('span', 'th-grow'), thTime, agEl('span', 'th-chev', '›'));
  const thMore = agEl('details', 'th-more'), thSum = agEl('summary'), thList = agEl('div', 'th-list'); thMore.append(thSum, thList);
  th.append(thHead, thText, thMore); thSec.append(agEl('h4', '', 'Thinking'), th);
  thHead.onclick = () => { if (a.thoughtOpen.has(name)) a.thoughtOpen.delete(name); else a.thoughtOpen.add(name); agentDirty('roster') };
  const saySec = agEl('div', 'ac-sec'), say = agEl('div', 'ac-say'); saySec.append(agEl('h4', '', 'Latest message'), say);
  const repSec = agEl('div', 'ac-sec'), repH = agEl('h4', '', 'Report'), rep = agEl('p', 'ac-report'); repSec.append(repH, rep);
  const stepSec = agEl('div', 'ac-sec'), steps = agEl('ul', 'ac-steps'); stepSec.append(agEl('h4', '', 'Recent steps'), steps);
  const foot = agEl('div', 'ac-foot'), btn = agEl('button', 'ad-btn small', 'See its messages'); btn.type = 'button'; btn.onclick = () => { agentSelect(name); agentSetTab('messages') }; foot.appendChild(btn);
  const detail = agEl('div', 'ac-detail'); detail.append(taskSec, planSec, memSec, hint, thSec, saySec, repSec, stepSec, foot);
  root.append(head, now, alert, detail);
  c = { root, av, nm, role, pill, now, nowText, alert, alertP, taskSec, task, planSec, planBox, memSec, memWho, memNotes, memTalk, memFiles, hint, thSec, th, thLabel, thTime, thText, thMore, thSum, thList, saySec, say, repSec, repH, rep, stepSec, steps };
  a.cards.set(name, c); return c;
}
function agentFillThought(c, ag) {
  const a = state.agent;
  if (ag.lead) { c.thSec.hidden = true; c.hint.hidden = false; return }
  c.hint.hidden = true; c.thSec.hidden = false;
  const all = [...(a.entries.get(ag.name) || new Map()).values()].filter(e => e.kind === 'thinking' && e.text && e.text.trim());
  const last = all[all.length - 1], open = a.thoughtOpen.has(ag.name);
  c.th.classList.toggle('open', open);
  if (!last) { c.th.classList.remove('live'); c.thLabel.textContent = agentIsActive(ag) ? 'Waiting for the model…' : 'No thoughts yet'; c.thTime.textContent = ''; c.thTime.dataset.ts = ''; c.thText.hidden = true; c.thMore.hidden = true; return }
  const live = !last.done && agentIsActive(ag);
  c.th.classList.toggle('live', live); c.thLabel.textContent = live ? 'Thinking…' : 'Last thought';
  c.thTime.dataset.ts = String(last.ts); c.thTime.dataset.live = live ? '1' : ''; c.thTime.textContent = live ? agDur(agNow() - last.ts) : agAgo(last.ts);
  c.thText.hidden = false;
  const shown = String(last.text).trim();
  if (c.thText.__v !== shown) { c.thText.textContent = shown; c.thText.__v = shown; c.thText.scrollTop = c.thText.scrollHeight }
  const earlier = all.slice(0, -1).slice(-5).reverse(); c.thMore.hidden = !earlier.length;
  const sig = earlier.map(e => e.id).join(',');
  if (c.thMore.__sig !== sig) { c.thMore.__sig = sig; c.thSum.textContent = 'Earlier thoughts (' + earlier.length + ')'; c.thList.replaceChildren(); earlier.forEach(e => { const p = agEl('p', 'th-old', String(e.text).trim()); p.onclick = () => p.classList.toggle('open'); c.thList.appendChild(p) }) }
}
function agentFillMemory(c, ag) {
  const notes = (ag.notes || []).slice(0, 8), peers = ag.peers || [], files = (ag.files || []).slice(-8);
  const sig = JSON.stringify([notes.map(n => [n.key, n.ts]), peers, files, ag.name]);
  if (c.memSec.__sig === sig) return; c.memSec.__sig = sig;
  c.memWho.textContent = 'only ' + (ag.lead ? 'the lead' : ag.name) + ' sees this';
  c.memNotes.replaceChildren();
  if (!notes.length) c.memNotes.appendChild(agEl('div', 'mem-empty', 'Nothing saved yet.'));
  notes.forEach(n => { const row = agEl('div', 'mem-note'); row.append(agEl('b', '', n.key), agEl('span', '', n.value)); c.memNotes.appendChild(row) });
  c.memTalk.replaceChildren();
  if (!peers.length) c.memTalk.appendChild(agEl('div', 'mem-empty', 'Nobody yet.'));
  peers.forEach(name => { const chip = agEl('span', 'mem-chip'); agTint(chip, name); chip.append(agEl('i'), document.createTextNode(name === 'lead' ? 'Lead' : name)); c.memTalk.appendChild(chip) });
  c.memFiles.replaceChildren();
  if (!files.length) c.memFiles.appendChild(agEl('div', 'mem-empty', 'None yet.'));
  files.forEach(f => c.memFiles.appendChild(agEl('span', 'mem-chip file', f)));
}
function agentFillCard(c, ag) {
  const a = state.agent, active = agentIsActive(ag);
  const open = a.cardOpen.has(ag.name);
  c.root.className = 'ac st-' + ag.status + (active ? ' active' : '') + (open ? ' open' : '');
  c.root.firstChild.setAttribute('aria-expanded', String(open));
  c.av.textContent = ag.lead ? 'L' : String(ag.name || '?').charAt(0);
  c.nm.textContent = ag.lead ? 'Lead' : ag.name;
  const bits = [ag.lead ? 'Plans, assigns and verifies' : (ag.role || '')]; if (ag.turns) bits.push(ag.turns + (ag.turns === 1 ? ' step' : ' steps'));
  c.role.textContent = bits.filter(Boolean).join(' · '); c.role.title = c.role.textContent;
  c.pill.textContent = AG_STATUS[ag.status] || ag.status;
  const nt = agentNowText(ag); c.nowText.textContent = nt.text; c.now.title = nt.text; c.now.className = 'ac-now' + (nt.quiet ? ' quiet' : '');
  const blocked = ag.status === 'blocked'; c.alert.hidden = !blocked;
  if (blocked) { c.alertP.textContent = (ag.blocked || 'No reason was given.') + (ag.recoveries ? '\nAutomatic restarts used: ' + ag.recoveries : '') }
  c.taskSec.hidden = ag.lead || !ag.task; c.task.textContent = ag.task || ''; c.task.title = ag.task || ''; c.task.classList.toggle('open', a.taskOpen.has(ag.name));
  c.planSec.hidden = !ag.lead || !a.plan;
  if (ag.lead && a.plan && c.planBox.__v !== a.plan) { c.planBox.__v = a.plan; c.planBox.replaceChildren(agentPlanList(agentPlanItems(a.plan))) }
  agentFillMemory(c, ag);
  agentFillThought(c, ag);
  const outs = [...(a.entries.get(ag.name) || new Map()).values()].filter(e => e.kind === 'output' && e.text && e.text.trim());
  const out = outs.length ? String(outs[outs.length - 1].text).trim() : '';
  c.saySec.hidden = ag.lead || !out; if (out && !ag.lead) c.say.textContent = out.slice(-900);
  const summary = ag.summary && !String(ag.summary).startsWith('BLOCKED') ? ag.summary : '';
  c.repSec.hidden = !summary;
  if (summary) { c.repH.textContent = ag.lead ? 'Latest' : 'Report'; c.rep.replaceChildren(); if (ag.result) c.rep.appendChild(agEl('span', 'ag-res ' + ag.result, ag.result)); c.rep.appendChild(document.createTextNode(summary)) }
  const steps = a.timeline.filter(i => i.t === 'act' && i.d.agent === ag.name && !['alert'].includes(i.d.kind)).slice(-5);
  c.stepSec.hidden = !steps.length;
  const sig = steps.map(i => i.d.id + (i.d.ok === false ? '!' : '')).join(',');
  if (c.steps.__sig !== sig) {
    c.steps.__sig = sig; c.steps.replaceChildren();
    steps.forEach(i => { const li = agEl('li', 'ac-step k-' + i.d.kind + (i.d.ok === false ? ' bad' : '')), ic = agEl('span', 'ad-ic'), t = agEl('span', 't', i.d.text || ''); ic.innerHTML = agIcon(i.d.kind); t.title = i.d.text || ''; li.append(ic, t, agEl('time', '', agClock(i.d.ts))); c.steps.appendChild(li) })
  }
}
function renderRoster() {
  const a = state.agent, host = $('adRoster');
  const list = [...a.agents.values()].filter(x => x.status !== 'retired').sort((x, y) => (y.lead ? 1 : 0) - (x.lead ? 1 : 0));
  const keep = new Set(list.map(x => x.name));
  a.cards.forEach((c, name) => { if (!keep.has(name)) { c.root.remove(); a.cards.delete(name) } });
  $('adNAgents').textContent = String(list.filter(x => !x.lead).length); $('adAgentsEmpty').hidden = list.length > 0;
  list.forEach((ag, index) => { const c = agentCard(ag.name); agentFillCard(c, ag); if (host.children[index] !== c.root) host.insertBefore(c.root, host.children[index] || null) });
}

/* ---------- render: timeline ---------- */
function agentItemVisible(item) { const a = state.agent, sel = a.selected; if (item.t === 'act' && !a.showActions) return false; if (!sel) return true; return item.t === 'act' ? item.d.agent === sel : (item.d.from === sel || item.d.to === sel || item.d.to === 'all') }
function agentActivityNode(item) {
  const d = item.d, node = agEl('div', 'ad-item k-' + d.kind + (d.ok === false ? ' bad' : '')), ic = agEl('span', 'ad-ic'), text = agEl('div', 'ad-text'), time = agEl('time', 'ad-time', agClock(d.ts));
  agTint(node, d.agent); ic.innerHTML = agIcon(d.kind);
  if (d.agent && d.agent !== 'system') { text.appendChild(agEl('span', 'ad-who', d.agent === 'lead' ? 'Lead' : d.agent)); text.appendChild(document.createTextNode(' ')) }
  text.appendChild(document.createTextNode(d.text || ''));
  node.append(ic, text, time);
  if (d.detail) { node.classList.add('has-detail'); node.appendChild(agEl('pre', 'ad-detail', d.detail)); node.onclick = () => node.classList.toggle('open') }
  return node;
}
function agentMessageNode(d) {
  const node = agEl('div', 'ad-item k-msg from-' + (d.from === 'user' ? 'user' : 'agent')), ic = agEl('span', 'ad-ic'), text = agEl('div', 'ad-text'), time = agEl('time', 'ad-time', agClock(d.ts));
  agTint(node, d.from); ic.innerHTML = agIcon(d.from === 'user' ? 'user' : 'msg');
  text.append(agEl('span', 'ad-who', d.from === 'lead' ? 'Lead' : d.from), agEl('span', 'ad-to', ' → ' + (d.to === 'lead' ? 'Lead' : d.to === 'all' ? 'everyone' : d.to)), agEl('div', 'ad-msgtext', d.text || ''));
  node.append(ic, text, time); node.classList.add('has-detail'); node.onclick = () => node.classList.toggle('open');
  return node;
}
function agentNear(el) { return el.scrollHeight - el.scrollTop - el.clientHeight < 90 }
function renderChips() {
  const a = state.agent, host = $('adChips'); host.replaceChildren();
  const names = [...a.agents.values()].filter(x => x.status !== 'retired').sort((x, y) => (y.lead ? 1 : 0) - (x.lead ? 1 : 0));
  if (a.selected && !a.agents.has(a.selected)) a.selected = '';
  const make = (label, value, tint) => { const b = agEl('button', 'ad-chip' + (a.selected === value ? ' on' : '')); b.type = 'button'; if (tint) { agTint(b, tint); b.appendChild(agEl('i')) } b.appendChild(document.createTextNode(label)); b.onclick = () => agentSelect(value); host.appendChild(b) };
  make('All', ''); names.forEach(ag => make(ag.lead ? 'Lead' : ag.name, ag.name, ag.name));
}
function renderFeed(full) {
  const a = state.agent, feed = $('adFeed'), body = $('adBody');
  const visible = a.tab === 'messages', near = agentNear(body) || full;
  const make = item => item.t === 'act' ? agentActivityNode(item) : agentMessageNode(item.d);
  if (full) {
    feed.replaceChildren(); a.feedQueue = [];
    const items = a.timeline.filter(agentItemVisible).slice(-300);
    if (!items.length) { const empty = agEl('div', 'ad-empty'); empty.append(agEl('b', '', a.selected ? 'No messages for ' + a.selected + ' yet' : 'No messages yet'), agEl('span', '', a.exists ? 'When agents ask each other for something or hand over a result, it shows up here.' : 'Send a request in Agent mode to start.')); feed.appendChild(empty) }
    else items.forEach(item => feed.appendChild(make(item)));
  } else {
    const fresh = a.feedQueue.splice(0).filter(agentItemVisible);
    if (fresh.length) { const empty = feed.querySelector('.ad-empty'); if (empty) empty.remove(); fresh.forEach(item => feed.appendChild(make(item))); while (feed.children.length > 400) feed.firstElementChild.remove() }
  }
  if (visible) { if (near) body.scrollTop = body.scrollHeight; $('adJump').classList.toggle('show', !near && !full) }
}

/* ---------- render: plan, files, strip ---------- */
function agentPlanItems(plan) {
  return String(plan || '').split('\n').map(x => x.trimEnd()).filter(x => x.trim()).map(line => {
    const m = line.match(/^\s*(?:[-*]|\d+[.)])\s*(?:\[( |x|X)\]\s*)?(.*)$/); const text = (m ? m[2] : line).trim();
    const done = !!(m && m[1] && m[1].toLowerCase() === 'x') || /\((?:done|complete|completed|finished)\)|\bstatus:\s*(?:done|complete)/i.test(text);
    return { text, done };
  });
}
function agentPlanList(items) { const ul = agEl('ul', 'ad-plan'); items.forEach(it => { const li = agEl('li', it.done ? 'done' : ''), box = agEl('i', '', '\u2713'); li.append(box, agEl('span', '', it.text)); ul.appendChild(li) }); return ul }
function renderFiles() {
  const a = state.agent, host = $('adFiles'); host.replaceChildren();
  const rows = [...a.files.values()].sort((x, y) => y.ts - x.ts), outputs = rows.filter(x => x.output), source = outputs.length ? outputs : rows, shown = source.slice(0, 24);
  $('adNFiles').textContent = String(shown.length);
  if (!rows.length) { const empty = agEl('div', 'ad-empty'); empty.append(agEl('b', '', 'No files written yet'), agEl('span', '', 'Files the team creates show up here.')); host.appendChild(empty); return }
  shown.forEach(f => {
    const r = agEl('div', 'ad-file' + (f.output ? ' openable' : '')), ic = agEl('span', 'ad-ic'), main = agEl('div'), rawPath = String(f.path || ''), shownPath = rawPath.startsWith('./') ? rawPath : './' + rawPath.replace(/^\/+/, ''), name = agEl('strong', '', shownPath); name.title = rawPath; ic.innerHTML = agIcon(f.output ? 'image' : 'file'); agTint(r, f.by);
    const sub = agEl('small', ''); sub.append(agEl('span', 'ad-who', f.output ? 'Final result' : (f.by === 'lead' ? 'Lead' : (f.by || 'team'))), document.createTextNode(' · ' + agClock(f.ts))); main.append(name, sub); r.append(ic, main, agEl('span', 'sz', agSize(f.size))); if (f.output) { r.title = 'Open generated result'; r.onclick = () => openWorkspaceFile(rawPath, f.area || 'work').catch(error => toast(error.message)) } host.appendChild(r)
  });
  const noteText = outputs.length && outputs.length < rows.length ? shown.length + ' results · intermediate files hidden' : source.length > shown.length ? 'Showing the latest ' + shown.length + ' of ' + source.length + ' ' + (outputs.length ? 'results' : 'files') : '';
  if (noteText) host.appendChild(agEl('div', 'ad-files-note', noteText))
}
function renderAgentTerminals() {
  const a = state.agent, host = $('adTerminal'); host.replaceChildren(); const rows = [...a.terminals.values()].sort((x, y) => (y.ts || 0) - (x.ts || 0));
  if (!rows.length) { host.appendChild(agEl('div', 'ad-empty', 'Terminal output appears here while commands run.')); return }
  rows.forEach(item => { const card = agEl('section', 'ad-term-card'), head = agEl('div', 'ad-term-head'), command = agEl('strong', '', item.command || 'Terminal'), status = agEl('span', 'ad-term-state' + (item.live ? ' live' : item.ok === false ? ' fail' : ''), item.live ? 'Running' : (item.returncode === undefined ? 'Finished' : ('Exit ' + item.returncode))); head.append(command, status); const pre = agEl('pre', 'ad-term-code', item.output || '(Waiting for output…)'); card.append(head, pre); host.appendChild(card) });
  const last = host.lastElementChild?.querySelector('.ad-term-code'); if (last && a.tab === 'terminal') last.scrollTop = last.scrollHeight;
}
function agentTerminalEvent(event) {
  const a = state.agent; let item = a.terminals.get(event.id) || { id: event.id, command: event.command || 'Terminal command', output: '', ts: event.ts || Date.now() / 1000, live: true };
  if (event.action === 'start') { item.command = event.command || item.command; item.output = '$ ' + item.command + '\n'; item.live = true; item.ts = event.ts || Date.now() / 1000; a.open = true; agentSetTab('terminal'); agentSyncPanel() }
  else if (event.action === 'chunk') { if (event.reset) item.output = String(event.text || ''); else item.output += String(event.text || ''); if (item.output.length > 24000) item.output = item.output.slice(-24000) }
  else if (event.action === 'done') { item.live = false; item.returncode = Number(event.returncode); item.ok = !!event.ok; item.elapsed = event.elapsed; item.output += '\n[Exit ' + item.returncode + ' · ' + (item.elapsed ?? '?') + 's]'; }
  a.terminals.set(event.id, item); agentDirty('terminal');
}

function renderStrip() {
  const a = state.agent, strip = $('agentStrip'); if (!a || !agentVisible()) return;
  const dots = $('agentStripDots'); dots.replaceChildren();
  [...a.agents.values()].filter(x => x.status !== 'retired').slice(0, 5).forEach(ag => { const dot = agEl('i', agentIsActive(ag) ? 'working' : ''); agTint(dot, ag.name); dots.appendChild(dot) });
  const o = agentOverall(), c = agentCounts(), t = $('agentStripText'); t.replaceChildren();
  t.appendChild(agEl('b', '', a.approvals.size ? 'Approval needed' : o.tone === 'done' ? 'Finished' : a.running ? 'Team working' : 'Team stopped'));
  const bits = []; if (c.total) { bits.push(c.done + '/' + c.total + ' done'); if (c.work) bits.push(c.work + ' working'); if (c.queued) bits.push(c.queued + ' queued'); if (c.block) bits.push(c.block + ' stuck') }
  if (bits.length) t.appendChild(agEl('em', '', ' · ' + bits.join(' · ')));
  strip.classList.toggle('attn', a.approvals.size > 0 || c.block > 0);
}
function agentSetTab(tab) {
  const a = state.agent; if (tab === 'agents') tab = 'team'; if (tab === 'timeline') tab = 'messages'; if (!AG_TABS.includes(tab)) tab = 'team'; a.tab = tab;
  document.querySelectorAll('#adTabs button').forEach(b => { const on = b.dataset.tab === tab; b.classList.toggle('on', on); b.setAttribute('aria-selected', on ? 'true' : 'false') });
  $('adPaneTeam').hidden = tab !== 'team'; $('adPaneMessages').hidden = tab !== 'messages'; $('adPaneFiles').hidden = tab !== 'files'; $('adPaneTerminal').hidden = tab !== 'terminal';
  const body = $('adBody'); if (tab === 'messages' || tab === 'terminal') requestAnimationFrame(() => { body.scrollTop = body.scrollHeight }); else body.scrollTop = 0;
}
function agentRender() {
  const a = state.agent; if (!a) return; a.raf = 0; const d = a.dirty; a.dirty = {};
  agentSyncPanel();
  if (d.head) renderHead(); if (d.banners) renderBanners(); if (d.roster || d.plan) renderRoster(); if (d.chips) renderChips();
  if (d.feed) renderFeed(!!d.feedFull); if (d.files) renderFiles(); if (d.terminal) renderAgentTerminals(); if (d.strip) renderStrip();
}
function agentTickRender() {
  const a = state.agent; if (!a || !a.exists) return;
  renderStatusLine();
  if (a.cdNode) { const left = Math.ceil(a.cooldown - agNow()); if (left > 0) a.cdNode.textContent = 'All agents pause and retry automatically in ' + left + 's.'; else agentDirty('banners') }
  document.querySelectorAll('#adRoster .th-time').forEach(el => { const ts = Number(el.dataset.ts); if (!ts) return; el.textContent = el.dataset.live ? agDur(agNow() - ts) : agAgo(ts) });
}

/* ---------- left chat: the lead thinks and replies in the conversation ---------- */
function agentLiveNode() {
  const a = state.agent; if (a.liveNode && a.liveNode.isConnected) return a.liveNode;
  if ($('main').classList.contains('empty')) { setEmpty(false); $('messages').replaceChildren() }
  const node = renderMessage('assistant', '', [], {});
  node.classList.add('from-agent', 'lead-only', 'live'); node.__worklog = [];
  a.liveNode = node; a.liveItems = new Map(); a.liveSeen = new Set(); a.liveStart = Date.now() / 1000;
  const status = node.querySelector('.assistant-status'); if (status) status.textContent = 'Working…';
  follow = true; scrollEnd(true); return node;
}
function agentLiveLabel() {
  const a = state.agent, node = a.liveNode; if (!node || !node.isConnected) return;
  const thinking = [...a.liveItems.values()].some(i => i.kind === 'thinking' && !i.done);
  const lead = a.agents.get('lead'), label = node.querySelector('.think-label');
  if (label) label.textContent = thinking ? 'Thinking…' : ((lead && lead.current) || 'Working…');
}
function agentLiveRefresh(node) {
  setThink(node, node.__worklog);
  const status = node.querySelector('.assistant-status'); if (status) status.textContent = node.__worklog.length ? '' : 'Working…';
  agentLiveLabel();
}
function agentLiveThought(entry) {
  const a = state.agent, node = agentLiveNode(); let item = a.liveItems.get(entry.id);
  if (!item) { item = { kind: 'thinking', text: 'Thinking', ok: null, detail: '', done: false }; a.liveItems.set(entry.id, item); node.__worklog.push(item) }
  item.detail = String(entry.text || ''); item.done = !!entry.done; agentLiveRefresh(node);
}
function agentLiveSay(entry) {
  const a = state.agent; if (a.liveItems.has(entry.id)) return;
  const node = agentLiveNode(), item = { text: String(entry.text || '').trim().slice(0, 500), ok: null, say: true };
  a.liveItems.set(entry.id, item); node.__worklog.push(item); agentLiveRefresh(node);
}
function agentLiveStep(d) {
  const a = state.agent; if (!d || d.agent !== 'lead' || !['run', 'read', 'write', 'list', 'search', 'alert'].includes(d.kind)) return;
  if (!a.running || a.liveSeen.has(d.id)) return;
  const node = agentLiveNode(); a.liveSeen.add(d.id);
  node.__worklog.push({ text: d.text || '', detail: d.detail || '', ok: d.kind === 'alert' ? false : d.ok }); agentLiveRefresh(node);
}
function agentLiveFromEntry(entry) {
  const a = state.agent; if (!a.running || !entry) return;
  if (entry.kind === 'thinking' && entry.text && entry.text.trim()) agentLiveThought(entry);
  else if (entry.kind === 'output' && entry.done && entry.text && entry.text.trim()) agentLiveSay(entry);
}
function agentLiveEnd() {
  const a = state.agent, node = a && a.liveNode; if (!node) return;
  a.liveNode = null; a.liveItems = new Map(); node.classList.remove('live');
  if (!node.__worklog.length && !node.dataset.raw) { node.remove(); return }
  setThink(node, node.__worklog); setThinkLabel(node, false, Date.now() / 1000 - a.liveStart);
  const status = node.querySelector('.assistant-status'); if (status) status.textContent = '';
  collapseThink(node);
}
function agentLiveFinish(message) {
  const a = state.agent, node = a.liveNode && a.liveNode.isConnected ? a.liveNode : null;
  if (!node) {
    if ($('main').classList.contains('empty')) { setEmpty(false); $('messages').replaceChildren() }
    const fresh = renderMessage('assistant', message.content, [], { worklog: message.worklog || [], reasoning: message.reasoning || '', thinkingSeconds: message.thinking_seconds || 0, model: message.model || null, stats: message.stats || null });
    fresh.classList.add('from-agent', 'lead-only'); follow = true; scrollEnd(true); return;
  }
  const safe = stripUnsupportedActions(message.content);
  const flat = s => String(s || '').replace(/\s+/g, ' ').trim().toLowerCase();
  node.__worklog = node.__worklog.filter(item => !(item.say && item.text && (flat(safe).includes(flat(item.text).slice(0, 80)) || flat(item.text).includes(flat(safe).slice(0, 80)))));
  node.dataset.raw = safe;
  const content = node.querySelector('.content'); content.innerHTML = renderMarkdown(safe); typesetMath(content); bindFileLinks(content); bindCopy(node);
  setResponseMeta(node, message.stats || null, message.model || null);
  node.classList.remove('live');
  const seconds = message.thinking_seconds || (Date.now() / 1000 - a.liveStart);
  setThink(node, node.__worklog); setThinkLabel(node, false, seconds);
  const status = node.querySelector('.assistant-status'); if (status) status.textContent = '';
  collapseThink(node);
  a.liveNode = null; a.liveItems = new Map(); follow = true; scrollEnd(true);
}
function agentSyncLive() {
  const a = state.agent; if (!a.running) return;
  const lead = a.entries.get('lead'); if (!lead) return;
  [...lead.values()].filter(e => e.kind === 'thinking' && !e.done && e.text && e.text.trim()).forEach(agentLiveThought);
}

/* ---------- data in ---------- */
function agentUpsertAgent(ag) {
  if (!ag || !ag.name) return; const a = state.agent, prev = a.agents.get(ag.name);
  const merged = Object.assign({}, prev || {}, ag); if (ag.entries === undefined && prev) merged.entries = prev.entries; a.agents.set(ag.name, merged);
  if (ag.status === 'retired' && a.selected === ag.name) a.selected = '';
  agentDirty('head', 'roster', 'strip'); if (!prev || prev.status !== ag.status) agentDirty('chips');
  if (ag.lead) agentLiveLabel();
}
function agentUpsertEntry(name, entry) {
  if (!entry || !entry.id) return; const a = state.agent; let map = a.entries.get(name); if (!map) { map = new Map(); a.entries.set(name, map) }
  map.set(entry.id, entry); while (map.size > 40) map.delete(map.keys().next().value);
  if (name !== 'lead') agentDirty('roster');
}
function agentAddActivity(d) {
  if (!d || !d.id) return; const a = state.agent; if (a.timelineIds.has('a' + d.id)) return; a.timelineIds.add('a' + d.id);
  const item = { t: 'act', ts: d.ts, d }; a.timeline.push(item); a.feedQueue.push(item);
  while (a.timeline.length > 600) { const old = a.timeline.shift(); a.timelineIds.delete((old.t === 'act' ? 'a' : 'm') + old.d.id) }
  if (d.kind === 'finish') { a.finished = true }
  if (d.kind === 'alert') agentDirty('banners');
  agentDirty('feed', 'roster');
}
function agentAddChannel(d) {
  if (!d || !d.id) return; const a = state.agent; if (a.timelineIds.has('m' + d.id)) return; a.timelineIds.add('m' + d.id);
  a.msgs.push(d); if (a.msgs.length > 400) a.msgs.shift();
  const item = { t: 'msg', ts: d.ts, d }; a.timeline.push(item); a.feedQueue.push(item);
  agentDirty('feed', 'strip');
}
function agentLabelMessage(node, message) {
  if (!node || !message || message.role !== 'assistant') return node;
  if (!message.agent && !message.agent_mode) return node;
  node.classList.add('from-agent');
  if (!message.agent || message.agent === 'lead') node.classList.add('lead-only');
  else { const label = node.querySelector('.assistant-heading>span'); if (label) label.textContent = message.agent }
  return node;
}
function agentRenderChat(message) {
  if (!message || !message.message_id || state.agentSeen.has(message.message_id)) return;
  state.agentSeen.add(message.message_id);
  if (message.role === 'assistant' && (!message.agent || message.agent === 'lead') && !message.quick) { agentLiveFinish(message); return }
  if ($('main').classList.contains('empty')) { setEmpty(false); $('messages').replaceChildren() }
  agentLabelMessage(renderMessage(message.role, message.content, [], { model: message.model || null, stats: message.stats || null, worklog: message.worklog || [], reasoning: message.reasoning || '', thinkingSeconds: message.thinking_seconds || 0 }), message); follow = true; scrollEnd(true);
}
function agentApplySnapshot(s) {
  const a = state.agent; a.exists = true; a.running = !!s.running; a.finished = !!s.finished; a.finishSummary = s.finish_summary || ''; a.continuous = !!s.continuous; a.idlePaused = !!s.idle_paused;
  a.goal = s.goal || ''; a.plan = s.plan || ''; a.decision = s.decision && s.decision.mode ? s.decision : null; a.startedAt = s.started_at || 0; if (s.now) a.skew = s.now - Date.now() / 1000;
  a.agents.clear(); a.entries.clear(); a.cards.forEach(card => card.root.remove()); a.cards.clear();
  (s.agents || []).forEach(ag => { a.agents.set(ag.name, ag); const map = new Map(); (ag.entries || []).forEach(e => map.set(e.id, e)); a.entries.set(ag.name, map) });
  a.timeline = []; a.timelineIds = new Set(); a.feedQueue = []; a.msgs = [];
  const items = []; (s.activity || []).forEach(d => items.push({ t: 'act', ts: d.ts, d })); (s.channel || []).forEach(d => items.push({ t: 'msg', ts: d.ts, d }));
  items.sort((x, y) => x.ts - y.ts).forEach(item => { a.timeline.push(item); a.timelineIds.add((item.t === 'act' ? 'a' : 'm') + item.d.id); if (item.t === 'msg') a.msgs.push(item.d) });
  a.files = new Map(); (s.files || []).forEach(f => a.files.set(f.path, f)); a.terminals = new Map(); (s.terminals || []).forEach(t => a.terminals.set(t.id, t));
  a.approvals = new Map(); (s.approvals || []).forEach(x => a.approvals.set(x.id, x));
  a.cooldown = s.cooldown_until || 0; a.reason = s.cooldown_reason || '';
  if (a.selected && !a.agents.has(a.selected)) a.selected = '';
  (s.chat || []).forEach(agentRenderChat);
  agentSyncLive();
  a.dirty.feedFull = true; agentDirty('head', 'banners', 'roster', 'chips', 'feed', 'files', 'terminal', 'strip');
}
function agentApplyEvent(event) {
  const a = state.agent; a.exists = true;
  switch (event.type) {
    case 'entry': agentUpsertEntry(event.agent, event.entry); if (event.agent === 'lead') agentLiveFromEntry(event.entry); break;
    case 'agent': agentUpsertAgent(event.agent); break;
    case 'activity': agentAddActivity(event.item); agentLiveStep(event.item); break;
    case 'channel': agentAddChannel(event.message); break;
    case 'note': { const ag = a.agents.get(event.agent); if (ag) { ag.notes = (ag.notes || []).filter(n => n.key !== event.key); ag.notes.unshift({ key: event.key, value: event.note.value, ts: event.note.ts }); agentDirty('roster') } break }
    case 'plan': a.plan = event.plan || ''; agentDirty('roster'); break;
    case 'decision': a.decision = event.decision && event.decision.mode ? event.decision : null; agentDirty('head'); break;
    case 'file': a.files.set(event.file.path, event.file); agentDirty('files'); if (event.file.output) openWorkspaceFile(event.file.path, event.file.area || 'work').catch(error => toast(error.message)); break;
    case 'terminal': agentTerminalEvent(event); break;
    case 'title': setTitle(event.title, $('chatMeta').textContent); refreshChats().catch(() => { }); break;
    case 'chat': agentRenderChat(event.message); break;
    case 'approval': a.approvals.set(event.approval.id, event.approval); agentDirty('banners', 'head', 'strip'); break;
    case 'approval_resolved': a.approvals.delete(event.id); agentDirty('banners', 'head', 'strip'); break;
    case 'mode': a.continuous = !!event.continuous; agentDirty('head'); break;
    case 'finished': a.finished = true; a.finishSummary = event.summary || ''; agentDirty('banners', 'head', 'strip'); break;
    case 'state':
      a.running = !!event.running; if (event.finished !== undefined) a.finished = !!event.finished; if (event.idle_paused !== undefined) a.idlePaused = !!event.idle_paused;
      if (event.cooldown_until !== undefined) { a.cooldown = event.cooldown_until; a.reason = event.cooldown_reason || '' }
      if (!a.running) agentLiveEnd();
      agentDirty('head', 'banners', 'roster', 'strip'); break;
  }
}
async function agentPoll() {
  const a = state.agent; if (!state.chatId || !a || a.busyPoll) return; a.busyPoll = true; const chatId = state.chatId;
  try {
    const d = await api('/api/agent/poll?chat_id=' + encodeURIComponent(chatId) + '&after=' + a.seq + '&epoch=' + encodeURIComponent(a.epoch));
    if (chatId !== state.chatId || a !== state.agent) return;
    if (d.now) a.skew = d.now - Date.now() / 1000;
    a.epoch = d.epoch || '';
    if (d.snapshot) { agentApplySnapshot(d.snapshot) } else if (d.snapshot === null) { a.exists = false }
    (d.events || []).forEach(agentApplyEvent);
    a.seq = d.seq || 0; a.running = !!d.running; if (!a.running) agentLiveEnd();
    if (d.finished !== undefined) a.finished = !!d.finished; if (d.continuous !== undefined && !d.snapshot) a.continuous = !!d.continuous; if (d.idle_paused !== undefined) a.idlePaused = !!d.idle_paused;
    if (d.cooldown_until !== undefined) { a.cooldown = d.cooldown_until || 0; a.reason = d.cooldown_reason || '' }
    agentDirty('head', 'strip'); agentSyncPanel();
    if (a.exists) ensureAgentTimer(); else if (state.agentTimer) { clearInterval(state.agentTimer); state.agentTimer = null }
  } catch (error) { } finally { a.busyPoll = false }
}
function ensureAgentTimer() {
  if (!state.chatId || !state.agent || !state.agent.exists) return;
  if (!state.agentTimer) state.agentTimer = setInterval(agentPoll, 1000);
  if (!state.agentTick) state.agentTick = setInterval(agentTickRender, 1000);
}
function agentOnChatLoaded(data) {
  (data.messages || []).forEach(message => { if (message.message_id) state.agentSeen.add(message.message_id) });
  if (data.agent_mode) setMode('agent', true); agentPoll();
}
async function sendAgent(text) {
  try {
    if (state.pendingUploads.length) { const uploaded = await attachFiles(); if (!uploaded) return }
    await ensureChat();
    const messageId = crypto.randomUUID ? crypto.randomUUID() : Date.now().toString(36) + Math.random().toString(36).slice(2);
    const route = $('topModel').value, a = state.agent;
    $('prompt').value = ''; autosize(); hint(); updateSend(); state.agentSeen.add(messageId);
    if ($('main').classList.contains('empty')) { setEmpty(false); $('messages').replaceChildren() }
    agentLiveEnd();
    const attachments = takeSentAttachments();
    renderMessage('user', text, null, { attachments }); follow = true; scrollEnd(true);
    const payload = { chat_id: state.chatId, text, route, message_id: messageId };
    if (a.prefSet) payload.continuous = a.continuous;
    let result;
    try { result = await api('/api/agent/send', payload) } catch (error) { $('prompt').value = text; autosize(); updateSend(); throw error }
    a.exists = true; a.prefSet = false; agentSyncPanel(); ensureAgentTimer(); await agentPoll(); refreshChats().catch(() => { });
    if (result && result.started) { a.open = true; agentSyncPanel() }
  } catch (error) { toast(error.message) }
}

/* ---------- wiring ---------- */
document.querySelectorAll('#modeToggle button').forEach(button => { button.onclick = () => setMode(button.dataset.mode) });
$('agentStop').onclick = async () => { try { await api('/api/agent/stop', { chat_id: state.chatId }); toast('Agent team stopped'); agentPoll() } catch (error) { toast(error.message) } };
$('adContinuous').onchange = async event => {
  const a = state.agent, value = event.target.checked; a.continuous = value; a.prefSet = true; agentDirty('head');
  if (state.chatId && a.exists) { try { await api('/api/agent/mode', { chat_id: state.chatId, continuous: value }); a.prefSet = false; agentPoll() } catch (error) { toast(error.message) } }
};
$('adShowActions').onchange = event => { const a = state.agent; a.showActions = event.target.checked; a.dirty.feedFull = true; agentDirty('feed') };
$('adGoal').onclick = () => { const a = state.agent; a.goalOpen = !a.goalOpen; agentDirty('head') };
$('adTabs').onclick = event => { const b = event.target.closest('button[data-tab]'); if (b) agentSetTab(b.dataset.tab) };
$('adBody').addEventListener('scroll', () => { const body = $('adBody'); if (agentNear(body)) $('adJump').classList.remove('show') });
$('adJump').onclick = () => { const body = $('adBody'); body.scrollTop = body.scrollHeight; $('adJump').classList.remove('show') };
$('agentStrip').onclick = () => { state.agent.open = true; agentSyncPanel() };
$('adClose').onclick = () => { state.agent.open = false; agentSyncPanel() };
document.addEventListener('keydown', event => { if (event.key === 'Escape' && state.agent && state.agent.open) { state.agent.open = false; agentSyncPanel() } });
agentReset();
try { if (localStorage.getItem('kurt_mode') === 'agent') setMode('agent', true) } catch (error) { }
$('messages').addEventListener('scroll', () => { const m = $('messages'); follow = m.scrollHeight - m.scrollTop - m.clientHeight < 60; $('toBottom').classList.toggle('show', !follow && !$('main').classList.contains('empty')) }); $('toBottom').onclick = () => { follow = true; scrollEnd(true); $('toBottom').classList.remove('show') };
$('closeArtifactPane').onclick = closeArtifactPane; $('artifactPaneCopy').onclick = copyActiveArtifact; $('artifactPaneDownload').onclick = downloadActiveArtifact; $('applySystemPromptProposal').onclick = applySystemPromptProposal; $('linkFolderBtn').onclick = linkSessionFolder;
$('sendBtn').onclick = () => { if (state.busy) { toast('Kurt is working. You can send again when it finishes.'); return } send() };
$('prompt').addEventListener('keydown', e => { if (e.key === 'Enter' && !e.shiftKey && !e.isComposing && e.keyCode !== 229) { e.preventDefault(); if (state.busy) toast('Kurt is working. You can send again when it finishes.'); else send() } });
$('prompt').addEventListener('input', () => { autosize(); updateSend(); slashActiveIndex = 0; renderSlashMenu() });
$('prompt').addEventListener('keydown', e => { if (handleSlashKeydown(e)) return });
$('prompt').addEventListener('click', renderSlashMenu);
$('prompt').addEventListener('paste', event => {

  const clipboardItems = Array.from(event.clipboardData?.items || []); const pastedImages = clipboardItems.filter(item => String(item.type || '').startsWith('image/')).map(item => item.getAsFile()).filter(Boolean);
  if (pastedImages.length) { event.preventDefault(); stageUploadFiles(pastedImages); updateSend(); return }
  const pastedText = event.clipboardData?.getData('text/plain') || '';
  if (pastedText.length > 16000) { event.preventDefault(); const stamp = new Date().toISOString().replace(/[:.]/g, '-'); const file = new File([pastedText], 'pasted-text-' + stamp + '.txt', { type: 'text/plain' }); if (file.size > 10 * 1024 * 1024) { toast('This pasted text exceeds the 10 MB attachment limit. Split it into smaller parts.'); return } stageUploadFiles([file]); $('prompt').value = 'I attached a large pasted text file. Please read it and help me with its contents.'; autosize(); updateSend(); toast('Large paste attached as a .txt file') }
});
$('newChat').onclick = newChat; $('selectAllChats').onchange = () => selectAllChats($('selectAllChats').checked); $('deleteSelectedChats').onclick = deleteSelectedChats; $('cancelChatSelect').onclick = () => setChatSelectionMode(false);
function fmtTokens(value) { const n = Number(value) || 0; if (n >= 1e6) return (n / 1e6).toFixed(2) + 'M'; if (n >= 1e4) return (n / 1e3).toFixed(1) + 'k'; return n.toLocaleString() }
function usageCard(title, bucket, note) {
  const card = document.createElement('div'); card.className = 'usage-card';
  const label = document.createElement('small'); label.textContent = title;
  const total = document.createElement('b'); total.textContent = fmtTokens((bucket.input_tokens || 0) + (bucket.output_tokens || 0));
  const detail = document.createElement('span'); detail.textContent = fmtTokens(bucket.input_tokens) + ' in · ' + fmtTokens(bucket.output_tokens) + ' out · ' + (bucket.requests || 0) + ' req' + (note ? ' · ' + note : '');
  card.append(label, total, detail); return card;
}
function usageHeading(text) { const h = document.createElement('div'); h.className = 'usage-heading'; h.textContent = text; return h }
async function renderUsage() {
  const root = $('usageSummary'); if (!root) return;
  let data;
  try { data = await api('/api/usage') } catch (error) { root.textContent = 'Could not load usage: ' + error.message; return }
  root.replaceChildren();
  const totals = data.totals || {};
  if (!totals.requests) { const empty = document.createElement('div'); empty.className = 'empty'; empty.textContent = 'No usage recorded yet. Send a message and your token usage will appear here.'; root.appendChild(empty); return }
  const cards = document.createElement('div'); cards.className = 'usage-cards';
  cards.append(usageCard('Today', data.windows.today), usageCard('Last 7 days', data.windows.week), usageCard('Last 30 days', data.windows.month), usageCard('All time', totals, totals.estimated_requests ? '~' + totals.estimated_requests + ' estimated' : ''));
  root.appendChild(cards);
  if ((data.days || []).length) {
    root.appendChild(usageHeading('Daily tokens (last 30 days)'));
    const bars = document.createElement('div'); bars.className = 'usage-bars';
    const peak = Math.max(1, ...data.days.map(day => (day.input_tokens || 0) + (day.output_tokens || 0)));
    data.days.slice().reverse().forEach(day => {
      const sum = (day.input_tokens || 0) + (day.output_tokens || 0);
      const row = document.createElement('div'); row.className = 'usage-bar-row';
      const name = document.createElement('span'); name.textContent = day.day;
      const track = document.createElement('div'); track.className = 'usage-bar-track';
      const fill = document.createElement('div'); fill.className = 'usage-bar-fill'; fill.style.width = Math.max(2, sum / peak * 100) + '%'; track.appendChild(fill);
      const value = document.createElement('span'); value.style.textAlign = 'right'; value.textContent = fmtTokens(sum);
      row.append(name, track, value); bars.appendChild(row);
    });
    root.appendChild(bars);
  }
  root.appendChild(usageHeading('By model'));
  const table = document.createElement('table'); table.className = 'usage-table';
  const head = document.createElement('tr');['Model', 'Requests', 'Input', 'Output', 'Total'].forEach(text => { const th = document.createElement('th'); th.textContent = text; head.appendChild(th) });
  const thead = document.createElement('thead'); thead.appendChild(head); table.appendChild(thead);
  const body = document.createElement('tbody');
  (data.models || []).forEach(model => {
    const tr = document.createElement('tr');
    [model.label || model.model, model.requests, fmtTokens(model.input_tokens), fmtTokens(model.output_tokens), fmtTokens((model.input_tokens || 0) + (model.output_tokens || 0))].forEach(value => { const td = document.createElement('td'); td.textContent = String(value); tr.appendChild(td) });
    body.appendChild(tr);
  });
  table.appendChild(body); root.appendChild(table);
  if (data.first_ts) { const since = document.createElement('div'); since.className = 'inline-note'; since.textContent = 'Tracking since ' + new Date(Number(data.first_ts) * 1000).toLocaleString() + ' · ' + data.records + ' request record(s) stored.'; root.appendChild(since) }
}
async function openUsage() { await openSettings(); activateSettingsTab('usage') }
function activateSettingsTab(tab) { if (tab === 'usage') renderUsage(); document.querySelectorAll('[data-settings-tab]').forEach(button => button.classList.toggle('active', button.dataset.settingsTab === tab)); document.querySelectorAll('[data-settings-panel]').forEach(panel => panel.classList.toggle('active', panel.dataset.settingsPanel === tab)); const area = document.querySelector('.settings-panel-area'); if (area) area.scrollTop = 0 }
document.querySelectorAll('[data-settings-tab]').forEach(b => b.onclick = () => activateSettingsTab(b.dataset.settingsTab));
let notebookNotes = [];
function isNotebookChat() { return !!state.chats.find(chat => chat.id === state.chatId && chat.notebook) }
function notebookTitle() { const chat = state.chats.find(item => item.id === state.chatId); return chat?.title || 'Notebook' }
function applyNotebookUi() { const on = isNotebookChat(); document.body.classList.toggle('nb-chat', on); $('notesBtn').hidden = !on; $('prompt').placeholder = on ? 'Jot something down, or ask about this notebook' : (state.mode === 'agent' ? 'Give the lead a goal, or message it while the team works' : 'How can I help you today?'); if (!on) notebookNotes = []; $('notebookCount').textContent = notebookNotes.length || '' }
function renderNotes() {
  $('notebookCount').textContent = notebookNotes.length || ''; const root = $('notebookList'); if (!root) return; root.innerHTML = ''; if (!notebookNotes.length) { root.innerHTML = '<div class="empty">Nothing written down yet. Message Kurt to jot something down.</div>'; return }
  notebookNotes.forEach(note => { const row = document.createElement('div'); row.className = 'key-row nb-row'; const info = document.createElement('div'); info.className = 'grow'; const text = document.createElement('b'); text.textContent = note.text; info.append(text); const remove = document.createElement('button'); remove.type = 'button'; remove.className = 'danger'; remove.textContent = 'Delete'; remove.onclick = () => deleteNote(note.id); row.append(info, remove); root.appendChild(row) })
}
async function refreshNotes() { if (!isNotebookChat()) return; const id = state.chatId; try { const data = await api('/api/notebook?chat_id=' + encodeURIComponent(id)); if (id !== state.chatId) return; notebookNotes = data.notes || []; renderNotes() } catch (error) { toast(error.message) } }
async function deleteNote(noteId) { try { const data = await api('/api/notebook', { chat_id: state.chatId, action: 'delete', id: noteId }); notebookNotes = data.notes || [] } catch (error) { toast(error.message) } renderNotes() }
async function newNotebook() { const result = await inAppDialog({ title: 'New notebook', message: 'Name your notebook. A chat is created for it where you can jot things down and ask about them later.', confirmText: 'Create', fields: [{ name: 'name', label: 'Notebook name', value: '', required: true, maxLength: 100 }] }); if (!result) return; const name = (result.name || '').trim(); if (!name) { toast('Give the notebook a name'); return } try { const data = await api('/api/notebooks', { name }); await refreshChats(); await loadChat(data.id); $('prompt').focus() } catch (error) { toast(error.message) } }
$('notesBtn').onclick = () => { $('notebookModalTitle').textContent = notebookTitle(); renderNotes(); $('notebookModal').classList.add('show'); refreshNotes() }; $('newNotebook').onclick = () => { document.body.classList.remove('nav-open'); newNotebook() };
async function openSettings() { activateSettingsTab('general'); $('settingsModal').classList.add('show'); try { await refreshBootstrap() } catch (error) { toast('Settings could not be refreshed: ' + error.message) } }
$('refreshUsage').onclick = renderUsage; $('resetUsage').onclick = async () => { if (!await confirmInApp('Reset usage statistics', 'Delete all recorded token usage? This cannot be undone.', 'Reset', true)) return; try { await api('/api/usage/reset', { approved: true }); await renderUsage(); toast('Usage statistics reset') } catch (error) { toast(error.message) } }; $('connectMcpServer').onclick = saveMcpServer; $('cancelMcpEdit').onclick = resetMcpForm; $('mcpServerTransport').onchange = toggleMcpTransportFields; $('saveSkill').onclick = saveSkillForm; $('cancelSkillEdit').onclick = resetSkillForm;
function setAvatar(el, src) { if (!el) return; el.textContent = ''; if (src) { const img = document.createElement('img'); img.alt = ''; img.src = src; el.appendChild(img) } else { el.innerHTML = '<svg viewBox="0 0 20 16" aria-hidden="true"><use href="#kurt-k"/></svg>' } }
function applyProfile() {
  const settings = state.settings || {}; const name = String(settings.user_name || '').trim(); const avatar = String(settings.user_avatar || '');
  setAvatar($('profileAvatar'), avatar); setAvatar($('profilePreview'), avatar);
  if ($('profileName')) $('profileName').textContent = name || 'Kurt';
  const input = $('profileNameInput'); if (input && document.activeElement !== input) input.value = name;
  if ($('profileAvatarRemove')) $('profileAvatarRemove').disabled = !avatar;
  if (state.profileName !== name) { state.profileName = name; if (document.querySelector('.welcome')) showWelcome() }
}
async function saveProfile(payload, message) { try { const data = await api('/api/settings', payload); state.settings = data.settings || state.settings; applyProfile(); toast(message) } catch (error) { toast(error.message) } }
function readAvatar(file) { return new Promise((resolve, reject) => { if (!file || !/^image\//.test(file.type)) { reject(new Error('Choose an image file')); return } const url = URL.createObjectURL(file); const image = new Image(); image.onload = () => { const size = 256, canvas = document.createElement('canvas'); canvas.width = canvas.height = size; const side = Math.min(image.width, image.height); canvas.getContext('2d').drawImage(image, (image.width - side) / 2, (image.height - side) / 2, side, side, 0, 0, size, size); URL.revokeObjectURL(url); resolve(canvas.toDataURL('image/webp', .9)) }; image.onerror = () => { URL.revokeObjectURL(url); reject(new Error('That image could not be read')) }; image.src = url }) }
$('saveProfile').onclick = () => saveProfile({ user_name: $('profileNameInput').value.trim() }, 'Name saved');
$('profileNameInput').onkeydown = event => { if (event.key === 'Enter') { event.preventDefault(); $('saveProfile').click() } };
$('profileAvatarBtn').onclick = () => $('profileAvatarFile').click();
$('profileAvatarFile').onchange = async () => { const input = $('profileAvatarFile'); const file = input.files && input.files[0]; input.value = ''; if (!file) return; try { const avatar = await readAvatar(file); await saveProfile({ user_avatar: avatar }, 'Profile picture updated') } catch (error) { toast(error.message) } };
$('profileAvatarRemove').onclick = () => saveProfile({ user_avatar: '' }, 'Profile picture removed');
async function saveSettings() { const payload = { system_prompt: $('systemPrompt').value, default_route: $('settingsModel').value }; const data = await api('/api/settings', payload); state.settings = data.settings || {}; await refreshBootstrap(true); toast('Settings saved') }
async function browseFiles() { await ensureChat(); const path = $('fileFolder').value.trim(); const d = await api('/api/files?chat_id=' + encodeURIComponent(state.chatId) + '&path=' + encodeURIComponent(path)); $('fileFolder').value = d.path; const el = $('filePicker'); el.innerHTML = ''; if (d.parent !== null) { const b = document.createElement('div'); b.className = 'file-row folder'; b.innerHTML = '<span>↰</span><label>Parent folder</label>'; b.onclick = () => { $('fileFolder').value = d.parent; browseFiles() }; el.appendChild(b) } d.items.forEach(item => { const row = document.createElement('div'); row.className = 'file-row' + (item.directory ? ' folder' : ''); if (item.directory) { row.innerHTML = `<span>📁</span><label>${esc(item.name)}/</label><span class="inline-note">Open</span>`; row.onclick = () => { $('fileFolder').value = item.path; browseFiles() } } else { row.innerHTML = `<input type="checkbox" value="${esc(item.path)}" ${state.selectedFiles.includes(item.path) ? 'checked' : ''}><label>${esc(item.name)}</label><small>${esc(item.size)}</small>`; const check = row.querySelector('input'); check.onchange = () => { if (check.checked && !state.selectedFiles.includes(item.path)) state.selectedFiles.push(item.path); else if (!check.checked) state.selectedFiles = state.selectedFiles.filter(x => x !== item.path); renderPendingUploads() }; const remove = document.createElement('button'); remove.type = 'button'; remove.className = 'file-remove danger'; remove.textContent = 'Delete'; remove.title = 'Permanently delete this local file'; remove.setAttribute('aria-label', 'Delete ' + item.name); remove.onclick = () => deleteLocalFile(item); row.appendChild(remove) } el.appendChild(row) }) }
async function deleteLocalFile(item) { if (!item || item.directory || !item.path) return; try { const review = await api('/api/files/delete/prepare', { chat_id: state.chatId, path: item.path }); const approved = await confirmInApp('Delete local file?', `Permanently delete this one file from your computer?\n\n${review.path}\n\nSize: ${formatFileSize(review.size)}\nThis cannot be undone. No other files or folders will be removed.`, 'Delete file', true); if (!approved) return; const result = await api('/api/files/delete', { chat_id: state.chatId, path: review.path, approved: true, expected_sha256: review.sha256, linked_root: review.linked_root, device: review.device, inode: review.inode }); state.selectedFiles = state.selectedFiles.filter(path => path !== item.path); await browseFiles(); renderPendingUploads(); toast(result.message || 'File deleted') } catch (error) { toast(error.message) } }
function formatFileSize(value) { const bytes = Math.max(0, Number(value) || 0); if (bytes < 1024) return bytes + ' B'; if (bytes < 1024 * 1024) return (bytes / 1024).toFixed(1) + ' KB'; return (bytes / 1024 / 1024).toFixed(1) + ' MB' }
function fileIconNode(item) { if (item.previewUrl && String(item.type || item.mime || '').startsWith('image/')) { const image = document.createElement('img'); image.className = 'attachment-thumb'; image.src = item.previewUrl; image.alt = item.name || 'Uploaded image'; return image } const icon = document.createElement('span'); icon.className = 'attachment-file-icon'; icon.innerHTML = '<svg class="ic" aria-hidden="true"><use href="#i-file"/></svg>'; return icon }
function makeUploadCard(item, { uploaded = false, removable = false, compact = false, index = -1 } = {}) {
  const row = document.createElement('div'); row.className = 'upload-item' + (compact ? ' attachment-chip' : '');
  row.appendChild(fileIconNode(item)); const info = document.createElement('span'); info.className = 'attachment-info';
  const name = document.createElement('span'); name.className = 'attachment-name'; name.textContent = item.name || String(item.path || '').split('/').pop() || 'Uploaded file'; name.title = item.path || name.textContent;
  const meta = document.createElement('span'); meta.className = 'attachment-meta'; meta.textContent = [formatFileSize(item.size), item.folderRoot ? 'Folder upload' : ''].filter(Boolean).join(' · ');
  const status = document.createElement('span'); status.className = 'attachment-status'; status.textContent = 'Added when you send';
  info.append(name, meta); if (!uploaded) info.appendChild(status); row.appendChild(info);
  if (removable) { const remove = document.createElement('button'); remove.type = 'button'; remove.className = 'attachment-remove'; remove.textContent = '×'; remove.title = 'Remove attachment'; remove.setAttribute('aria-label', 'Remove ' + name.textContent); remove.onclick = () => { const removed = state.pendingUploads.splice(index, 1)[0]; if (removed?.previewUrl) URL.revokeObjectURL(removed.previewUrl); renderPendingUploads() }; row.appendChild(remove) }
  return row
}
function takeSentAttachments() { const paths = (state.composerFiles || []).map(item => item.path); paths.forEach(path => state.sentPaths.add(path)); state.composerFiles = []; renderPendingUploads(); return paths }
function renderComposerAttachments() { const root = $('composerAttachments'); if (!root) return; root.replaceChildren(); const pending = state.pendingUploads || [], uploaded = state.composerFiles || []; pending.forEach((item, index) => root.appendChild(makeUploadCard(item, { removable: true, index, compact: true }))); uploaded.forEach(item => root.appendChild(makeUploadCard(item, { uploaded: true, compact: true }))); root.hidden = !pending.length && !uploaded.length }
function renderPendingUploads() {
  const root = $('uploadList'); if (!root) return; root.replaceChildren();
  const pending = state.pendingUploads || [], uploaded = state.uploadedFiles || []; const projectCount = state.selectedFiles.length + state.selectedFolders.length;
  if (!pending.length && !projectCount && !uploaded.length) { const empty = document.createElement('div'); empty.className = 'upload-empty'; empty.textContent = 'No files selected.'; root.appendChild(empty) }
  if (pending.length) { const label = document.createElement('div'); label.className = 'upload-section-label'; label.textContent = 'Ready to add'; root.appendChild(label); pending.forEach((item, index) => root.appendChild(makeUploadCard(item, { removable: true, index }))) }
  if (state.selectedFiles.length || state.selectedFolders.length) { const label = document.createElement('div'); label.className = 'upload-section-label'; label.textContent = 'From project workspace'; root.appendChild(label); state.selectedFolders.forEach(path => { const card = makeUploadCard({ name: path.split('/').pop() || 'Project folder', path, size: 0, folderRoot: path }, { removable: false }); root.appendChild(card) }); state.selectedFiles.forEach(path => root.appendChild(makeUploadCard({ name: path.split('/').pop(), path, size: 0 }, { removable: false }))) }
  if (uploaded.length) { const label = document.createElement('div'); label.className = 'upload-section-label'; label.textContent = 'Already in this chat'; root.appendChild(label); uploaded.forEach(item => root.appendChild(makeUploadCard(item, { uploaded: true }))) }
  renderComposerAttachments()
}
function stageUploadFiles(files) { for (const file of files || []) { const relative = String(file.webkitRelativePath || file.name).replace(/\\/g, '/'); const folderRoot = file.webkitRelativePath ? relative.split('/')[0] : ''; if (state.pendingUploads.some(x => x.path === relative)) continue; const previewUrl = String(file.type || '').startsWith('image/') ? URL.createObjectURL(file) : null; state.pendingUploads.push({ file, path: relative, name: file.name, size: file.size, type: file.type || '', folderRoot, previewUrl }) } renderPendingUploads() }
function stageLocalFiles(input) { stageUploadFiles(Array.from(input.files || [])); input.value = '' }
function bytesToBase64(buffer) { const bytes = new Uint8Array(buffer); let binary = ''; const chunk = 0x8000; for (let i = 0; i < bytes.length; i += chunk)binary += String.fromCharCode(...bytes.subarray(i, i + chunk)); return btoa(binary) }
async function loadUploadedImagePreviews() { const items = (state.uploadedFiles || []).filter(item => item.image && !item.previewUrl); await Promise.all(items.map(async item => { try { const url = '/api/context/preview?chat_id=' + encodeURIComponent(state.chatId) + '&path=' + encodeURIComponent(item.path); const response = await fetch(url, { headers: { 'X-Kurt-Token': TOKEN } }); if (!response.ok) return; item.previewUrl = URL.createObjectURL(await response.blob()) } catch (error) { console.warn('Could not load an attachment preview:', error) } })); renderPendingUploads() }
async function attachFiles() {
  if (state.uploadPromise) return await state.uploadPromise;
  state.uploadPromise = (async () => {
    if (!state.selectedFiles.length && !state.selectedFolders.length && !state.pendingUploads.length) return true;
    const uploads = []; let total = 0;
    for (const item of state.pendingUploads) { if (item.file.size > 10 * 1024 * 1024) throw new Error(item.file.name + ' exceeds the 10 MB per-file limit.'); total += item.file.size; if (total > 20 * 1024 * 1024) throw new Error('Local file selection exceeds the 20 MB import limit.'); uploads.push({ path: item.path, folder_root: item.folderRoot || '', content: bytesToBase64(await item.file.arrayBuffer()) }) }
    await ensureChat();
    const previewMap = new Map([...(state.uploadedFiles || []), ...state.pendingUploads].filter(item => item.previewUrl).map(item => [item.path, item.previewUrl]));
    const result = await api('/api/context/import', { chat_id: state.chatId, selected_files: state.selectedFiles, selected_folders: state.selectedFolders, uploads });
    state.contextCount = Number(result.items?.length ?? ((state.contextCount || 0) + Number(result.files || 0)));
    state.uploadedFiles = (result.items || []).map(item => ({ ...item, previewUrl: previewMap.get(item.path) || null }));
    { const justAdded = new Set(state.pendingUploads.map(item => item.path)), roots = state.pendingUploads.map(item => item.folderRoot).filter(Boolean); const fresh = state.uploadedFiles.filter(item => justAdded.has(item.path) || roots.some(root => item.path === root || item.path.startsWith(root + '/')) || !state.sentPaths.has(item.path)); fresh.forEach(item => state.sentPaths.delete(item.path)); state.composerFiles = fresh }
    state.selectedFiles = []; state.selectedFolders = [];
    state.pendingUploads.forEach(item => { if (item.previewUrl && !state.uploadedFiles.some(uploaded => uploaded.previewUrl === item.previewUrl)) URL.revokeObjectURL(item.previewUrl) });
    state.pendingUploads = []; renderPendingUploads(); $('filesModal').classList.remove('show'); hint(); await refreshChats(); loadUploadedImagePreviews(); toast(result.message || 'Files added to this chat'); return true;
  })();
  try { return await state.uploadPromise } catch (error) { toast(error.message); return false } finally { state.uploadPromise = null }
}

function closeChatFiles() { const panel = $('chatFilesPanel'); if (panel) panel.hidden = true; const button = $('chatFilesBtn'); if (button) button.setAttribute('aria-expanded', 'false') }
function chatFileSection(body, label, items, open) {
  if (!items.length) return;
  const head = document.createElement('div'); head.className = 'cf-label'; head.textContent = label + ' · ' + items.length; body.appendChild(head);
  items.forEach(item => {
    const row = document.createElement('button'); row.type = 'button'; row.className = 'cf-row'; row.title = item.path;
    row.innerHTML = '<svg class="ic" aria-hidden="true"><use href="#i-file"/></svg>';
    const name = document.createElement('span'); name.className = 'cf-name'; name.textContent = item.name || item.path;
    const size = document.createElement('span'); size.className = 'cf-size'; size.textContent = formatFileSize(item.size);
    row.append(name, size);
    if (open) row.onclick = () => { closeChatFiles(); open(item).catch(error => toast(error.message)) };
    else row.style.cursor = 'default';
    body.appendChild(row)
  })
}
async function renderChatFiles() {
  const body = $('chatFilesBody'); if (!body) return; body.replaceChildren();
  const waiting = (state.pendingUploads || []).map(item => ({ name: item.name, path: item.path, size: item.size }));
  let data = { uploaded: [], created: [] };
  if (state.chatId) { try { data = await api('/api/chat/files?chat_id=' + encodeURIComponent(state.chatId)) } catch (error) { const bad = document.createElement('div'); bad.className = 'cf-empty'; bad.textContent = error.message; body.appendChild(bad); return } }
  body.replaceChildren();
  chatFileSection(body, 'Waiting to send', waiting, null);
  chatFileSection(body, 'Uploaded by you', data.uploaded || [], item => openWorkspaceFile(item.path, item.area));
  chatFileSection(body, 'Made by Kurt', data.created || [], item => openWorkspaceFile(item.path, item.area));
  if (!body.children.length) { const empty = document.createElement('div'); empty.className = 'cf-empty'; empty.textContent = 'No files yet. Files you upload or Kurt creates in this chat will be listed here.'; body.appendChild(empty) }
}
async function toggleChatFiles() {
  const panel = $('chatFilesPanel'), button = $('chatFilesBtn'); if (!panel) return;
  if (!panel.hidden) { closeChatFiles(); return }
  panel.hidden = false; button.setAttribute('aria-expanded', 'true'); await renderChatFiles();
}
function wireChatFiles() {
  $('chatFilesBtn').onclick = event => { event.stopPropagation(); toggleChatFiles() }; $('chatFilesClose').onclick = closeChatFiles;
  document.addEventListener('click', event => { if (!event.target.closest('#chatFilesPanel,#chatFilesBtn')) closeChatFiles() });
  document.addEventListener('keydown', event => { if (event.key === 'Escape') closeChatFiles() });
}
function openComposerFilePicker() { const picker = $('composerFiles'); if (!picker) return; picker.click() }
async function handleComposerFiles() { const picker = $('composerFiles'); if (!picker.files || !picker.files.length) return; stageLocalFiles(picker); updateSend(); $('prompt').focus() }
async function startDownload() { const model = $('downloadModel').value.trim(); if (!model) { toast('Enter a model ID, repository or URL'); return } try { const d = await api('/api/download', { model, source: $('downloadSource').value }); $('downloadCaption').textContent = 'Queued: ' + model; $('localDownloadStatus').textContent = 'Download queued: ' + model; $('downloadModel').value = ''; toast('Download started in background'); pollDownload() } catch (e) { toast(e.message) } }
async function pollDownload() { try { const d = await api('/api/download/status'); const job = d.job; if (!job) return; const percent = job.total ? job.completed / job.total * 100 : 0; $('downloadFill').style.width = (job.state === 'done' ? 100 : percent) + '%'; $('downloadCaption').textContent = job.state === 'running' ? `${job.model} · ${percent.toFixed(1)}% · ${job.human}` : `${job.model} · ${job.state}${job.error ? ' · ' + job.error : ''}`; if (job.state === 'done') { await refreshBootstrap(); $('localDownloadStatus').textContent = job.model + ' installed successfully.'; toast('Model download complete') } else if (job.state === 'error') { $('localDownloadStatus').textContent = job.error || 'Download failed'; toast(job.error || 'Download failed') } else { $('localDownloadStatus').textContent = job.model + ' · ' + percent.toFixed(1) + '% · ' + job.human; setTimeout(pollDownload, 1000) } } catch (e) { console.error(e) } }
$('sidebarSettings').onclick = openSettings; $('chatSearch').oninput = () => renderChats(); wirePlusMenu(); $('composerFiles').onchange = handleComposerFiles; $('topModel').onchange = async () => { renderRoutePicker(); try { await api('/api/settings', { default_route: $('topModel').value }); $('settingsModel').value = $('topModel').value; syncSelect($('settingsModel')); state.settings.default_route = $('topModel').value; toast('Chat route selected') } catch (error) { toast(error.message) } }; $('settingsModel').onchange = () => { $('topModel').value = $('settingsModel').value; $('topModel').dispatchEvent(new Event('change', { bubbles: true })) }; $('saveSettings').onclick = saveSettings; $('shareLocation').onchange = async () => { const box = $('shareLocation'), value = box.checked; try { await api('/api/settings', { share_location: value }); state.settings.share_location = value; toast(value ? 'Kurt can now see your date, time and location' : 'Kurt no longer looks up your location') } catch (error) { box.checked = !value; toast(error.message) } }; $('alwaysAllow').onchange = async () => { const box = $('alwaysAllow'), value = box.checked; if (value && !await confirmInApp('Turn on Always allow?', 'Kurt will write, modify, and delete files and run commands without asking you first, anywhere your account has permission. You can turn this off at any time.', 'Always allow', true)) { box.checked = false; return } try { await api('/api/settings', { always_allow: value }); state.settings.always_allow = value; hint(); toast(value ? 'Always allow is on' : 'Always allow is off') } catch (error) { box.checked = !value; toast(error.message) } }; $('reloadSettings').onclick = () => refreshBootstrap(true).then(() => toast('Settings reloaded')).catch(error => toast(error.message)); $('systemPrompt').addEventListener('input', () => { $('systemPrompt').dataset.dirty = '1' }); $('addKey').onclick = async () => { const value = $('keyValue').value.trim(); if (!value) { toast('Enter an API key'); return } try { await api('/api/settings', { key_action: 'add', provider: $('keyProvider').value, group: 'default', label: $('keyLabel').value, value }); $('keyValue').value = ''; await refreshBootstrap(); toast('API key saved locally') } catch (error) { toast(error.message) } }; $('keySort').onchange = () => { state.keySort = $('keySort').value; renderKeys() }; $('addFailoverMember').onclick = () => addFailoverMember(); $('saveFailoverGroup').onclick = saveFailoverGroup; $('cancelFailoverGroup').onclick = resetFailoverForm; $('refreshFiles').onclick = browseFiles; $('selectCurrentFolder').onclick = () => { const path = $('fileFolder').value.trim(); if (!state.selectedFolders.includes(path)) state.selectedFolders.push(path); renderPendingUploads(); toast('Current folder staged for this chat') }; $('chooseLocalFiles').onclick = () => $('localFiles').click(); $('chooseLocalFolder').onclick = () => $('localFolder').click(); $('localFiles').onchange = () => stageLocalFiles($('localFiles')); $('localFolder').onchange = () => stageLocalFiles($('localFolder')); $('attachFiles').onclick = () => { if (!state.chatId && !state.selectedFiles.length && !state.selectedFolders.length) { $('filesModal').classList.remove('show'); updateSend(); toast('Files will be added when you send your first message'); return } attachFiles() }; $('startDownload').onclick = startDownload; document.querySelectorAll('[data-close]').forEach(button => button.onclick = () => $(button.dataset.close).classList.remove('show')); document.querySelectorAll('.modal-backdrop').forEach(backdrop => backdrop.onclick = event => { if (event.target === backdrop) backdrop.classList.remove('show') }); document.addEventListener('click', event => { if (!event.target.closest('#chatContextMenu,.chat-more')) closeChatMenu(); if (!event.target.closest('.custom-select')) closeCustomSelects(); if (!event.target.closest('#routePicker,#routeFlyout')) closeRouteFlyout(); if (!event.target.closest('#plusMenu,#contextBtn')) closePlusMenu() }); document.addEventListener('keydown', event => { if (event.key === 'Escape') { closeChatMenu(); closeCustomSelects(); closeRouteFlyout(); closePlusMenu() } });
const toggleSidebar = () => { if (matchMedia('(max-width:700px)').matches) { document.body.classList.toggle('nav-open') } else { const collapsed = document.documentElement.classList.toggle('side-collapsed'); try { localStorage.setItem('kurt-side-collapsed', collapsed ? '1' : '0') } catch (error) { } } }; $('menuBtn').onclick = toggleSidebar; $('sideToggle').onclick = toggleSidebar; $('scrim').onclick = () => document.body.classList.remove('nav-open'); document.querySelector('.sidebar').addEventListener('click', event => { if (event.target.closest('.chat-item,#newChat,#sidebarSettings')) document.body.classList.remove('nav-open') }); $('exportChatBtn').onclick = downloadChatHistory; wireChatFiles(); document.querySelectorAll('[data-theme-pref]').forEach(b => b.onclick = () => setThemePref(b.dataset.themePref)); systemLight.addEventListener('change', applyTheme); applyTheme(); enhanceAllSelects();
(() => { const sync = () => document.body.classList.toggle('modal-open', !!document.querySelector('.modal-backdrop.show,.dialog-backdrop.show')); const observer = new MutationObserver(sync); document.querySelectorAll('.modal-backdrop,.dialog-backdrop').forEach(node => observer.observe(node, { attributes: true, attributeFilter: ['class'] })); sync() })();
$('showApiModelForm').onclick = () => openApiModelForm(null); $('cancelApiModel').onclick = closeApiModelForm; $('addApiModel').onclick = saveApiModel;
makeSortable($('failoverMembers'), '.failover-member-row');
showWelcome();
resetFailoverForm();
(async () => {
  try { await refreshBootstrap() } catch (error) { toast('Settings could not be loaded: ' + error.message) }
  try { await refreshChats() } catch (error) { toast('Chats could not be loaded: ' + error.message) }
  pollDownload();
})();