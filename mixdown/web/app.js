const SOURCE_NAMES = { youtube: 'YouTube', spotify: 'Spotify' };
const KIND_NAMES = {
  youtube: { track: 'video', playlist: 'playlist' },
  spotify: { track: 'track', album: 'album', playlist: 'playlist' },
};
const THEME_ICONS = {
  dark: '<svg viewBox="0 0 24 24"><path d="M21 13A9 9 0 1 1 11 3a7 7 0 0 0 10 10z"/></svg>',
  light: '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4 12H2M22 12h-2M5 5l1.5 1.5M17.5 17.5 19 19M5 19l1.5-1.5M17.5 6.5 19 5"/></svg>',
};
const COVER = '<svg viewBox="0 0 100 100" aria-hidden="true"><rect width="100" height="100" fill="#3d348b"/><circle cx="56" cy="56" r="24" fill="#f7b801"/><rect y="64" width="100" height="36" fill="#f35b04"/></svg>';

const SEARCH_DELAY_MS = 400;
const MIN_LIVE_LETTERS = 3;
const FOLDER_ICON = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3 6h6l2 3h10v10H3z"/></svg>';

const CANT_REACH = "Can't reach Mixdown. Check it's still running.";
const SAVE_HINT = 'Copies the MP3s straight into a folder or USB drive';
const DOWNLOAD_HINT = 'Sends the MP3s through your browser';
const CHECK_HINT = 'Only checked tracks are converted, saved and downloaded';
const STOPPED = 'Mixdown has stopped. Open it again to carry on.';
const LOST_AFTER_MS = 3000;

const $ = id => document.getElementById(id);
const EMPTY_LIST = '<p class="hint">Paste a link or search for a song, and it\'s added here.</p>';
const ALREADY_ADDED = "That's already in your list.";

let list = { items: [], paused: false, pause_reason: '', warning: '', busy: false };
let search = null;
let config = null;
let events = null;
let pendingSave = null;
let saveNote = null;
let searchTimer = null;
let latestAsk = 0;
let choosingFolder = false;
let holding = false;
const expanded = new Set();

function esc(text) {
  const holder = document.createElement('div');
  holder.textContent = text;
  return holder.innerHTML.replaceAll('"', '&quot;');
}

function clock(seconds) {
  const rest = String(seconds % 60).padStart(2, '0');
  return `${Math.floor(seconds / 60)}:${rest}`;
}

function plural(count, word) {
  return `${count} ${word}${count === 1 ? '' : 's'}`;
}

function allTracks() {
  return list.items.flatMap(item => item.tracks);
}

function withStatus(tracks, status) {
  return tracks.filter(track => track.status === status);
}

function isSingle(item) {
  return item.kind === 'track';
}

function kindLabel(item) {
  return `${SOURCE_NAMES[item.source]} ${KIND_NAMES[item.source][item.kind]}`;
}

function fileUrl(item, track) {
  return `/api/jobs/${item.id}/tracks/${track.number}/file`;
}

function nameOf(title, address) {
  if (!address?.startsWith('https://')) return esc(title);
  return `<a class="name-link" href="${esc(address)}" target="_blank" rel="noopener">${esc(title)}</a>`;
}

function art(item) {
  return `<div class="art">${item.cover ? `<img src="${esc(item.cover)}" alt="">` : COVER}</div>`;
}

function compareLink(track) {
  return `<a class="compare" href="${esc(track.match_url)}" target="_blank" rel="noopener">Compare on YouTube</a>`;
}

function state(html) {
  return `<div class="state">${html}</div>`;
}

function trackStatus(item, track) {
  if (track.status === 'ready') {
    const doubt = track.doubtful ? state(`<div class="label">May be wrong</div>${compareLink(track)}`) : '';
    return doubt + saveButton(track.title, item.id, track.number) + downloadLink(fileUrl(item, track), track.title, 'Download');
  }
  if (track.status === 'waiting') return 'Waiting';
  if (track.status === 'new') return clock(track.seconds);
  if (track.status === 'failed') return state(`<div class="label">Failed</div><div>${esc(track.error)}</div>`) + retryButton(item, track);
  return state(`<div class="label">Downloading ${track.percent}%</div><div class="mini"><i style="width:${track.percent}%"></i></div>`);
}

