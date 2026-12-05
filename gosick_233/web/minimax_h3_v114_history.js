import { closeOnOutsideClick } from './minimax_h3_v114_dialog.js';

const ENDPOINT = '/minimax_h3/v114/history';

function button(label, kind = '') {
  const element = document.createElement('button');
  element.type = 'button';
  element.className = `h3-v114-history-button ${kind}`;
  element.textContent = label;
  return element;
}

function installStyles() {
  if (document.getElementById('h3-v114-history-styles')) return;
  const style = document.createElement('style');
  style.id = 'h3-v114-history-styles';
  style.textContent = `
    .h3-v114-history-overlay{position:fixed;inset:0;z-index:12000;display:grid;place-items:center;padding:18px;background:#000b;backdrop-filter:blur(3px)}
    .h3-v114-history-dialog{box-sizing:border-box;display:flex;flex-direction:column;width:min(1000px,calc(100vw - 36px));max-height:calc(100vh - 36px);padding:18px;border:1px solid #397b84;border-radius:12px;background:#10191d;color:#dce9ec;box-shadow:0 24px 70px #000c;font:14px/1.5 system-ui,sans-serif}
    .h3-v114-history-header{display:flex;align-items:flex-start;justify-content:space-between;gap:14px;flex-shrink:0}
    .h3-v114-history-header h2{margin:0;font-size:19px;color:#e9fbfd}.h3-v114-history-header p{margin:4px 0 0;color:#a9c0c5;font-size:12px}
    .h3-v114-history-button{min-height:36px;padding:6px 12px;border:1px solid #397b84;border-radius:7px;background:#18343b;color:#d8f8fc;font:inherit;cursor:pointer}.h3-v114-history-button:hover:not(:disabled){border-color:#67d9e7;background:#244952}.h3-v114-history-button:disabled{opacity:.4;cursor:not-allowed}.h3-v114-history-button.danger{border-color:#93535e;background:#351d24;color:#ffc4cd}.h3-v114-history-button.danger:hover:not(:disabled){background:#552a35}.h3-v114-history-button.primary{border-color:#319464;background:#173b2a;color:#bfffd8}
    .h3-v114-history-toolbar{display:flex;align-items:center;flex-wrap:wrap;gap:8px;margin:16px 0 10px;flex-shrink:0}.h3-v114-history-select-all{display:flex;align-items:center;gap:8px;min-height:36px;cursor:pointer;margin-right:3px}.h3-v114-history-dialog input[type=checkbox]{width:19px;height:19px;margin:0;accent-color:#52c5d4;cursor:pointer;flex-shrink:0}
    .h3-v114-history-count{margin:0 0 9px;color:#a9c0c5;font-size:12px;flex-shrink:0}.h3-v114-history-list{min-height:130px;overflow:auto;overscroll-behavior:contain;display:flex;flex-direction:column;gap:10px;padding:2px 5px 2px 0}
    .h3-v114-history-entry{padding:12px;border:1px solid #2b4850;border-radius:9px;background:#111d21}.h3-v114-history-entry.selected{border-color:#59c9d8;background:#14282e}.h3-v114-history-entry-header{display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:8px}.h3-v114-history-check{display:flex;align-items:center;gap:9px;min-height:36px;cursor:pointer;color:#e5f5f8}.h3-v114-history-meta{margin:3px 0 7px 28px;color:#a9c0c5;font-size:12px;overflow-wrap:anywhere}.h3-v114-history-entry-actions{display:flex;gap:7px;flex-wrap:wrap}.h3-v114-history-preview{margin:0 0 7px;white-space:pre-wrap;overflow-wrap:anywhere;color:#c4d5d9;font-size:13px;display:-webkit-box;-webkit-line-clamp:3;-webkit-box-orient:vertical;overflow:hidden}.h3-v114-history-entry details{color:#9fdde5;font-size:12px}.h3-v114-history-entry summary{cursor:pointer;min-height:28px}.h3-v114-history-entry pre{max-height:300px;overflow:auto;white-space:pre-wrap;overflow-wrap:anywhere;font:13px/1.65 system-ui,sans-serif;color:#deeaed;padding:10px;border-radius:7px;background:#0c1518;margin:5px 0 0}.h3-v114-history-empty{margin:auto;text-align:center;color:#a9c0c5;padding:32px 10px}
    .h3-v114-history-footer{display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;margin-top:12px;flex-shrink:0}.h3-v114-history-status{margin:0;min-height:21px;color:#a9c0c5;overflow-wrap:anywhere}.h3-v114-history-status[data-kind=error]{color:#ff9da8}.h3-v114-history-status[data-kind=success]{color:#7fe2a9}
    .h3-v114-history-seeds{margin:0 0 9px;color:#b4dce3;font-size:12px;overflow-wrap:anywhere;user-select:text}
    .h3-v114-history-content{display:grid;grid-template-columns:minmax(0,1fr) auto;align-items:start;gap:18px;margin-top:8px}.h3-v114-history-text{min-width:0}.h3-v114-history-text .h3-v114-history-meta{margin-left:0}
    .h3-v114-history-search{box-sizing:border-box;flex-shrink:0;width:100%;min-height:38px;margin-top:14px;padding:8px 12px;border:1px solid #397b84;border-radius:8px;background:#0c1518;color:#deeaed;font:inherit;outline:none}.h3-v114-history-search:focus{border-color:#67d9e7}.h3-v114-history-search::placeholder{color:#8ba6ad}.h3-v114-history-button.favorite{min-width:36px;padding:0 7px;background:transparent;border-color:#42616a;color:#bdd0d5;font-size:25px;line-height:1}.h3-v114-history-button.favorite[aria-pressed=true]{color:#ffcf69;border-color:#a88b4d;background:#312a18}
    .h3-v114-history-videos{display:flex;flex-wrap:wrap;justify-content:flex-end;align-items:flex-start;gap:10px;max-width:370px;margin:0}.h3-v114-history-video{position:relative;display:flex;flex-direction:column;align-items:center;width:180px;height:102px;max-width:100%;padding:0;border:1px solid #397b84;border-radius:8px;overflow:hidden;background:#080f12;color:#d8f8fc;cursor:pointer;font:12px/1.5 system-ui,sans-serif}.h3-v114-history-video:hover{border-color:#67d9e7}.h3-v114-history-video img{display:block;width:100%;height:102px;object-fit:contain;background:#080f12}.h3-v114-history-video .h3-v114-history-branch{position:absolute;top:6px;left:6px;padding:2px 7px;border-radius:4px;background:#000b;color:#fff;font-size:12px;pointer-events:none}.h3-v114-history-play{position:absolute;top:calc(50% - 20px);left:calc(50% - 20px);width:40px;height:40px;display:grid;place-items:center;border-radius:50%;background:#0009;color:white;font-size:21px;pointer-events:none}
    .h3-v114-history-player-overlay{z-index:12010}.h3-v114-history-player{width:min(1000px,calc(100vw - 36px));min-height:0}.h3-v114-history-player video{display:block;width:100%;min-height:0;max-height:calc(100vh - 180px);margin-top:12px;background:#000;object-fit:contain}.h3-v114-history-player-status{margin:10px 0 0;color:#ff9da8;font-size:13px}
    @media(max-width:800px){.h3-v114-history-videos{max-width:150px}.h3-v114-history-video{width:150px}}
    @media(max-width:600px){.h3-v114-history-dialog{padding:12px}.h3-v114-history-toolbar{gap:6px}.h3-v114-history-entry-header{align-items:flex-start}.h3-v114-history-entry-actions{width:100%;margin-left:28px}.h3-v114-history-entry-actions button{font-size:12px}.h3-v114-history-meta{margin-left:0}.h3-v114-history-content{gap:10px}.h3-v114-history-videos{max-width:105px}.h3-v114-history-video{width:105px;height:70px}.h3-v114-history-video img{height:70px}}
  `;
  document.head.append(style);
}

