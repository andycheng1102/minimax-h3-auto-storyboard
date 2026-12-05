import { api } from '../../scripts/api.js';
import { closeOnOutsideClick } from './minimax_h3_v115_dialog.js';

const FILE = 'minimax_h3_v115_prompt_templates.json';

function element(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function styles() {
  if (document.getElementById('h3-v115-templates-style')) return;
  const style = element('style');
  style.id = 'h3-v115-templates-style';
  style.textContent = `
    .h3-v115-templates-overlay{position:fixed;inset:0;z-index:12000;display:grid;place-items:center;padding:18px;background:#000b;backdrop-filter:blur(3px)}
    .h3-v115-templates-dialog{box-sizing:border-box;display:flex;flex-direction:column;gap:14px;width:min(820px,100%);max-height:calc(100dvh - 36px);overflow:auto;padding:18px;border:1px solid #397b84;border-radius:12px;background:#10191d;color:#dce9ec;font:14px/1.5 system-ui,sans-serif;box-shadow:0 24px 70px #000c}
    .h3-v115-templates-dialog *{box-sizing:border-box}.h3-v115-templates-dialog header{display:flex;align-items:center;justify-content:space-between;gap:12px}.h3-v115-templates-dialog h2{margin:0;font-size:20px}
    .h3-v115-templates-dialog button{min-height:38px;padding:7px 12px;border:1px solid #397b84;border-radius:7px;background:#18343b;color:#d8f8fc;font:inherit;cursor:pointer}.h3-v115-templates-dialog button:hover:not(:disabled){background:#244952;border-color:#67d9e7}.h3-v115-templates-dialog button:disabled{opacity:.45;cursor:default}.h3-v115-templates-dialog button.primary{background:#67e8f9;color:#082027;border-color:#67e8f9;font-weight:650}.h3-v115-templates-dialog button.danger{background:#351d24;border-color:#93535e;color:#ffc4cd}
    .h3-v115-templates-dialog :focus-visible{outline:2px solid #67e8f9;outline-offset:3px}
    .h3-v115-templates-dialog button.primary:hover:not(:disabled){background:#a5f3fc;border-color:#a5f3fc}
    .h3-v115-templates-list{display:flex;flex-direction:column;gap:10px;max-height:60vh;overflow:auto;padding:3px;min-height:0}.h3-v115-template-row{display:flex;align-items:center;gap:12px;padding:10px;border:1px solid #31515a;border-radius:8px;background:#111d21;flex-shrink:0}.h3-v115-templates-dialog .h3-v115-template-title{flex:1;min-width:0;padding:6px 2px;border:0;background:transparent;text-align:left;font-weight:650;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.h3-v115-templates-dialog .h3-v115-template-title:hover:not(:disabled){background:transparent;color:#67e8f9}.h3-v115-template-row-actions{display:flex;gap:7px;flex-shrink:0}.h3-v115-template-row-actions button{font-size:13px;padding:7px 9px}.h3-v115-templates-dialog .h3-v115-template-add{display:flex;align-items:center;justify-content:center;gap:10px;min-height:64px;border-style:dashed;background:#10272d;flex-shrink:0}.h3-v115-template-plus{font-size:26px;font-weight:400;line-height:1}
    .h3-v115-templates-editor{display:flex;flex-direction:column;gap:12px;min-width:0}.h3-v115-templates-editor label{display:flex;flex-direction:column;gap:6px;color:#b2c6cd}.h3-v115-templates-editor input,.h3-v115-templates-editor textarea{width:100%;padding:9px 11px;border:1px solid #397b84;border-radius:7px;background:#0c1518;color:#deeaed;font:inherit}.h3-v115-templates-editor textarea{height:clamp(230px,40vh,460px);min-height:180px;resize:vertical;line-height:1.65}
    .h3-v115-templates-actions{display:flex;gap:8px;flex-wrap:wrap;justify-content:flex-end;border-top:1px solid #31515a;padding-top:14px}.h3-v115-templates-note{margin:0;color:#a9c0c5;font-size:13px}.h3-v115-templates-status{min-height:22px;margin:0;color:#a9c0c5}.h3-v115-templates-status[data-error=true]{color:#ff9da8}.h3-v115-template-editor-overlay{z-index:12010}.h3-v115-template-editor-dialog{width:min(780px,100%)}
    @media(max-width:640px){.h3-v115-templates-dialog{padding:12px}.h3-v115-template-row{flex-wrap:wrap;gap:4px}.h3-v115-templates-dialog .h3-v115-template-title{flex-basis:100%}.h3-v115-template-row-actions{flex-wrap:wrap;justify-content:flex-end;width:100%}.h3-v115-templates-editor textarea{height:230px}}
  `;
  document.head.append(style);
}

function dialogFrame(title, overlayClass = '', dialogClass = '', canClose = () => true, onClose) {
  const previousFocus = document.activeElement;
  const overlay = element('div', `h3-v115-templates-overlay ${overlayClass}`);
  const dialog = element('section', `h3-v115-templates-dialog ${dialogClass}`);
  dialog.setAttribute('role', 'dialog');
  dialog.setAttribute('aria-modal', 'true');
  dialog.setAttribute('aria-label', title);
  const header = element('header');
  const closeButton = element('button', '', '关闭');
  header.append(element('h2', '', title), closeButton);
  dialog.append(header);
  overlay.append(dialog); document.body.append(overlay);
  let closed = false;
  const close = () => {
    if (!canClose() || closed) return;
    closed = true; overlay.remove(); previousFocus?.focus(); onClose?.();
  };
  closeButton.onclick = close;
  closeOnOutsideClick(overlay, close);
  overlay.addEventListener('pointerdown', event => event.stopPropagation());
  overlay.addEventListener('wheel', event => event.stopPropagation(), {passive: true});
  overlay.addEventListener('keyup', event => event.stopPropagation());
  overlay.addEventListener('keydown', event => {
    event.stopPropagation();
    if (event.key === 'Escape') { event.preventDefault(); close(); }
    if (event.key !== 'Tab') return;
    const controls = [...dialog.querySelectorAll('button,input,textarea')].filter(control => !control.disabled);
    const first = controls[0], last = controls.at(-1);
    if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus(); }
    else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus(); }
  });
  closeButton.focus();
  return {dialog, closeButton, close};
}