function chosen(tracks) {
  return tracks.filter(track => track.selected);
}

function checkbox(title, job, number, tracks) {
  const picked = chosen(tracks).length;
  const mark = picked === tracks.length ? ' checked' : picked ? ' data-mixed' : '';
  const target = `data-job="${job}"${number ? ` data-number="${number}"` : ''}`;
  return `<label class="check" title="${CHECK_HINT}"><input type="checkbox" data-act="select" ${target}${mark} aria-label="Include ${esc(title)}"></label>`;
}

function retryButton(item, track) {
  return `<button class="retry" data-act="retry" data-job="${item.id}" data-number="${track.number}" aria-label="Retry ${esc(track.title)}">Retry</button>`;
}

function downloadLink(address, title, words) {
  return `<a class="small" href="${address}" download aria-label="Download ${esc(title)}" title="${DOWNLOAD_HINT}">${words}</a>`;
}

function saveButton(title, job, number) {
  const target = `data-job="${job}"${number ? ` data-number="${number}"` : ''}`;
  return `<button class="small" data-act="save" ${target} aria-label="Save ${esc(title)} to folder" title="${SAVE_HINT}">Save</button>`;
}

function removeButton(item) {
  return `<button class="remove" data-act="remove" data-job="${item.id}" aria-label="Remove ${esc(item.title)}">×</button>`;
}

function singleItem(item) {
  const track = item.tracks[0];
  return `
    <div class="item ${track.status}${track.doubtful ? ' doubtful' : ''}${track.selected ? '' : ' off'}">
      <div class="who">
        <span class="chevron"></span>
        ${art(item)}
        <span class="words"><span class="title">${nameOf(item.title, item.key)}</span><span class="artist">${esc(track.artist)}</span></span>
      </div>
      <div class="status">${trackStatus(item, track)}</div>
      <div class="action">${checkbox(item.title, item.id, null, item.tracks)}${removeButton(item)}</div>
    </div>`;
}

function groupStatus(item) {
  const going = item.tracks.filter(track => track.status !== 'new');
  const picked = chosen(item.tracks).length;
  if (!going.length) {
    return picked === item.tracks.length ? plural(picked, 'track') : `${picked} of ${plural(item.tracks.length, 'track')} selected`;
  }
  const ready = withStatus(going, 'ready').length;
  const failed = withStatus(going, 'failed').length;
  const doubtful = going.filter(track => track.doubtful).length;
  const done = ready + failed === going.length;
  const percent = Math.round(ready / going.length * 100);
  return state(`
    <div>${done && !failed ? plural(ready, 'track') : `${ready} of ${plural(going.length, 'track')}`}</div>
    ${failed ? `<div class="failed-note">${failed} failed</div>` : ''}
    ${doubtful ? `<div class="doubt-note">${doubtful} may be wrong</div>` : ''}
    ${done ? '' : `<div class="mini"><i style="width:${percent}%"></i></div>`}`);
}

function groupButtons(item) {
  const picked = chosen(item.tracks);
  const failed = withStatus(picked, 'failed').length;
  const ready = withStatus(picked, 'ready').length;
  const retry = failed ? `<button class="retry" data-act="retry-item" data-job="${item.id}" aria-label="Retry failed tracks in ${esc(item.title)}">Retry</button>` : '';
  const keep = ready ? saveButton(item.title, item.id) : '';
  const zip = ready ? downloadLink(`/api/jobs/${item.id}/zip`, `${item.title} as ZIP`, 'Download ZIP') : '';
  return retry + keep + zip;
}