function openVideoPreview(entry, media, onClose) {
  const overlay = document.createElement('div');
  overlay.className = 'h3-v114-history-overlay h3-v114-history-player-overlay';
  const dialog = document.createElement('section');
  dialog.className = 'h3-v114-history-dialog h3-v114-history-player';
  dialog.setAttribute('role', 'dialog');
  dialog.setAttribute('aria-modal', 'true');
  const label = media.branch === 'first' ? '一采' : '二采';
  dialog.setAttribute('aria-label', `${label}视频预览`);
  const header = document.createElement('header');
  header.className = 'h3-v114-history-header';
  const title = document.createElement('h2');
  title.textContent = `${label}视频 · 片段 ${entry.segment_index}/${entry.segment_count} · ${entry.seconds} 秒`;
  const close = button('关闭播放');
  header.append(title, close);
  const video = document.createElement('video');
  video.controls = true;
  video.autoplay = true;
  video.playsInline = true;
  video.preload = 'metadata';
  const query = new URLSearchParams({ filename: media.filename, subfolder: media.subfolder || '', type: 'output' });
  video.src = `/view?${query}`;
  const status = document.createElement('p');
  status.className = 'h3-v114-history-player-status';
  status.hidden = true;
  video.onerror = () => {
    status.textContent = '无法播放视频，文件可能已移动或删除，或浏览器不支持此视频格式。';
    status.hidden = false;
  };
  dialog.append(header, video, status);
  overlay.append(dialog);
  document.body.append(overlay);
  let closed = false;
  const dismiss = () => {
    if (closed) return;
    closed = true;
    video.pause();
    video.removeAttribute('src');
    video.load();
    overlay.remove();
    onClose?.();
  };
  close.onclick = dismiss;
  closeOnOutsideClick(overlay, dismiss);
  overlay.addEventListener('pointerdown', event => event.stopPropagation());
  overlay.addEventListener('wheel', event => event.stopPropagation(), { passive: true });
  return dismiss;
}