export function openPromptTemplates(onExport) {
  styles();
  let templates = [], ready = false, busy = false, closed = false, editorFrame = null;
  const frame = dialogFrame('提示词模板', '', '', () => !busy, () => {
    editorFrame?.close(); closed = true;
  });
  const {dialog, closeButton} = frame;
  const list = element('div', 'h3-v115-templates-list');
  list.setAttribute('aria-label', '已保存模板');
  const add = element('button', 'h3-v115-template-add');
  const plus = element('span', 'h3-v115-template-plus', '＋');
  plus.setAttribute('aria-hidden', 'true');
  add.append(plus, element('span', '', '添加模板'));
  const status = element('p', 'h3-v115-templates-status', '正在读取模板…');
  status.setAttribute('role', 'status');
  dialog.append(list, element('p', 'h3-v115-templates-note', '点击名称编辑；导出会追加到原提示词末尾。'), status);
  const message = (text, error = false) => { status.textContent = text; status.dataset.error = String(error); };
  const sync = () => {
    for (const control of dialog.querySelectorAll('button')) control.disabled = busy || !ready;
    closeButton.disabled = busy;
    for (const control of editorFrame?.dialog.querySelectorAll('button,input,textarea') || []) control.disabled = busy;
  };
  const focusTemplate = id => {
    const row = [...list.querySelectorAll('.h3-v115-template-row')].find(item => item.dataset.id === id);
    (row?.querySelector('.h3-v115-template-title') || add).focus();
  };
  const persist = async next => {
    busy = true; sync();
    try {
      await api.storeUserData(FILE, next);
      templates = next;
    } finally { busy = false; sync(); }
  };
  const exportPrompt = (template, scope) => {
    try {
      const count = onExport(template.prompt, scope);
      message(scope === 'all' ? `已追加到全部 ${count} 个片段，原提示词保留。` : '已追加到当前片段，原提示词保留。');
    } catch (error) { message(error.message, true); }
  };
  const openEditor = template => {
    let editingId = template?.id || null;
    editorFrame = dialogFrame(template ? '编辑模板' : '添加模板', 'h3-v115-template-editor-overlay', 'h3-v115-template-editor-dialog', () => !busy, () => {
      editorFrame = null; focusTemplate(editingId);
    });
    const editor = element('div', 'h3-v115-templates-editor');
    const nameLabel = element('label', '', '模板名称');
    const name = element('input');
    name.type = 'text'; name.placeholder = '自定义模板名称'; name.value = template?.name || '';
    nameLabel.append(name);
    const promptLabel = element('label', '', '模板提示词');
    const prompt = element('textarea');
    prompt.placeholder = '手动输入你的提示词模板。'; prompt.value = template?.prompt || '';
    promptLabel.append(prompt); editor.append(nameLabel, promptLabel);
    const feedback = element('p', 'h3-v115-templates-status');
    feedback.setAttribute('role', 'status');
    const fail = text => { feedback.textContent = text; feedback.dataset.error = 'true'; };
    const actions = element('footer', 'h3-v115-templates-actions');
    const cancel = element('button', '', '取消');
    const save = element('button', 'primary', '保存模板');
    const currentEditor = editorFrame;
    cancel.onclick = currentEditor.close;
    save.onclick = async () => {
      if (!name.value.trim()) { fail('请输入模板名称。'); name.focus(); return; }
      if (!prompt.value.trim()) { fail('请输入模板提示词。'); prompt.focus(); return; }
      const saved = {id: editingId || crypto.randomUUID(), name: name.value.trim(), prompt: prompt.value};
      const next = editingId ? templates.map(item => item.id === editingId ? saved : item) : [...templates, saved];
      try {
        await persist(next); editingId = saved.id; renderList(); currentEditor.close();
        message(`已保存模板“${saved.name}”。`);
      } catch (error) { fail(`保存失败：${error.message}`); save.focus(); }
    };
    actions.append(cancel, save); currentEditor.dialog.append(editor, feedback, actions);
    name.focus();
  };
  const renderList = () => {
    list.replaceChildren();
    for (const template of templates) {
      const row = element('article', 'h3-v115-template-row');
      row.dataset.id = template.id;
      const title = element('button', 'h3-v115-template-title', template.name);
      title.title = `编辑模板：${template.name}`;
      title.onclick = () => openEditor(template);
      const actions = element('div', 'h3-v115-template-row-actions');
      const current = element('button', '', '导出到当前片段');
      const all = element('button', '', '导出到所有片段');
      const remove = element('button', 'danger', '删除');
      remove.setAttribute('aria-label', `删除模板 ${template.name}`);
      current.onclick = () => exportPrompt(template, 'current');
      all.onclick = () => exportPrompt(template, 'all');
      remove.onclick = async () => {
        try {
          await persist(templates.filter(item => item.id !== template.id)); renderList();
          message(`已删除模板“${template.name}”。`); add.focus();
        } catch (error) { message(`删除失败：${error.message}`, true); remove.focus(); }
      };
      actions.append(current, all, remove); row.append(title, actions); list.append(row);
    }
    list.append(add); sync();
  };
  add.onclick = () => openEditor(null);
  renderList();
  (async () => {
    try {
      const response = await api.getUserData(FILE);
      if (closed) return;
      if (response.status === 404) templates = [];
      else {
        if (!response.ok) throw new Error(`HTTP ${response.status}`);
        templates = await response.json();
        if (!Array.isArray(templates)) throw new Error('模板文件格式无效');
      }
      ready = true; renderList(); message('');
    } catch (error) { message(`读取模板失败：${error.message}`, true); }
  })();
  return frame.close;
}