function groupItem(item) {
  const isOpen = expanded.has(item.id);
  return `
    <div class="item group${chosen(item.tracks).length ? '' : ' off'}">
      <div class="who">
        <button class="expander" data-act="toggle" data-job="${item.id}" aria-expanded="${isOpen}" aria-label="${isOpen ? 'Hide' : 'Show'} tracks in ${esc(item.title)}">
          <span class="chevron"></span>
          ${art(item)}
        </button>
        <span class="words"><span class="title">${nameOf(item.title, item.key)}</span><span class="artist">${kindLabel(item)}</span></span>
      </div>
      <div class="status">${groupStatus(item)}${groupButtons(item)}</div>
      <div class="action">${checkbox(item.title, item.id, null, item.tracks)}${removeButton(item)}</div>
    </div>`;
}

function row(item, track) {
  return `
    <div class="row ${track.status}${track.doubtful ? ' doubtful' : ''}${track.selected ? '' : ' off'}">
      <div class="n">${track.number}</div>
      <div><div class="title">${nameOf(track.title, track.link)}</div><div class="artist">${esc(track.artist)}</div></div>
      <div class="status">${trackStatus(item, track)}</div>
      <div class="action">${checkbox(track.title, item.id, track.number, [track])}</div>
    </div>`;
}

function notice(text) {
  return text ? `<div class="notice">${esc(text)}</div>` : '';
}

function itemParts(item) {
  const rows = !isSingle(item) && expanded.has(item.id) ? item.tracks.map(track => row(item, track)) : [];
  return [isSingle(item) ? singleItem(item) : groupItem(item), notice(item.warning), ...rows];
}

function pauseNotice() {
  if (!list.paused) return '';
  return `
    <div class="notice">
      <div><b>Downloads paused</b>${esc(list.pause_reason)} Finished tracks are safe.</div>
      <button class="btn" data-act="resume">Resume</button>
    </div>`;
}

function listHead(tracks) {
  const fresh = withStatus(chosen(tracks), 'new').length;
  const convert = fresh ? `<button class="btn" data-act="start">Convert ${plural(fresh, 'track')} to MP3</button>` : '';
  return `
    <section class="list-head">
      <div>
        <h1>Your list</h1>
        <div class="meta"><span>${plural(list.items.length, 'item')}, ${plural(tracks.length, 'track')}</span>
          <button class="quiet" data-act="clear">Clear list</button></div>
      </div>
      <div class="list-actions">${convert}</div>
    </section>`;
}

function chosenFolder() {
  const folder = config?.save_folder;
  if (!folder) return '';
  return `
    <div class="finished-folder">
      ${FOLDER_ICON}<span class="folder-path" title="${esc(folder)}">${esc(folder)}</span>
      <button class="quiet" data-act="change-folder">Change folder</button>
    </div>`;
}

function saveResult() {
  if (!saveNote) return '';
  return `<div class="finished-note ${saveNote.kind}" role="status">${esc(saveNote.text)}</div>`;
}

function readyPanel(tracks) {
  const ready = withStatus(tracks, 'ready');
  if (!ready.length) return '';
  const picked = chosen(ready).length;
  const count = picked === ready.length ? `${plural(picked, 'track')} ready` : `${picked} of ${ready.length} ready tracks selected`;
  const zip = picked
    ? `<a class="btn outline" href="/api/list/zip" download title="${DOWNLOAD_HINT}">Download ZIP</a>`
    : '<button class="btn outline" disabled>Download ZIP</button>';
  return `
    <section class="finished" aria-label="Finished tracks">
      <div class="finished-top">
        <b class="finished-count">${count}</b>
        <div class="finished-actions">
          <button class="btn" data-act="save" title="${SAVE_HINT}"${picked ? '' : ' disabled'}>Save to folder</button>
          ${zip}
        </div>
      </div>
      ${chosenFolder()}
      ${saveResult()}
    </section>`;
}

function progress(tracks) {
  const going = tracks.filter(track => track.status !== 'new');
  if (!going.length) return '';
  const ready = withStatus(going, 'ready').length;
  const failed = withStatus(going, 'failed').length;
  const percent = Math.round(ready / going.length * 100);
  const failedNote = failed ? `, <span class="failed-note">${failed} failed</span>` : '';
  return `
    <div class="progress-label"><span>${ready} of ${going.length} ready${failedNote}</span><span>${percent}%</span></div>
    <div class="bar"><i style="width:${percent}%"></i></div>`;
}