async function requestHistory(path = '', options = {}) {
  const response = await fetch(ENDPOINT + path, { cache: 'no-store', ...options });
  const data = await response.json().catch(() => ({}));
  if (!response.ok || !data.ok) throw new Error(data.error || `无法读取生成历史（HTTP ${response.status}）`);
  return data;
}

export function openGenerationHistory(onExport) {
  installStyles();
  const overlay = document.createElement('div');
  overlay.className = 'h3-v114-history-overlay';
  const dialog = document.createElement('section');
  dialog.className = 'h3-v114-history-dialog';
  dialog.setAttribute('role', 'dialog');
  dialog.setAttribute('aria-modal', 'true');
  dialog.setAttribute('aria-label', '生成历史');
  const header = document.createElement('header');
  header.className = 'h3-v114-history-header';
  const heading = document.createElement('div');
  const title = document.createElement('h2');
  title.textContent = '生成历史';
  const note = document.createElement('p');
  note.textContent = '视频成功生成后自动记录，点击缩略图播放独立保存的视频。导出提示词和秒数，按生成顺序追加为新片段。';
  heading.append(title, note);
  const close = button('关闭');
  header.append(heading, close);
  const toolbar = document.createElement('div');
  toolbar.className = 'h3-v114-history-toolbar';
  const selectAllLabel = document.createElement('label');
  selectAllLabel.className = 'h3-v114-history-select-all';
  const selectAll = document.createElement('input');
  selectAll.type = 'checkbox';
  selectAllLabel.append(selectAll, document.createTextNode('全选已加载'));
  const exportSelected = button('导出已选到新片段', 'primary');
  const deleteSelected = button('删除已选', 'danger');
  const clear = button('清空历史', 'danger');
  const refresh = button('刷新');
  const favorites = button('收藏夹');
  favorites.setAttribute('aria-pressed', 'false');
  toolbar.append(selectAllLabel, exportSelected, deleteSelected, favorites, clear, refresh);
  const search = document.createElement('input');
  search.type = 'search';
  search.className = 'h3-v114-history-search';
  search.placeholder = '搜索提示词关键词';
  search.setAttribute('aria-label', '搜索提示词关键词');
  search.maxLength = 500;
  const count = document.createElement('p');
  count.className = 'h3-v114-history-count';
  const list = document.createElement('div');
  list.className = 'h3-v114-history-list';
  const footer = document.createElement('footer');
  footer.className = 'h3-v114-history-footer';
  const feedback = document.createElement('p');
  feedback.className = 'h3-v114-history-status';
  feedback.setAttribute('role', 'status');
  const more = button('加载更多');
  footer.append(feedback, more);
  dialog.append(header, search, toolbar, count, list, footer);
  overlay.append(dialog);
  document.body.append(overlay);

  let entries = [], total = 0, nextBefore = null, hasMore = false, busy = false;
  let allTotal = 0, favoriteTotal = 0, clearableTotal = 0, favoritesOnly = false, mutating = false;
  let loadController = null, loadToken = 0, searchTimer = null, closed = false;
  let closePlayer = null;
  const selected = new Map();
  const setFeedback = (message, kind = '') => { feedback.textContent = message; feedback.dataset.kind = kind; };
  const syncActions = () => {
    count.textContent = `${search.value.trim() ? '匹配' : '共'} ${total} 条 · 已加载 ${entries.length} 条 · 已选 ${selected.size} 条 · 最新生成在前`;
    title.textContent = favoritesOnly ? '收藏夹' : '生成历史';
    dialog.setAttribute('aria-label', title.textContent);
    favorites.textContent = favoritesOnly ? '返回历史' : `收藏夹 (${favoriteTotal})`;
    favorites.setAttribute('aria-pressed', String(favoritesOnly));
    favorites.disabled = search.disabled = mutating;
    selectAll.checked = entries.length > 0 && entries.every(entry => selected.has(entry.id));
    selectAll.indeterminate = selected.size > 0 && !selectAll.checked;
    selectAll.disabled = busy || !entries.length;
    exportSelected.disabled = deleteSelected.disabled = busy || !selected.size;
    clear.disabled = busy || !clearableTotal;
    clear.title = '清空未收藏的历史，保留全部收藏';
    refresh.disabled = busy;
    close.disabled = mutating;
    more.hidden = !hasMore;
    more.disabled = busy;
    for (const item of list.querySelectorAll('button,input')) item.disabled = busy;
  };
  const exportEntries = records => {
    if (busy) return;
    try {
      onExport([...records].sort((a, b) => a.seq - b.seq));
      setFeedback(`已导出 ${records.length} 条到主界面的新片段。历史记录仍然保留。`, 'success');
    } catch (error) { setFeedback(error.message || String(error), 'error'); }
  };
  const renderEntries = () => {
    closePlayer?.();
    list.replaceChildren();
    if (!entries.length) {
      const empty = document.createElement('p');
      empty.className = 'h3-v114-history-empty';
      empty.textContent = busy ? '正在读取…' : search.value.trim() ? '没有匹配的提示词。'
        : favoritesOnly ? '还没有收藏。点击历史记录上的 ☆ 即可收藏。' : '还没有生成历史。之后成功生成的视频会记录在这里。';
      list.append(empty);
    }
    for (const entry of entries) {
      const row = document.createElement('article');
      row.className = `h3-v114-history-entry${selected.has(entry.id) ? ' selected' : ''}`;
      row.dataset.historyId = entry.id;
      const rowHeader = document.createElement('div');
      rowHeader.className = 'h3-v114-history-entry-header';
      const choice = document.createElement('label');
      choice.className = 'h3-v114-history-check';
      const checkbox = document.createElement('input');
      checkbox.type = 'checkbox';
      checkbox.checked = selected.has(entry.id);
      checkbox.setAttribute('aria-label', `选择 ${new Date(entry.created_at).toLocaleString()} 片段 ${entry.segment_index}`);
      checkbox.onchange = () => {
        if (checkbox.checked) selected.set(entry.id, entry); else selected.delete(entry.id);
        row.classList.toggle('selected', checkbox.checked);
        syncActions();
      };
      const stamp = document.createElement('strong');
      stamp.textContent = new Date(entry.created_at).toLocaleString('zh-CN', { hour12: false });
      choice.append(checkbox, stamp);
      const actions = document.createElement('div');
      actions.className = 'h3-v114-history-entry-actions';
      const favorite = button(entry.favorite ? '★' : '☆', 'favorite');
      favorite.title = entry.favorite ? '取消收藏' : '收藏';
      favorite.setAttribute('aria-label', favorite.title);
      favorite.setAttribute('aria-pressed', String(Boolean(entry.favorite)));
      favorite.onclick = () => setFavorite(entry);
      const singleExport = button('导出到新片段');
      singleExport.onclick = () => exportEntries([entry]);
      const singleDelete = button('删除', 'danger');
      singleDelete.onclick = () => removeEntries([entry.id]);
      actions.append(favorite, singleExport, singleDelete);
      rowHeader.append(choice, actions);
      const metadata = document.createElement('p');
      metadata.className = 'h3-v114-history-meta';
      metadata.textContent = [`${entry.seconds} 秒`, `片段 ${entry.segment_index}/${entry.segment_count}`, String(entry.mode || '').toUpperCase(), entry.model].filter(Boolean).join(' · ');
      const seeds = document.createElement('p');
      seeds.className = 'h3-v114-history-seeds';
      const recordedSeeds = Array.isArray(entry.seeds) ? entry.seeds : [];
      const distinctSeeds = [...new Set(recordedSeeds.map(item => String(item.seed)))];
      seeds.textContent = distinctSeeds.length === 1 ? `种子：${distinctSeeds[0]}` : recordedSeeds
        .map(item => `${item.branch === 'first' ? '一采' : '二采'}种子：${item.seed}`).join(' · ');
      seeds.hidden = !recordedSeeds.length;
      const preview = document.createElement('p');
      preview.className = 'h3-v114-history-preview';
      preview.textContent = entry.prompt;
      const details = document.createElement('details');
      const summary = document.createElement('summary');
      summary.textContent = '查看完整提示词';
      const fullPrompt = document.createElement('pre');
      fullPrompt.textContent = entry.prompt;
      details.append(summary, fullPrompt);
      const content = document.createElement('div');
      content.className = 'h3-v114-history-content';
      const text = document.createElement('div');
      text.className = 'h3-v114-history-text';
      text.append(metadata, seeds, preview, details);
      content.append(text);
      const videos = document.createElement('div');
      videos.className = 'h3-v114-history-videos';
      for (const media of entry.videos || []) {
        if (!['first', 'second'].includes(media.branch)) continue;
        const label = media.branch === 'first' ? '一采' : '二采';
        const thumb = button('');
        thumb.className = 'h3-v114-history-video';
        thumb.setAttribute('aria-label', `播放${label}视频`);
        thumb.dataset.branch = media.branch;
        const image = document.createElement('img');
        image.alt = `${label}视频缩略图`;
        image.loading = 'lazy';
        image.src = `${ENDPOINT}/${encodeURIComponent(entry.id)}/thumbnail/${media.branch}`;
        const play = document.createElement('div');
        play.className = 'h3-v114-history-play';
        play.textContent = '▶';
        const caption = document.createElement('span');
        caption.className = 'h3-v114-history-branch';
        caption.textContent = label;
        image.onerror = () => {
          image.style.display = 'none';
          thumb.dataset.unavailable = 'true';
          thumb.title = `${label}视频缩略图不可用`;
        };
        thumb.append(image, play, caption);
        thumb.onclick = () => {
          closePlayer?.();
          closePlayer = openVideoPreview(entry, media, () => { closePlayer = null; });
        };
        videos.append(thumb);
      }
      if (videos.childElementCount) content.append(videos);
      row.append(rowHeader, content);
      list.append(row);
    }
    syncActions();
  };
  const load = async (append, message = '') => {
    if (closed || mutating || (append && busy)) return;
    loadController?.abort();
    const controller = new AbortController();
    loadController = controller;
    const token = ++loadToken;
    busy = true;
    syncActions();
    setFeedback('正在读取生成历史…');
    try {
      const query = new URLSearchParams({ limit: '50', q: search.value.trim(), favorites: favoritesOnly ? '1' : '0' });
      if (append && nextBefore) query.set('before', String(nextBefore));
      const data = await requestHistory(`?${query}`, { signal: controller.signal });
      if (closed || token !== loadToken) return;
      if (!append) { entries = []; selected.clear(); }
      const known = new Set(entries.map(entry => entry.id));
      entries.push(...data.entries.filter(entry => !known.has(entry.id)));
      total = data.total;
      allTotal = data.all_total ?? data.total;
      favoriteTotal = data.favorite_total ?? entries.filter(entry => entry.favorite).length;
      clearableTotal = data.clearable_total ?? allTotal - favoriteTotal;
      nextBefore = data.next_before;
      hasMore = data.has_more;
      setFeedback(message, message ? 'success' : '');
    } catch (error) {
      if (error.name !== 'AbortError' && !closed && token === loadToken) setFeedback(error.message || String(error), 'error');
    } finally {
      if (!closed && token === loadToken) { loadController = null; busy = false; renderEntries(); }
    }
  };
  const setFavorite = async entry => {
    if (busy) return;
    busy = mutating = true;
    syncActions();
    try {
      const data = await requestHistory('/favorite', { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ id: entry.id, favorite: !entry.favorite }) });
      favoriteTotal += Number(data.favorite) - Number(Boolean(entry.favorite));
      entry.favorite = data.favorite;
      clearableTotal = allTotal - favoriteTotal;
      if (favoritesOnly && !data.favorite) {
        entries = entries.filter(item => item.id !== entry.id);
        selected.delete(entry.id);
        total = Math.max(0, total - 1);
      }
      setFeedback(data.favorite ? '已收藏，清空历史时会保留。' : '已取消收藏。', 'success');
    } catch (error) { setFeedback(error.message || String(error), 'error'); }
    finally { busy = mutating = false; renderEntries(); }
  };
  const removeEntries = async ids => {
    if (busy || !ids.length || !window.confirm(`确定删除这 ${ids.length} 条生成历史？`)) return;
    busy = mutating = true;
    syncActions();
    try {
      const data = await requestHistory('/delete', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ ids }) });
      const removed = new Set(ids);
      favoriteTotal = Math.max(0, favoriteTotal - entries.filter(entry => removed.has(entry.id) && entry.favorite).length);
      allTotal = Math.max(0, allTotal - data.deleted);
      clearableTotal = allTotal - favoriteTotal;
      entries = entries.filter(entry => !removed.has(entry.id));
      ids.forEach(id => selected.delete(id));
      total = Math.max(0, total - data.deleted);
      setFeedback(`已删除 ${data.deleted} 条生成历史。`, 'success');
    } catch (error) { setFeedback(error.message || String(error), 'error'); }
    finally { busy = mutating = false; renderEntries(); }
  };
  selectAll.onchange = () => {
    for (const entry of entries) {
      if (selectAll.checked) selected.set(entry.id, entry); else selected.delete(entry.id);
    }
    renderEntries();
  };
  exportSelected.onclick = () => exportEntries([...selected.values()]);
  deleteSelected.onclick = () => removeEntries([...selected.keys()]);
  clear.onclick = async () => {
    if (busy || !clearableTotal || !window.confirm(`确定清空 ${clearableTotal} 条未收藏的生成历史？全部收藏将保留。此操作无法撤销。`)) return;
    busy = mutating = true;
    syncActions();
    let deleted = null;
    try {
      const data = await requestHistory('/clear', { method: 'POST' });
      deleted = data.deleted;
    } catch (error) { setFeedback(error.message || String(error), 'error'); }
    finally { busy = mutating = false; renderEntries(); }
    if (deleted !== null) await load(false, `已清空 ${deleted} 条未收藏历史，收藏已保留。`);
  };
  favorites.onclick = () => {
    if (mutating) return;
    clearTimeout(searchTimer);
    favoritesOnly = !favoritesOnly;
    load(false);
  };
  search.oninput = () => {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(() => load(false), 180);
  };
  refresh.onclick = () => load(false);
  more.onclick = () => load(true);
  const cleanup = () => {
    closed = true;
    ++loadToken;
    clearTimeout(searchTimer);
    loadController?.abort();
    closePlayer?.();
    overlay.remove();
  };
  const dismiss = () => { if (!mutating) cleanup(); };
  close.onclick = dismiss;
  closeOnOutsideClick(overlay, dismiss);
  overlay.addEventListener('pointerdown', event => event.stopPropagation());
  overlay.addEventListener('wheel', event => event.stopPropagation(), { passive: true });
  load(false);
  return cleanup;
}