function listParts() {
  if (!list.items.length) return [EMPTY_LIST];
  const tracks = allTracks();
  return [listHead(tracks), notice(list.warning), pauseNotice(), readyPanel(tracks), progress(tracks), ...list.items.flatMap(itemParts)];
}

// Redraws only what changed, so a button being clicked isn't replaced mid-click.
function sameControl(control) {
  const { act, job, number } = control.dataset;
  if (!act) return null;
  return `[data-act="${act}"]${job ? `[data-job="${job}"]` : ''}${number ? `[data-number="${number}"]` : ':not([data-number])'}`;
}

function render() {
  renderResults();
  if (holding) return;
  const parts = listParts();
  const view = $('view');
  const focused = view.contains(document.activeElement) ? sameControl(document.activeElement) : null;
  parts.forEach((html, index) => {
    const slot = view.children[index] ?? view.appendChild(document.createElement('div'));
    if (slot.dataset.drawn === html) return;
    slot.innerHTML = html;
    slot.dataset.drawn = html;
  });
  while (view.children.length > parts.length) view.lastChild.remove();
  for (const box of view.querySelectorAll('[data-mixed]')) box.indeterminate = true;
  if (focused && !view.contains(document.activeElement)) view.querySelector(focused)?.focus();
}

function redraw() {
  for (const slot of $('view').children) delete slot.dataset.drawn;
  render();
}

function release() {
  holding = false;
  setTimeout(render);
}

function isAdded(result) {
  return list.items.some(item => item.key === result.key);
}

function resultButton(result, index) {
  const title = esc(result.title);
  if (isAdded(result)) return `<button class="retry" disabled aria-label="Added ${title}">Added</button>`;
  return `<button class="retry" data-act="add" data-index="${index}" aria-label="Add ${title}">Add</button>`;
}

function resultRow(result, index) {
  return `
    <div class="row result">
      <div><div class="title">${nameOf(result.title, result.key)}</div><div class="artist">${esc(result.artist)}</div></div>
      <div class="status">${clock(result.seconds)}</div>
      <div class="action">${resultButton(result, index)}</div>
    </div>`;
}

function renderResults() {
  $('results').hidden = !search;
  if (!search) return;
  const heading = search.results.length ? `Results for “${esc(search.query)}”` : `Nothing found for “${esc(search.query)}”`;
  const html = `
    <div class="results-head"><span>${heading}</span><button class="quiet" data-act="close-results">Close results</button></div>
    ${search.results.map(resultRow).join('')}`;
  if ($('results').dataset.drawn === html) return;
  $('results').innerHTML = html;
  $('results').dataset.drawn = html;
}

function showError(message) {
  $('error').textContent = message;
  $('error').hidden = !message;
}

function showStatus(message) {
  $('status').textContent = message;
  $('status').hidden = !message;
}

async function sendJson(method, url, body) {
  let response;
  let data;
  try {
    response = await fetch(url, {
      method,
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body ?? {}),
    });
    data = response.status === 204 ? {} : await response.json();
  } catch {
    throw new Error(CANT_REACH);
  }
  if (!response.ok) throw new Error(data.detail);
  return data;
}

const postJson = (url, body) => sendJson('POST', url, body);

function followList() {
  events?.close();
  if (!list.busy && !list.paused) return;
  events = new EventSource('/api/list/events');
  events.onmessage = message => {
    list = JSON.parse(message.data);
    render();
    if (!list.busy && !list.paused) events.close();
  };
}

async function refreshList() {
  list = await (await fetch('/api/list')).json();
  render();
  followList();
}

async function addLink(text) {
  closeResults();
  showStatus('Looking up this link…');
  const added = await postJson('/api/jobs', { url: text });
  $('link').value = '';
  await refreshList();
  showStatus(added.duplicate ? ALREADY_ADDED : '');
}

function closeResults() {
  search = null;
  renderResults();
}

// Each new request makes older answers out of date, so a slow one can't overwrite a newer one.
function newAsk() {
  clearTimeout(searchTimer);
  latestAsk += 1;
  return latestAsk;
}

async function searchFor(text, ask) {
  showStatus('Searching…');
  const { results } = await postJson('/api/search', { query: text });
  if (ask !== latestAsk) return;
  search = { query: text.trim(), results };
  showStatus('');
  renderResults();
}

async function searchIfWords(text, ask) {
  const { kind } = await postJson('/api/classify', { text });
  if (ask !== latestAsk) return;
  if (kind === 'search') return searchFor(text, ask);
  showStatus('');
  closeResults();
}

async function submitBox(event) {
  event.preventDefault();
  const text = $('link').value;
  const ask = newAsk();
  $('go').disabled = true;
  showError('');
  showStatus('');
  try {
    const { kind } = await postJson('/api/classify', { text });
    await (kind === 'search' ? searchFor(text, ask) : addLink(text));
  } catch (error) {
    if (ask === latestAsk) {
      showStatus('');
      showError(error.message);
    }
  } finally {
    $('go').disabled = false;
  }
}

async function searchWhileTyping() {
  const text = $('link').value;
  const ask = latestAsk;
  showError('');
  try {
    await searchIfWords(text, ask);
  } catch (error) {
    if (ask === latestAsk) {
      showStatus('');
      showError(error.message);
    }
  }
}

function onTyping(event) {
  if (event.isComposing) return;
  newAsk();
  const text = $('link').value.trim();
  if (!text) {
    showStatus('');
    return closeResults();
  }
  if (text.length >= MIN_LIVE_LETTERS) searchTimer = setTimeout(searchWhileTyping, SEARCH_DELAY_MS);
  else showStatus('');
}

function toggleExpanded(id) {
  if (expanded.has(id)) expanded.delete(id);
  else expanded.add(id);
  render();
}

async function addResult(index) {
  const added = await postJson('/api/list/results', { key: search.results[index].key });
  await refreshList();
  showStatus(added.duplicate ? ALREADY_ADDED : '');
}

const ACTIONS = {
  start: () => postJson('/api/list/start').then(refreshList),
  resume: () => postJson('/api/list/resume').then(refreshList),
  clear: () => sendJson('DELETE', '/api/list').then(refreshList),
  remove: ({ job }) => sendJson('DELETE', `/api/jobs/${job}`).then(refreshList),
  retry: ({ job, number }) => postJson(`/api/jobs/${job}/tracks/${number}/retry`).then(refreshList),
  'retry-item': ({ job }) => postJson(`/api/jobs/${job}/retry-failed`).then(refreshList),
  add: ({ index }) => addResult(Number(index)),
  save: ({ job, number }) => saveOrChoose({ job, number: number ? Number(number) : undefined }),
  select: ({ job, number }, box) => postJson(`/api/jobs/${job}/select`, { selected: box.checked, number: number ? Number(number) : null }).then(refreshList),
  'change-folder': () => openPicker(null),
};

function savedMessage({ saved, skipped, folder }) {
  if (!saved) return `Nothing new to save: ${skipped === 1 ? 'that track is' : `all ${skipped} are`} already in ${folder}.`;
  const already = skipped ? ` ${skipped} more ${skipped === 1 ? 'was' : 'were'} already there.` : '';
  return `Saved ${plural(saved, 'track')} to ${folder}.${already}`;
}

function showSaveNote(kind, text) {
  saveNote = text ? { kind, text } : null;
  render();
}

async function saveNow(target) {
  showSaveNote('working', 'Saving…');
  try {
    showSaveNote('saved', savedMessage(await postJson('/api/save', target)));
  } catch (error) {
    showSaveNote('problem', error.message);
  }
}

function saveOrChoose(target) {
  return config?.save_folder ? saveNow(target) : openPicker(target);
}

function folderRow(folder) {
  return `<button class="pick" data-path="${esc(folder.path)}"><span class="pick-name">${esc(folder.name)}</span></button>`;
}

function showPickerError(message) {
  $('picker-error').textContent = message;
  $('picker-error').hidden = !message;
}

function updateUseButton() {
  $('picker-use').disabled = !$('folder-path').value.trim();
}

async function browse(path) {
  showPickerError('');
  const listing = await postJson('/api/folders', { path });
  const up = listing.path ? `<button class="pick" data-path="${esc(listing.parent)}"><span class="pick-name">↑ Up</span></button>` : '';
  $('folder-path').value = listing.path;
  $('folder-list').innerHTML = up + listing.folders.map(folderRow).join('');
  updateUseButton();
}

async function chooseInSystemWindow(target) {
  if (choosingFolder) return;
  choosingFolder = true;
  showSaveNote('working', 'Choose a folder in the window that opened. It may be behind this one.');
  try {
    const { path, unavailable } = await postJson('/api/pick-folder');
    showSaveNote();
    if (unavailable) return await openPageDialog(target);
    if (!path) return;
    config.save_folder = path;
    render();
    if (target) await saveNow(target);
  } finally {
    choosingFolder = false;
  }
}

function openPicker(target) {
  return config?.native_picker ? chooseInSystemWindow(target) : openPageDialog(target);
}

async function openPageDialog(target) {
  pendingSave = target;
  try {
    await browse(config?.save_folder ?? '');
  } catch {
    await browse('');
  }
  $('picker').showModal();
}

async function useFolder() {
  showPickerError('');
  try {
    const { path } = await postJson('/api/save-folder', { path: $('folder-path').value });
    config.save_folder = path;
    $('picker').close();
    render();
    if (pendingSave) await saveNow(pendingSave);
  } catch (error) {
    if ($('picker').open) showPickerError(error.message);
    else showError(error.message);
  }
}

function onAction(event) {
  const control = event.target.closest('[data-act]');
  if (!control) return;
  const { act } = control.dataset;
  if (act === 'toggle') return toggleExpanded(control.dataset.job);
  if (act === 'close-results') {
    newAsk();
    showStatus('');
    return closeResults();
  }
  showError('');
  ACTIONS[act](control.dataset, control).catch(error => {
    showError(error.message);
    redraw();
  });
}

function showThemeIcon() {
  const next = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark';
  $('theme').innerHTML = THEME_ICONS[next];
  $('theme').setAttribute('aria-label', `Switch to ${next} mode`);
  $('theme').title = `Switch to ${next} mode`;
}

function toggleTheme() {
  const next = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark';
  document.documentElement.dataset.theme = next;
  localStorage.setItem('theme', next);
  showThemeIcon();
}

async function loadConfig() {
  config = await (await fetch('/api/config')).json();
  $('demo').hidden = !config.demo;
  render();
}

// Mixdown runs for as long as a page holds this open.
function stayConnected() {
  const alive = new EventSource('/api/alive');
  let waiting = 0;
  let lost = false;
  alive.onmessage = () => {
    clearTimeout(waiting);
    waiting = 0;
    if (!lost) return;
    lost = false;
    $('lost').hidden = true;
    loadConfig();
    refreshList();
  };
  alive.onerror = () => {
    if (waiting) return;
    waiting = setTimeout(() => {
      lost = true;
      $('lost').textContent = STOPPED;
      $('lost').hidden = false;
    }, LOST_AFTER_MS);
  };
}

$('paste').addEventListener('submit', submitBox);
$('link').addEventListener('input', onTyping);
$('link').addEventListener('compositionend', onTyping);
$('theme').addEventListener('click', toggleTheme);
$('view').addEventListener('click', onAction);
$('view').addEventListener('pointerdown', () => {
  holding = true;
});
for (const end of ['pointerup', 'pointercancel', 'blur']) window.addEventListener(end, release);
$('results').addEventListener('click', onAction);
$('folder-list').addEventListener('click', event => {
  const row = event.target.closest('[data-path]');
  if (row) browse(row.dataset.path).catch(error => showPickerError(error.message));
});
$('picker-path').addEventListener('submit', event => {
  event.preventDefault();
  browse($('folder-path').value).catch(error => showPickerError(error.message));
});
$('folder-path').addEventListener('input', updateUseButton);
$('picker-use').addEventListener('click', useFolder);
$('picker-cancel').addEventListener('click', () => $('picker').close());
showThemeIcon();
stayConnected();
render();
loadConfig();
refreshList();
