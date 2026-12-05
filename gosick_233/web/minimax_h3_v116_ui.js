import { app } from "../../scripts/app.js";
import { openGenerationHistory } from "./minimax_h3_v116_history.js";
import { upgradeV116Prompt } from "./minimax_h3_v116_memory.js";
import { openMediaEditor } from "./minimax_h3_v116_media.js";
import { bindListSelection, closeOnOutsideClick } from "./minimax_h3_v116_dialog.js";
import { openPromptTemplates } from "./minimax_h3_v116_templates.js";
import { appliedMvTrack, buildMvPanel, clearAppliedMv, mvFrameRanges } from "./minimax_h3_v116_mv.js";

const NODE_CLASSES = new Set(["gosick_233_MiniMaxH3EasyV116"]);
const SEGMENTS_PROP = "minimax_h3_v116_segments";
const ACTIVE_PROP = "minimax_h3_v116_active_segment";
const AI_COLLAPSED_PROP = "minimax_h3_v116_ai_collapsed";
const AI_LANGUAGE_PROP = "minimax_h3_v116_ai_output_language";
const AI_REASONING_PROP = "minimax_h3_v116_ai_reasoning_enabled";
const DIRECTOR_STYLE_PROP = "minimax_h3_v116_director_style_id";
const VISUAL_STYLE_PROP = "minimax_h3_v116_visual_style_id";
const BATCH_DRAFT_PROP = "minimax_h3_v116_batch_ai_draft";
const SECOND_RESUME_PROP = "minimax_h3_v116_second_pass_resume";
const CUSTOM_RANGE_PROP = "minimax_h3_v116_custom_range";
const CONT_PROP = "minimax_h3_v116_continuation";
const SECOND_PASS_SAVE_CLASS = "gosick_233_ConditionalSecondPassSaveV116";
const LEGACY_SECOND_PASS_SAVE_CLASS = "gosick_233_MiniMaxH3ConditionalSaveVideo";
const FIRST_PASS_SAVE_CLASS = "gosick_233_MiniMaxH3ConditionalFirstPassSaveVideo";
const SECOND_PASS_SWITCH_CLASS = "gosick_233_MiniMaxH3SecondPassSwitch";
const INTERNAL_BOOLEAN_WIDGETS = new Map([
  // The v1.12 extension already owns the shared save and switch classes.
  ["gosick_233_SaveChainV116", ["save_first"]],
]);
const PROMPT_API_SETTINGS_ENDPOINT = "/minimax_h3/prompt_writer/settings";
const PROMPT_API_MODELS_ENDPOINT = "/minimax_h3/prompt_writer/models/fetch";
const STORYBOARD_JOBS_ENDPOINT = "/minimax_h3/v116/prompt/jobs";
const STORYBOARD_BATCH_ENDPOINT = "/minimax_h3/v116/prompt/batch";
const STORYBOARD_PLAN_ENDPOINT = "/minimax_h3/v116/prompt/plan";
const BATCH_TARGET_CHARS = 7000;
const STYLE_CATALOG_ENDPOINT = "/minimax_h3/v116/prompt/styles";
const AI_MAX_OUTPUT_TOKENS = 64000;
const MAX_SEGMENTS = 128;
const MAX_DURATION_REQUEST = 30;
const MODES = { T2VA: "t2va", I2VA: "i2va", FL2VA: "fl2va", L2VA: "l2va", REF2VA: "ref2va" };
const LIMITS = {
  [MODES.T2VA]: { image: 0, video: 0, audio: 0, total: 0 },
  [MODES.I2VA]: { image: 1, video: 0, audio: 0, total: 1 },
  [MODES.FL2VA]: { image: 2, video: 0, audio: 0, total: 2 },
  [MODES.L2VA]: { image: 1, video: 0, audio: 0, total: 1 },
  [MODES.REF2VA]: { image: 9, video: 3, audio: 3, total: 15 },
};
const ACCEPT = {
  image: "image/png,image/jpeg,image/webp,image/gif,image/bmp",
  video: "video/webm,video/mp4,video/x-matroska,image/gif",
  audio: "audio/mpeg,audio/wav,audio/x-wav,audio/ogg",
};
const LABELS = { image: "图片", video: "视频", audio: "音频" };
const WIDGET_LABELS = {
  mode: "模式",
  prompt: "提示词",
  resolution: "分辨率",
  aspect_ratio: "宽高比",
  width: "宽度",
  height: "高度",
  seconds: "秒数",
  advanced: "高级选项",
  fps: "帧率",
  keyframe_role: "首尾帧设置",
  ref_image_size: "参考图尺寸",
  reference_mention_mode: "@引用方式",
};
const OPTION_LABELS = {
  mode: {
    t2va: "T2VA（文生视频）",
    i2va: "I2VA（首帧生视频）",
    fl2va: "FL2VA（首尾帧生视频）",
    l2va: "L2VA（尾帧生视频）",
    ref2va: "Ref2VA（参考生视频）",
  },
  resolution: { custom: "自定义" },
  keyframe_role: { first: "首帧优先", last: "尾帧优先" },
  ref_image_size: { "1k": "短边最大1K像素", "2k": "短边最大2K像素" },
  reference_mention_mode: { filename: "按文件名", index: "按序号" },
};
const PARAMETER_WIDGETS = ["mode", "resolution", "aspect_ratio", "width", "height", "advanced", "fps", "ref_image_size", "reference_mention_mode"];

function uid() {
  return globalThis.crypto?.randomUUID?.() || `h3-${Date.now()}-${Math.random().toString(16).slice(2)}`;
}

function cloneWorkflowData(value) {
  // Newer ComfyUI frontends wrap node properties in reactive proxies that
  // structuredClone cannot copy. These persisted settings are JSON data.
  return value == null ? value : JSON.parse(JSON.stringify(value));
}

function widget(node, name) {
  return node?.widgets?.find((item) => item.name === name);
}

function graphNodeByClass(node, className) {
  const graph = node?.graph || app.graph;
  return graph?._nodes?.find((item) => item?.type === className || item?.comfyClass === className);
}

function disconnectInputByName(node, name) {
  const index = node?.inputs?.findIndex((item) => item?.name === name) ?? -1;
  if (index < 0 || node.inputs[index]?.link == null || typeof node.disconnectInput !== "function") return false;
  node.disconnectInput(index);
  return true;
}

function migrateObsoleteControlLinksV116(node) {
  let changed = disconnectInputByName(node, "second_pass_enabled");
  const graph = node?.graph || app.graph;
  for (const item of graph?._nodes || []) {
    if (item?.type === FIRST_PASS_SAVE_CLASS || item?.comfyClass === FIRST_PASS_SAVE_CLASS) {
      changed = disconnectInputByName(item, "二采时保存一采") || changed;
    } else if ([SECOND_PASS_SAVE_CLASS, LEGACY_SECOND_PASS_SAVE_CLASS].includes(item?.type) || [SECOND_PASS_SAVE_CLASS, LEGACY_SECOND_PASS_SAVE_CLASS].includes(item?.comfyClass)) {
      changed = disconnectInputByName(item, "开启保存二采") || changed;
    } else if (item?.type === "gosick_233_SaveChainV116" || item?.comfyClass === "gosick_233_SaveChainV116") {
      changed = disconnectInputByName(item, "save_first") || changed;
    }
  }
  if (changed) markChanged(node);
}

function secondPassSaveWidget(node) {
  const saveNode = graphNodeByClass(node, SECOND_PASS_SAVE_CLASS) || graphNodeByClass(node, LEGACY_SECOND_PASS_SAVE_CLASS);
  if (!saveNode) return null;
  const control = widget(saveNode, "开启保存二采") || saveNode.widgets?.find((item) => typeof item?.value === "boolean");
  return control ? { saveNode, control } : null;
}

function firstPassSaveWidget(node) {
  const saveNode = graphNodeByClass(node, FIRST_PASS_SAVE_CLASS);
  if (!saveNode) return null;
  const control = widget(saveNode, "二采时保存一采");
  return control ? { saveNode, control } : null;
}

function secondPassEnabledWidget(node) {
  const direct = widget(node, "second_pass_enabled");
  if (direct) return { saveNode: node, control: direct };
  const switchNode = graphNodeByClass(node, SECOND_PASS_SWITCH_CLASS);
  const control = switchNode ? widget(switchNode, "开启二采") : null;
  return control ? { saveNode: switchNode, control } : null;
}

function secondPassEnabledValue(node) {
  return !!secondPassEnabledWidget(node)?.control.value;
}

function secondPassControlTargets(node) {
  const graph = node?.graph || app.graph;
  const switchNode = graphNodeByClass(node, SECOND_PASS_SWITCH_CLASS);
  const firstSaveNode = graphNodeByClass(node, FIRST_PASS_SAVE_CLASS);
  return [
    { saveNode: node, control: widget(node, "second_pass_enabled") },
    { saveNode: switchNode, control: switchNode ? widget(switchNode, "开启二采") : null },
    { saveNode: firstSaveNode, control: firstSaveNode ? widget(firstSaveNode, "开启二采") : null },
  ].filter((target) => target.saveNode && target.control && target.saveNode.graph === graph);
}

function syncSecondPassControls(node, enabled) {
  for (const target of secondPassControlTargets(node)) target.control.value = !!enabled;
}

function setSecondPassEnabled(node, enabled) {
  const targets = secondPassControlTargets(node);
  if (!targets.length) return false;
  for (const target of targets) {
    target.control.value = !!enabled;
    target.control.callback?.(target.control.value, target.saveNode, target.control);
    target.saveNode.setDirtyCanvas?.(true, true);
  }
  markChanged(node);
  return true;
}

function setBooleanTarget(node, target, enabled) {
  if (!target) return false;
  target.control.value = !!enabled;
  target.control.callback?.(target.control.value, target.saveNode, target.control);
  target.saveNode.setDirtyCanvas?.(true, true);
  markChanged(node);
  return true;
}

function setSecondPassStandaloneSave(node, enabled) {
  return setBooleanTarget(node, secondPassSaveWidget(node), enabled);
}

function setFirstPassStandaloneSave(node, enabled) {
  return setBooleanTarget(node, firstPassSaveWidget(node), enabled);
}

function eventComesFromTextEditor(event) {
  const path = typeof event.composedPath === "function" ? event.composedPath() : [event.target];
  return path.some((target) => target instanceof HTMLElement && (
    target.isContentEditable || target.matches?.("input, textarea, select")
  ));
}

function isolateTextEditingFromCanvas(container) {
  if (!container || container.__h3V116TextEditingIsolated) return;
  container.__h3V116TextEditingIsolated = true;
  for (const eventName of ["keydown", "keyup", "copy", "cut", "paste"]) {
    container.addEventListener(eventName, (event) => {
      if (eventComesFromTextEditor(event)) event.stopPropagation();
    });
  }
}

function canonicalMode(value) {
  const text = String(value || "").trim().toLowerCase();
  if (text.includes("ref2va") || text === "reference") return MODES.REF2VA;
  if (text.includes("fl2va")) return MODES.FL2VA;
  if (text.includes("l2va")) return MODES.L2VA;
  if (text.includes("i2va") || text.includes("图生")) return MODES.I2VA;
  return MODES.T2VA;
}

function currentMode(node) {
  return canonicalMode(widget(node, "mode")?.value);
}

function canonicalOption(name, value) {
  const raw = String(value ?? "");
  const definitions = OPTION_LABELS[name] || {};
  for (const [key, label] of Object.entries(definitions)) {
    if (raw === key || raw === label) return key;
  }
  return raw;
}

function localizeComboWidget(target) {
  const definitions = OPTION_LABELS[target?.name];
  if (!target || !definitions) return;
  const canonical = canonicalOption(target.name, target.value);
  const sourceValues = Array.isArray(target.options?.values) ? target.options.values : [];
  const canonicalValues = sourceValues.map((value) => canonicalOption(target.name, value));
  const uniqueValues = [...new Set(canonicalValues)];
  target.options ||= {};
  target.options.values = uniqueValues.map((value) => definitions[value] || value);
  target.value = definitions[canonical] || canonical;
  target.serializeValue = () => canonicalOption(target.name, target.value);
}

function localizeNode(node) {
  for (const item of node?.widgets || []) {
    if (WIDGET_LABELS[item.name]) item.label = WIDGET_LABELS[item.name];
    localizeComboWidget(item);
  }
  for (const input of node?.inputs || []) {
    if (input.name === "h3_bundle") { input.label = "H3 模型组合"; input.localized_name = input.label; }
  }
  const outputLabels = { model: "模型", h3_context: "H3 上下文", preview_frames: "预览帧数" };
  for (const output of node?.outputs || []) {
    const label = outputLabels[String(output.name || "").toLowerCase()];
    if (label) { output.label = label; output.localized_name = label; }
  }
}

function isCustomResolution(node) {
  return canonicalOption("resolution", widget(node, "resolution")?.value).toLowerCase() === "custom";
}

function advancedEnabled(node) {
  const value = widget(node, "advanced")?.value;
  return value === true || value === 1 || String(value).toLowerCase() === "true";
}

function parameterDisplayValue(name, value) {
  const canonical = canonicalOption(name, value);
  return OPTION_LABELS[name]?.[canonical] || String(value ?? "");
}

function commitParameterValue(node, name, value) {
  const target = widget(node, name);
  if (!target) return;
  target.value = value;
  if (typeof target.callback === "function") target.callback.call(target, value);
  else {
    syncNativeWidgetVisibility(node);
    if (name === "mode") render(node);
    markChanged(node);
  }
}

function createParameterPanel(node) {
  const panel = document.createElement("section");
  panel.className = "h3-v116-parameter-panel";
  const header = document.createElement("header");
  const title = document.createElement("strong");
  title.textContent = "生成参数";
  header.append(title);
  const body = document.createElement("div");
  body.className = "h3-v116-parameter-body";
  const rows = {};
  const controls = {};
  for (const name of PARAMETER_WIDGETS) {
    const target = widget(node, name);
    if (!target) continue;
    const row = document.createElement("label");
    row.className = "h3-v116-parameter-row";
    const label = document.createElement("span");
    const localizedLabel = WIDGET_LABELS[name] || name;
    label.textContent = localizedLabel;
    let control;
    if (name === "advanced") {
      control = document.createElement("button");
      control.type = "button";
      control.className = "h3-v116-parameter-toggle";
      control.onclick = () => commitParameterValue(node, name, !advancedEnabled(node));
    } else if (["width", "height", "fps"].includes(name)) {
      control = document.createElement("input");
      control.type = "number";
      if (target.options?.min != null) control.min = String(target.options.min);
      if (target.options?.max != null) control.max = String(target.options.max);
      if (target.options?.step != null) control.step = String(target.options.step);
      control.addEventListener("change", () => commitParameterValue(node, name, Number(control.value)));
    } else {
      control = document.createElement("select");
      const values = Array.isArray(target.options?.values) ? target.options.values : [];
      for (const value of values) {
        const option = document.createElement("option");
        option.value = String(value);
        option.textContent = parameterDisplayValue(name, value);
        control.append(option);
      }
      control.addEventListener("change", () => commitParameterValue(node, name, control.value));
    }
    control.setAttribute("aria-label", localizedLabel);
    row.append(label, control);
    body.append(row);
    rows[name] = row;
    controls[name] = control;
  }
  panel.append(header, body);
  node.__h3V116ParameterPanel = panel;
  node.__h3V116ParameterRows = rows;
  node.__h3V116ParameterControls = controls;
  return panel;
}

function syncParameterPanel(node) {
  const rows = node.__h3V116ParameterRows;
  const controls = node.__h3V116ParameterControls;
  if (!rows || !controls) return;
  const custom = isCustomResolution(node);
  const advanced = advancedEnabled(node);
  const visibility = {
    mode: true,
    resolution: true,
    aspect_ratio: !custom,
    width: custom,
    height: custom,
    advanced: true,
    fps: advanced,
    ref_image_size: advanced,
    reference_mention_mode: advanced && currentMode(node) === MODES.REF2VA,
  };
  for (const name of PARAMETER_WIDGETS) {
    if (rows[name]) rows[name].hidden = !visibility[name];
    const target = widget(node, name);
    const control = controls[name];
    if (!target || !control) continue;
    if (name === "advanced") {
      control.textContent = advanced ? "收起 ▲" : "展开 ▼";
      control.dataset.enabled = advanced ? "true" : "false";
      control.setAttribute("aria-pressed", advanced ? "true" : "false");
      control.setAttribute("aria-expanded", advanced ? "true" : "false");
    } else if (control.tagName === "SELECT") {
      const canonical = canonicalOption(name, target.value);
      const matched = [...control.options].find((option) => canonicalOption(name, option.value) === canonical);
      if (matched) control.value = matched.value;
    } else {
      control.value = String(target.value ?? "");
    }
  }
}

function generationFps(node) {
  return Number(widget(node, "fps")?.value) || 24;
}

function alignFrames(frames) {
  // Allow for floating-point error when converting an aligned duration back to frames.
  return 5 + 17 * Math.max(0, Math.ceil((frames - 5 - 1e-7) / 17));
}

function boundedSeconds(seconds, fps) {
  return Math.max(5 / fps, Math.min(alignFrames(MAX_DURATION_REQUEST * fps) / fps, seconds));
}

function displaySeconds(seconds) {
  return String(Number(seconds.toFixed(9)));
}

function syncDurationFields(node, seconds) {
  const fps = generationFps(node);
  const duration = node.__h3V116Seconds;
  const frames = node.__h3V116Frames;
  if (!duration || !frames) return;
  const maxFrames = alignFrames(MAX_DURATION_REQUEST * fps);
  duration.min = displaySeconds(5 / fps);
  duration.max = displaySeconds(maxFrames / fps);
  duration.value = displaySeconds(seconds);
  frames.max = String(maxFrames);
  frames.value = String(alignFrames(seconds * fps));
}

function freshSegment(prompt = "", seconds = 5) {
  return {
    id: uid(),
    prompt: String(prompt || ""),
    ai_idea: "",
    seconds: Number(seconds) || 5,
    assets: { image: [], video: [], audio: [] },
  };
}

function normalAsset(asset, mediaType) {
  if (!asset || typeof asset !== "object" || !String(asset.filename || "").trim()) return null;
  return {
    id: String(asset.id || uid()),
    media_type: mediaType,
    filename: String(asset.filename).trim(),
    subfolder: String(asset.subfolder || "").trim(),
    storage_type: "input",
    ...(asset.original ? { original: cloneWorkflowData(asset.original) } : {}),
    ...(asset.edit ? { edit: cloneWorkflowData(asset.edit) } : {}),
    ...(asset.edit_pending === true ? { edit_pending: true } : {}),
    ...(mediaType === "audio" && asset.mv_slot ? { mv_slot: true } : {}),
  };
}

function state(node) {
  node.properties ||= {};
  let segments = Array.isArray(node.properties[SEGMENTS_PROP]) ? node.properties[SEGMENTS_PROP] : [];
  if (!segments.length) segments = [freshSegment(widget(node, "prompt")?.value, widget(node, "seconds")?.value)];
  const fps = generationFps(node);
  const track = appliedMvTrack(node);
  const continuation = node.properties[CONT_PROP];
  const legacyBatch = continuation?.enabled;
  segments = segments.slice(0, MAX_SEGMENTS).map((segment, index) => {
    const value = segment && typeof segment === "object" ? segment : freshSegment();
    value.id = String(value.id || uid());
    value.prompt = String(value.prompt || "");
    value.ai_idea = String(value.ai_idea || "");
    value.seconds = boundedSeconds(Number(value.seconds) || 5, fps);
    if (value.continuation_mode === undefined) {
      if (value.continuation_enabled && value.continuation_source) value.continuation_mode = "upload";
      else if (legacyBatch && index > 0) value.continuation_mode = "previous";
    }
    delete value.continuation_enabled;
    value.assets = value.assets && typeof value.assets === "object" ? value.assets : {};
    for (const type of Object.keys(LABELS)) {
      value.assets[type] = (Array.isArray(value.assets[type]) ? value.assets[type] : [])
        .map((asset) => normalAsset(asset, type)).filter(Boolean);
    }
    const audio = value.assets.audio;
    if (track && (!audio.length || audio[0].mv_slot)) {
      audio[0] = normalAsset({ ...track, mv_slot: true }, "audio");
    } else if (!track && audio[0]?.mv_slot) {
      audio.shift();
    }
    return value;
  });
  if (legacyBatch !== undefined) delete continuation.enabled;
  const active = Math.max(0, Math.min(segments.length - 1, Number(node.properties[ACTIVE_PROP]) || 0));
  node.properties[SEGMENTS_PROP] = segments;
  node.properties[ACTIVE_PROP] = active;
  return { segments, active, segment: segments[active] };
}

function markChanged(node) {
  node.setDirtyCanvas?.(true, true);
  app.graph?.setDirtyCanvas?.(true, true);
  app.graph?.change?.();
}

function activeManifest(node, segment = state(node).segment, mvAudio = null) {
  const mode = currentMode(node);
  const limit = LIMITS[mode];
  if (mode === MODES.T2VA) return [];
  if (mode !== MODES.REF2VA) return segment.assets.image.slice(0, limit.image);
  const result = [];
  for (const type of ["image", "video", "audio"]) {
    const assets = segment.assets[type];
    const selected = type === "audio" && mvAudio ? [mvAudio, ...assets.slice(1)]
      : assets.filter((asset) => !asset.mv_slot);
    result.push(...selected.slice(0, limit[type]));
  }
  return result.slice(0, limit.total);
}

function mvReferenceAsset(track, range) {
  return { ...track, media_type: "audio", mv_range: range };
}

function syncRuntimeWidgets(node) {
  const { segment: current, segments, active } = state(node);
  const prompt = widget(node, "prompt");
  const seconds = widget(node, "seconds");
  const manifest = widget(node, "media_manifest");
  if (prompt) prompt.value = current.prompt;
  if (seconds) seconds.value = current.seconds;
  if (manifest) {
    const track = appliedMvTrack(node);
    const reference = track ? mvReferenceAsset(track, mvFrameRanges(segments)[active]) : null;
    manifest.value = JSON.stringify(activeManifest(node, current, reference));
  }
  syncSecondPassControls(node, secondPassEnabledValue(node));
}

function promptEditorRawText(editor) {
  if (!editor) return "";
  let result = "";
  const walk = (parent) => {
    for (const child of parent.childNodes || []) {
      if (child.nodeType === Node.TEXT_NODE) {
        result += String(child.nodeValue || "").replaceAll("\u200B", "");
      } else if (child.nodeType === Node.ELEMENT_NODE && child.classList?.contains("h3-v116-mention-chip")) {
        result += child.dataset.token || "";
      } else if (child.nodeName === "BR") {
        result += "\n";
      } else {
        const before = result.length;
        walk(child);
        if (["DIV", "P"].includes(child.nodeName) && result.length > before && !result.endsWith("\n")) result += "\n";
      }
    }
  };
  walk(editor);
  return result;
}

function promptEditorText(editor) {
  return promptEditorRawText(editor).replace(/\n+$/u, "");
}

function captureEditor(node) {
  const current = state(node).segment;
  if (node.__h3V116Prompt) current.prompt = promptEditorText(node.__h3V116Prompt);
  syncRuntimeWidgets(node);
}

function hideNativeWidget(target) {
  if (!target || target.__h3V116Hidden) return;
  target.__h3V116Hidden = true;
  target.computeSize = () => [0, -4];
  target.hidden = true;
  target.serialize = true;
}

function hideConditionalWidget(target) {
  if (!target || target.__h3V116ConditionalHidden) return false;
  target.__h3V116ConditionalHidden = true;
  target.__h3V116OriginalType = target.type;
  target.__h3V116OriginalComputeSize = target.computeSize;
  target.__h3V116HadComputeSize = Object.prototype.hasOwnProperty.call(target, "computeSize");
  target.__h3V116OriginalComputedHeight = target.computedHeight;
  target.__h3V116HadComputedHeight = Object.prototype.hasOwnProperty.call(target, "computedHeight");
  target.hidden = true;
  target.type = "hidden";
  target.computeSize = () => [0, -4];
  target.computedHeight = 0;
  target.options ||= {};
  target.options.hidden = true;
  target.options.canvasOnly = true;
  if (target.inputEl) target.inputEl.style.display = "none";
  if (target.element) target.element.style.display = "none";
  return true;
}

function showConditionalWidget(target) {
  if (!target || !target.__h3V116ConditionalHidden) return false;
  target.__h3V116ConditionalHidden = false;
  target.hidden = false;
  target.type = target.__h3V116OriginalType || "combo";
  if (target.__h3V116HadComputeSize) target.computeSize = target.__h3V116OriginalComputeSize;
  else delete target.computeSize;
  if (target.__h3V116HadComputedHeight) target.computedHeight = target.__h3V116OriginalComputedHeight;
  else delete target.computedHeight;
  if (target.options) { target.options.hidden = false; target.options.canvasOnly = false; }
  if (target.inputEl) target.inputEl.style.display = "";
  if (target.element) target.element.style.display = "";
  localizeComboWidget(target);
  return true;
}

function setConditionalVisible(target, visible) {
  return visible ? showConditionalWidget(target) : hideConditionalWidget(target);
}

function syncNativeWidgetVisibility(node) {
  hideNativeWidget(widget(node, "continuation_config"));
  if (node.__h3V116ParameterRows) {
    for (const name of [...PARAMETER_WIDGETS, "keyframe_role"]) hideNativeWidget(widget(node, name));
    syncParameterPanel(node);
    node._widgetSlotsDirty = true;
    node.setDirtyCanvas?.(true, true);
    app.graph?.setDirtyCanvas?.(true, true);
    return;
  }
  const custom = isCustomResolution(node);
  const advanced = advancedEnabled(node);
  const changed = [
    setConditionalVisible(widget(node, "aspect_ratio"), !custom),
    setConditionalVisible(widget(node, "width"), custom),
    setConditionalVisible(widget(node, "height"), custom),
    setConditionalVisible(widget(node, "fps"), advanced),
    setConditionalVisible(widget(node, "keyframe_role"), false),
    setConditionalVisible(widget(node, "ref_image_size"), advanced),
    setConditionalVisible(widget(node, "reference_mention_mode"), advanced && currentMode(node) === MODES.REF2VA),
  ].some(Boolean);
  if (changed) {
    node._widgetSlotsDirty = true;
    node.setDirtyCanvas?.(true, true);
    app.graph?.setDirtyCanvas?.(true, true);
  }
}

function status(node, message, kind = "") {
  if (!node.__h3V116Status) return;
  node.__h3V116Status.textContent = message || "";
  node.__h3V116Status.dataset.kind = kind;
}

function hideInternalBooleanWidgets(node, names) {
  for (const name of names || []) hideNativeWidget(widget(node, name));
}

function assetUrl(asset) {
  const query = new URLSearchParams({ filename: asset.filename, subfolder: asset.subfolder || "", type: "input" });
  return `/view?${query}`;
}

function findSegment(node, id) {
  return state(node).segments.find((item) => item.id === id) || null;
}

function deleteSegment(node, index) {
  captureEditor(node);
  const current = state(node);
  if (index < 0 || index >= current.segments.length) return;
  current.segments.splice(index, 1);
  if (!current.segments.length) current.segments.push(freshSegment());
  let nextActive = current.active;
  if (index < current.active) nextActive -= 1;
  else if (index === current.active) nextActive = Math.min(index, current.segments.length - 1);
  node.properties[ACTIVE_PROP] = Math.max(0, nextActive);
  render(node);
  markChanged(node);
}

function aiStatus(node, message, kind = "") {
  if (!node.__h3V116AiStatus) return;
  node.__h3V116AiStatus.textContent = String(message || "");
  node.__h3V116AiStatus.dataset.kind = kind;
}

function syncAiIdea(node, markDirty = true) {
  if (!node.__h3V116AiIdea) return;
  state(node).segment.ai_idea = promptEditorText(node.__h3V116AiIdea);
  if (markDirty) markChanged(node);
}

function aiImageReferences(node, segment) {
  const mode = currentMode(node);
  const limit = LIMITS[mode];
  if (!limit?.image) return [];
  return segment.assets.image.slice(0, limit.image).map((asset, index) => ({
    tag: `<Picture ${index + 1}>`,
    filename: asset.filename,
    subfolder: asset.subfolder || "",
    type: "input",
  }));
}

function aiReferenceContext(node, segment) {
  const mode = currentMode(node);
  const limit = LIMITS[mode];
  if (!limit?.total) return "无素材引用";
  const types = mode === MODES.REF2VA ? ["image", "video", "audio"] : ["image"];
  const lines = [];
  for (const type of types) {
    segment.assets[type].slice(0, limit[type]).forEach((asset, index) => {
      lines.push(`@${LABELS[type]}${index + 1}：${asset.filename}`);
    });
  }
  return lines.join("\n") || "无素材引用";
}

async function pollAiJob(node, jobId) {
  for (;;) {
    const response = await fetch(`${STORYBOARD_JOBS_ENDPOINT}/${encodeURIComponent(jobId)}`, { cache: "no-store" });
    const data = await response.json().catch(() => ({}));
    if (!response.ok || !data.ok) throw new Error(data.error || `HTTP ${response.status}`);
    aiStatus(node, String(data.stage || "正在生成当前片段提示词…").replaceAll("分镜", "片段"), "loading");
    if (data.status === "completed") return data.result;
    if (data.status === "cancelled") {
      const error = new Error("生成已终止");
      error.cancelled = true;
      throw error;
    }
    if (data.status === "failed") throw new Error(data.error || "提示词生成失败");
    await new Promise((resolve) => setTimeout(resolve, 1500));
  }
}

async function generateCurrentAiPrompt(node) {
  captureEditor(node);
  syncAiIdea(node, false);
  const snapshot = state(node);
  const target = snapshot.segment;
  const idea = String(target.ai_idea || "").trim();
  if (!idea) {
    aiStatus(node, "请先输入当前片段的视频想法", "error");
    node.__h3V116AiIdea?.focus();
    return;
  }
  const generate = node.__h3V116AiGenerate;
  const stop = node.__h3V116AiStop;
  const mode = currentMode(node);
  const imageReferences = aiImageReferences(node, target);
  const referenceContext = aiReferenceContext(node, target);
  generate.disabled = true;
  stop.disabled = true;
  generate.textContent = imageReferences.length ? "识图并生成中…" : "生成中…";
  aiStatus(node, `正在生成片段 ${snapshot.active + 1} 的提示词…`, "loading");
  try {
    const response = await fetch(STORYBOARD_JOBS_ENDPOINT, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        idea,
        segment_count: 1,
        mode,
        image_references: imageReferences,
        reference_context: referenceContext,
        duration_seconds: Number(target.seconds || 5),
        enable_reasoning: Boolean(node.properties?.[AI_REASONING_PROP]),
        max_output_tokens: AI_MAX_OUTPUT_TOKENS,
        output_language: node.properties?.[AI_LANGUAGE_PROP] === "en" ? "en" : "zh",
        ...(node.properties?.[DIRECTOR_STYLE_PROP] && node.properties[DIRECTOR_STYLE_PROP] !== "none" ? { director_style_id: node.properties[DIRECTOR_STYLE_PROP] } : {}),
        ...(node.properties?.[VISUAL_STYLE_PROP] && node.properties[VISUAL_STYLE_PROP] !== "none" ? { visual_style_id: node.properties[VISUAL_STYLE_PROP] } : {}),
        self_contained_segments: false,
      }),
    });
    const created = await response.json().catch(() => ({}));
    if (!response.ok || !created.ok || !created.job_id) throw new Error(created.error || `HTTP ${response.status}`);
    node.__h3V116AiJobId = created.job_id;
    stop.disabled = false;
    const result = await pollAiJob(node, created.job_id);
    const segmentText = String(Array.isArray(result?.segments) ? result.segments[0] || "" : "").trim();
    const globalText = String(result?.global || "").trim();
    const prompt = segmentText;
    if (!prompt) throw new Error("模型返回了空提示词");
    const liveTarget = findSegment(node, target.id);
    if (!liveTarget) throw new Error("生成期间当前片段已被删除，结果未写入");
    liveTarget.prompt = prompt;
    if (state(node).segment.id === target.id) {
      setPromptEditorContent(node, prompt);
      syncRuntimeWidgets(node);
    }
    // 后端在严格格式校验失败时会降级为"按原文保留"并回传 warnings，
    // 这里要把降级原因说出来，否则用户不知道字段可能不齐。
    const warnings = Array.isArray(result?.warnings) ? result.warnings.filter(Boolean) : [];
    aiStatus(
      node,
      warnings.length
        ? `已写入下方文本框（⚠ ${warnings[0]}）`
        : `片段 ${snapshot.active + 1} 的提示词已生成并写入下方文本框`,
      "success",
    );
    markChanged(node);
  } catch (error) {
    aiStatus(node, error?.cancelled ? "生成已终止" : `生成失败：${error.message || error}`, error?.cancelled ? "" : "error");
  } finally {
    node.__h3V116AiJobId = null;
    generate.disabled = false;
    generate.textContent = "生成当前片段提示词";
    stop.disabled = true;
  }
}

async function cancelCurrentAiPrompt(node) {
  const jobId = node.__h3V116AiJobId;
  if (!jobId) return;
  node.__h3V116AiStop.disabled = true;
  aiStatus(node, "正在终止生成…", "loading");
  const response = await fetch(`${STORYBOARD_JOBS_ENDPOINT}/${encodeURIComponent(jobId)}`, { method: "DELETE" });
  const data = await response.json().catch(() => ({}));
  if (!response.ok || !data.ok) throw new Error(data.error || `HTTP ${response.status}`);
}

let promptApiSettingsCache = null;

async function loadPromptApiSettings(force = false) {
  if (promptApiSettingsCache && !force) return { ...promptApiSettingsCache };
  const response = await fetch(PROMPT_API_SETTINGS_ENDPOINT, { headers: { Accept: "application/json" } });
  const data = await response.json().catch(() => ({}));
  if (!response.ok || !data.ok) throw new Error(data.error || `HTTP ${response.status}`);
  promptApiSettingsCache = { ...(data.settings || {}) };
  return { ...promptApiSettingsCache };
}

function aiSettingsField(labelText, control) {
  const row = document.createElement("label");
  row.className = "h3-v116-ai-settings-row";
  const label = document.createElement("span");
  label.textContent = labelText;
  row.append(label, control);
  return row;
}

function aiSettingsSwitch(labelText, checked) {
  const row = document.createElement("label");
  row.className = "h3-v116-ai-settings-switch";
  const label = document.createElement("span");
  label.textContent = labelText;
  const input = document.createElement("input");
  input.type = "checkbox";
  input.checked = Boolean(checked);
  row.append(label, input);
  return { row, input };
}

function fillAiModelSelect(select, models, selected) {
  const values = [...new Set((models || []).map((item) => String(item || "").trim()).filter(Boolean))];
  const current = String(selected || "").trim();
  if (current && !values.includes(current)) values.unshift(current);
  select.replaceChildren();
  if (!values.length) {
    const option = document.createElement("option");
    option.value = "";
    option.textContent = "请先拉取模型";
    select.append(option);
    select.disabled = true;
    return;
  }
  values.forEach((value) => {
    const option = document.createElement("option");
    option.value = value;
    option.textContent = value;
    select.append(option);
  });
  select.disabled = false;
  select.value = values.includes(current) ? current : values[0];
}

async function openAiApiSettings(node) {
  let settings;
  try {
    settings = await loadPromptApiSettings(true);
  } catch (error) {
    aiStatus(node, `读取 API 设置失败：${error.message}`, "error");
    return;
  }
  document.querySelector(".h3-v116-ai-settings-overlay")?.remove();
  const overlay = document.createElement("div");
  overlay.className = "h3-v116-ai-settings-overlay";
  const dialog = document.createElement("section");
  dialog.className = "h3-v116-ai-settings-dialog";
  const header = document.createElement("header");
  const title = document.createElement("strong");
  title.textContent = "AI 提示词 API 设置";
  const close = document.createElement("button");
  close.type = "button";
  close.className = "h3-v116-ai-settings-close";
  close.textContent = "×";
  close.setAttribute("aria-label", "关闭 API 设置");
  header.append(title, close);
  const providerGrid = document.createElement("div");
  providerGrid.className = "h3-v116-ai-provider-grid";
  const dialogStatus = document.createElement("div");
  dialogStatus.className = "h3-v116-ai-settings-status";
  const baseFormats = [["openai", "OpenAI 兼容"], ["responses", "OpenAI Responses"], ["gemini", "Gemini 原生"], ["ollama", "Ollama"]];
  // 实测 llama-cpp-python 0.3.31 已带 MTMDChatHandler / Qwen35ChatHandler，
  // 内置进程可以识图，所以文本和识图两栏都放开「本地 GGUF」。
  const localFormats = baseFormats.concat([["local", "本地 GGUF（进程内）"]]);

  const makeProvider = (prefix, headingText, noteText) => {
    const field = (name) => prefix ? `${prefix}_${name}` : name;
    const section = document.createElement("section");
    section.className = "h3-v116-ai-provider";
    const heading = document.createElement("strong");
    heading.textContent = headingText;
    const note = document.createElement("div");
    note.className = "h3-v116-ai-provider-note";
    note.textContent = noteText;
    const format = document.createElement("select");
    const formatList = localFormats;
    formatList.forEach(([value, label]) => {
      const option = document.createElement("option");
      option.value = value;
      option.textContent = label;
      format.append(option);
    });
    format.value = String(settings[field("api_format")] || "openai");
    const url = document.createElement("input");
    url.type = "text";
    url.value = String(settings[field("api_url")] || "");
    url.placeholder = "https://example.com/v1";
    const key = document.createElement("input");
    key.type = "password";
    key.autocomplete = "off";
    key.value = String(settings[field("api_key")] || "");
    key.placeholder = "API Key";
    // 说明行必须在这里创建：下面 syncLocalMode() 会立刻读它，
    // 放到 modelLine 之后会触发 TDZ，整个对话框都渲染不出来。
    const localHint = document.createElement("div");
    localHint.className = "h3-v116-ai-provider-note";
    localHint.textContent = "列表里只出现可对话的模型；同目录的 mmproj 视觉投影器会自动配对，无需单独选择。";
    localHint.style.display = "none";
    // 本地 GGUF 不需要地址和 Key，直接禁用输入框，避免误填后以为没生效
    const syncLocalMode = () => {
      const isLocal = format.value === "local";
      url.disabled = isLocal;
      key.disabled = isLocal;
      url.placeholder = isLocal ? "本地模型 · 无需地址" : "https://example.com/v1";
      key.placeholder = isLocal ? "本地模型 · 无需 Key" : "API Key";
      localHint.style.display = isLocal ? "" : "none";
    };
    format.addEventListener("change", syncLocalMode);
    syncLocalMode();
    const modelLine = document.createElement("div");
    modelLine.className = "h3-v116-ai-model-line";
    const fetchModels = document.createElement("button");
    fetchModels.type = "button";
    fetchModels.textContent = "拉取模型";
    const model = document.createElement("select");
    fillAiModelSelect(model, settings[field("available_models")], settings[field("model")]);
    modelLine.append(fetchModels, model);
    section.append(heading, note, aiSettingsField("API 格式", format), aiSettingsField("API 地址", url), aiSettingsField("API Key", key), aiSettingsField("模型", modelLine), localHint);
    fetchModels.onclick = async () => {
      fetchModels.disabled = true;
      fetchModels.textContent = "拉取中…";
      dialogStatus.textContent = "";
      try {
        const response = await fetch(PROMPT_API_MODELS_ENDPOINT, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ api_format: format.value, api_url: url.value.trim(), api_key: key.value }),
        });
        const data = await response.json().catch(() => ({}));
        if (!response.ok || !data.ok || !Array.isArray(data.models)) throw new Error(data.error || `HTTP ${response.status}`);
        fillAiModelSelect(model, data.models, model.value || settings[field("model")]);
        const extra = format.value === "local"
          ? (data.note ? `（已配对：${data.note}）` : "（视觉投影器 mmproj 自动配对，不在列表内）")
          : "";
        dialogStatus.textContent = `${headingText}已拉取 ${data.models.length} 个模型${extra}`;
        dialogStatus.dataset.kind = "success";
      } catch (error) {
        dialogStatus.textContent = `${headingText}拉取失败：${error.message}`;
        dialogStatus.dataset.kind = "error";
      } finally {
        fetchModels.disabled = false;
        fetchModels.textContent = "拉取模型";
      }
    };
    return { field, section, format, url, key, model };
  };

  const textProvider = makeProvider("", "文本生成模型", "负责理解当前片段创意并生成正式 H3 提示词。");
  const visionProvider = makeProvider("vision", "图片识别模型", "负责识别当前片段中的图片素材，并把客观分析交给文本模型。");
  providerGrid.append(textProvider.section, visionProvider.section);
  const readMedia = aiSettingsSwitch("文本模型直接读取媒体（独立识图不受此开关影响）", settings.read_media);
  const autoOptimize = aiSettingsSwitch("运行工作流时自动优化", settings.optimize_on_run);
  const unloadOllama = aiSettingsSwitch("优化后立即卸载本地模型（下次需重新加载）", settings.unload_ollama_after_optimize === true);
  const footer = document.createElement("footer");
  const save = document.createElement("button");
  save.type = "button";
  save.className = "h3-v116-ai-settings-save";
  save.textContent = "保存";
  footer.append(save);
  dialog.append(header, providerGrid, dialogStatus, readMedia.row, autoOptimize.row, unloadOllama.row, footer);
  isolateTextEditingFromCanvas(dialog);
  overlay.append(dialog);
  document.body.append(overlay);
  const closeDialog = () => overlay.remove();
  close.onclick = closeDialog;
  closeOnOutsideClick(overlay, closeDialog);
  overlay.onkeydown = (event) => { if (event.key === "Escape") closeDialog(); };
  overlay.tabIndex = -1;
  dialog.onpointerdown = (event) => event.stopPropagation();
  close.focus();

  save.onclick = async () => {
    // 本地 GGUF 没有 API 地址，校验必须按格式区分，否则保存永远被拦
    const textIsLocal = textProvider.format.value === "local";
    if ((!textIsLocal && !textProvider.url.value.trim()) || !textProvider.model.value) {
      dialogStatus.textContent = textIsLocal ? "请选择本地 GGUF 模型" : "请完整配置文本生成模型";
      dialogStatus.dataset.kind = "error";
      return;
    }
    const visionIsLocal = visionProvider.format.value === "local";
    const visionStarted = Boolean(visionProvider.url.value.trim() || visionProvider.key.value || visionProvider.model.value);
    if (visionStarted && (!visionProvider.model.value || (!visionIsLocal && !visionProvider.url.value.trim()))) {
      dialogStatus.textContent = visionIsLocal ? "请选择本地识图模型" : "图片识别模型配置不完整";
      dialogStatus.dataset.kind = "error";
      return;
    }
    save.disabled = true;
    const providerPayload = (provider) => ({
      [provider.field("api_format")]: provider.format.value,
      [provider.field("api_url")]: provider.url.value.trim(),
      [provider.field("api_key")]: provider.key.value,
      [provider.field("model")]: provider.model.value,
      [provider.field("available_models")]: [...provider.model.options].map((option) => option.value).filter(Boolean),
    });
    try {
      const response = await fetch(PROMPT_API_SETTINGS_ENDPOINT, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          ...providerPayload(textProvider),
          ...providerPayload(visionProvider),
          read_media: readMedia.input.checked,
          optimize_on_run: autoOptimize.input.checked,
          unload_ollama_after_optimize: unloadOllama.input.checked,
        }),
      });
      const data = await response.json().catch(() => ({}));
      if (!response.ok || !data.ok) throw new Error(data.error || `HTTP ${response.status}`);
      promptApiSettingsCache = { ...(data.settings || {}) };
      aiStatus(node, "文本与识图 API 设置已保存", "success");
      closeDialog();
    } catch (error) {
      dialogStatus.textContent = `保存失败：${error.message}`;
      dialogStatus.dataset.kind = "error";
    } finally {
      save.disabled = false;
    }
  };
}

async function uploadOne(file) {
  const body = new FormData();
  body.append("image", file);
  body.append("subfolder", "minimax_h3_v116");
  const response = await fetch("/upload/image", { method: "POST", body });
  const data = await response.json().catch(() => ({}));
  if (!response.ok || !data.name) throw new Error(data.error || `${response.status} ${response.statusText}`);
  return { id: uid(), filename: data.name, subfolder: data.subfolder || "", storage_type: "input" };
}

function validateSegment(node, segment) {
  const mode = currentMode(node);
  const manifest = activeManifest(node, segment);
  const counts = { image: 0, video: 0, audio: 0 };
  manifest.forEach((asset) => { counts[asset.media_type] += 1; });
  const expected = { [MODES.T2VA]: 0, [MODES.I2VA]: 1, [MODES.FL2VA]: 2, [MODES.L2VA]: 1 }[mode];
  if (expected != null && counts.image !== expected) {
    return `${mode.toUpperCase()} 需要 ${expected} 张图片，当前为 ${counts.image} 张`;
  }
  if (mode === MODES.REF2VA && counts.image + counts.video === 0) return "多参模式至少需要一张图片或一个视频";
  if (!String(segment.prompt || "").trim()) return "当前片段提示词为空";
  return "";
}

function referenceOptions(node) {
  const mode = currentMode(node);
  const limit = LIMITS[mode];
  if (!limit?.total) return [];
  const segment = state(node).segment;
  const track = appliedMvTrack(node);
  const types = mode === MODES.REF2VA ? ["image", "audio", "video"] : ["image"];
  return types.flatMap((type) => segment.assets[type].slice(0, limit[type]).map((asset, index) => {
    const reference = type === "audio" && index === 0 && track ? track : asset;
    return {
      token: `@${LABELS[type]}${index + 1}`,
      filename: reference.filename,
      type,
      previewUrl: assetUrl(reference),
    };
  }));
}

function mentionThumb(option, menu = false) {
  const className = menu ? "h3-v116-mention-menu-thumb" : "h3-v116-mention-chip-thumb";
  if (option.type === "image") {
    const image = document.createElement("img");
    image.className = className;
    image.src = option.previewUrl;
    image.alt = "";
    return image;
  }
  if (option.type === "video") {
    const video = document.createElement("video");
    video.className = `${className} is-video`;
    video.src = option.previewUrl;
    video.muted = true;
    video.preload = "metadata";
    video.playsInline = true;
    video.addEventListener("loadedmetadata", () => {
      if (Number.isFinite(video.duration) && video.duration > 0.1) video.currentTime = 0.1;
    }, { once: true });
    return video;
  }
  const audio = document.createElement("span");
  audio.className = `${className} is-audio`;
  audio.textContent = "音";
  return audio;
}

function makeMentionChip(option) {
  const chip = document.createElement("span");
  chip.className = "h3-v116-mention-chip";
  chip.contentEditable = "false";
  chip.dataset.token = option.token;
  chip.dataset.type = option.type;
  chip.title = option.filename;
  const label = document.createElement("span");
  label.className = "h3-v116-mention-chip-label";
  label.textContent = option.token;
  chip.append(mentionThumb(option), label);
  chip.addEventListener("pointerdown", (event) => {
    event.preventDefault();
    event.stopPropagation();
    const selection = window.getSelection();
    const range = document.createRange();
    const before = event.clientX < chip.getBoundingClientRect().left + chip.getBoundingClientRect().width / 2;
    before ? range.setStartBefore(chip) : range.setStartAfter(chip);
    range.collapse(true);
    selection.removeAllRanges();
    selection.addRange(range);
    chip.closest(".h3-v116-prompt-editor,.h3-v116-ai-idea,.h3-v116-batch-idea")?.focus();
  });
  return chip;
}

function setPromptEditorContent(node, value) {
  const editor = node.__h3V116Prompt;
  setRichEditorContent(node, editor, value);
}

function setAiIdeaContent(node, value) {
  const editor = node.__h3V116AiIdea;
  setRichEditorContent(node, editor, value);
}

function setRichEditorContent(node, editor, value) {
  if (!editor) return;
  const text = String(value || "");
  editor.replaceChildren();
  appendRichEditorContent(node, editor, text);
}

function appendRichEditorContent(node, parent, text) {
  const options = new Map(referenceOptions(node).map((option) => [option.token, option]));
  const pattern = /@(图片|视频|音频)\d+/gu;
  let cursor = 0;
  for (const match of text.matchAll(pattern)) {
    if (match.index > cursor) parent.append(document.createTextNode(text.slice(cursor, match.index)));
    const option = options.get(match[0]);
    parent.append(option ? makeMentionChip(option) : document.createTextNode(match[0]));
    cursor = match.index + match[0].length;
  }
  if (cursor < text.length) parent.append(document.createTextNode(text.slice(cursor)));
}

function setPromptCaretOffset(editor, requestedOffset) {
  const selection = window.getSelection();
  const range = document.createRange();
  let offset = Math.max(0, Number(requestedOffset) || 0);
  for (const child of editor.childNodes) {
    const length = child.nodeType === Node.TEXT_NODE
      ? String(child.nodeValue || '').replaceAll('\u200B', '').length
      : (child.classList?.contains('h3-v116-mention-chip') ? String(child.dataset.token || '').length : promptEditorRawText(child).length);
    if (offset <= length) {
      if (child.nodeType === Node.TEXT_NODE) range.setStart(child, Math.min(offset, child.nodeValue?.length || 0));
      else range.setStart(offset === 0 ? editor : editor, [...editor.childNodes].indexOf(child) + (offset === 0 ? 0 : 1));
      range.collapse(true); selection.removeAllRanges(); selection.addRange(range); return;
    }
    offset -= length;
  }
  range.selectNodeContents(editor); range.collapse(false); selection.removeAllRanges(); selection.addRange(range);
}

function promptCaretOffset(editor) {
  const selection = window.getSelection();
  if (!selection?.rangeCount || !selection.isCollapsed) return null;
  const caret = selection.getRangeAt(0);
  if (!editor.contains(caret.startContainer) && caret.startContainer !== editor) return null;
  const prefix = document.createRange();
  prefix.selectNodeContents(editor);
  prefix.setEnd(caret.startContainer, caret.startOffset);
  return promptEditorRawText(prefix.cloneContents()).length;
}

function deleteAdjacentPromptLineBreak(node, editor, event) {
  if (!['Backspace', 'Delete'].includes(event.key)) return false;
  const offset = promptCaretOffset(editor);
  if (offset == null) return false;
  const text = promptEditorText(editor);
  const index = event.key === 'Backspace' ? offset - 1 : offset;
  if (index < 0 || text[index] !== '\n') return false;
  event.preventDefault();
  const next = text.slice(0, index) + text.slice(index + 1);
  setRichEditorContent(node, editor, next);
  setPromptCaretOffset(editor, index);
  editor.dispatchEvent(new Event('input', { bubbles: true }));
  return true;
}

function pastePlainPrompt(node, editor, event) {
  event.preventDefault();
  const text = String(event.clipboardData?.getData('text/plain') || '').replace(/\r\n?/gu, '\n');
  const selection = window.getSelection();
  let range = selection?.rangeCount ? selection.getRangeAt(0) : null;
  if (!range || (!editor.contains(range.startContainer) && range.startContainer !== editor)) {
    range = document.createRange(); range.selectNodeContents(editor); range.collapse(false);
  }
  range.deleteContents();
  const fragment = document.createDocumentFragment();
  appendRichEditorContent(node, fragment, text);
  const caret = document.createTextNode('\u200B');
  fragment.append(caret); range.insertNode(fragment);
  const next = document.createRange(); next.setStart(caret, 1); next.collapse(true);
  selection.removeAllRanges(); selection.addRange(next);
  editor.dispatchEvent(new Event('input', { bubbles: true }));
}

function mentionRange(editor) {
  const selection = window.getSelection();
  if (!selection?.rangeCount || !selection.isCollapsed) return null;
  const selectionRange = selection.getRangeAt(0);
  if (!editor.contains(selectionRange.startContainer) && selectionRange.startContainer !== editor) return null;
  let container = selectionRange.startContainer;
  let offset = selectionRange.startOffset;
  if (container === editor || container.nodeType !== Node.TEXT_NODE) {
    const candidate = container.childNodes?.[offset - 1];
    if (candidate?.nodeType !== Node.TEXT_NODE) return null;
    container = candidate;
    offset = candidate.nodeValue?.length || 0;
  }
  const match = String(container.nodeValue || "").slice(0, offset).match(/@([^\s@]*)$/u);
  if (!match) return null;
  const range = document.createRange();
  range.setStart(container, offset - match[0].length);
  range.setEnd(container, offset);
  return { range, query: match[1].toLowerCase() };
}

function insertChipAtRange(node, range, option) {
  const editor = node.__h3V116Prompt;
  if (!editor || !range) return;
  const chip = makeMentionChip(option);
  const caret = document.createTextNode("\u200B");
  range.deleteContents();
  const fragment = document.createDocumentFragment();
  fragment.append(chip, caret);
  range.insertNode(fragment);
  const selection = window.getSelection();
  const next = document.createRange();
  next.setStart(caret, 1);
  next.collapse(true);
  selection.removeAllRanges();
  selection.addRange(next);
  node.__h3V116PromptCaretRange = next.cloneRange();
  node.__h3V116ActiveEditor = "prompt";
  editor.dispatchEvent(new Event("input", { bubbles: true }));
  editor.focus();
}

function insertReference(node, text) {
  const useAiEditor = node.__h3V116ActiveEditor === "ai" && !Boolean(node.properties?.[AI_COLLAPSED_PROP]);
  const editor = useAiEditor ? node.__h3V116AiIdea : node.__h3V116Prompt;
  if (!editor) return;
  const option = referenceOptions(node).find((item) => item.token === text);
  const selection = window.getSelection();
  const savedRange = useAiEditor ? node.__h3V116AiCaretRange : node.__h3V116PromptCaretRange;
  let range = savedRange?.cloneRange?.() || (selection?.rangeCount ? selection.getRangeAt(0).cloneRange() : null);
  if (!range || (!editor.contains(range.startContainer) && range.startContainer !== editor)) {
    range = document.createRange();
    range.selectNodeContents(editor);
    range.collapse(false);
  }
  if (option) useAiEditor ? insertAiChipAtRange(node, range, option) : insertChipAtRange(node, range, option);
}

function rememberPromptCaret(node) {
  const editor = node.__h3V116Prompt;
  const selection = window.getSelection();
  if (!editor || !selection?.rangeCount || !selection.isCollapsed) return;
  const range = selection.getRangeAt(0);
  if (editor.contains(range.startContainer) || range.startContainer === editor) {
    node.__h3V116PromptCaretRange = range.cloneRange();
    node.__h3V116ActiveEditor = "prompt";
  }
}

function rememberAiCaret(node) {
  const editor = node.__h3V116AiIdea;
  const selection = window.getSelection();
  if (!editor || !selection?.rangeCount || !selection.isCollapsed) return;
  const range = selection.getRangeAt(0);
  if (editor.contains(range.startContainer) || range.startContainer === editor) {
    node.__h3V116AiCaretRange = range.cloneRange();
    node.__h3V116ActiveEditor = "ai";
  }
}

function closeMentionMenu(node) {
  if (node.__h3V116MentionCloseTimer) {
    clearTimeout(node.__h3V116MentionCloseTimer);
    node.__h3V116MentionCloseTimer = null;
  }
  if (!node.__h3V116MentionMenu) return;
  node.__h3V116MentionMenu.hidden = true;
  node.__h3V116MentionMenu.replaceChildren();
  node.__h3V116MentionState = null;
  node.__h3V116MentionIndex = 0;
}

function scheduleMentionClose(node) {
  if (node.__h3V116MentionCloseTimer) clearTimeout(node.__h3V116MentionCloseTimer);
  node.__h3V116MentionCloseTimer = setTimeout(() => {
    node.__h3V116MentionCloseTimer = null;
    closeMentionMenu(node);
  }, 100);
}

function chooseMention(node, option) {
  const state = node.__h3V116MentionState;
  if (!state?.range) return;
  insertChipAtRange(node, state.range, option);
  closeMentionMenu(node);
}

function updateMentionMenu(node) {
  if (node.__h3V116MentionCloseTimer) {
    clearTimeout(node.__h3V116MentionCloseTimer);
    node.__h3V116MentionCloseTimer = null;
  }
  const area = node.__h3V116Prompt;
  const menu = node.__h3V116MentionMenu;
  if (!area || !menu) { closeMentionMenu(node); return; }
  const range = mentionRange(area);
  if (!range) { closeMentionMenu(node); return; }
  const options = referenceOptions(node).filter((item) => item.token.slice(1).toLowerCase().includes(range.query));
  if (!options.length) { closeMentionMenu(node); return; }
  node.__h3V116MentionIndex = Math.min(node.__h3V116MentionIndex || 0, options.length - 1);
  node.__h3V116MentionState = { range: range.range.cloneRange(), options };
  menu.replaceChildren();
  const title = document.createElement("div");
  title.className = "h3-v116-mention-title";
  title.textContent = "引用素材";
  menu.append(title);
  options.forEach((option, index) => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = `h3-v116-mention-option${index === node.__h3V116MentionIndex ? " active" : ""}`;
    button.setAttribute("role", "option");
    button.setAttribute("aria-selected", index === node.__h3V116MentionIndex ? "true" : "false");
    const text = document.createElement("span");
    const main = document.createElement("strong");
    const detail = document.createElement("small");
    main.textContent = option.token.slice(1);
    detail.textContent = option.filename;
    text.append(main, detail);
    button.append(mentionThumb(option, true), text);
    button.onmousedown = (event) => event.preventDefault();
    button.onclick = () => chooseMention(node, option);
    menu.append(button);
  });
  menu.hidden = false;
  const caretRect = range.range.getBoundingClientRect();
  const wrapRect = area.parentElement.getBoundingClientRect();
  menu.style.left = `${Math.max(0, Math.min(wrapRect.width - 220, caretRect.left - wrapRect.left))}px`;
  menu.style.top = `${caretRect.bottom - wrapRect.top + 5}px`;
}

function closeAiMentionMenu(node) {
  if (node.__h3V116AiMentionCloseTimer) {
    clearTimeout(node.__h3V116AiMentionCloseTimer);
    node.__h3V116AiMentionCloseTimer = null;
  }
  if (!node.__h3V116AiMentionMenu) return;
  node.__h3V116AiMentionMenu.hidden = true;
  node.__h3V116AiMentionMenu.replaceChildren();
  node.__h3V116AiMentionState = null;
  node.__h3V116AiMentionIndex = 0;
}

function scheduleAiMentionClose(node) {
  if (node.__h3V116AiMentionCloseTimer) clearTimeout(node.__h3V116AiMentionCloseTimer);
  node.__h3V116AiMentionCloseTimer = setTimeout(() => {
    node.__h3V116AiMentionCloseTimer = null;
    closeAiMentionMenu(node);
  }, 100);
}

function insertAiChipAtRange(node, range, option) {
  const editor = node.__h3V116AiIdea;
  if (!editor || !range) return;
  const chip = makeMentionChip(option);
  const caret = document.createTextNode("\u200B");
  range.deleteContents();
  const fragment = document.createDocumentFragment();
  fragment.append(chip, caret);
  range.insertNode(fragment);
  const selection = window.getSelection();
  const next = document.createRange();
  next.setStart(caret, 1);
  next.collapse(true);
  selection.removeAllRanges();
  selection.addRange(next);
  node.__h3V116AiCaretRange = next.cloneRange();
  node.__h3V116ActiveEditor = "ai";
  editor.dispatchEvent(new Event("input", { bubbles: true }));
  editor.focus();
}

function chooseAiMention(node, option) {
  const current = node.__h3V116AiMentionState;
  if (!current?.range) return;
  insertAiChipAtRange(node, current.range, option);
  closeAiMentionMenu(node);
}

function updateAiMentionMenu(node) {
  if (node.__h3V116AiMentionCloseTimer) {
    clearTimeout(node.__h3V116AiMentionCloseTimer);
    node.__h3V116AiMentionCloseTimer = null;
  }
  const area = node.__h3V116AiIdea;
  const menu = node.__h3V116AiMentionMenu;
  if (!area || !menu) { closeAiMentionMenu(node); return; }
  const range = mentionRange(area);
  if (!range) { closeAiMentionMenu(node); return; }
  const options = referenceOptions(node).filter((item) => item.token.slice(1).toLowerCase().includes(range.query));
  if (!options.length) { closeAiMentionMenu(node); return; }
  node.__h3V116AiMentionIndex = Math.min(node.__h3V116AiMentionIndex || 0, options.length - 1);
  node.__h3V116AiMentionState = { range: range.range.cloneRange(), options };
  menu.replaceChildren();
  const title = document.createElement("div");
  title.className = "h3-v116-mention-title";
  title.textContent = "引用当前片段素材";
  menu.append(title);
  options.forEach((option, index) => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = `h3-v116-mention-option${index === node.__h3V116AiMentionIndex ? " active" : ""}`;
    button.setAttribute("role", "option");
    button.setAttribute("aria-selected", index === node.__h3V116AiMentionIndex ? "true" : "false");
    const text = document.createElement("span");
    const main = document.createElement("strong");
    const detail = document.createElement("small");
    main.textContent = option.token.slice(1);
    detail.textContent = option.filename;
    text.append(main, detail);
    button.append(mentionThumb(option, true), text);
    button.onmousedown = (event) => event.preventDefault();
    button.onclick = () => chooseAiMention(node, option);
    menu.append(button);
  });
  menu.hidden = false;
  menu.style.left = `${area.offsetLeft}px`;
  menu.style.top = `${area.offsetTop + area.offsetHeight + 4}px`;
}

function deleteAdjacentMentionChip(node, event, editor = node.__h3V116Prompt, closeMenu = closeMentionMenu) {
  if (!['Backspace', 'Delete'].includes(event.key)) return false;
  const selection = window.getSelection();
  if (!editor || !selection?.rangeCount || !selection.isCollapsed) return false;
  const range = selection.getRangeAt(0);
  if (!editor.contains(range.startContainer) && range.startContainer !== editor) return false;
  const backward = event.key === 'Backspace';
  let candidate = null;
  let sentinel = null;
  const container = range.startContainer;
  const offset = range.startOffset;
  if (container.nodeType === Node.TEXT_NODE) {
    const text = String(container.nodeValue || '');
    const nearby = backward ? text.slice(0, offset) : text.slice(offset);
    if (nearby.replaceAll('\u200B', '') !== '') return false;
    sentinel = container;
    candidate = backward ? container.previousSibling : container.nextSibling;
  } else {
    candidate = container.childNodes?.[backward ? offset - 1 : offset] || null;
  }
  while (candidate?.nodeType === Node.TEXT_NODE && !String(candidate.nodeValue || '').replaceAll('\u200B', '').trim()) {
    sentinel ||= candidate;
    candidate = backward ? candidate.previousSibling : candidate.nextSibling;
  }
  if (!candidate?.classList?.contains('h3-v116-mention-chip')) return false;
  event.preventDefault();
  const parent = candidate.parentNode;
  const index = [...parent.childNodes].indexOf(candidate);
  candidate.remove();
  if (sentinel?.parentNode === parent) sentinel.remove();
  const caret = document.createRange();
  caret.setStart(parent, Math.min(index, parent.childNodes.length));
  caret.collapse(true);
  selection.removeAllRanges();
  selection.addRange(caret);
  editor.dispatchEvent(new Event('input', { bubbles: true }));
  closeMenu(node);
  return true;
}

function stopAudioPreview(node, reset = true) {
  const preview = node.__h3V116AudioPreview;
  if (!preview) return;
  preview.audio.pause();
  if (reset) preview.audio.currentTime = 0;
  preview.button.textContent = "▶";
  preview.button.title = `播放${preview.filename}`;
  preview.button.setAttribute("aria-label", preview.button.title);
  if (reset) node.__h3V116AudioPreview = null;
}

function audioPreview(node, asset, range = null) {
  const container = document.createElement("div");
  container.className = "h3-v116-preview h3-v116-audio-preview";
  const button = document.createElement("button");
  button.type = "button";
  button.className = "h3-v116-audio-toggle";
  button.textContent = "▶";
  button.title = `播放${asset.filename}`;
  button.setAttribute("aria-label", button.title);
  button.onpointerdown = (event) => event.stopPropagation();
  button.onclick = async (event) => {
    event.stopPropagation();
    let active = node.__h3V116AudioPreview;
    if (active?.assetId === asset.id) {
      if (active.audio.paused) {
        try { await active.audio.play(); }
        catch (error) { status(node, `音频播放失败：${error.message || error}`, "error"); }
      } else {
        active.audio.pause();
      }
      return;
    }
    stopAudioPreview(node);
    if (range) node.__h3V116Mv?.pause();
    const audio = new Audio(assetUrl(asset));
    audio.preload = "metadata";
    const start = range?.start ?? 0;
    const reset = () => { audio.currentTime = start; };
    if (range) {
      reset();
      audio.addEventListener("timeupdate", () => {
        if (!audio.paused && audio.currentTime >= range.end) {
          audio.pause();
          reset();
        }
      });
    }
    active = { assetId: asset.id, audio, button, filename: asset.filename };
    node.__h3V116AudioPreview = active;
    audio.addEventListener("play", () => {
      button.textContent = "❚❚";
      button.title = `暂停${asset.filename}`;
      button.setAttribute("aria-label", button.title);
      status(node, `正在试听：${asset.filename}`, "loading");
    });
    audio.addEventListener("pause", () => {
      button.textContent = "▶";
      button.title = `继续播放${asset.filename}`;
      button.setAttribute("aria-label", button.title);
    });
    audio.addEventListener("ended", () => {
      reset();
      button.textContent = "▶";
      button.title = `播放${asset.filename}`;
      button.setAttribute("aria-label", button.title);
      status(node, "试听结束", "success");
    });
    audio.addEventListener("error", () => status(node, `无法播放音频：${asset.filename}`, "error"));
    try { await audio.play(); }
    catch (error) { status(node, `音频播放失败：${error.message || error}`, "error"); }
  };
  container.append(button);
  return container;
}

function mvAudioCard(node, track, frames, asReference) {
  const start = frames.start / 24;
  const end = frames.end / 24;
  const card = document.createElement("article");
  card.className = "h3-v116-mv-audio-card";
  const info = document.createElement("div");
  const label = document.createElement("strong");
  label.textContent = asReference ? "参考音频 1 · MV 配乐" : "MV 配乐";
  const name = document.createElement("span");
  name.textContent = track.filename;
  name.title = track.filename;
  const time = document.createElement("small");
  time.textContent = `原曲 ${Number(start.toFixed(3))}–${Number(end.toFixed(3))} 秒`;
  info.append(label, name, time);
  card.append(audioPreview(node, track, { start, end }), info);
  return card;
}

function buildSegmentOverview(node) {
  const panel = document.createElement("section");
  panel.className = "h3-v116-parameter-panel h3-v116-segment-overview";
  panel.setAttribute("aria-label", "片段");
  const header = document.createElement("header");
  const title = document.createElement("strong");
  title.textContent = "片段";
  header.append(title);
  const body = document.createElement("div");
  body.className = "h3-v116-segment-body";
  const viewport = document.createElement("div");
  viewport.className = "h3-v116-track-viewport";
  const tabs = document.createElement("div");
  tabs.className = "h3-v116-tabs";
  const box = document.createElement("div");
  box.className = "h3-v116-select-box";
  box.hidden = true;
  viewport.append(tabs, box);

  const actions = document.createElement("div");
  actions.className = "h3-v116-selection-actions";
  const count = document.createElement("span");
  count.setAttribute("role", "status");
  const join = makeButton("连成续写组", "subtle");
  const split = makeButton("断开续接", "subtle");
  const clear = makeButton("取消选择", "subtle");
  const enableAll = makeButton("全部开启续写", "subtle");
  const disableAll = makeButton("全部关闭续写", "subtle");
  const hint = document.createElement("span");
  hint.className = "h3-v116-selection-hint";
  hint.textContent = "按住鼠标左键拖动，可框选多个片段";
  actions.append(count, join, split, clear, enableAll, disableAll, hint);
  body.append(viewport, actions);
  panel.append(header, body);

  let selected = new Set();
  let displayedSegments = [];
  let drag;
  let ignoreClick = false;
  let animationId = 0;

  function canJoin(segments, index) {
    return index > 0 && selected.has(segments[index].id)
      && selected.has(segments[index - 1].id) && segments[index].continuation_mode !== "upload";
  }

  function enabledMode(segment, index) {
    if (segment.continuation_source && (!index || segment.continuation_mode !== "previous")) return "upload";
    return index ? "previous" : "off";
  }

  function syncSelection() {
    for (const card of tabs.querySelectorAll(".h3-v116-tab-wrap")) {
      const isSelected = selected.has(card.dataset.segmentId);
      card.classList.toggle("is-selected", isSelected);
      card.querySelector(".h3-v116-tab").setAttribute("aria-pressed", String(isSelected));
    }
    const supported = supportsContinuation(node);
    count.textContent = `已选 ${selected.size} 段`;
    join.disabled = !supported || !displayedSegments.some((_, index) => canJoin(displayedSegments, index));
    split.disabled = !supported || !displayedSegments.some(segment =>
      selected.has(segment.id) && segment.continuation_mode === "previous");
    clear.disabled = !selected.size;
    enableAll.disabled = !supported || !displayedSegments.some((segment, index) =>
      enabledMode(segment, index) !== (segment.continuation_mode || "off"));
    disableAll.disabled = !supported || !displayedSegments.some(segment =>
      segment.continuation_mode === "previous" || segment.continuation_mode === "upload");
  }

  function setAllContinuation(enabled) {
    captureEditor(node);
    for (const [index, segment] of state(node).segments.entries()) {
      segment.continuation_mode = enabled ? enabledMode(segment, index) : "off";
    }
    render(node);
    markChanged(node);
  }

  enableAll.onclick = () => setAllContinuation(true);
  disableAll.onclick = () => setAllContinuation(false);
  clear.onclick = () => {
    selected.clear();
    syncSelection();
  };
  join.onclick = () => {
    captureEditor(node);
    const { segments } = state(node);
    for (const [index, segment] of segments.entries()) {
      if (!selected.has(segment.id) || segment.continuation_mode === "upload") continue;
      if (canJoin(segments, index)) segment.continuation_mode = "previous";
      else if (selected.has(segments[index + 1]?.id) && segments[index + 1].continuation_mode !== "upload") {
        segment.continuation_mode = "off";
      }
    }
    render(node);
    markChanged(node);
  };
  split.onclick = () => {
    captureEditor(node);
    for (const segment of state(node).segments) {
      if (selected.has(segment.id) && segment.continuation_mode === "previous") segment.continuation_mode = "off";
    }
    render(node);
    markChanged(node);
  };

  function drawSelection() {
    const bounds = tabs.getBoundingClientRect();
    if (!tabs.offsetWidth || !tabs.offsetHeight) return;
    const scaleX = bounds.width / tabs.offsetWidth;
    const scaleY = bounds.height / tabs.offsetHeight;
    const startX = bounds.left + (drag.contentX - tabs.scrollLeft) * scaleX;
    const x = Math.max(bounds.left, Math.min(bounds.right, drag.x));
    const y = Math.max(bounds.top, Math.min(bounds.top + tabs.clientHeight * scaleY, drag.y));
    const left = Math.min(startX, x), right = Math.max(startX, x);
    const top = Math.min(drag.startY, y), bottom = Math.max(drag.startY, y);
    Object.assign(box.style, {
      left: `${(Math.max(bounds.left, left) - bounds.left) / scaleX}px`,
      top: `${(top - bounds.top) / scaleY}px`,
      width: `${(Math.min(bounds.right, right) - Math.max(bounds.left, left)) / scaleX}px`,
      height: `${(bottom - top) / scaleY}px`,
    });
    selected = new Set(drag.initial);
    for (const card of tabs.querySelectorAll(".h3-v116-tab-wrap")) {
      const rect = card.getBoundingClientRect();
      if (rect.right >= left && rect.left <= right && rect.bottom >= top && rect.top <= bottom) {
        selected.add(card.dataset.segmentId);
      }
    }
    syncSelection();
  }

  function continueSelection() {
    if (!drag?.active) return;
    const bounds = tabs.getBoundingClientRect();
    const edge = Math.min(36, bounds.width / 4);
    const previousScroll = tabs.scrollLeft;
    if (drag.x < bounds.left + edge) tabs.scrollLeft -= 14;
    else if (drag.x > bounds.right - edge) tabs.scrollLeft += 14;
    if (tabs.scrollLeft !== previousScroll) drawSelection();
    animationId = requestAnimationFrame(continueSelection);
  }

  tabs.addEventListener("pointerdown", event => {
    if (event.button !== 0 || event.pointerType !== "mouse") return;
    ignoreClick = false;
    if (event.target.closest(".h3-v116-tab-delete")) return;
    const bounds = tabs.getBoundingClientRect();
    const scale = bounds.width / tabs.offsetWidth;
    if (event.clientY - bounds.top >= tabs.clientHeight * bounds.height / tabs.offsetHeight) return;
    drag = {
      id: event.pointerId, startX: event.clientX, startY: event.clientY, active: false,
      contentX: tabs.scrollLeft + (event.clientX - bounds.left) / scale,
      initial: event.ctrlKey || event.metaKey ? new Set(selected) : new Set(),
      before: new Set(selected),
    };
    window.addEventListener("pointermove", move, true);
    window.addEventListener("pointerup", finish, true);
    window.addEventListener("pointercancel", finish, true);
  });

  function move(event) {
    if (!drag || event.pointerId !== drag.id) return;
    if (!drag.active && Math.hypot(event.clientX - drag.startX, event.clientY - drag.startY) < 5) return;
    drag.x = event.clientX;
    drag.y = event.clientY;
    if (!drag.active) {
      drag.active = true;
      ignoreClick = true;
      tabs.setPointerCapture(event.pointerId);
      box.hidden = false;
      animationId = requestAnimationFrame(continueSelection);
    }
    event.preventDefault();
    drawSelection();
  }

  function finish(event) {
    if (!drag || event.pointerId !== drag.id) return;
    if (event.type !== "pointerup" && drag.active) {
      selected = drag.before;
      syncSelection();
    }
    drag = null;
    box.hidden = true;
    cancelAnimationFrame(animationId);
    window.removeEventListener("pointermove", move, true);
    window.removeEventListener("pointerup", finish, true);
    window.removeEventListener("pointercancel", finish, true);
  }

  tabs.addEventListener("lostpointercapture", finish);
  tabs.addEventListener("click", event => {
    if (!ignoreClick || !event.detail) return;
    ignoreClick = false;
    event.stopImmediatePropagation();
    event.preventDefault();
  }, true);
  panel.addEventListener("keydown", event => {
    if (event.key !== "Escape" || !selected.size) return;
    event.stopPropagation();
    clear.click();
  });

  function setDuration(button, index, seconds) {
    const visible = Number(seconds.toFixed(3));
    const title = `片段 ${index + 1} · ${visible} 秒`;
    button.querySelector(".h3-v116-tab-seconds").textContent = `${visible}秒`;
    button.setAttribute("aria-label", button.title ? `${title}，${button.title}` : title);
  }

  function renderOverview(segments, active) {
    const previousScroll = tabs.scrollLeft;
    const supported = supportsContinuation(node);
    displayedSegments = segments;
    selected = new Set(segments.filter(segment => selected.has(segment.id)).map(segment => segment.id));
    tabs.replaceChildren();
    let group;
    segments.forEach((segment, index) => {
      const previous = supported && segment.continuation_mode === "previous";
      const uploaded = supported && segment.continuation_mode === "upload";
      if (!previous || index === 0) {
        const linked = supported && segments[index + 1]?.continuation_mode === "previous";
        group = document.createElement("div");
        group.className = `h3-v116-track-group${linked || uploaded ? " is-linked" : ""}`;
        if (linked || uploaded) {
          const label = document.createElement("span");
          label.className = "h3-v116-track-label";
          label.textContent = uploaded ? (linked ? "上传源 · 续写" : "上传源") : "续写组";
          group.append(label);
        }
        tabs.append(group);
      }
      const card = document.createElement("div");
      card.className = "h3-v116-tab-wrap";
      card.dataset.segmentId = segment.id;
      const button = makeButton("");
      button.className = `h3-v116-tab${index === active ? " active" : ""}`;
      if (index === active) button.setAttribute("aria-current", "true");
      button.title = uploaded ? "使用上传视频续写"
        : (previous ? (index ? `续接片段 ${index}` : "需要上传续写源") : "");
      const ordinal = document.createElement("span");
      ordinal.className = "h3-v116-tab-number";
      ordinal.textContent = String(index + 1).padStart(2, "0");
      const seconds = document.createElement("span");
      seconds.className = "h3-v116-tab-seconds";
      button.append(ordinal, seconds);
      button.onclick = (event) => {
        if (event.ctrlKey || event.metaKey) {
          if (selected.has(segment.id)) selected.delete(segment.id);
          else selected.add(segment.id);
          syncSelection();
          return;
        }
        captureEditor(node);
        selected.clear();
        node.properties[ACTIVE_PROP] = index;
        render(node);
        if (!event.detail) tabs.querySelector(".h3-v116-tab.active")?.focus({preventScroll: true});
        markChanged(node);
      };
      const remove = makeButton("×");
      remove.className = "h3-v116-tab-delete";
      remove.title = `删除片段 ${index + 1}`;
      remove.setAttribute("aria-label", remove.title);
      remove.onclick = () => deleteSegment(node, index);
      card.append(button, remove);
      group.append(card);
      setDuration(button, index, segment.seconds);
    });
    tabs.scrollLeft = previousScroll;
    syncSelection();
  }

  return {
    panel,
    body,
    render: renderOverview,
    updateDuration(index, seconds) {
      const button = tabs.querySelectorAll(".h3-v116-tab")[index];
      if (button) setDuration(button, index, seconds);
    },
  };
}

function commitSegmentDuration(node) {
  if (appliedMvTrack(node)) {
    render(node);
  } else {
    const {active, segment} = state(node);
    syncDurationFields(node, segment.seconds);
    node.__h3V116SegmentOverview.updateDuration(active, segment.seconds);
    syncRuntimeWidgets(node);
  }
  markChanged(node);
}

function render(node) {
  node.__refreshContinuation?.();
  if (!node.__h3V116Panel) return;
  syncParameterPanel(node);
  stopAudioPreview(node);
  closeMentionMenu(node);
  const currentState = state(node);
  const { segments, active, segment } = currentState;
  const mode = currentMode(node);
  const limit = LIMITS[mode];
  const track = appliedMvTrack(node);
  const mvAudio = track && (mode === MODES.T2VA || mode === MODES.REF2VA)
    ? mvAudioCard(node, track, mvFrameRanges(segments)[active], mode === MODES.REF2VA) : null;
  node.__h3V116SegmentOverview.render(segments, active);

  if (node.__h3V116AiIdea && document.activeElement !== node.__h3V116AiIdea) setAiIdeaContent(node, segment.ai_idea || "");
  node.__h3V116RefreshAiCollapsed?.();
  node.__h3V116Mv?.refresh();

  setPromptEditorContent(node, segment.prompt);
  syncDurationFields(node, segment.seconds);
  node.__h3V116Media.replaceChildren();
  if (mode === MODES.T2VA && mvAudio) {
    const column = document.createElement("section");
    column.className = "h3-v116-media-column";
    const label = document.createElement("strong");
    label.textContent = "音频";
    column.append(label, mvAudio);
    node.__h3V116Media.append(column);
  } else if (mode === MODES.T2VA) {
    const empty = document.createElement("div");
    empty.className = "h3-v116-empty";
    empty.textContent = "文生视频模式不需要素材；已添加的素材会保留，切回其他模式后继续可用。";
    node.__h3V116Media.append(empty);
  } else {
    const types = mode === MODES.REF2VA ? ["image", "audio", "video"] : ["image"];
    for (const type of types) node.__h3V116Media.append(mediaColumn(node, segment, type, limit, type === "audio" ? mvAudio : null));
  }
  node.__h3V116ClearVideo.hidden = mode !== MODES.REF2VA;
  node.__h3V116ClearAudio.hidden = mode !== MODES.REF2VA;
  syncRuntimeWidgets(node);
  status(node, "");
}

const DROP_PREVIEW_CLASSES = ["drop-shift-left", "drop-shift-right", "drop-neighbor", "drop-zone-active"];

function clearDropPreview(node) {
  for (const element of node.__h3V116Panel?.querySelectorAll?.(`.${DROP_PREVIEW_CLASSES.join(",.")}`) || []) {
    element.classList.remove(...DROP_PREVIEW_CLASSES);
    delete element.dataset.dropSide;
  }
  node.__h3V116DropPreviewTarget = null;
  node.__h3V116DropPreviewSide = "";
}

function shiftForGap(element, className) {
  if (element?.classList?.contains("h3-v116-asset") && element.classList.contains("dragging")) return;
  element?.classList?.add(className);
}

function previewDropZone(node, zone) {
  if (node.__h3V116DropPreviewTarget === zone) return;
  clearDropPreview(node);
  node.__h3V116DropPreviewTarget = zone;
  zone.classList.add("drop-zone-active");
  const left = zone.previousElementSibling;
  const right = zone.nextElementSibling;
  left?.classList?.add("drop-neighbor");
  right?.classList?.add("drop-neighbor");
  shiftForGap(left, "drop-shift-left");
  shiftForGap(right, "drop-shift-right");
}

function closestDropZone(list, clientX) {
  let closest = null;
  let shortestDistance = Number.POSITIVE_INFINITY;
  for (const zone of list.querySelectorAll(".h3-v116-drop-zone")) {
    const rect = zone.getBoundingClientRect();
    const distance = Math.abs(clientX - (rect.left + rect.width / 2));
    if (distance < shortestDistance) {
      closest = zone;
      shortestDistance = distance;
    }
  }
  return closest;
}

function dropZone(node, segment, type, beforeAssetId = null) {
  const zone = document.createElement("span");
  zone.className = "h3-v116-drop-zone";
  zone.dataset.beforeAssetId = beforeAssetId || "";
  zone.setAttribute("aria-hidden", "true");
  zone.addEventListener("dragover", (event) => {
    if (node.__h3V116DraggingAsset?.type !== type) return;
    event.preventDefault();
    event.stopPropagation();
    event.dataTransfer.dropEffect = "move";
    previewDropZone(node, zone);
  });
  zone.addEventListener("drop", (event) => {
    event.preventDefault();
    event.stopPropagation();
    clearDropPreview(node);
    try {
      const source = JSON.parse(event.dataTransfer.getData("text/h3-v116-asset"));
      if (source.type === type) reorderAsset(node, segment.id, type, source.id, beforeAssetId);
    } catch { /* Ignore unrelated drags. */ }
  });
  return zone;
}

function mediaColumn(node, segment, type, limit, mvAudio = null) {
  const column = document.createElement("section");
  column.className = "h3-v116-media-column";
  const head = document.createElement("header");
  const title = document.createElement("strong");
  const activeCount = Math.min(segment.assets[type].length, limit[type]);
  title.textContent = `${LABELS[type]} ${activeCount}/${limit[type]}`;
  const add = document.createElement("button");
  add.type = "button";
  add.className = "h3-v116-add-tile";
  add.textContent = "+";
  add.title = `添加${LABELS[type]}素材`;
  add.setAttribute("aria-label", add.title);
  const total = activeManifest(node, segment).length;
  add.disabled = activeCount >= limit[type] || total >= limit.total;
  add.onclick = () => chooseFiles(node, segment, type, limit);
  head.append(title);
  column.append(head);
  if (mvAudio) column.append(mvAudio);

  const list = document.createElement("div");
  list.className = "h3-v116-asset-list";
  const first = mvAudio ? 1 : 0;
  const visible = segment.assets[type].slice(first, limit[type]);
  visible.forEach((asset, index) => {
    list.append(dropZone(node, segment, type, asset.id));
    list.append(assetCard(node, segment, type, asset, first + index));
  });
  if (visible.length) list.append(dropZone(node, segment, type));
  list.append(add);
  const acceptRowDrag = (event) => {
    if (node.__h3V116DraggingAsset?.type !== type) return;
    const zone = closestDropZone(list, event.clientX);
    if (!zone) return;
    event.preventDefault();
    event.dataTransfer.dropEffect = "move";
    previewDropZone(node, zone);
  };
  list.addEventListener("dragenter", acceptRowDrag, true);
  list.addEventListener("dragover", acceptRowDrag, true);
  list.addEventListener("drop", (event) => {
    if (node.__h3V116DraggingAsset?.type !== type) return;
    const zone = closestDropZone(list, event.clientX);
    if (!zone) return;
    event.preventDefault();
    clearDropPreview(node);
    try {
      const source = JSON.parse(event.dataTransfer.getData("text/h3-v116-asset"));
      if (source.type === type) reorderAsset(node, segment.id, type, source.id, zone.dataset.beforeAssetId || null);
    } catch { /* Ignore unrelated drags. */ }
  });
  list.addEventListener("dragleave", (event) => {
    const rect = list.getBoundingClientRect();
    const outside = event.clientX < rect.left || event.clientX > rect.right || event.clientY < rect.top || event.clientY > rect.bottom;
    if (outside) clearDropPreview(node);
  });
  column.append(list);
  const hiddenCount = Math.max(0, segment.assets[type].length - limit[type]);
  if (hiddenCount) {
    const note = document.createElement("div");
    note.className = "h3-v116-retained";
    note.textContent = `另有 ${hiddenCount} 个素材仅在多参模式保留`;
    column.append(note);
  }
  return column;
}

function reorderAsset(node, segmentId, type, sourceId, targetId, side = "before") {
  const liveSegment = findSegment(node, segmentId);
  if (!liveSegment) return;
  const items = liveSegment.assets[type];
  const sourceIndex = items.findIndex((item) => item.id === sourceId);
  if (sourceIndex < 0) return;
  if (targetId === sourceId) return;
  const [moved] = items.splice(sourceIndex, 1);
  const targetIndex = targetId == null ? items.length : items.findIndex((item) => item.id === targetId);
  const insertionIndex = targetIndex < 0 ? items.length : Math.min(items.length, targetIndex + (side === "after" ? 1 : 0));
  items.splice(insertionIndex, 0, moved);
  render(node);
  markChanged(node);
}

function assetCard(node, segment, type, asset, index) {
  const card = document.createElement("article");
  card.className = "h3-v116-asset";
  card.draggable = true;
  card.title = `${asset.filename}（拖动可调整顺序）`;
  card.dataset.index = String(index);
  card.dataset.type = type;
  if (type === "image" || type === "video") {
    card.title = `${asset.filename}（双击预览和编辑；拖动调整顺序）`;
    card.addEventListener("dblclick", (event) => {
      if (event.target.closest("button")) return;
      event.preventDefault(); event.stopPropagation();
      openMediaEditor(asset, type, updated => {
        const live = findSegment(node, segment.id);
        const position = live?.assets[type].findIndex(item => item.id === asset.id) ?? -1;
        if (position < 0) throw new Error("素材已移除，无法应用编辑");
        live.assets[type][position] = normalAsset(updated, type);
        render(node); markChanged(node);
      }, node, type === "video" ? {
        referenceVideo: true,
        applyDuration(seconds) {
          const live = findSegment(node, segment.id);
          if (!live) throw new Error("片段已移除，无法应用时长");
          const fps = generationFps(node);
          live.seconds = boundedSeconds(seconds, fps);
          commitSegmentDuration(node);
          return {seconds: live.seconds, frames: alignFrames(live.seconds * fps)};
        },
      } : undefined);
    });
  }
  card.addEventListener("dragstart", (event) => {
    event.dataTransfer.effectAllowed = "move";
    event.dataTransfer.setData("text/h3-v116-asset", JSON.stringify({ type, id: asset.id }));
    node.__h3V116DraggingAsset = { type, id: asset.id };
    const ghost = card.cloneNode(true);
    ghost.classList.add("h3-v116-drag-ghost");
    document.body.append(ghost);
    event.dataTransfer.setDragImage(ghost, ghost.offsetWidth / 2, 28);
    setTimeout(() => ghost.remove(), 0);
    requestAnimationFrame(() => card.classList.add("dragging"));
  });
  card.addEventListener("dragend", () => {
    card.classList.remove("dragging");
    node.__h3V116DraggingAsset = null;
    clearDropPreview(node);
  });
  let preview;
  if (type === "image") {
    preview = document.createElement("img");
    preview.className = "h3-v116-preview";
    preview.src = assetUrl(asset);
    preview.alt = asset.filename;
    preview.loading = "lazy";
  } else if (type === "video") {
    preview = document.createElement("video");
    preview.className = "h3-v116-preview";
    preview.src = assetUrl(asset);
    preview.muted = true;
    preview.preload = "metadata";
    preview.playsInline = true;
    preview.addEventListener("loadedmetadata", () => {
      if (Number.isFinite(preview.duration) && preview.duration > 0.1) {
        preview.currentTime = asset.edit_pending && asset.edit ? Math.min(preview.duration, Number(asset.edit.start) + 0.1) : 0.1;
      }
    }, { once: true });
    preview.setAttribute("aria-label", asset.filename);
  } else {
    preview = audioPreview(node, asset);
  }
  const info = document.createElement("div");
  info.className = "h3-v116-asset-info";
  const tag = document.createElement("button");
  tag.type = "button";
  tag.className = "h3-v116-tag";
  const role = currentMode(node) === MODES.FL2VA && type === "image" ? (index === 0 ? " · 首帧" : " · 尾帧") : "";
  tag.textContent = `@${LABELS[type]}${index + 1}${role}`;
  tag.title = "插入到当前提示词";
  tag.onpointerdown = (event) => event.stopPropagation();
  tag.onclick = () => insertReference(node, `@${LABELS[type]}${index + 1}`);
  const name = document.createElement("span");
  name.className = "h3-v116-filename";
  name.textContent = asset.filename;
  name.title = asset.filename;
  info.append(tag, name);
  if (asset.edit_pending && asset.edit) {
    const selection = document.createElement("span");
    selection.className = "h3-v116-filename";
    selection.textContent = `选区 ${Number(asset.edit.start).toFixed(3)}–${Number(asset.edit.end).toFixed(3)} 秒 · 倍率 ${asset.edit.scale} · ${asset.edit.keep_audio ? "保留音频" : "无声"}`;
    selection.title = selection.textContent;
    info.append(selection);
  }
  const actions = document.createElement("div");
  actions.className = "h3-v116-asset-actions";
  const remove = document.createElement("button");
  remove.type = "button";
  remove.textContent = "×";
  remove.title = `移除${LABELS[type]}素材`;
  remove.setAttribute("aria-label", remove.title);
  remove.onpointerdown = (event) => event.stopPropagation();
  remove.onclick = () => {
    segment.assets[type].splice(index, 1);
    render(node);
    markChanged(node);
  };
  actions.append(remove);
  card.append(preview, info, actions);
  return card;
}

function chooseFiles(node, segment, type, limit) {
  const segmentId = segment.id;
  const input = document.createElement("input");
  input.type = "file";
  input.multiple = true;
  input.accept = ACCEPT[type];
  input.onchange = async () => {
    const files = Array.from(input.files || []);
    if (!files.length) return;
    let added = 0;
    status(node, `正在上传${LABELS[type]}…`, "loading");
    try {
      for (const file of files) {
        const liveSegment = findSegment(node, segmentId);
        if (!liveSegment) throw new Error("目标片段已被删除，请重新添加素材");
        const typeRemaining = limit[type] - Math.min(liveSegment.assets[type].length, limit[type]);
        const totalRemaining = limit.total - activeManifest(node, liveSegment).length;
        if (typeRemaining <= 0 || totalRemaining <= 0) break;
        const asset = await uploadOne(file);
        asset.media_type = type;
        const latestSegment = findSegment(node, segmentId);
        if (!latestSegment) throw new Error("目标片段已被删除，请重新添加素材");
        latestSegment.assets[type].push(asset);
        added += 1;
      }
      render(node);
      status(node, `已添加 ${added} 个${LABELS[type]}素材`, "success");
      markChanged(node);
    } catch (error) {
      status(node, `上传失败：${error.message}`, "error");
    }
  };
  input.click();
}

async function queueCurrent(node) {
  captureEditor(node);
  const current = state(node).segment;
  const error = validateSegment(node, current);
  if (error) { status(node, error, "error"); return false; }
  syncRuntimeWidgets(node);
  await app.queuePrompt(0, 1);
  status(node, "当前片段已提交", "success");
  return true;
}

async function queueCurrentAndFollowing(node) {
  captureEditor(node);
  const snapshot = state(node);
  const original = snapshot.active;
  const jobs = snapshot.segments
    .map((segment, index) => ({ segment, index }))
    .filter(({ segment, index }) => index >= original && String(segment.prompt || "").trim());
  if (!jobs.length) throw new Error("当前及后续片段的提示词均为空");
  for (const { segment, index } of jobs) {
    const validation = validateSegment(node, segment);
    if (validation) throw new Error(`片段 ${index + 1}：${validation}`);
  }
  let submitted = 0;
  let failure = null;
  try {
    for (const { index } of jobs) {
      node.properties[ACTIVE_PROP] = index;
      render(node);
      syncRuntimeWidgets(node);
      status(node, `正在将片段 ${index + 1} 加入队列…`, "loading");
      await app.queuePrompt(0, 1);
      submitted += 1;
    }
  } catch (error) {
    failure = new Error(`队列提交中断，已提交 ${submitted}/${jobs.length} 个片段：${error.message || error}`);
  } finally {
    node.properties[ACTIVE_PROP] = original;
    render(node);
  }
  if (failure) throw failure;
  status(node, `已按顺序将 ${submitted} 个片段全部加入队列`, "success");
  return true;
}

function makeButton(label, className = "") {
  const button = document.createElement("button");
  button.type = "button";
  button.className = `h3-v116-button ${className}`.trim();
  button.textContent = label;
  return button;
}

let styleCatalogPromise = null;
let activeStyleMenu = null;

function loadStyleCatalog() {
  if (!styleCatalogPromise) {
    styleCatalogPromise = fetch(STYLE_CATALOG_ENDPOINT, { cache: "no-store" })
      .then(async (response) => {
        const data = await response.json();
        if (!response.ok || !data.ok || data.directors?.length !== 55 || data.visuals?.length !== 30) {
          throw new Error(data.error || "风格清单不完整");
        }
        return data;
      })
      .catch((error) => { styleCatalogPromise = null; throw error; });
  }
  return styleCatalogPromise;
}

function styleProperty(kind) {
  return kind === "director" ? DIRECTOR_STYLE_PROP : VISUAL_STYLE_PROP;
}

function styleRows(catalog, kind) {
  return kind === "director" ? catalog.directors : catalog.visuals;
}

function refreshStyleButtons(node, catalog = null) {
  const buttons = node.__v116StyleButtons;
  if (!buttons) return;
  for (const button of [...buttons]) {
    const kind = button.dataset.styleKind;
    const id = String(node.properties?.[styleProperty(kind)] || "none");
    const row = styleRows(catalog || { directors: [], visuals: [] }, kind).find((item) => item.id === id);
    const label = row?.label || (id === "none" ? "无" : id);
    button.textContent = `${kind === "director" ? "导演风格" : "画面风格"}：${label} ▾`;
    button.title = `选择${kind === "director" ? "导演" : "画面"}风格，当前：${label}`;
  }
}

function closeStyleMenu() {
  activeStyleMenu?.cleanup();
  activeStyleMenu = null;
}

async function openStyleMenu(node, button, kind) {
  closeStyleMenu();
  const menu = document.createElement("div");
  menu.className = "h3-v116-style-menu";
  menu.setAttribute("role", "dialog");
  menu.setAttribute("aria-label", kind === "director" ? "选择导演风格" : "选择画面风格");
  const search = document.createElement("input");
  search.type = "search";
  search.className = "h3-v116-style-search";
  search.placeholder = "搜索导演、风格、运镜或光影";
  search.setAttribute("aria-label", "搜索风格");
  if (kind === "visual") search.placeholder = "搜索画面风格或视觉特征";
  const list = document.createElement("div");
  list.className = "h3-v116-style-list";
  list.setAttribute("role", "listbox");
  menu.append(search, list);
  document.body.append(menu);
  const position = () => {
    const rect = button.getBoundingClientRect();
    const width = Math.min(440, window.innerWidth - 20);
    menu.style.width = `${width}px`;
    menu.style.left = `${Math.max(10, Math.min(rect.left, window.innerWidth - width - 10))}px`;
    const height = Math.min(menu.offsetHeight || 440, window.innerHeight - 20);
    menu.style.top = `${rect.bottom + height + 8 <= window.innerHeight ? rect.bottom + 4 : Math.max(10, rect.top - height - 4)}px`;
  };
  const removeOutsideClick = closeOnOutsideClick(document, event => {
    event.stopPropagation();
    closeStyleMenu();
  }, event => !menu.contains(event.target) && !button.contains(event.target));
  const cleanup = () => {
    removeOutsideClick();
    window.removeEventListener("resize", position);
    window.removeEventListener("scroll", position, true);
    menu.remove();
  };
  activeStyleMenu = { cleanup };
  window.addEventListener("resize", position);
  window.addEventListener("scroll", position, true);
  search.addEventListener("wheel", (event) => { event.preventDefault(); list.scrollTop += event.deltaY; }, { passive: false });
  position();
  search.focus();
  try {
    const catalog = await loadStyleCatalog();
    if (!menu.isConnected) return;
    refreshStyleButtons(node, catalog);
    const rows = styleRows(catalog, kind);
    const renderRows = () => {
      const query = search.value.trim().toLocaleLowerCase();
      const filtered = rows.filter((row) => {
        const terms = kind === "director"
          ? [row.label, row.nameEn, row.style, ...(row.techniques || []), row.lighting]
          : [row.label, row.description, ...(row.tags || []), row.cameraStyle, row.colorPalette];
        return !query || terms.some((term) => String(term || "").toLocaleLowerCase().includes(query));
      });
      list.replaceChildren();
      if (!filtered.length) {
        const empty = document.createElement("div");
        empty.className = "h3-v116-style-empty";
        empty.textContent = "没有匹配的风格";
        list.append(empty);
      }
      for (const row of filtered) {
        const option = document.createElement("button");
        option.type = "button";
        option.className = "h3-v116-style-option";
        option.setAttribute("role", "option");
        option.setAttribute("aria-selected", String((node.properties?.[styleProperty(kind)] || "none") === row.id));
        const main = document.createElement("span");
        main.className = "h3-v116-style-main";
        const title = document.createElement("strong");
        title.textContent = row.label;
        const description = document.createElement("small");
        description.textContent = kind === "director" ? row.style : row.description;
        main.append(title, description);
        option.append(main);
        const badgeText = kind === "director" ? (row.id === "none" ? "不指定" : String(row.style || "").split(/[、，,]/)[0]) : "";
        if (badgeText) {
          const badge = document.createElement("span");
          badge.className = "h3-v116-style-badge";
          badge.textContent = badgeText;
          option.append(badge);
        }
        option.onclick = () => {
          node.properties[styleProperty(kind)] = row.id;
          refreshStyleButtons(node, catalog);
          markChanged(node);
          closeStyleMenu();
          button.focus();
        };
        list.append(option);
      }
      list.scrollTop = 0;
    };
    search.addEventListener("input", renderRows);
    renderRows();
    position();
  } catch (error) {
    list.textContent = `加载风格失败：${error.message || error}`;
    position();
  }
}

function makeStyleButton(node, kind) {
  const button = makeButton("", "subtle h3-v116-style-button");
  button.dataset.styleKind = kind;
  button.onclick = () => openStyleMenu(node, button, kind);
  const buttons = (node.__v116StyleButtons ||= new Set());
  buttons.add(button);
  if (buttons.size > 24) {
    for (const stale of [...buttons].slice(0, -4)) if (!stale.isConnected) buttons.delete(stale);
  }
  refreshStyleButtons(node);
  loadStyleCatalog().then((catalog) => refreshStyleButtons(node, catalog)).catch(() => {});
  return button;
}

function batchReferenceOptions(draft, mode) {
  const limit = LIMITS[mode];
  if (!limit?.total) return [];
  const types = mode === MODES.REF2VA ? ["image", "audio", "video"] : ["image"];
  return types.flatMap((type) => draft.assets[type].slice(0, limit[type]).map((asset, index) => ({
    token: `@${LABELS[type]}${index + 1}`,
    filename: asset.filename,
    type,
    previewUrl: assetUrl(asset),
  })));
}

function batchReferenceContext(draft, mode) {
  const options = batchReferenceOptions(draft, mode);
  return options.length ? options.map((item) => `${item.token}：${item.filename}`).join("\n") : "无素材引用";
}

function batchImageReferences(draft, mode) {
  const limit = LIMITS[mode];
  if (!limit?.image) return [];
  return draft.assets.image.slice(0, limit.image).map((asset, index) => ({
    tag: `<Picture ${index + 1}>`,
    filename: asset.filename,
    subfolder: asset.subfolder || "",
    type: "input",
  }));
}

function cloneBatchAssets(assets) {
  return Object.fromEntries(Object.keys(LABELS).map((type) => [
    type,
    assets[type].map((asset) => ({ ...asset, id: uid(), media_type: type })),
  ]));
}

function batchDraftState(node) {
  node.properties ||= {};
  const saved = node.properties[BATCH_DRAFT_PROP];
  const value = saved && typeof saved === "object" ? saved : {};
  value.count = Math.max(1, Math.min(MAX_SEGMENTS, Math.trunc(Number(value.count) || 5)));
  value.seconds = Math.max(1, Math.min(30, Number(value.seconds) || Number(state(node).segment.seconds) || 5));
  value.idea = String(value.idea || "");
  value.auto = Boolean(value.auto);
  value.assets = value.assets && typeof value.assets === "object" ? value.assets : {};
  for (const type of Object.keys(LABELS)) {
    value.assets[type] = (Array.isArray(value.assets[type]) ? value.assets[type] : [])
      .map((asset) => normalAsset(asset, type)).filter(Boolean);
  }
  node.properties[BATCH_DRAFT_PROP] = value;
  return value;
}

function openBatchAiDialog(node) {
  document.querySelector(".h3-v116-batch-overlay")?.remove();
  captureEditor(node);
  const mode = currentMode(node);
  const limit = LIMITS[mode];
  const savedDraft = batchDraftState(node);
  const draft = {
    assets: cloneBatchAssets(savedDraft.assets),
    count: savedDraft.count,
    seconds: savedDraft.seconds,
    idea: savedDraft.idea,
    auto: Boolean(savedDraft.auto),
    jobId: null,
    running: false,
  };
  const overlay = document.createElement("div");
  overlay.className = "h3-v116-batch-overlay";
  const dialog = document.createElement("section");
  dialog.className = "h3-v116-batch-dialog";
  dialog.setAttribute("role", "dialog");
  dialog.setAttribute("aria-modal", "true");
  dialog.setAttribute("aria-label", "AI生成全部片段");
  const header = document.createElement("header");
  const heading = document.createElement("div");
  const title = document.createElement("strong");
  title.textContent = "AI生成全部片段";
  const subtitle = document.createElement("small");
  subtitle.textContent = "整批生成成功后，才会一次性覆盖写入主界面";
  heading.append(title, subtitle);
  const close = document.createElement("button");
  close.type = "button";
  close.className = "h3-v116-batch-close";
  close.textContent = "×";
  close.title = "关闭";
  close.setAttribute("aria-label", "关闭AI生成全部片段界面");
  header.append(heading, close);

  const config = document.createElement("div");
  config.className = "h3-v116-batch-config";
  const makeNumber = (labelText, value, min, max) => {
    const label = document.createElement("label");
    label.textContent = labelText;
    const input = document.createElement("input");
    input.type = "number";
    input.value = String(value);
    input.min = String(min);
    input.max = String(max);
    input.step = "1";
    label.append(input);
    return { label, input };
  };
  const countField = makeNumber("片段数量（1–128）", draft.count, 1, MAX_SEGMENTS);
  const durationField = makeNumber("统一片段时长（秒）", draft.seconds, 1, 30);
  const autoField = document.createElement("label");
  autoField.style.display = "flex";
  autoField.style.alignItems = "center";
  autoField.style.gap = "8px";
  const autoBox = document.createElement("input");
  autoBox.type = "checkbox";
  autoBox.checked = draft.auto;
  autoBox.style.width = "16px";
  autoBox.style.minWidth = "16px";
  autoBox.style.margin = "0";
  const autoText = document.createElement("span");
  autoText.textContent = "AI 自动分镜（段数由剧情决定）";
  autoField.append(autoBox, autoText);
  const syncAutoField = () => {
    countField.input.disabled = autoBox.checked || draft.running;
    countField.label.style.opacity = autoBox.checked ? "0.5" : "";
    countField.input.title = autoBox.checked ? "自动模式下这里是最多段数上限，实际段数由 AI 规划" : "";
    countField.label.firstChild.textContent = autoBox.checked ? "最多段数（自动模式）" : "片段数量（1–128）";
    autoField.style.opacity = draft.running ? "0.5" : "";
    autoBox.disabled = draft.running;
  };
  autoBox.onchange = () => {
    draft.auto = autoBox.checked;
    syncAutoField();
    persistBatchDraft();
  };
  config.append(countField.label, durationField.label, autoField);
  syncAutoField();

  const ideaWrap = document.createElement("div");
  ideaWrap.className = "h3-v116-batch-idea-wrap";
  const ideaLabel = document.createElement("label");
  ideaLabel.textContent = "提示词输入";
  const idea = document.createElement("div");
  idea.className = "h3-v116-batch-idea";
  idea.contentEditable = "true";
  idea.spellcheck = false;
  idea.setAttribute("role", "textbox");
  idea.setAttribute("aria-multiline", "true");
  idea.dataset.placeholder = "描述整组片段的故事、画面、动作、镜头和声音；输入 @ 可引用下方素材。";
  const mentionMenu = document.createElement("div");
  mentionMenu.className = "h3-v116-mention-menu h3-v116-batch-mention-menu";
  mentionMenu.hidden = true;
  mentionMenu.setAttribute("role", "listbox");
  ideaWrap.append(ideaLabel, idea, mentionMenu);

  const persistBatchDraft = () => {
    draft.count = Math.max(1, Math.min(MAX_SEGMENTS, Math.trunc(Number(countField.input.value) || 1)));
    draft.seconds = Math.max(1, Math.min(30, Number(durationField.input.value) || 5));
    draft.idea = promptEditorText(idea);
    node.properties[BATCH_DRAFT_PROP] = {
      count: draft.count,
      seconds: draft.seconds,
      idea: draft.idea,
      auto: Boolean(draft.auto),
      assets: cloneBatchAssets(draft.assets),
    };
    markChanged(node);
  };
  countField.input.addEventListener("change", persistBatchDraft);
  durationField.input.addEventListener("change", persistBatchDraft);

  const mediaTitle = document.createElement("div");
  mediaTitle.className = "h3-v116-batch-section-title";
  mediaTitle.textContent = `共享素材 · ${mode.toUpperCase()}（成功后复制到每个片段）`;
  const media = document.createElement("div");
  media.className = "h3-v116-batch-media";

  const statusLine = document.createElement("div");
  statusLine.className = "h3-v116-batch-status";
  statusLine.setAttribute("aria-live", "polite");
  const setBatchStatus = (message, kind = "") => {
    statusLine.textContent = message || "";
    statusLine.dataset.kind = kind;
  };

  let mentionIndex = 0;
  let ideaCaretRange = null;
  const rememberIdeaCaret = () => {
    const selection = window.getSelection();
    if (!selection?.rangeCount || !selection.isCollapsed) return;
    const range = selection.getRangeAt(0);
    if (idea.contains(range.startContainer) || range.startContainer === idea) ideaCaretRange = range.cloneRange();
  };
  const restoreBatchIdea = () => {
    const options = new Map(batchReferenceOptions(draft, mode).map((option) => [option.token, option]));
    const text = String(draft.idea || "");
    const pattern = /@(图片|视频|音频)\d+/gu;
    let cursor = 0;
    idea.replaceChildren();
    for (const match of text.matchAll(pattern)) {
      if (match.index > cursor) idea.append(document.createTextNode(text.slice(cursor, match.index)));
      const option = options.get(match[0]);
      idea.append(option ? makeMentionChip(option) : document.createTextNode(match[0]));
      cursor = match.index + match[0].length;
    }
    if (cursor < text.length) idea.append(document.createTextNode(text.slice(cursor)));
    ideaCaretRange = null;
  };
  const closeMention = () => {
    mentionMenu.hidden = true;
    mentionMenu.replaceChildren();
  };
  const updateBatchMentionMenu = () => {
    const found = mentionRange(idea);
    if (!found) { closeMention(); return; }
    const options = batchReferenceOptions(draft, mode).filter((item) => item.token.slice(1).toLowerCase().includes(found.query));
    if (!options.length) { closeMention(); return; }
    mentionIndex = Math.min(mentionIndex, options.length - 1);
    mentionMenu.replaceChildren();
    const menuTitle = document.createElement("div");
    menuTitle.className = "h3-v116-mention-title";
    menuTitle.textContent = "引用共享素材";
    mentionMenu.append(menuTitle);
    options.forEach((option, index) => {
      const button = document.createElement("button");
      button.type = "button";
      button.className = `h3-v116-mention-option${index === mentionIndex ? " active" : ""}`;
      const text = document.createElement("span");
      const main = document.createElement("strong");
      const detail = document.createElement("small");
      main.textContent = option.token.slice(1);
      detail.textContent = option.filename;
      text.append(main, detail);
      button.append(mentionThumb(option, true), text);
      button.onmousedown = (event) => event.preventDefault();
      button.onclick = () => {
        const range = found.range;
        const chip = makeMentionChip(option);
        const caret = document.createTextNode("\u200B");
        range.deleteContents();
        const fragment = document.createDocumentFragment();
        fragment.append(chip, caret);
        range.insertNode(fragment);
        const selection = window.getSelection();
        const next = document.createRange();
        next.setStart(caret, 1);
        next.collapse(true);
        selection.removeAllRanges();
        selection.addRange(next);
        ideaCaretRange = next.cloneRange();
        idea.dispatchEvent(new Event("input", { bubbles: true }));
        idea.focus();
        closeMention();
      };
      mentionMenu.append(button);
    });
    mentionMenu.hidden = false;
  };
  idea.addEventListener("input", () => { rememberIdeaCaret(); persistBatchDraft(); updateBatchMentionMenu(); });
  idea.addEventListener("click", () => { rememberIdeaCaret(); updateBatchMentionMenu(); });
  idea.addEventListener("keyup", rememberIdeaCaret);
  idea.addEventListener("focus", rememberIdeaCaret);
  idea.addEventListener("keydown", (event) => {
    if (deleteAdjacentMentionChip(node, event, idea, () => closeMention())) return;
    if (mentionMenu.hidden) return;
    const options = [...mentionMenu.querySelectorAll("button")];
    if (event.key === "Escape") { event.preventDefault(); closeMention(); return; }
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      mentionIndex = (mentionIndex + (event.key === "ArrowDown" ? 1 : -1) + options.length) % options.length;
      updateBatchMentionMenu();
    } else if ((event.key === "Enter" || event.key === "Tab") && options.length) {
      event.preventDefault();
      options[mentionIndex]?.click();
    }
  });
  idea.addEventListener("paste", (event) => {
    event.preventDefault();
    document.execCommand("insertText", false, event.clipboardData?.getData("text/plain") || "");
  });

  const insertBatchReference = (option) => {
    if (!option) return;
    const selection = window.getSelection();
    let range = ideaCaretRange?.cloneRange?.() || null;
    if (!range || (!idea.contains(range.startContainer) && range.startContainer !== idea)) {
      range = document.createRange();
      range.selectNodeContents(idea);
      range.collapse(false);
    }
    const chip = makeMentionChip(option);
    const caret = document.createTextNode("\u200B");
    range.deleteContents();
    const fragment = document.createDocumentFragment();
    fragment.append(chip, caret);
    range.insertNode(fragment);
    const next = document.createRange();
    next.setStart(caret, 1);
    next.collapse(true);
    selection.removeAllRanges();
    selection.addRange(next);
    ideaCaretRange = next.cloneRange();
    idea.dispatchEvent(new Event("input", { bubbles: true }));
    idea.focus();
  };

  const chooseBatchFiles = (type) => {
    const input = document.createElement("input");
    input.type = "file";
    input.multiple = true;
    input.accept = ACCEPT[type];
    input.onchange = async () => {
      const files = Array.from(input.files || []);
      if (!files.length) return;
      let added = 0;
      setBatchStatus(`正在上传${LABELS[type]}…`, "loading");
      try {
        for (const file of files) {
          const used = Object.values(draft.assets).reduce((sum, items) => sum + items.length, 0);
          if (draft.assets[type].length >= limit[type] || used >= limit.total) break;
          const asset = await uploadOne(file);
          asset.media_type = type;
          draft.assets[type].push(asset);
          added += 1;
          persistBatchDraft();
          renderBatchMedia();
        }
        setBatchStatus(`已添加 ${added} 个${LABELS[type]}素材`, "success");
      } catch (error) {
        setBatchStatus(`上传失败：${error.message || error}`, "error");
      }
    };
    input.click();
  };

  const clearBatchDropPreview = () => {
    for (const element of dialog.querySelectorAll(`.${DROP_PREVIEW_CLASSES.join(",.")}`)) {
      element.classList.remove(...DROP_PREVIEW_CLASSES);
    }
    draft.dropTarget = null;
  };
  const previewBatchDropZone = (zone) => {
    if (draft.dropTarget === zone) return;
    clearBatchDropPreview();
    draft.dropTarget = zone;
    zone.classList.add("drop-zone-active");
    const left = zone.previousElementSibling;
    const right = zone.nextElementSibling;
    left?.classList?.add("drop-neighbor");
    right?.classList?.add("drop-neighbor");
    shiftForGap(left, "drop-shift-left");
    shiftForGap(right, "drop-shift-right");
  };
  const reorderBatchAsset = (type, sourceId, beforeId) => {
    const items = draft.assets[type];
    const sourceIndex = items.findIndex((item) => item.id === sourceId);
    if (sourceIndex < 0) return;
    const [moved] = items.splice(sourceIndex, 1);
    const targetIndex = beforeId ? items.findIndex((item) => item.id === beforeId) : items.length;
    items.splice(targetIndex < 0 ? items.length : targetIndex, 0, moved);
    persistBatchDraft();
    renderBatchMedia();
    restoreBatchIdea();
  };
  const batchDropZone = (type, beforeId = null) => {
    const zone = document.createElement("span");
    zone.className = "h3-v116-drop-zone";
    zone.dataset.beforeAssetId = beforeId || "";
    zone.setAttribute("aria-hidden", "true");
    zone.addEventListener("dragover", (event) => {
      if (draft.dragging?.type !== type) return;
      event.preventDefault();
      event.stopPropagation();
      event.dataTransfer.dropEffect = "move";
      previewBatchDropZone(zone);
    });
    zone.addEventListener("drop", (event) => {
      if (draft.dragging?.type !== type) return;
      event.preventDefault();
      event.stopPropagation();
      const sourceId = draft.dragging.id;
      clearBatchDropPreview();
      reorderBatchAsset(type, sourceId, beforeId);
    });
    return zone;
  };

  const renderBatchMedia = () => {
    media.replaceChildren();
    if (mode === MODES.T2VA) {
      const empty = document.createElement("div");
      empty.className = "h3-v116-empty";
      empty.textContent = "文生视频模式不需要素材。";
      media.append(empty);
      return;
    }
    const types = mode === MODES.REF2VA ? ["image", "audio", "video"] : ["image"];
    for (const type of types) {
      const row = document.createElement("section");
      row.className = "h3-v116-batch-media-row";
      const rowHead = document.createElement("header");
      const label = document.createElement("strong");
      label.textContent = `${LABELS[type]} ${draft.assets[type].length}/${limit[type]}`;
      rowHead.append(label);
      const list = document.createElement("div");
      list.className = "h3-v116-batch-asset-list";
      const visibleAssets = draft.assets[type].slice(0, limit[type]);
      visibleAssets.forEach((asset, index) => {
        list.append(batchDropZone(type, asset.id));
        const card = document.createElement("div");
        card.className = "h3-v116-batch-asset h3-v116-asset";
        if (type === "image" || type === "video") {
          card.title = "双击预览和编辑";
          card.addEventListener("dblclick", (event) => {
            if (event.target.closest("button")) return;
            event.preventDefault(); event.stopPropagation();
            openMediaEditor(asset, type, updated => {
              const position = draft.assets[type].findIndex(item => item.id === asset.id);
              if (position < 0) throw new Error("素材已移除");
              draft.assets[type][position] = normalAsset(updated, type);
              persistBatchDraft(); renderBatchMedia(); restoreBatchIdea(); markChanged(node);
            }, node, {referenceVideo: type === "video"});
          });
        }
        card.draggable = visibleAssets.length > 1;
        card.addEventListener("dragstart", (event) => {
          draft.dragging = { type, id: asset.id };
          card.classList.add("dragging");
          event.dataTransfer.effectAllowed = "move";
          event.dataTransfer.setData("text/h3-v116-batch-asset", JSON.stringify(draft.dragging));
          const ghost = card.cloneNode(true);
          ghost.classList.add("h3-v116-drag-ghost");
          document.body.append(ghost);
          event.dataTransfer.setDragImage(ghost, 46, 30);
          setTimeout(() => ghost.remove(), 0);
        });
        card.addEventListener("dragend", () => {
          card.classList.remove("dragging");
          draft.dragging = null;
          clearBatchDropPreview();
        });
        let preview;
        if (type === "image") {
          preview = document.createElement("img");
          preview.src = assetUrl(asset);
          preview.alt = asset.filename;
        } else if (type === "video") {
          preview = document.createElement("video");
          preview.src = assetUrl(asset);
          preview.muted = true;
          preview.preload = "metadata";
          preview.playsInline = true;
        } else {
          preview = audioPreview(node, asset);
        }
        preview.classList.add("h3-v116-preview");
        const tag = document.createElement("button");
        tag.type = "button";
        tag.className = "h3-v116-tag";
        tag.textContent = `@${LABELS[type]}${index + 1}`;
        tag.title = "插入到提示词输入";
        tag.onpointerdown = (event) => { event.preventDefault(); event.stopPropagation(); };
        tag.onclick = () => insertBatchReference(batchReferenceOptions(draft, mode).find((item) => item.token === tag.textContent));
        const remove = document.createElement("button");
        remove.type = "button";
        remove.className = "h3-v116-batch-asset-delete";
        remove.textContent = "×";
        remove.title = `移除${LABELS[type]}素材`;
        remove.setAttribute("aria-label", remove.title);
        remove.onpointerdown = (event) => event.stopPropagation();
        remove.onclick = () => { draft.assets[type].splice(index, 1); persistBatchDraft(); renderBatchMedia(); restoreBatchIdea(); };
        card.append(preview, tag, remove);
        list.append(card);
      });
      if (visibleAssets.length) list.append(batchDropZone(type));
      const add = document.createElement("button");
      add.type = "button";
      add.className = "h3-v116-batch-add h3-v116-add-tile";
      add.textContent = "+";
      add.title = `添加${LABELS[type]}素材`;
      add.setAttribute("aria-label", add.title);
      const total = Object.values(draft.assets).reduce((sum, items) => sum + items.length, 0);
      add.disabled = draft.assets[type].length >= limit[type] || total >= limit.total;
      add.onclick = () => chooseBatchFiles(type);
      list.append(add);
      const acceptRowDrag = (event) => {
        if (draft.dragging?.type !== type) return;
        const zone = closestDropZone(list, event.clientX);
        if (!zone) return;
        event.preventDefault();
        event.dataTransfer.dropEffect = "move";
        previewBatchDropZone(zone);
      };
      list.addEventListener("dragenter", acceptRowDrag, true);
      list.addEventListener("dragover", acceptRowDrag, true);
      list.addEventListener("drop", (event) => {
        if (draft.dragging?.type !== type) return;
        const zone = closestDropZone(list, event.clientX);
        if (!zone) return;
        event.preventDefault();
        const sourceId = draft.dragging.id;
        clearBatchDropPreview();
        reorderBatchAsset(type, sourceId, zone.dataset.beforeAssetId || null);
      });
      list.addEventListener("dragleave", (event) => {
        const rect = list.getBoundingClientRect();
        const outside = event.clientX < rect.left || event.clientX > rect.right || event.clientY < rect.top || event.clientY > rect.bottom;
        if (outside) clearBatchDropPreview();
      });
      row.append(rowHead, list);
      media.append(row);
    }
  };

  const controls = document.createElement("div");
  controls.className = "h3-v116-batch-controls";
  const settings = makeButton("API 设置", "subtle");
  settings.onclick = () => openAiApiSettings(node);
  const directorStyle = makeStyleButton(node, "director");
  const visualStyle = makeStyleButton(node, "visual");
  const language = makeButton(node.properties[AI_LANGUAGE_PROP] === "en" ? "English" : "中文", "subtle");
  const refreshLanguage = () => {
    language.textContent = node.properties[AI_LANGUAGE_PROP] === "en" ? "English" : "中文";
    language.dataset.language = node.properties[AI_LANGUAGE_PROP] === "en" ? "en" : "zh";
  };
  language.onclick = () => {
    node.properties[AI_LANGUAGE_PROP] = node.properties[AI_LANGUAGE_PROP] === "en" ? "zh" : "en";
    refreshLanguage();
    markChanged(node);
  };
  const reasoning = makeButton("", "subtle");
  const refreshReasoning = () => {
    const enabled = Boolean(node.properties[AI_REASONING_PROP]);
    reasoning.textContent = enabled ? "思考：开" : "思考：关";
    reasoning.dataset.enabled = enabled ? "true" : "false";
    reasoning.setAttribute("aria-pressed", enabled ? "true" : "false");
  };
  reasoning.onclick = () => {
    node.properties[AI_REASONING_PROP] = !Boolean(node.properties[AI_REASONING_PROP]);
    refreshReasoning();
    markChanged(node);
  };
  refreshLanguage();
  refreshReasoning();
  const generate = makeButton("AI生成并写入全部片段", "generate");
  const stop = makeButton("终止生成", "danger");
  stop.disabled = true;
  const setRunning = (running) => {
    draft.running = running;
    generate.disabled = running;
    stop.disabled = !running;
    close.disabled = running;
    syncAutoField();
    durationField.input.disabled = running;
    settings.disabled = running;
    directorStyle.disabled = running;
    visualStyle.disabled = running;
    language.disabled = running;
    reasoning.disabled = running;
    idea.contentEditable = running ? "false" : "true";
    for (const button of media.querySelectorAll(".h3-v116-batch-add,.h3-v116-batch-asset-delete")) button.disabled = running;
  };
  generate.onclick = async () => {
    const autoMode = autoBox.checked;
    const segmentCount = Math.max(1, Math.min(MAX_SEGMENTS, Math.trunc(Number(countField.input.value) || 1)));
    const seconds = Math.max(1, Math.min(30, Number(durationField.input.value) || 5));
    countField.input.value = String(segmentCount);
    durationField.input.value = String(seconds);
    const ideaText = promptEditorText(idea).trim();
    if (!ideaText) { setBatchStatus("请先输入整组片段的视频想法", "error"); idea.focus(); return; }
    persistBatchDraft();
    const generationAssets = cloneBatchAssets(draft.assets);
    setRunning(true);
    setBatchStatus(
      autoMode ? "正在分析剧情并规划分镜…" : `正在生成 ${segmentCount} 个片段，请保持此界面打开…`,
      "loading",
    );
    try {
      const response = await fetch(autoMode ? STORYBOARD_BATCH_ENDPOINT : STORYBOARD_JOBS_ENDPOINT, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          idea: ideaText,
          segment_count: autoMode ? 1 : segmentCount,
          max_segments: segmentCount,
          target_chars: autoMode ? BATCH_TARGET_CHARS : 0,
          mode,
          image_references: batchImageReferences({ assets: generationAssets }, mode),
          reference_context: batchReferenceContext({ assets: generationAssets }, mode),
          duration_seconds: seconds,
          enable_reasoning: Boolean(node.properties[AI_REASONING_PROP]),
          max_output_tokens: AI_MAX_OUTPUT_TOKENS,
          output_language: node.properties[AI_LANGUAGE_PROP] === "en" ? "en" : "zh",
          ...(node.properties?.[DIRECTOR_STYLE_PROP] && node.properties[DIRECTOR_STYLE_PROP] !== "none" ? { director_style_id: node.properties[DIRECTOR_STYLE_PROP] } : {}),
          ...(node.properties?.[VISUAL_STYLE_PROP] && node.properties[VISUAL_STYLE_PROP] !== "none" ? { visual_style_id: node.properties[VISUAL_STYLE_PROP] } : {}),
          self_contained_segments: true,
        }),
      });
      const created = await response.json().catch(() => ({}));
      if (!response.ok || !created.ok || !created.job_id) throw new Error(created.error || `HTTP ${response.status}`);
      draft.jobId = created.job_id;
      let result;
      let plannedTotal = 0;
      let planSummary = "";
      for (;;) {
        const polled = await fetch(`${STORYBOARD_JOBS_ENDPOINT}/${encodeURIComponent(draft.jobId)}`, { cache: "no-store" });
        const data = await polled.json().catch(() => ({}));
        if (!polled.ok || !data.ok) throw new Error(data.error || `HTTP ${polled.status}`);
        if (autoMode) {
          const total = Number(data.total) || (Array.isArray(data.plan?.segments) ? data.plan.segments.length : 0);
          if (total) plannedTotal = total;
          if (!planSummary && data.plan) {
            const motif = String(data.plan.visual_motif || "").trim();
            const shots = (data.plan.segments || [])
              .map((seg) => `段${seg.index}:${seg.shot_size || "?"}／${String(seg.camera_move || "固定").slice(0, 12)}`)
              .join("  ");
            planSummary = [motif ? `视觉母题「${motif}」` : "", shots].filter(Boolean).join("；");
          }
          const done = Math.max(0, (Number(data.current) || 0) - 1);
          const ratio = typeof data.progress === "number" ? Math.round(data.progress * 100) : 0;
          const label = String(data.stage || "正在生成…");
          setBatchStatus(
            [
              plannedTotal ? `${label}（已完成 ${done}/${plannedTotal}，约 ${ratio}%）` : label,
              planSummary,
            ].filter(Boolean).join("　"),
            "loading",
          );
        } else {
          setBatchStatus(String(data.stage || `正在生成 ${segmentCount} 个片段…`).replaceAll("分镜", "片段"), "loading");
        }
        if (data.status === "completed") { result = data.result; break; }
        if (data.status === "cancelled") { const error = new Error("生成已终止"); error.cancelled = true; throw error; }
        if (data.status === "failed") throw new Error(data.error || "全部片段生成失败");
        await new Promise((resolve) => setTimeout(resolve, 1500));
      }
      const globalText = String(result?.global || "").trim();
      const generated = Array.isArray(result?.segments) ? result.segments.map((item) => String(item || "").trim()) : [];
      if (!generated.length || generated.some((item) => !item)) {
        throw new Error(`模型返回了 ${generated.filter(Boolean).length} 个有效片段，主界面未改动`);
      }
      if (!autoMode && generated.length !== segmentCount) {
        throw new Error(`返回了 ${generated.length} 个有效片段，但要求 ${segmentCount} 个，主界面未改动`);
      }
      const nextSegments = generated.map((segmentText) => {
        const segment = freshSegment([globalText ? `全局提示词：\n${globalText}` : "", segmentText].filter(Boolean).join("\n\n"), seconds);
        segment.assets = cloneBatchAssets(generationAssets);
        return segment;
      });
      node.properties[SEGMENTS_PROP] = nextSegments;
      node.properties[ACTIVE_PROP] = 0;
      clearAppliedMv(node);
      render(node);
      markChanged(node);
      const producedCount = nextSegments.length;
      const planWarnings = autoMode && result?.plan && Array.isArray(result.plan.warnings) ? result.plan.warnings : [];
      status(node, `AI 已生成并写入 ${producedCount} 个片段`, "success");
      setBatchStatus(
        [
          autoMode
            ? `AI 已规划 ${producedCount} 段并写入：每段约 ${BATCH_TARGET_CHARS} 字、统一 ${seconds} 秒、共享素材已复制到每段。`
            : `所有元素已写入主界面：${producedCount} 个片段、统一 ${seconds} 秒、共享素材已复制到每个片段。`,
          planWarnings.length ? `⚠ 分镜提示：${planWarnings.slice(0, 2).join("；")}` : "",
        ].filter(Boolean).join("　"),
        "success",
      );
      generate.textContent = "重新生成并覆盖主界面";
    } catch (error) {
      setBatchStatus(error?.cancelled ? "生成已终止，主界面未改动" : `生成失败：${error.message || error}；主界面未改动`, error?.cancelled ? "" : "error");
    } finally {
      draft.jobId = null;
      setRunning(false);
      renderBatchMedia();
    }
  };
  stop.onclick = async () => {
    if (!draft.jobId) return;
    stop.disabled = true;
    setBatchStatus("正在终止生成…", "loading");
    try {
      const response = await fetch(`${STORYBOARD_JOBS_ENDPOINT}/${encodeURIComponent(draft.jobId)}`, { method: "DELETE" });
      const data = await response.json().catch(() => ({}));
      if (!response.ok || !data.ok) throw new Error(data.error || `HTTP ${response.status}`);
    } catch (error) {
      setBatchStatus(`终止失败：${error.message || error}`, "error");
      stop.disabled = false;
    }
  };
  controls.append(settings, language, reasoning, directorStyle, visualStyle, generate, stop);
  const footer = document.createElement("footer");
  const done = makeButton("关闭", "subtle");
  const dismiss = () => {
    if (draft.running) return;
    persistBatchDraft();
    stopAudioPreview(node);
    overlay.remove();
  };
  close.onclick = dismiss;
  done.onclick = dismiss;
  footer.append(done);
  closeOnOutsideClick(overlay, dismiss);
  overlay.addEventListener("keydown", (event) => { if (event.key === "Escape") dismiss(); });
  dialog.append(header, config, ideaWrap, mediaTitle, media, controls, statusLine, footer);
  isolateTextEditingFromCanvas(dialog);
  overlay.append(dialog);
  document.body.append(overlay);
  restoreBatchIdea();
  renderBatchMedia();
  idea.focus();
}

function setup(node) {
  if (node.__h3V116Panel || typeof document === "undefined" || typeof node.addDOMWidget !== "function") return;
  node.title = "MiniMax H3 Easy v1.16";
  localizeNode(node);
  hideNativeWidget(widget(node, "prompt"));
  hideNativeWidget(widget(node, "seconds"));
  hideNativeWidget(widget(node, "media_manifest"));
  hideNativeWidget(widget(node, "second_pass_enabled"));
  for (const name of [...PARAMETER_WIDGETS, "keyframe_role"]) hideNativeWidget(widget(node, name));
  const panel = document.createElement("section");
  panel.className = "h3-v116-panel";
  isolateTextEditingFromCanvas(panel);
  panel.addEventListener("pointerdown", (event) => {
    event.stopPropagation();
    if (node.__h3V116MentionMenu && event.target !== node.__h3V116Prompt && !node.__h3V116MentionMenu.contains(event.target)) {
      closeMentionMenu(node);
    }
    if (node.__h3V116AiMentionMenu && event.target !== node.__h3V116AiIdea && !node.__h3V116AiMentionMenu.contains(event.target)) {
      closeAiMentionMenu(node);
    }
  });

  const parameterPanel = createParameterPanel(node);

  const overview = buildSegmentOverview(node);
  const segmentActions = document.createElement("div");
  segmentActions.className = "h3-v116-actions";
  const add = makeButton("＋ 添加片段");
  const copy = makeButton("复制片段");
  const clearSegments = makeButton("清空所有片段", "danger");
  const copyPreviousAssets = makeButton("复制前片段素材", "accent");
  const templates = makeButton("提示词模板");
  templates.onclick = () => {
    node.__h3V116TemplatesClose?.();
    node.__h3V116TemplatesClose = openPromptTemplates((text, scope) => {
      captureEditor(node);
      const current = state(node);
      const targets = scope === "all" ? current.segments : [current.segment];
      for (const segment of targets) segment.prompt = segment.prompt ? `${segment.prompt}\n\n${text}` : text;
      render(node); markChanged(node);
      status(node, `模板已追加到 ${targets.length} 个片段，原提示词保留`, "success");
      return targets.length;
    });
  };
  const replayQueue = buildReplayQueueV116(node, archiveId => openHistory(archiveId));
  const historySelection = new Map();
  const history = makeButton("生成历史");
  const openHistory = (archiveId) => {
    node.__h3V116HistoryClose?.();
    node.__h3V116HistoryClose = openGenerationHistory((entries) => {
      if (node.__v116QueueBusy) throw new Error("请等本次视频生成完成后再导出到新片段");
      captureEditor(node);
      const current = state(node);
      if (current.segments.length + entries.length > MAX_SEGMENTS) {
        throw new Error(`主界面最多支持 ${MAX_SEGMENTS} 个片段，目前还可添加 ${MAX_SEGMENTS - current.segments.length} 个；请减少勾选数量`);
      }
      const added = entries.map((entry) => freshSegment(entry.prompt, entry.seconds));
      const firstAdded = current.segments.length;
      node.properties[SEGMENTS_PROP] = [...current.segments, ...added];
      node.properties[ACTIVE_PROP] = firstAdded;
      render(node);
      markChanged(node);
      status(node, `已从生成历史追加 ${added.length} 个新片段`, "success");
    }, entries => replayQueue.add(entries), historySelection, archiveId);
  };
  history.onclick = () => openHistory();
  add.onclick = () => {
    captureEditor(node);
    const current = state(node);
    if (current.segments.length >= MAX_SEGMENTS) { status(node, `最多支持${MAX_SEGMENTS}个片段`, "error"); return; }
    current.segments.push(freshSegment("", current.segment.seconds));
    node.properties[ACTIVE_PROP] = current.segments.length - 1;
    render(node);
    markChanged(node);
  };
  copy.onclick = () => {
    captureEditor(node);
    const current = state(node);
    if (current.segments.length >= MAX_SEGMENTS) { status(node, `最多支持${MAX_SEGMENTS}个片段`, "error"); return; }
    const clone = cloneWorkflowData(current.segment);
    clone.id = uid();
    Object.values(clone.assets).flat().forEach((asset) => { asset.id = uid(); });
    current.segments.splice(current.active + 1, 0, clone);
    node.properties[ACTIVE_PROP] = current.active + 1;
    render(node);
    markChanged(node);
  };
  clearSegments.onclick = () => {
    captureEditor(node);
    if (!window.confirm("确定清空所有片段？全部提示词、时长设置和素材引用都会被清除，素材文件本身不会从磁盘删除。")) return;
    node.properties[SEGMENTS_PROP] = [freshSegment()];
    node.properties[ACTIVE_PROP] = 0;
    clearAppliedMv(node);
    render(node);
    markChanged(node);
  };
  copyPreviousAssets.onclick = () => {
    captureEditor(node);
    const current = state(node);
    if (current.active <= 0) { status(node, "当前是第一个片段，没有前片段素材", "error"); return; }
    const previous = current.segments[current.active - 1];
    const types = currentMode(node) === MODES.REF2VA ? ["image", "video", "audio"] : ["image"];
    for (const type of types) current.segment.assets[type] = previous.assets[type].map((asset) => ({ ...asset, id: uid() }));
    render(node);
    status(node, "已复制前片段素材", "success");
    markChanged(node);
  };

  if (!["zh", "en"].includes(node.properties[AI_LANGUAGE_PROP])) node.properties[AI_LANGUAGE_PROP] = "zh";
  if (!node.properties[DIRECTOR_STYLE_PROP]) node.properties[DIRECTOR_STYLE_PROP] = "none";
  if (!node.properties[VISUAL_STYLE_PROP]) node.properties[VISUAL_STYLE_PROP] = "none";
  const aiPanel = document.createElement("section");
  aiPanel.className = "h3-v116-ai-panel";
  const aiHeader = document.createElement("header");
  const aiTitle = document.createElement("strong");
  aiTitle.textContent = "AI 输入 · 当前片段";
  const aiCollapse = document.createElement("button");
  aiCollapse.type = "button";
  aiCollapse.className = "h3-v116-ai-collapse";
  aiHeader.append(aiTitle, aiCollapse);
  const aiBody = document.createElement("div");
  aiBody.className = "h3-v116-ai-body";
  const aiIdea = document.createElement("div");
  aiIdea.className = "h3-v116-ai-idea";
  aiIdea.contentEditable = "true";
  aiIdea.spellcheck = false;
  aiIdea.setAttribute("role", "textbox");
  aiIdea.setAttribute("aria-multiline", "true");
  aiIdea.setAttribute("aria-label", "当前片段 AI 输入");
  aiIdea.dataset.placeholder = "描述当前片段想要生成的画面、动作、镜头和声音；输入 @ 可引用当前片段素材。";
  const aiMentionMenu = document.createElement("div");
  aiMentionMenu.className = "h3-v116-mention-menu h3-v116-ai-mention-menu";
  aiMentionMenu.hidden = true;
  aiMentionMenu.setAttribute("role", "listbox");
  aiIdea.addEventListener("beforeinput", (event) => {
    if (event.inputType === "insertText" && event.data === "@") setTimeout(() => updateAiMentionMenu(node), 0);
  });
  aiIdea.addEventListener("input", () => {
    syncAiIdea(node);
    rememberAiCaret(node);
    updateAiMentionMenu(node);
  });
  aiIdea.addEventListener("click", () => { rememberAiCaret(node); updateAiMentionMenu(node); });
  aiIdea.addEventListener("keyup", () => rememberAiCaret(node));
  aiIdea.addEventListener("focus", () => rememberAiCaret(node));
  aiIdea.addEventListener("keydown", (event) => {
    if (deleteAdjacentMentionChip(node, event, aiIdea, closeAiMentionMenu)) return;
    if (aiMentionMenu.hidden) return;
    const options = [...aiMentionMenu.querySelectorAll("button")];
    if (event.key === "Escape") { event.preventDefault(); closeAiMentionMenu(node); return; }
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      const delta = event.key === "ArrowDown" ? 1 : -1;
      node.__h3V116AiMentionIndex = (node.__h3V116AiMentionIndex + delta + options.length) % options.length;
      updateAiMentionMenu(node);
      return;
    }
    if ((event.key === "Enter" || event.key === "Tab") && options.length) {
      event.preventDefault();
      options[node.__h3V116AiMentionIndex || 0]?.click();
    }
  });
  aiIdea.addEventListener("blur", () => scheduleAiMentionClose(node));
  aiIdea.addEventListener("paste", (event) => {
    event.preventDefault();
    document.execCommand("insertText", false, event.clipboardData?.getData("text/plain") || "");
  });
  const aiActions = document.createElement("div");
  aiActions.className = "h3-v116-ai-actions";
  const aiSettings = makeButton("API 设置", "subtle");
  aiSettings.onclick = () => openAiApiSettings(node);
  const aiDirectorStyle = makeStyleButton(node, "director");
  const aiVisualStyle = makeStyleButton(node, "visual");
  const aiLanguage = makeButton("中文", "subtle");
  const refreshAiLanguage = () => {
    const language = node.properties[AI_LANGUAGE_PROP] === "en" ? "en" : "zh";
    aiLanguage.textContent = language === "zh" ? "中文" : "English";
    aiLanguage.dataset.language = language;
    aiLanguage.title = language === "zh" ? "生成中文描述；点击切换为英文" : "生成英文描述；点击切换为中文";
  };
  aiLanguage.onclick = () => {
    node.properties[AI_LANGUAGE_PROP] = node.properties[AI_LANGUAGE_PROP] === "en" ? "zh" : "en";
    refreshAiLanguage();
    markChanged(node);
  };
  refreshAiLanguage();
  const aiReasoning = makeButton("思考：关", "subtle");
  const refreshAiReasoning = () => {
    const enabled = Boolean(node.properties[AI_REASONING_PROP]);
    aiReasoning.textContent = enabled ? "思考：开" : "思考：关";
    aiReasoning.dataset.enabled = enabled ? "true" : "false";
    aiReasoning.setAttribute("aria-pressed", enabled ? "true" : "false");
  };
  aiReasoning.onclick = () => {
    node.properties[AI_REASONING_PROP] = !Boolean(node.properties[AI_REASONING_PROP]);
    refreshAiReasoning();
    aiStatus(node, node.properties[AI_REASONING_PROP] ? "思考模式已开启" : "思考模式已关闭", "success");
    markChanged(node);
  };
  refreshAiReasoning();
  const aiGenerate = makeButton("生成当前片段提示词", "generate");
  aiGenerate.onclick = () => generateCurrentAiPrompt(node);
  const aiGenerateAll = makeButton("AI生成全部片段", "generate-all");
  aiGenerateAll.onclick = () => openBatchAiDialog(node);
  const aiStop = makeButton("终止生成", "danger");
  aiStop.disabled = true;
  aiStop.onclick = async () => {
    try { await cancelCurrentAiPrompt(node); }
    catch (error) { aiStatus(node, `终止失败：${error.message || error}`, "error"); }
  };
  aiActions.append(aiSettings, aiLanguage, aiReasoning, aiDirectorStyle, aiVisualStyle, aiGenerate, aiGenerateAll, aiStop);
  const aiStatusLine = document.createElement("div");
  aiStatusLine.className = "h3-v116-ai-status";
  aiStatusLine.setAttribute("aria-live", "polite");
  aiBody.append(aiIdea, aiMentionMenu, aiActions, aiStatusLine);
  aiPanel.append(aiHeader, aiBody);
  const refreshAiCollapsed = () => {
    const collapsed = Boolean(node.properties[AI_COLLAPSED_PROP]);
    aiPanel.classList.toggle("collapsed", collapsed);
    aiCollapse.textContent = collapsed ? "展开" : "折叠";
    aiCollapse.setAttribute("aria-expanded", collapsed ? "false" : "true");
  };
  aiCollapse.onclick = () => {
    node.properties[AI_COLLAPSED_PROP] = !Boolean(node.properties[AI_COLLAPSED_PROP]);
    refreshAiCollapsed();
    markChanged(node);
  };

  const mvPanel = buildMvPanel(node, {
    maxSegments: MAX_SEGMENTS, makeButton, uploadOne, assetUrl,
    onApply(entries) {
      captureEditor(node);
      const current = state(node);
      node.properties[SEGMENTS_PROP] = entries.map(({ prompt, seconds, continuing }, index) => {
        const segment = freshSegment(prompt, seconds);
        const previous = current.segments[index];
        const hasAssets = previous && Object.values(previous.assets).some((list) => list.some((asset) => !asset.mv_slot));
        segment.assets = cloneWorkflowData(hasAssets ? previous.assets : current.segment.assets);
        segment.continuation_mode = continuing ? "previous" : "off";
        return segment;
      });
      node.properties[ACTIVE_PROP] = 0;
    },
    onChange(generationChanged) {
      if (generationChanged) render(node);
      markChanged(node);
    },
  });

  const editRow = document.createElement("div");
  editRow.className = "h3-v116-edit-row";
  const promptWrap = document.createElement("div");
  promptWrap.className = "h3-v116-prompt-wrap";
  const promptLabel = document.createElement("label");
  promptLabel.textContent = "当前片段提示词";
  const prompt = document.createElement("div");
  prompt.id = `h3-v116-prompt-${uid()}`;
  promptLabel.htmlFor = prompt.id;
  prompt.className = "h3-v116-prompt-editor";
  prompt.contentEditable = "true";
  prompt.spellcheck = false;
  prompt.setAttribute("role", "textbox");
  prompt.setAttribute("aria-multiline", "true");
  prompt.setAttribute("aria-label", "当前片段提示词");
  prompt.dataset.placeholder = "输入 @ 可选择当前片段素材，也可以点击素材标签插入引用。";
  const mentionMenu = document.createElement("div");
  mentionMenu.className = "h3-v116-mention-menu";
  mentionMenu.hidden = true;
  mentionMenu.setAttribute("role", "listbox");
  prompt.addEventListener("input", () => {
    state(node).segment.prompt = promptEditorText(prompt);
    syncRuntimeWidgets(node);
    updateMentionMenu(node);
    rememberPromptCaret(node);
    markChanged(node);
  });
  prompt.addEventListener("click", () => { rememberPromptCaret(node); updateMentionMenu(node); });
  prompt.addEventListener("keyup", () => rememberPromptCaret(node));
  prompt.addEventListener("focus", () => rememberPromptCaret(node));
  prompt.addEventListener("keydown", (event) => {
    if (deleteAdjacentPromptLineBreak(node, prompt, event)) return;
    if (deleteAdjacentMentionChip(node, event)) return;
    if (mentionMenu.hidden) return;
    const options = [...mentionMenu.querySelectorAll("button")];
    if (event.key === "Escape") { event.preventDefault(); closeMentionMenu(node); return; }
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      const delta = event.key === "ArrowDown" ? 1 : -1;
      node.__h3V116MentionIndex = (node.__h3V116MentionIndex + delta + options.length) % options.length;
      updateMentionMenu(node);
      return;
    }
    if ((event.key === "Enter" || event.key === "Tab") && options.length) {
      event.preventDefault();
      options[node.__h3V116MentionIndex || 0]?.click();
    }
  });
  prompt.addEventListener("paste", (event) => pastePlainPrompt(node, prompt, event));
  prompt.addEventListener("blur", () => scheduleMentionClose(node));
  promptWrap.append(promptLabel, prompt, mentionMenu);
  const durationGroup = document.createElement("div");
  durationGroup.className = "h3-v116-duration";
  const durationWrap = document.createElement("label");
  durationWrap.textContent = "当前片段时长（秒）";
  const seconds = document.createElement("input");
  seconds.type = "number";
  seconds.step = "any";
  durationWrap.append(seconds);

  const frameWrap = document.createElement("label");
  frameWrap.textContent = "帧数";
  const frames = document.createElement("input");
  frames.type = "number";
  frames.min = "5";
  frames.step = "17";
  frames.title = "按 H3 的 5、22、39……向上对齐，续写上下文按所选时长模式计算";
  frameWrap.append(frames);
  durationGroup.append(durationWrap, frameWrap);

  for (const field of [seconds, frames]) {
    field.addEventListener("input", () => {
      const value = field.valueAsNumber;
      if (!Number.isFinite(value)) return;
      const fps = generationFps(node);
      const { segment } = state(node);
      if (field === seconds) {
        segment.seconds = boundedSeconds(value, fps);
        frames.value = String(alignFrames(segment.seconds * fps));
      } else {
        segment.seconds = boundedSeconds(alignFrames(value) / fps, fps);
        seconds.value = displaySeconds(segment.seconds);
      }
    });
    field.addEventListener("change", () => commitSegmentDuration(node));
    field.addEventListener("keydown", (event) => {
      if (event.key !== "Enter") return;
      event.preventDefault();
      event.stopPropagation();
      field.blur();
    });
  }
  segmentActions.append(add, copy, clearSegments, copyPreviousAssets, templates, durationGroup);
  editRow.append(promptWrap);

  const media = document.createElement("div");
  media.className = "h3-v116-media";
  const clearActions = document.createElement("div");
  clearActions.className = "h3-v116-clear-actions";
  const clearButtons = {};
  for (const type of ["image", "audio", "video"]) {
    const button = makeButton(`清空${LABELS[type]}`, "subtle");
    button.onclick = () => {
      const items = state(node).segment.assets[type];
      if (!items.length) return;
      if (!window.confirm(`确定清空当前片段的${LABELS[type]}素材？素材文件本身不会从磁盘删除。`)) return;
      state(node).segment.assets[type] = [];
      render(node);
      markChanged(node);
    };
    clearActions.append(button);
    clearButtons[type] = button;
  }
  const clearAll = makeButton("全部清空", "danger");
  clearAll.onclick = () => {
    const assets = state(node).segment.assets;
    if (!Object.values(assets).some((items) => items.length)) return;
    if (!window.confirm("确定清空当前片段的全部素材？素材文件本身不会从磁盘删除。")) return;
    state(node).segment.assets = { image: [], video: [], audio: [] };
    render(node);
    markChanged(node);
  };
  clearActions.append(clearAll);
  const queueActions = document.createElement("div");
  queueActions.className = "h3-v116-queue-actions";
  const queue = makeButton("▶ 生成当前片段", "generate");
  const queueAll = makeButton("▶ 生成全部片段", "generate-all");
  const queueRange = makeButton("▶ 生成连续自定义片段", "generate-all");
  const rangeSettingsButton = makeButton("设置", "range-settings");
  const rangeGroup = document.createElement("div");
  rangeGroup.className = "h3-v116-split-action";
  rangeGroup.append(queueRange, rangeSettingsButton);
  const resumeSecondOnly = makeButton("▶ 继续二采", "generate");
  const resumeSecondFollowing = makeButton("▶ 继续二采及后续批量", "generate-all");
  resumeSecondOnly.title = "只重跑报错片段的二采；成功后结束本批次，不提交后续片段";
  resumeSecondFollowing.title = "重跑报错片段的二采；成功后继续提交该批次后续片段";
  node.__v116ResumeOnlyButton = resumeSecondOnly;
  node.__v116ResumeFollowingButton = resumeSecondFollowing;
  node.__v116QueueButton = queue;
  node.__v116QueueAllButton = queueAll;
  node.__v116QueueRangeButton = queueRange;
  node.__v116RangeSettingsButton = rangeSettingsButton;
  refreshSecondResumeButton(node);
  const setQueueBusy = (busy) => {
    node.__v116QueueBusy = busy;
    queue.disabled = queueAll.disabled = queueRange.disabled = rangeSettingsButton.disabled = busy;
    resumeSecondOnly.disabled = resumeSecondFollowing.disabled = busy;
  };
  const finishQueueAction = () => {
    node.__v116QueueBusy = false;
    queue.disabled = false;
    rangeSettingsButton.disabled = false;
    refreshGenerationButtonsV116(node);
    refreshSecondResumeButton(node);
  };
  queue.onclick = async () => {
    setQueueBusy(true);
    try { await runSegmentsV116(node, { kind: "current" }); } catch (error) { status(node, `提交失败：${error.message || error}`, "error"); }
    finally { finishQueueAction(); }
  };
  queueAll.onclick = async () => {
    setQueueBusy(true);
    try { await runSegmentsV116(node, { kind: "all" }); }
    catch (error) { status(node, `全部片段生成停止：${error.message || error}`, "error"); }
    finally { finishQueueAction(); }
  };
  queueRange.onclick = async () => {
    setQueueBusy(true);
    try {
      const range = customRangeSettingsV116(node);
      await runSegmentsV116(node, { kind: "range", start: range.start - 1, end: range.end - 1 });
    } catch (error) { status(node, `自定义连续片段生成停止：${error.message || error}`, "error"); }
    finally { finishQueueAction(); }
  };
  rangeSettingsButton.onclick = () => customRangeDialogV116(node);
  resumeSecondOnly.onclick = async () => {
    setQueueBusy(true);
    try { await resumeSecondPassV116(node, false); }
    catch (error) { status(node, `继续二采停止：${error.message || error}`, "error"); }
    finally { finishQueueAction(); }
  };
  resumeSecondFollowing.onclick = async () => {
    setQueueBusy(true);
    try { await resumeSecondPassV116(node, true); }
    catch (error) { status(node, `继续二采及后续批量停止：${error.message || error}`, "error"); }
    finally { finishQueueAction(); }
  };
  const stopChain = makeButton("当前片段完成后停止");
  stopChain.onclick = () => { node.__v116Stop = true; status(node, "当前任务会继续完成，后续片段不再提交", "loading"); };
  queueActions.append(queue, queueAll, rangeGroup, resumeSecondOnly, resumeSecondFollowing, stopChain, history);
  const statusLine = document.createElement("div");
  statusLine.className = "h3-v116-status";
  statusLine.setAttribute("aria-live", "polite");
  const batchGuardHint = document.createElement("div");
  batchGuardHint.className = "h3-v116-batch-guard";
  batchGuardHint.setAttribute("role", "alert");
  batchGuardHint.hidden = true;
  const materialPane = document.createElement("aside");
  materialPane.className = "h3-v116-material-pane";
  const materialHeader = document.createElement("header");
  const materialTitle = document.createElement("strong");
  materialTitle.textContent = "当前片段素材";
  materialHeader.append(materialTitle);
  const mediaEditHint = document.createElement("p");
  mediaEditHint.className = "h3-v116-media-edit-hint";
  mediaEditHint.textContent = "双击图片或视频素材进行编辑";
  materialPane.append(materialHeader, clearActions, media, mediaEditHint, batchGuardHint, statusLine);
  const controlPane = document.createElement("div");
  controlPane.className = "h3-v116-control-pane";
  const { row: continuationRow, mergeRow } = continuationControls(node);
  overview.body.append(segmentActions, continuationRow);
  controlPane.append(parameterPanel, overview.panel, mergeRow, aiPanel, mvPanel.panel, editRow, queueActions, replayQueue.panel);
  panel.append(materialPane, controlPane);
  const previousWidth = Math.max(720, Number(node.size?.[0]) || 0);
  const foldWidth = Math.max(1440, previousWidth);
  const foldHeight = Math.max(680, Number(node.size?.[1]) || 0);
  if (foldWidth > previousWidth && node.pos && Number.isFinite(Number(node.pos[0]))) node.pos[0] -= foldWidth - previousWidth;
  if (typeof node.setSize === "function") node.setSize([foldWidth, foldHeight]);
  else node.size = [foldWidth, foldHeight];
  const domWidget = node.addDOMWidget("h3_v116_segments", "h3_v116_segments", panel, {
    serialize: false,
    canvasOnly: true,
    margin: 10,
    getMinHeight: () => 600,
    getHeight: () => "100%",
    afterResize(resizedNode) {
      this.width = Number(resizedNode?.size?.[0]) || Number(resizedNode?.width) || this.width;
      resizedNode._widgetSlotsDirty = true;
    },
  });
  if (!domWidget) return;
  domWidget.serialize = false;
  domWidget.width = Number(node.size?.[0]) || Number(node.width) || domWidget.width;
  node.__h3V116Panel = panel;
  node.__h3V116SegmentOverview = overview;
  node.__h3V116Prompt = prompt;
  node.__h3V116MentionMenu = mentionMenu;
  node.__h3V116Seconds = seconds;
  node.__h3V116Frames = frames;
  node.__h3V116AiIdea = aiIdea;
  node.__h3V116AiMentionMenu = aiMentionMenu;
  node.__h3V116AiGenerate = aiGenerate;
  node.__h3V116AiStop = aiStop;
  node.__h3V116AiStatus = aiStatusLine;
  node.__h3V116RefreshAiCollapsed = refreshAiCollapsed;
  node.__h3V116Mv = mvPanel;
  node.__h3V116Media = media;
  node.__h3V116ClearVideo = clearButtons.video;
  node.__h3V116ClearAudio = clearButtons.audio;
  node.__h3V116Status = statusLine;
  node.__v116BatchGuardHint = batchGuardHint;
  node.__refreshBatchGuard = () => refreshGenerationButtonsV116(node);
  for (const name of PARAMETER_WIDGETS) {
    const target = widget(node, name);
    if (!target || target.__h3V116Wrapped) continue;
    target.__h3V116Wrapped = true;
    const original = target.callback;
    target.callback = function(value) {
      original?.call(this, value);
      syncNativeWidgetVisibility(node);
      if (name === "mode") render(node);
      if (name === "fps") render(node);
      markChanged(node);
    };
  }
  syncNativeWidgetVisibility(node);
  render(node);
  refreshGenerationButtonsV116(node);
}

function addStyles() {
  if (document.getElementById("h3-v116-styles")) return;
  const style = document.createElement("style");
  style.id = "h3-v116-styles";
  style.textContent = `
    :is(.h3-v116-panel, .h3-v116-ai-settings-dialog, .h3-v116-style-menu, .h3-v116-batch-dialog,
        .h3-v116-media-dialog, .h3-v116-templates-dialog, .h3-v116-history-dialog),
    :is(.h3-v116-panel, .h3-v116-ai-settings-dialog, .h3-v116-style-menu, .h3-v116-batch-dialog,
        .h3-v116-media-dialog, .h3-v116-templates-dialog, .h3-v116-history-dialog) * {
      scrollbar-width:thin;
      scrollbar-color:#3b515a #0d151a;
    }
    .h3-v116-media-edit-hint{margin:12px 2px;color:#a9c0c5;font-size:13px;line-height:1.6}
    .h3-v116-panel{box-sizing:border-box;display:grid;grid-template-columns:minmax(0,1fr) minmax(0,2fr);gap:10px;width:100%;height:100%;min-height:0;overflow:hidden;padding:10px;border:1px solid #397b84;border-radius:10px;background:#10191d;color:#dce9ec;font:12px/1.4 system-ui,sans-serif}.h3-v116-material-pane,.h3-v116-control-pane{box-sizing:border-box;min-width:0;min-height:0}.h3-v116-material-pane{height:100%;overflow:auto;padding:0 8px 8px;border:1px solid #31515a;border-radius:9px;background:#111d21}.h3-v116-material-pane>header{position:sticky;top:0;z-index:8;display:flex;align-items:center;min-height:32px;margin:0 -8px 5px;padding:4px 9px;border-radius:8px 8px 0 0;background:#15272c;color:#dff8fb}.h3-v116-control-pane{height:100%;overflow:auto;padding:0 5px 8px 1px}
    .h3-v116-panel button,.h3-v116-panel input,.h3-v116-panel select,.h3-v116-prompt-editor{font:inherit}
    .h3-v116-track-viewport{position:relative;min-width:0;overflow:hidden;border-radius:8px;background:#0d151a}
    .h3-v116-tabs{display:flex;flex-wrap:nowrap;align-items:stretch;gap:5px;padding:3px 4px;overflow-x:auto;overflow-y:hidden;touch-action:pan-x;user-select:none}
    .h3-v116-track-group{position:relative;display:flex;flex:none;align-items:flex-end;gap:4px;padding:18px 4px 4px;border:1px solid transparent;border-radius:9px}
    .h3-v116-track-group.is-linked{background:#24263e;border-color:#4b4d71}
    .h3-v116-track-label{position:absolute;top:1px;left:5px;font-size:10px;line-height:15px;font-weight:650;color:#d0cef7;white-space:nowrap}
    .h3-v116-select-box{position:absolute;z-index:3;box-sizing:border-box;border:1px solid #96b6ff;border-radius:2px;background:#79a1fc26;pointer-events:none}
    .h3-v116-segment-body{padding:5px 7px 0}.h3-v116-segment-body>.h3-v116-actions{margin:3px 0 7px}
    .h3-v116-selection-actions{display:flex;flex-wrap:wrap;align-items:center;gap:6px;padding:5px 0;color:#ccdbf6}
    .h3-v116-selection-hint{margin-inline-start:6px;color:#a9c6cb}
    .h3-v116-parameter-panel{margin:0 0 7px;border:1px solid #31515a;border-radius:9px;background:#111d21;overflow:hidden}.h3-v116-parameter-panel>header{display:flex;align-items:center;min-height:28px;padding:3px 8px;border-radius:8px 8px 0 0;background:#15272c;color:#dff8fb}.h3-v116-parameter-body{display:flex;flex-direction:column;padding:3px 7px 5px}.h3-v116-parameter-row{display:flex;align-items:center;justify-content:space-between;gap:10px;min-height:29px;padding:2px;border-bottom:1px solid #23383e;color:#b9cdd1}.h3-v116-parameter-row[hidden]{display:none}.h3-v116-parameter-row:last-child{border-bottom:0}.h3-v116-parameter-row>span{flex:0 0 34%;font-weight:700}.h3-v116-parameter-row>select,.h3-v116-parameter-row>input,.h3-v116-parameter-toggle{box-sizing:border-box;width:min(62%,390px);height:26px;padding:2px 8px;border:1px solid #31515a;border-radius:6px;background:#0d1417;color:#f0f7f8;outline:none}.h3-v116-parameter-row>select{cursor:pointer}.h3-v116-parameter-row>select:focus,.h3-v116-parameter-row>input:focus,.h3-v116-parameter-toggle:focus-visible{border-color:#61d5e4;box-shadow:0 0 0 2px #61d5e426}.h3-v116-parameter-toggle{cursor:pointer;text-align:center}.h3-v116-parameter-toggle[data-enabled="true"]{border-color:#3b8ea0;background:#17353b;color:#c8f7fb}
    .h3-v116-tab-wrap{position:relative;flex:none}
    .h3-v116-button{min-height:32px;padding:6px 10px;border:1px solid #345761;border-radius:8px;background:#17262c;color:#dce9ec;cursor:pointer;white-space:nowrap}
    .h3-v116-panel .h3-v116-tab{box-sizing:border-box;display:flex;flex-direction:column;justify-content:center;align-items:center;gap:2px;width:56px;height:54px;padding:2px 1px;border:1px solid #344a57;border-radius:6px;background:#17252e;color:#e2edf4;cursor:pointer;font-variant-numeric:tabular-nums}
    .h3-v116-track-group.is-linked .h3-v116-tab{background:#2d2f4b;border-color:#565981}
    .h3-v116-tab-number{font-size:17px;line-height:21px;font-weight:700}
    .h3-v116-tab-seconds{font-size:11px;line-height:15px;color:#c8d3e1;white-space:nowrap}
    .h3-v116-panel .h3-v116-tab.active{border-color:#68cfd3;background:#20535d;color:#f0ffff}
    .h3-v116-tab:hover{filter:brightness(1.14)}
    .h3-v116-tab-wrap.is-selected .h3-v116-tab{outline:2px solid #9bb8ff;outline-offset:-2px}
    .h3-v116-tab:focus-visible{outline:2px solid #edecff;outline-offset:1px}
    .h3-v116-tab-delete{position:absolute;top:-3px;right:-3px;z-index:2;display:grid;place-items:center;width:18px;height:18px;padding:0;opacity:0;border:1px solid #775b67;border-radius:50%;background:#362932;color:#ffdce0;cursor:pointer}
    .h3-v116-tab-wrap:hover .h3-v116-tab-delete,.h3-v116-tab-wrap:focus-within .h3-v116-tab-delete{opacity:1}
    .h3-v116-tab-delete:hover,.h3-v116-tab-delete:focus-visible{border-color:#f4a2b2;background:#6a2d38}
    .h3-v116-button:hover:not(:disabled),.h3-v116-icon-button:hover:not(:disabled){border-color:#59c8d8;background:#1d3a42}
    .h3-v116-actions,.h3-v116-clear-actions,.h3-v116-queue-actions{display:flex;align-items:flex-end;flex-wrap:wrap;gap:7px;margin:7px 0}.h3-v116-button.danger{border-color:#8d4d55;background:#392126;color:#ffdce0}
    .h3-v116-button.accent{border-color:#8a763a;background:#37301b;color:#ffe7a0}.h3-v116-button.generate{border-color:#319464;background:#173b2a;color:#bfffd8}.h3-v116-button.generate-all{border-color:#387eaf;background:#172f43;color:#cbeaff}.h3-v116-button.subtle{min-height:28px;padding:4px 8px}.h3-v116-split-action{display:inline-flex;align-items:stretch}.h3-v116-split-action>.h3-v116-button{border-radius:0}.h3-v116-split-action>.h3-v116-button:first-child{border-radius:8px 0 0 8px}.h3-v116-split-action>.h3-v116-button:last-child{min-width:76px;margin-left:-1px;border-radius:0 8px 8px 0;border-color:#4a89b3;background:#1a3548;color:#d6efff}.h3-v116-split-action>.h3-v116-button:focus-visible{position:relative;z-index:2;outline:2px solid #63d8e777;outline-offset:1px}
    .h3-v116-ai-panel{margin:9px 0;border:1px solid #31515a;border-radius:9px;background:#111d21;overflow:visible}.h3-v116-ai-panel>header{display:flex;align-items:center;justify-content:space-between;min-height:34px;padding:5px 8px;border-radius:8px 8px 0 0;background:#15272c;color:#dff8fb}.h3-v116-ai-panel.collapsed{overflow:hidden}.h3-v116-ai-panel.collapsed>header{border-radius:8px}.h3-v116-ai-collapse{min-height:26px;padding:3px 9px;border:1px solid #39636d;border-radius:6px;background:#172f35;color:#bcebf0;cursor:pointer}.h3-v116-ai-panel.collapsed .h3-v116-ai-body{display:none}.h3-v116-ai-body{position:relative;display:flex;flex-direction:column;gap:7px;padding:8px}.h3-v116-ai-mention-menu{z-index:30}.h3-v116-ai-idea{box-sizing:border-box;width:100%;min-height:92px;max-height:210px;overflow:auto;padding:8px;border:1px solid #31515a;border-radius:7px;background:#0d1417;color:#f0f7f8;line-height:1.5;white-space:pre-wrap;word-break:break-word;outline:none}.h3-v116-ai-idea:focus{border-color:#61d5e4;box-shadow:0 0 0 2px #61d5e426}.h3-v116-ai-idea:empty::before{content:attr(data-placeholder);color:#7f969b;pointer-events:none}.h3-v116-ai-actions{display:flex;align-items:center;flex-wrap:wrap;gap:7px}.h3-v116-ai-actions [data-language="zh"]{border-color:#3b8ea0;color:#bceff5}.h3-v116-ai-actions [data-language="en"]{border-color:#65964a;color:#d8f5bd}.h3-v116-ai-actions [data-enabled="true"]{border-color:#8a6bc3;background:#30234a;color:#eadcff}.h3-v116-ai-status{min-height:18px;color:#91a9ae}.h3-v116-ai-status[data-kind="loading"]{color:#ffe08a}.h3-v116-ai-status[data-kind="success"]{color:#7fe2a9}.h3-v116-ai-status[data-kind="error"]{color:#ff9da8}
    .h3-v116-replay-queue{display:grid;grid-template-columns:minmax(0,1fr);gap:7px;padding:9px;border:1px solid #29434b;border-radius:7px;margin-top:6px}
    .h3-v116-replay-actions{display:flex;flex-wrap:wrap;align-items:center;gap:6px}
    .h3-v116-replay-list{display:grid;gap:4px;max-height:170px;overflow:auto;overscroll-behavior:contain}
    .h3-v116-replay-item{display:grid;grid-template-columns:auto auto auto auto minmax(0,1fr);align-items:center;gap:6px}
    .h3-v116-replay-item.selected{background:#18343b}
    .h3-v116-replay-item button{white-space:nowrap}
    .h3-v116-replay-item span{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
    .h3-v116-replay-queue [role=status]:empty{display:none}
    .h3-v116-ai-settings-overlay{position:fixed;inset:0;z-index:12000;display:grid;place-items:center;padding:18px;background:#000a;backdrop-filter:blur(2px)}.h3-v116-ai-settings-dialog{box-sizing:border-box;width:min(880px,calc(100vw - 36px));max-height:calc(100vh - 36px);overflow:auto;padding:16px;border:1px solid #397b84;border-radius:12px;background:#10191d;color:#dce9ec;box-shadow:0 24px 70px #000c;font:12px/1.4 system-ui,sans-serif}.h3-v116-ai-settings-dialog>header{display:flex;align-items:center;justify-content:space-between;margin-bottom:12px;font-size:16px}.h3-v116-ai-settings-close{width:32px;height:32px;padding:0;border:1px solid #49646b;border-radius:7px;background:#17262c;color:#dce9ec;font-size:22px;cursor:pointer}.h3-v116-ai-provider-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px}.h3-v116-ai-provider{min-width:0;padding:12px;border:1px solid #2b4850;border-radius:9px;background:#111d21}.h3-v116-ai-provider-note{min-height:32px;margin:4px 0 8px;color:#8fa7ac;font-size:11px}.h3-v116-ai-settings-row{display:flex;flex-direction:column;gap:5px;margin:9px 0;color:#b7c8cc}.h3-v116-ai-settings-row>input,.h3-v116-ai-settings-row>select,.h3-v116-ai-model-line select{box-sizing:border-box;width:100%;height:34px;padding:5px 8px;border:1px solid #31515a;border-radius:7px;background:#0d1417;color:#f0f7f8;outline:none}.h3-v116-ai-model-line{display:grid;grid-template-columns:auto minmax(0,1fr);gap:7px}.h3-v116-ai-model-line button,.h3-v116-ai-settings-save{min-height:34px;padding:5px 11px;border:1px solid #397b84;border-radius:7px;background:#18343b;color:#d8f8fc;cursor:pointer}.h3-v116-ai-settings-switch{display:flex;align-items:center;justify-content:space-between;gap:15px;margin:11px 0}.h3-v116-ai-settings-switch input{width:18px;height:18px;accent-color:#52c5d4}.h3-v116-ai-settings-status{min-height:18px;margin-top:8px}.h3-v116-ai-settings-status[data-kind="success"]{color:#7fe2a9}.h3-v116-ai-settings-status[data-kind="error"]{color:#ff9da8}.h3-v116-ai-settings-dialog footer{display:flex;justify-content:flex-end;margin-top:13px}.h3-v116-ai-settings-save{min-width:86px;border-color:#319464;background:#173b2a;color:#bfffd8;font-weight:700}.h3-v116-range-dialog{width:min(470px,calc(100vw - 36px))}.h3-v116-range-dialog header .h3-v116-button{min-height:32px}.h3-v116-range-fields{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px}.h3-v116-range-fields label{display:flex;flex-direction:column;gap:6px;color:#b7c8cc;font-weight:700}.h3-v116-range-fields select{box-sizing:border-box;width:100%;height:38px;padding:5px 8px;border:1px solid #31515a;border-radius:7px;background:#0d1417;color:#f0f7f8;font:inherit;outline:none}.h3-v116-range-fields select:focus{border-color:#61d5e4;box-shadow:0 0 0 2px #61d5e426}.h3-v116-range-fields p{grid-column:1/-1;margin:2px 0 0;padding:9px;border:1px solid #31515a;border-radius:7px;background:#111d21;color:#a9c0c5}@media(max-width:760px){.h3-v116-ai-provider-grid,.h3-v116-range-fields{grid-template-columns:1fr}}
    .h3-v116-batch-overlay{position:fixed;inset:0;z-index:11900;display:grid;place-items:center;padding:18px;background:#000b;backdrop-filter:blur(3px)}.h3-v116-batch-dialog{box-sizing:border-box;display:flex;flex-direction:column;width:min(1040px,calc(100vw - 36px));max-height:calc(100vh - 36px);overflow:auto;padding:16px;border:1px solid #397b84;border-radius:12px;background:#10191d;color:#dce9ec;box-shadow:0 24px 70px #000d;font:12px/1.4 system-ui,sans-serif;animation:h3-v116-batch-in .2s ease-out}.h3-v116-batch-dialog button,.h3-v116-batch-dialog input{font:inherit}.h3-v116-batch-dialog>header{display:flex;align-items:center;justify-content:space-between;gap:16px;margin-bottom:12px}.h3-v116-batch-dialog>header>div{display:flex;min-width:0;flex-direction:column}.h3-v116-batch-dialog>header strong{font-size:16px;color:#e9fbfd}.h3-v116-batch-dialog>header small{margin-top:2px;color:#8fa7ac}.h3-v116-batch-close{flex:0 0 34px;width:34px;height:34px;padding:0;border:1px solid #49646b;border-radius:8px;background:#17262c;color:#dce9ec;font-size:22px;line-height:1;cursor:pointer}.h3-v116-batch-close:hover:not(:disabled),.h3-v116-batch-close:focus-visible{border-color:#62d3e2;background:#1d3a42;outline:none}.h3-v116-batch-close:disabled{opacity:.4;cursor:not-allowed}.h3-v116-batch-config{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px;margin-bottom:11px}.h3-v116-batch-config label{display:flex;flex-direction:column;gap:5px;padding:9px;border:1px solid #2b4850;border-radius:8px;background:#111d21;color:#c8d9dc;font-weight:700}.h3-v116-batch-config input{box-sizing:border-box;width:100%;height:34px;padding:5px 8px;border:1px solid #31515a;border-radius:7px;background:#0d1417;color:#f0f7f8;outline:none}.h3-v116-batch-config input:focus{border-color:#61d5e4;box-shadow:0 0 0 2px #61d5e426}.h3-v116-batch-idea-wrap{position:relative;display:flex;flex-direction:column;gap:5px;margin-bottom:11px;font-weight:700}.h3-v116-batch-idea{box-sizing:border-box;width:100%;min-height:130px;max-height:260px;overflow:auto;padding:9px;border:1px solid #31515a;border-radius:8px;background:#0d1417;color:#f0f7f8;font-weight:400;line-height:1.55;white-space:pre-wrap;word-break:break-word;outline:none}.h3-v116-batch-idea:focus{border-color:#61d5e4;box-shadow:0 0 0 2px #61d5e426}.h3-v116-batch-idea:empty::before{content:attr(data-placeholder);color:#7f969b;pointer-events:none}.h3-v116-batch-mention-menu{left:0;top:calc(100% + 4px);z-index:4}.h3-v116-batch-section-title{margin:1px 0 6px;color:#dff8fb;font-weight:700}.h3-v116-batch-media{display:flex;flex-direction:column;gap:8px}.h3-v116-batch-media-row{min-width:0;padding:8px;border:1px solid #2b4850;border-radius:8px;background:#111d21}.h3-v116-batch-media-row>header{margin-bottom:7px}.h3-v116-batch-asset-list{display:flex;align-items:flex-start;gap:7px;min-height:105px;overflow-x:auto;padding:2px}.h3-v116-batch-asset{position:relative;box-sizing:border-box;display:grid;flex:0 0 92px;grid-template-rows:68px auto;gap:3px;width:92px;height:105px;padding:4px;border:1px solid #29444b;border-radius:8px;background:#0c1518;overflow:hidden}.h3-v116-batch-asset>.h3-v116-preview{width:100%;height:68px}.h3-v116-batch-asset-delete{position:absolute;top:5px;right:5px;z-index:3;width:26px;height:26px;padding:0;border:1px solid #8e5660;border-radius:6px;background:#301d22dd;color:#ffdce0;cursor:pointer;box-shadow:0 2px 7px #0008}.h3-v116-batch-asset-delete:hover:not(:disabled),.h3-v116-batch-asset-delete:focus-visible{border-color:#ef8794;background:#5a2932;outline:none}.h3-v116-batch-asset-delete:disabled{opacity:.4;cursor:not-allowed}.h3-v116-batch-add{flex:0 0 92px;width:92px;height:105px;border:1px dashed #3c7380;border-radius:8px;background:#13262c;color:#8ceaf5;font-size:25px;cursor:pointer}.h3-v116-batch-add:hover:not(:disabled){border-color:#67d9e7;background:#18353d}.h3-v116-batch-add:disabled{opacity:.4;cursor:not-allowed}.h3-v116-batch-controls{display:flex;align-items:center;flex-wrap:wrap;gap:7px;margin-top:12px}.h3-v116-batch-controls [data-language="zh"]{border-color:#3b8ea0;color:#bceff5}.h3-v116-batch-controls [data-language="en"]{border-color:#65964a;color:#d8f5bd}.h3-v116-batch-controls [data-enabled="true"]{border-color:#8a6bc3;background:#30234a;color:#eadcff}.h3-v116-batch-status{min-height:20px;margin-top:8px;color:#91a9ae}.h3-v116-batch-status[data-kind="loading"]{color:#ffe08a}.h3-v116-batch-status[data-kind="success"]{color:#7fe2a9}.h3-v116-batch-status[data-kind="error"]{color:#ff9da8}.h3-v116-batch-dialog>footer{display:flex;justify-content:flex-end;margin-top:7px}@keyframes h3-v116-batch-in{from{opacity:0;transform:translateY(10px) scale(.985)}to{opacity:1;transform:none}}@media(max-width:720px){.h3-v116-batch-config{grid-template-columns:1fr}.h3-v116-batch-dialog{padding:12px}}
    .h3-v116-duration{display:flex;flex-wrap:wrap;align-items:center;gap:7px 12px}.h3-v116-duration label{display:flex;align-items:center;gap:7px;min-height:32px;font-weight:700;white-space:nowrap}.h3-v116-duration input{box-sizing:border-box;width:64px;height:32px;border:1px solid #31515a;border-radius:7px;background:#0d1417;color:#f0f7f8;padding:5px 8px;font:inherit;font-weight:400}.h3-v116-duration label:first-child input{width:104px}
    .h3-v116-edit-row{display:grid;grid-template-columns:minmax(0,1fr);gap:10px;margin:9px 0}.h3-v116-prompt-wrap{position:relative;display:flex;flex-direction:column;gap:5px;font-weight:700}.h3-v116-edit-row label{font-weight:700}
    .h3-v116-edit-row input,.h3-v116-prompt-editor{box-sizing:border-box;width:100%;border:1px solid #31515a;border-radius:7px;background:#0d1417;color:#f0f7f8;padding:8px;outline:none}.h3-v116-prompt-editor{min-height:156px;max-height:320px;overflow:auto;line-height:1.5;white-space:pre-wrap;word-break:break-word;font-weight:400}.h3-v116-prompt-editor:focus,.h3-v116-edit-row input:focus{border-color:#61d5e4;box-shadow:0 0 0 2px #61d5e426}.h3-v116-prompt-editor:empty::before{content:attr(data-placeholder);color:#7f969b;pointer-events:none}
    .h3-v116-mention-chip{display:inline-flex;align-items:center;max-width:180px;margin:0 2px;padding:1px 4px 1px 2px;border:1px solid #37c89b66;border-radius:5px;background:#173f32;color:#32efbd;font-weight:700;vertical-align:baseline;white-space:nowrap;user-select:all}.h3-v116-mention-chip-label{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.h3-v116-mention-chip-thumb{display:inline-flex;align-items:center;justify-content:center;flex:0 0 16px;width:16px;height:16px;margin-right:3px;border-radius:3px;background:#285448;color:#d8fff2;font-size:9px;object-fit:cover;overflow:hidden}.h3-v116-mention-chip-thumb.is-video{background:#28528a}.h3-v116-mention-chip-thumb.is-audio{background:#755527}
    .h3-v116-mention-menu{position:absolute;z-index:20;width:220px;max-width:calc(100% - 8px);max-height:190px;overflow:auto;padding:4px;border:1px solid #4c5558;border-radius:8px;background:#181818;box-shadow:0 10px 28px #0009}.h3-v116-mention-title{padding:4px 7px 6px;color:#9ea7aa;font-size:11px;font-weight:500}.h3-v116-mention-option{display:grid;grid-template-columns:36px minmax(0,1fr);align-items:center;gap:8px;width:100%;min-height:44px;padding:4px 7px;border:0;border-radius:6px;background:transparent;color:#dce9ec;text-align:left;cursor:pointer}.h3-v116-mention-option>span:not(.h3-v116-mention-menu-thumb){display:flex;min-width:0;flex-direction:column}.h3-v116-mention-option strong,.h3-v116-mention-option small{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.h3-v116-mention-option strong{font-size:13px}.h3-v116-mention-option small{color:#9ea7aa;font-size:10px;font-weight:400}.h3-v116-mention-option:hover,.h3-v116-mention-option.active{background:#294033;color:#fff}.h3-v116-mention-menu-thumb{display:flex;align-items:center;justify-content:center;width:36px;height:36px;border-radius:5px;background:#285448;color:#d8fff2;font-size:12px;object-fit:cover;overflow:hidden}.h3-v116-mention-menu-thumb.is-video{background:#28528a}.h3-v116-mention-menu-thumb.is-audio{background:#755527}
    .h3-v116-media{display:flex;flex-direction:column;gap:8px}.h3-v116-media-column{min-width:0;border:1px solid #2b4850;border-radius:8px;padding:8px;background:#111d21}
    .h3-v116-media-column>header{display:flex;align-items:center;margin-bottom:7px}.h3-v116-add-tile{flex:0 0 92px;width:92px;height:105px;border:1px dashed #3c7380;border-radius:8px;background:#13262c;color:#8ceaf5;font-size:25px;cursor:pointer;transition:transform .2s ease,border-color .18s ease,background .18s ease,box-shadow .18s ease}.h3-v116-add-tile:hover:not(:disabled){border-color:#67d9e7;background:#18353d}.h3-v116-add-tile:disabled,.h3-v116-button:disabled{opacity:.4;cursor:not-allowed}
    .h3-v116-asset-list{display:flex;flex-flow:row nowrap;align-items:flex-start;gap:0;min-height:113px;overflow-x:auto;overflow-y:hidden;padding:4px 14px 8px 7px}.h3-v116-drop-zone{position:relative;align-self:stretch;flex:0 0 7px;min-width:7px;height:105px;z-index:4}.h3-v116-drop-zone:first-child{flex-basis:4px;min-width:4px}
    .h3-v116-asset{position:relative;box-sizing:border-box;display:grid;flex:0 0 92px;grid-template-rows:68px auto;gap:3px;width:92px;height:105px;padding:4px;border:1px solid #29444b;border-radius:8px;background:#0c1518;cursor:grab;overflow:hidden;transition:transform .2s ease,opacity .2s ease,border-color .2s ease,box-shadow .2s ease}.h3-v116-asset:active{cursor:grabbing}.h3-v116-asset.dragging{z-index:10;opacity:.62;transform:translateY(-7px) scale(1.045) rotate(1deg);border-color:#75e6f2;box-shadow:0 14px 28px #000a,0 0 0 2px #63d8e755;cursor:grabbing}.h3-v116-asset.drop-shift-left,.h3-v116-add-tile.drop-shift-left{transform:translateX(-11px)}.h3-v116-asset.drop-shift-right,.h3-v116-add-tile.drop-shift-right{transform:translateX(11px)}.h3-v116-asset.drop-neighbor,.h3-v116-add-tile.drop-neighbor{border-color:#8cf4ff;background-color:#123039;box-shadow:0 0 0 2px #63d8e744,0 0 12px #63d8e733}.h3-v116-drag-ghost{position:fixed!important;left:-10000px!important;top:-10000px!important;z-index:99999!important;opacity:.92!important;transform:rotate(2deg) scale(1.05)!important;border-color:#8cf4ff!important;box-shadow:0 18px 36px #000b!important;pointer-events:none!important}
    .h3-v116-preview{display:flex;align-items:center;justify-content:center;width:100%;height:68px;border-radius:5px;background:#1b2b30;color:#69d5e2;font-size:11px;object-fit:cover}.h3-v116-asset-info{min-width:0;display:flex;flex-direction:column}.h3-v116-tag{overflow:hidden;text-overflow:ellipsis;white-space:nowrap;padding:0;border:0;background:transparent;color:#70dce9;text-align:left;cursor:pointer;font-size:11px;font-weight:700}.h3-v116-filename{display:none}
    .h3-v116-audio-preview{background:linear-gradient(145deg,#173039,#102127)}.h3-v116-audio-toggle{display:flex;align-items:center;justify-content:center;width:48px;height:48px;padding:0;border:1px solid #55aebb;border-radius:50%;background:#173d46;color:#c9fbff;font-size:20px;line-height:1;cursor:pointer;transition:background .16s ease,border-color .16s ease,box-shadow .16s ease}.h3-v116-audio-toggle:hover,.h3-v116-audio-toggle:focus-visible{border-color:#8cf4ff;background:#205560;box-shadow:0 0 0 3px #63d8e733;outline:none}
    .h3-v116-asset-actions{position:absolute;top:5px;right:5px;z-index:3;display:flex}.h3-v116-asset-actions button{width:26px;height:26px;padding:0;border:1px solid #8e5660;border-radius:6px;background:#301d22dd;color:#ffdce0;cursor:pointer;box-shadow:0 2px 7px #0008}.h3-v116-asset-actions button:hover,.h3-v116-asset-actions button:focus-visible{border-color:#ef8794;background:#5a2932;outline:none}.h3-v116-empty{padding:14px;border:1px dashed #36535a;border-radius:7px;color:#90a9ae;text-align:center}.h3-v116-retained{margin-top:5px;color:#d7b96a;font-size:10px}.h3-v116-batch-guard{margin-top:8px;padding:8px 9px;border:1px solid #8e5660;border-radius:7px;background:#321d22;color:#ffb0ba;line-height:1.45;white-space:pre-line}.h3-v116-batch-guard[hidden]{display:none}.h3-v116-status{min-height:20px;margin-top:5px}.h3-v116-status[data-kind="error"]{color:#ff9da8}.h3-v116-status[data-kind="success"]{color:#7fe2a9}.h3-v116-status[data-kind="loading"]{color:#ffe08a}
    .h3-v116-batch-asset-list{gap:0;min-height:113px;overflow-y:hidden;padding:4px 14px 8px 7px}
    .h3-v116-style-button{max-width:260px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
    .h3-v116-style-menu{position:fixed;z-index:13000;box-sizing:border-box;display:flex;flex-direction:column;max-height:min(440px,calc(100vh - 20px));padding:7px;border:1px solid #3b5159;border-radius:12px;background:#1a1a1a;color:#f3f3f3;box-shadow:0 18px 44px #000c;font:12px/1.5 system-ui,sans-serif}
    .h3-v116-style-search{box-sizing:border-box;flex:none;width:100%;height:34px;margin:0 0 5px;padding:6px 11px;border:1px solid #34383a;border-radius:9px;background:#232323;color:#f5f5f5;outline:none}.h3-v116-style-search:focus{border-color:#68c5d1}.h3-v116-style-search::placeholder{color:#9a9a9a}
    .h3-v116-style-list{min-height:0;overflow-y:auto;overscroll-behavior:contain}.h3-v116-style-option{box-sizing:border-box;display:flex;align-items:center;justify-content:space-between;gap:12px;width:100%;min-height:57px;padding:7px 10px;border:0;border-bottom:1px solid #2b2b2b;border-radius:5px;background:transparent;color:#eee;text-align:left;cursor:pointer}.h3-v116-style-option:hover,.h3-v116-style-option[aria-selected="true"]{background:#303839}.h3-v116-style-main{display:flex;min-width:0;flex-direction:column;gap:3px}.h3-v116-style-main strong{font-size:13px}.h3-v116-style-main small{overflow:hidden;color:#a5a5a5;font-size:11px;text-overflow:ellipsis;white-space:nowrap}.h3-v116-style-badge{flex:none;max-width:100px;overflow:hidden;padding:3px 9px;border-radius:999px;background:#303030;color:#eee;font-size:11px;text-overflow:ellipsis;white-space:nowrap}.h3-v116-style-empty{padding:18px;color:#aaa;text-align:center}
    @media(prefers-reduced-motion:reduce){.h3-v116-asset,.h3-v116-add-tile,.h3-v116-audio-toggle{transition:none}.h3-v116-batch-dialog{animation:none}.h3-v116-asset.dragging,.h3-v116-asset.drop-shift-left,.h3-v116-asset.drop-shift-right,.h3-v116-add-tile.drop-shift-left,.h3-v116-add-tile.drop-shift-right{transform:none}}
  `;
  style.textContent += `
    .h3-v116-mv-panel textarea{display:block;margin-top:4px;resize:vertical;font:inherit}
    .h3-v116-mv-track{flex-wrap:nowrap;min-width:0}
    .h3-v116-mv-track button{flex:none}
    .h3-v116-mv-audio-card{
      display:flex;align-items:center;gap:9px;margin:6px 0;padding:6px;
      border:1px solid #31515a;border-radius:6px;background:#0d171b;
    }
    .h3-v116-mv-audio-card>.h3-v116-audio-preview{flex:0 0 42px;height:42px}
    .h3-v116-mv-audio-card>div:last-child{display:grid;min-width:0;color:#b4cdd1}
    .h3-v116-mv-audio-card strong{color:#c4edf3}
    .h3-v116-mv-audio-card span{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
    .h3-v116-mv-filename{min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;color:#b4cdd1}
    .h3-v116-mv-player{
      box-sizing:border-box;width:min(100%,600px);min-height:38px;
      display:flex;align-items:center;gap:10px;padding:4px 8px 4px 4px;
      border:1px solid #31515a;border-radius:7px;background:#0d171b;
    }
    .h3-v116-mv-player .h3-v116-mv-play{
      display:grid;place-items:center;flex:none;width:29px;height:28px;padding:0;color:#c4edf3;
    }
    .h3-v116-mv-play::before{
      content:"";border-top:5px solid transparent;border-bottom:5px solid transparent;
      border-left:8px solid currentColor;margin-left:2px;
    }
    .h3-v116-mv-play[data-playing="true"]::before{
      box-sizing:border-box;width:9px;height:10px;margin-left:0;
      border:0;border-left:3px solid currentColor;border-right:3px solid currentColor;
    }
    .h3-v116-mv-time{flex:none;min-width:7em;white-space:nowrap;font-variant-numeric:tabular-nums;color:#b4cdd1}
    .h3-v116-mv-volume{display:flex;align-items:center;gap:6px;flex:none;padding-left:8px;border-left:1px solid #27434b}
    .h3-v116-mv-volume button{min-width:62px;min-height:26px;padding:3px 5px}
    .h3-v116-mv-player input[type=range]{
      appearance:none;box-sizing:border-box;margin:0;height:22px;background:transparent;cursor:pointer;
    }
    .h3-v116-mv-player input:disabled{opacity:.45;cursor:default}
    .h3-v116-mv-seek{flex:1 1 110px;min-width:24px}
    .h3-v116-mv-volume-level{width:clamp(32px,6vw,62px)}
    .h3-v116-mv-player input::-webkit-slider-runnable-track{
      height:4px;border-radius:6px;background:linear-gradient(to right,#68c5d1 var(--h3-mv-fill,0%),#2c424b var(--h3-mv-fill,0%));
    }
    .h3-v116-mv-player input::-moz-range-track{
      height:4px;border-radius:6px;background:linear-gradient(to right,#68c5d1 var(--h3-mv-fill,0%),#2c424b var(--h3-mv-fill,0%));
    }
    .h3-v116-mv-player input::-webkit-slider-thumb{
      appearance:none;width:10px;height:10px;margin-top:-3px;border-radius:50%;background:#bcebf0;
    }
    .h3-v116-mv-player input::-moz-range-thumb{
      width:10px;height:10px;border:0;border-radius:50%;background:#bcebf0;
    }
    .h3-v116-mv-player :is(input,button):focus-visible{outline:2px solid #66d1df;outline-offset:2px;border-radius:4px}
    .h3-v116-mv-format-trigger{align-self:flex-start}
    .h3-v116-mv-format-dialog{
      box-sizing:border-box;width:min(850px,calc(100vw - 32px));max-height:calc(100dvh - 32px);overflow:auto;
      padding:18px;border:1px solid #397b84;border-radius:12px;background:#10191d;color:#dce9ec;
      font:14px/1.5 system-ui,sans-serif;box-shadow:0 20px 60px #0008;
    }
    .h3-v116-mv-format-dialog::backdrop{background:#0009}
    .h3-v116-mv-format-dialog>header,.h3-v116-mv-format-dialog>footer,
    .h3-v116-mv-format-fields section>div{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap}
    .h3-v116-mv-format-dialog>footer{justify-content:flex-start;column-gap:16px}
    .h3-v116-mv-format-dialog>footer>[role="status"]{margin-inline-start:auto}
    .h3-v116-mv-format-hint{font-size:13px;color:#a9c0c6}
    .h3-v116-mv-format-dialog h2{font-size:18px;margin:0;color:#dff8fb}
    .h3-v116-mv-format-fields{display:grid;gap:14px;margin:14px 0}
    .h3-v116-mv-format-fields section{display:grid;min-width:0;gap:6px}
    .h3-v116-mv-format-fields textarea{
      box-sizing:border-box;width:100%;padding:9px 10px;resize:vertical;
      border:1px solid #31515a;border-radius:7px;background:#0d1417;color:#dce9ec;
      font:inherit;scrollbar-width:thin;scrollbar-color:#3b515a #0d151a;
    }
    .h3-v116-mv-format-fields section:last-child textarea{font:13px/1.5 ui-monospace,monospace}
    .h3-v116-mv-format-dialog :focus-visible{outline:2px solid #66d1df;outline-offset:2px}
    .h3-v116-mv-panel [hidden]{display:none}
  `;
  document.head.append(style);
}

app.registerExtension({
  name: "gosick_233.minimax_h3_v116_ui",
  beforeRegisterNodeDef(nodeType, nodeData) {
    const internalBooleanNames = INTERNAL_BOOLEAN_WIDGETS.get(nodeData?.name);
    if (internalBooleanNames) {
      const created = nodeType.prototype.onNodeCreated;
      nodeType.prototype.onNodeCreated = function(...args) {
        const result = created?.apply(this, args);
        setTimeout(() => hideInternalBooleanWidgets(this, internalBooleanNames), 0);
        return result;
      };
      const configured = nodeType.prototype.onConfigure;
      nodeType.prototype.onConfigure = function(info) {
        const result = configured?.call(this, info);
        setTimeout(() => hideInternalBooleanWidgets(this, internalBooleanNames), 0);
        return result;
      };
      return;
    }
    if (!NODE_CLASSES.has(nodeData?.name)) return;
    addStyles();
    const created = nodeType.prototype.onNodeCreated;
    nodeType.prototype.onNodeCreated = function(...args) {
      const result = created?.apply(this, args);
      setTimeout(() => setup(this), 0);
      return result;
    };
    const configured = nodeType.prototype.onConfigure;
    nodeType.prototype.onConfigure = function(info) {
      const result = configured?.call(this, info);
      setTimeout(() => { migrateObsoleteControlLinksV116(this); setup(this); localizeNode(this); syncNativeWidgetVisibility(this); render(this); }, 0);
      return result;
    };
    const serialized = nodeType.prototype.onSerialize;
    nodeType.prototype.onSerialize = function(info) {
      captureEditor(this);
      syncRuntimeWidgets(this);
      return serialized?.call(this, info);
    };
    const removed = nodeType.prototype.onRemoved;
    nodeType.prototype.onRemoved = function(...args) {
      this.__h3V116MediaClose?.();
      this.__h3V116HistoryClose?.();
      this.__h3V116TemplatesClose?.();
      this.__h3V116Mv?.pause();
      stopAudioPreview(this);
      closeMentionMenu(this);
      return removed?.apply(this, args);
    };
  },
});

const EXACT_MERGE_DURATION = 'Exact Merged Duration';

function supportsContinuation(node) {
  return [MODES.T2VA, MODES.REF2VA].includes(currentMode(node));
}

function contSettings(node) {
  const defaults = { context_frames: 39, reference_audio_enabled: true, duration_mode: 'Net New Content', audio_tail_carryover: 'Full Previous Tail', audio_feather_ticks: 0, handover_preset: 'Balanced', video_crossfade_frames: 4, audio_crossfade_ms: 15, merge_first_enabled: true, merge_second_enabled: true, include_uploaded_source: false, archive_first: false };
  const current = node.properties[CONT_PROP] ||= {};
  for (const [key, value] of Object.entries(defaults)) if (current[key] === undefined) current[key] = value;
  return current;
}
function continuationDialog(node) {
  const previousFocus = document.activeElement;
  const overlay = document.createElement('div');
  overlay.className = 'h3-v116-ai-settings-overlay';
  const dialog = document.createElement('div');
  dialog.className = 'h3-v116-ai-settings-dialog';
  dialog.setAttribute('role', 'dialog'); dialog.setAttribute('aria-modal', 'true');
  dialog.setAttribute('aria-label', '续写设置');
  const header = document.createElement('header'); header.textContent = '续写设置 · Infinite Continuation v1.4';
  const close = makeButton('关闭'); header.append(close); dialog.append(header);
  const c = contSettings(node);
  const fields = [
    ['context_frames', '保留视频上下文（帧）', [['1', '1（单帧锚定）'], ['39', '39（推荐）'], ['90', '90'], ['141', '141'], ['192', '192']]],
    ['reference_audio_enabled', '续写音频参考', [['true', '开启（参考上一段声音）'], ['false', '关闭（仅参考画面）']]],
    ['duration_mode', '片段时长计算', [['Net New Content', '新增内容时长'], ['Total Generation', '含上下文的总时长'], [EXACT_MERGE_DURATION, '精确合并时长']]],
    ['audio_tail_carryover', '音频衔接', [['Full Previous Tail', '保留上一段完整音频尾部'], ['Match Video Handover', '与视频交接边界一致']]],
    ['handover_preset', '交接检测', [['Balanced', '均衡'], ['Motion Safe', '动作保护']]],
    ['audio_feather_ticks', '音频保护羽化（默认 0）', [0, 65]],
    ['video_crossfade_frames', '合并视频过渡（帧）', [0, 16]],
    ['audio_crossfade_ms', '合并音频过渡（毫秒）', [0, 100]],
    ['include_uploaded_source', '合并时包含上传源视频', [['false', '关闭（只保留新内容）'], ['true', '开启（完整源视频 + 新内容）']]],
  ];
  for (const [key, label, options] of fields) {
    const row = document.createElement('label'); row.className = 'h3-v116-ai-settings-row'; row.textContent = label;
    const numeric = typeof options[0] === 'number';
    const control = document.createElement(numeric ? 'input' : 'select');
    if (numeric) { control.type = 'number'; control.min = options[0]; control.max = options[1]; control.step = 1; }
    else for (const [value, text] of options) control.add(new Option(text, value));
    control.value = String(c[key]);
    control.onchange = () => { c[key] = ['include_uploaded_source', 'reference_audio_enabled'].includes(key) ? control.value === 'true' : (numeric || key === 'context_frames' ? Math.max(Number(control.min) || 0, Math.min(Number(control.max) || 192, Number(control.value))) : control.value); refreshGenerationButtonsV116(node); markChanged(node); };
    row.append(control); dialog.append(row);
  }
  const note = document.createElement('p');
  note.textContent = '单帧模式：本段一采用上一段一采交接帧作为第 0 帧锚点；开启二采时，再用上一段二采同一交接帧锚定本段二采第 0 帧。多帧模式：一采使用上一段一采 AV 上下文，二采锚点位于上下文末帧。上传视频作为第 0 段并使用同一个安全交接点；“包含上传源视频”会把完整源视频放到最终成片开头。两个合并保存开关互相独立。';
  note.textContent += ' 多帧模式关闭“续写音频参考”后，仅保留画面上下文，本段仍正常生成声音；单帧模式本身不使用音频参考。';
  note.textContent += ' 精确合并时长按所选片段的秒数之和输出，精确到 24 FPS 的一帧；如包含上传源视频，其时长另计。';
  dialog.append(note); overlay.append(dialog); document.body.append(overlay);
  const dismiss = () => { overlay.remove(); previousFocus?.focus(); };
  close.onclick = dismiss;
  closeOnOutsideClick(overlay, dismiss);
  overlay.onkeydown = e => {
    e.stopPropagation();
    if (e.key === 'Escape') dismiss();
    if (e.key === 'Tab') {
      const controls = [...dialog.querySelectorAll('button,input,select')];
      const first = controls[0], last = controls.at(-1);
      if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
      else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
    }
  };
  close.focus();
}
function continuationControls(node) {
  const row = document.createElement('div'); row.className = 'h3-v116-actions';
  const enabled = makeButton('');
  enabled.onclick = () => {
    const { segment } = state(node);
    segment.continuation_mode = ['previous', 'upload'].includes(segment.continuation_mode)
      ? 'off'
      : (segment.continuation_source ? 'upload' : 'previous');
    render(node);
    markChanged(node);
  };
  const settingsButton = makeButton('续写设置'); settingsButton.onclick = () => continuationDialog(node);
  const source = makeButton('上传续写源');
  source.onclick = () => {
    const segmentId = state(node).segment.id;
    const input = document.createElement('input'); input.type = 'file'; input.accept = 'video/*';
    input.onchange = async () => {
      if (!input.files?.length) return;
      try {
        status(node, '正在上传续写源视频…', 'loading');
        const asset = await uploadOne(input.files[0]);
        const segment = findSegment(node, segmentId);
        if (!segment) throw new Error('目标片段已删除');
        segment.continuation_source = asset; segment.continuation_mode = 'upload';
        render(node); markChanged(node); status(node, '续写源视频已上传', 'success');
      } catch (e) { status(node, e.message, 'error'); }
    }; input.click();
  };
  const clear = makeButton('移除续写源');
  clear.onclick = () => {
    const { segment } = state(node);
    delete segment.continuation_source;
    if (segment.continuation_mode === 'upload') segment.continuation_mode = 'off';
    render(node);
    markChanged(node);
  };
  const label = document.createElement('span'); label.style.overflowWrap = 'anywhere';
  label.title = '双击预览、裁剪和缩小续写源视频';
  label.style.cursor = 'pointer';
  label.ondblclick = () => {
    const segment = state(node).segment;
    if (!segment.continuation_source) return;
    openMediaEditor(segment.continuation_source, 'video', updated => {
      const live = findSegment(node, segment.id);
      if (!live?.continuation_source) throw new Error('续写源已移除');
      live.continuation_source = updated; render(node); markChanged(node);
    }, node);
  };
  row.append(enabled, settingsButton, source, clear, label);
  const mergeRow = document.createElement('div'); mergeRow.className = 'h3-v116-actions';
  const saveFirstStandalone = makeButton('');
  const saveSecondStandalone = makeButton('');
  const secondPassToggle = makeButton('');
  const mergeFirst = makeButton('');
  const mergeSecond = makeButton('');
  secondPassToggle.title = '控制是否执行二采；与二采独立保存、二采合并保存互相独立。';
  secondPassToggle.onclick = () => {
    setSecondPassEnabled(node, !secondPassEnabledValue(node));
    node.__refreshContinuation?.();
  };
  saveFirstStandalone.title = '控制每个片段的一采 MP4 是否单独保存；不影响一采合并保存。';
  saveFirstStandalone.onclick = () => {
    const target = firstPassSaveWidget(node);
    if (!target) return;
    setFirstPassStandaloneSave(node, !target.control.value);
    node.__refreshContinuation?.();
  };
  saveSecondStandalone.title = '控制每个片段的二采 MP4（2c）是否单独保存；不影响二采合并保存。';
  saveSecondStandalone.onclick = () => {
    const target = secondPassSaveWidget(node);
    if (!target) return;
    setSecondPassStandaloneSave(node, !target.control.value);
    node.__refreshContinuation?.();
  };
  mergeFirst.onclick = () => { const c = contSettings(node); c.merge_first_enabled = !c.merge_first_enabled; node.__refreshContinuation?.(); refreshGenerationButtonsV116(node); markChanged(node); };
  mergeSecond.onclick = () => { const c = contSettings(node); c.merge_second_enabled = !c.merge_second_enabled; node.__refreshContinuation?.(); refreshGenerationButtonsV116(node); markChanged(node); };
  const archiveFirst = makeButton('');
  archiveFirst.title = '保存一采 Latent 和生成时使用的参考素材，之后可从生成历史再次二采';
  archiveFirst.onclick = () => {
    const config = contSettings(node);
    config.archive_first = !config.archive_first;
    node.__refreshContinuation?.();
    markChanged(node);
  };
  mergeRow.append(secondPassToggle, saveFirstStandalone, saveSecondStandalone, mergeFirst, mergeSecond, archiveFirst);
  node.__refreshContinuation = () => {
    const archive = contSettings(node).archive_first;
    archiveFirst.textContent = `保留一采 Latent：${archive ? '开' : '关'}`;
    archiveFirst.setAttribute('aria-pressed', String(archive));
    const supported = supportsContinuation(node);
    const { segment: s, active } = state(node);
    const uploading = s.continuation_mode === 'upload';
    const following = s.continuation_mode === 'previous';
    const linked = supported && (uploading || following);
    enabled.textContent = `当前片段续写：${linked ? '开' : '关'}`;
    enabled.setAttribute('aria-pressed', String(linked));
    enabled.disabled = !supported || (!active && !s.continuation_source && !linked);
    enabled.title = !supported ? '此模式不支持续写' : (!active && !s.continuation_source
      ? '片段 1 可通过上传续写源开始续写'
      : '控制当前片段是否续写');
    const secondPass = secondPassEnabledWidget(node);
    secondPassToggle.textContent = `开启二采：${secondPass?.control.value ? '开' : '关'}`;
    secondPassToggle.setAttribute('aria-pressed', String(!!secondPass?.control.value));
    secondPassToggle.disabled = !secondPass;
    const firstSave = firstPassSaveWidget(node);
    saveFirstStandalone.textContent = `一采独立保存：${firstSave?.control.value ? '开' : '关'}`;
    saveFirstStandalone.setAttribute('aria-pressed', String(!!firstSave?.control.value));
    saveFirstStandalone.disabled = !firstSave;
    const secondSave = secondPassSaveWidget(node);
    saveSecondStandalone.textContent = `二采独立保存：${secondSave?.control.value ? '开' : '关'}`;
    saveSecondStandalone.setAttribute('aria-pressed', String(!!secondSave?.control.value));
    saveSecondStandalone.disabled = !secondSave || !secondPass?.control.value;
    saveSecondStandalone.title = secondPass?.control.value
      ? '控制每个片段的二采 MP4（2c）是否单独保存；不影响二采合并保存。'
      : '请先开启二采';
    mergeFirst.textContent = `一采合并保存：${contSettings(node).merge_first_enabled ? '开' : '关'}`;
    mergeSecond.textContent = `二采合并保存：${contSettings(node).merge_second_enabled ? '开' : '关'}`;
    mergeFirst.setAttribute('aria-pressed', String(contSettings(node).merge_first_enabled));
    mergeSecond.setAttribute('aria-pressed', String(contSettings(node).merge_second_enabled));
    for (const b of [settingsButton, source, clear]) b.disabled = !supported;
    mergeFirst.disabled = !supported;
    mergeSecond.disabled = !supported || !secondPass?.control.value;
    mergeSecond.title = secondPass?.control.value ? '' : '请先开启二采';
    clear.hidden = !s.continuation_source;
    label.textContent = supported
      ? (uploading ? (s.continuation_source?.filename || '请选择上传源')
        : (following && active ? `续接片段 ${active}` : (s.continuation_source?.filename || '')))
      : '此模式不支持续写';
    refreshGenerationButtonsV116(node);
    refreshSecondResumeButton(node);
  };
  return { row, mergeRow };
}

function customRangeSettingsV116(node) {
  const count = Math.max(1, state(node).segments.length);
  const range = node.properties[CUSTOM_RANGE_PROP] ||= {};
  range.start = Math.max(1, Math.min(count, Math.trunc(Number(range.start) || 1)));
  range.end = Math.max(range.start, Math.min(count, Math.trunc(Number(range.end) || count)));
  return range;
}

function customRangeDialogV116(node) {
  const previousFocus = document.activeElement;
  const overlay = document.createElement("div");
  overlay.className = "h3-v116-ai-settings-overlay";
  const dialog = document.createElement("div");
  dialog.className = "h3-v116-ai-settings-dialog h3-v116-range-dialog";
  dialog.setAttribute("role", "dialog");
  dialog.setAttribute("aria-modal", "true");
  dialog.setAttribute("aria-label", "连续自定义片段设置");
  const header = document.createElement("header");
  const title = document.createElement("strong");
  title.textContent = "连续自定义片段设置";
  const close = makeButton("关闭");
  header.append(title, close);
  const body = document.createElement("div");
  body.className = "h3-v116-range-fields";
  const startLabel = document.createElement("label");
  startLabel.textContent = "开头片段";
  const startSelect = document.createElement("select");
  startSelect.setAttribute("aria-label", "开头片段");
  const endLabel = document.createElement("label");
  endLabel.textContent = "末尾片段";
  const endSelect = document.createElement("select");
  endSelect.setAttribute("aria-label", "末尾片段");
  const count = state(node).segments.length;
  for (let index = 1; index <= count; index++) {
    startSelect.add(new Option(`片段 ${index}`, String(index)));
    endSelect.add(new Option(`片段 ${index}`, String(index)));
  }
  const range = customRangeSettingsV116(node);
  startSelect.value = String(range.start);
  endSelect.value = String(range.end);
  const summary = document.createElement("p");
  const updateSummary = () => {
    const { jobs } = selectedJobsV116(state(node), { kind: "range", start: range.start - 1, end: range.end - 1 }, appliedMvTrack(node));
    summary.textContent = generationIssueV116(node, jobs)
      || `将依次生成片段 ${range.start} 到片段 ${range.end}。`;
  };
  const commit = (changed) => {
    if (changed === "start" && Number(startSelect.value) > Number(endSelect.value)) endSelect.value = startSelect.value;
    if (changed === "end" && Number(endSelect.value) < Number(startSelect.value)) startSelect.value = endSelect.value;
    range.start = Number(startSelect.value);
    range.end = Number(endSelect.value);
    updateSummary();
    refreshGenerationButtonsV116(node);
    markChanged(node);
  };
  startSelect.onchange = () => commit("start");
  endSelect.onchange = () => commit("end");
  startLabel.append(startSelect);
  endLabel.append(endSelect);
  body.append(startLabel, endLabel, summary);
  dialog.append(header, body);
  overlay.append(dialog);
  document.body.append(overlay);
  const dismiss = () => { overlay.remove(); previousFocus?.focus(); };
  close.onclick = dismiss;
  closeOnOutsideClick(overlay, dismiss);
  overlay.onkeydown = (event) => {
    event.stopPropagation();
    if (event.key === "Escape") return dismiss();
    if (event.key !== "Tab") return;
    const focusable = [close, startSelect, endSelect].filter((item) => !item.disabled);
    const first = focusable[0], last = focusable.at(-1);
    if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus(); }
    else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus(); }
  };
  updateSummary();
  startSelect.focus();
}

function generationIssueV116(node, jobs) {
  const supported = supportsContinuation(node);
  if (jobs[0].mvAudio && currentMode(node) !== MODES.REF2VA) return "MV 参考音频需要使用参考生视频模式（Ref2VA）。";
  if (jobs[0].mvAudio && generationFps(node) !== 24) return "MV 生成需要 24 FPS。";
  const first = jobs[0];
  if (supported && first.segment.continuation_mode === "previous") {
    const number = first.segment_number;
    return number > 1
      ? `片段 ${number} 需要续接片段 ${number - 1}，请将前一段纳入本次生成，或为片段 ${number} 上传续写源。`
      : "片段 1 需要上传续写源，或关闭该片段的续写。";
  }
  const missing = supported && jobs.find(({ segment }) =>
    segment.continuation_mode === "upload" && !segment.continuation_source);
  if (missing) return `片段 ${missing.segment_number} 需要上传续写源。`;
  const continues = (segment) => segment.continuation_mode === "previous" || segment.continuation_mode === "upload";
  const hasChain = supported && jobs.some(({ segment }) => continues(segment));
  if (hasChain && generationFps(node) !== 24) return "续写需要将帧率设为 24 FPS。";
  const config = contSettings(node);
  const secondPass = secondPassEnabledValue(node);
  const firstStandalone = firstPassSaveWidget(node)?.control.value;
  const secondStandalone = secondPass && secondPassSaveWidget(node)?.control.value;
  const hasStandalone = jobs.some(({ segment }, index) => !supported ||
    (!continues(segment) && jobs[index + 1]?.segment.continuation_mode !== "previous"));
  if (hasStandalone && !firstStandalone && !secondStandalone) {
    return "本次包含独立片段，请至少开启一项独立保存（一采或已开启二采时的二采）。";
  }
  const firstOutput = firstStandalone || (hasChain && config.merge_first_enabled);
  const secondOutput = secondPass && (secondStandalone || (hasChain && config.merge_second_enabled));
  if (secondPass && !secondOutput) {
    return hasChain
      ? "请开启二采独立保存或二采合并保存。"
      : "所选片段没有续写组，请开启二采独立保存。";
  }
  if (!firstOutput && !secondOutput) {
    return hasChain
      ? "请开启一采独立保存或一采合并保存。"
      : "所选片段没有续写组，请开启一采独立保存。";
  }
  return "";
}

function refreshGenerationButtonsV116(node) {
  const snapshot = state(node);
  const range = customRangeSettingsV116(node);
  const selections = [
    [node.__v116QueueButton, { kind: "current" }, "当前片段"],
    [node.__v116QueueAllButton, { kind: "all" }, "全部片段"],
    [node.__v116QueueRangeButton, { kind: "range", start: range.start - 1, end: range.end - 1 }, `片段 ${range.start}–${range.end}`],
  ];
  const messages = new Map();
  for (const [button, selection, label] of selections) {
    if (!button) continue;
    const { jobs } = selectedJobsV116(snapshot, selection, appliedMvTrack(node));
    const issue = generationIssueV116(node, jobs);
    button.disabled = Boolean(node.__v116QueueBusy || issue);
    button.title = issue;
    if (issue) {
      if (!messages.has(issue)) messages.set(issue, []);
      messages.get(issue).push(label);
    }
  }
  const settingsButton = node.__v116RangeSettingsButton;
  node.__h3V116Mv?.refresh();
  if (settingsButton) {
    settingsButton.disabled = Boolean(node.__v116QueueBusy);
    settingsButton.textContent = `设置 ${range.start}–${range.end}`;
  }
  const hint = node.__v116BatchGuardHint;
  if (hint) {
    hint.hidden = messages.size === 0;
    hint.textContent = [...messages].map(([issue, labels]) => `${labels.join("、")}：${issue}`).join("\n");
  }
}
function secondResumeState(node) {
  const value = node.properties?.[SECOND_RESUME_PROP];
  return value && typeof value === 'object' && value.chain_id && Array.isArray(value.jobs) ? value : null;
}

function setSecondResumeState(node, value) {
  if (value) node.properties[SECOND_RESUME_PROP] = value;
  else delete node.properties[SECOND_RESUME_PROP];
  refreshSecondResumeButton(node);
  markChanged(node);
}

function refreshSecondResumeButton(node) {
  const only = node.__v116ResumeOnlyButton;
  const following = node.__v116ResumeFollowingButton;
  if (!only || !following) return;
  const recovery = secondResumeState(node);
  const failedSegment = recovery?.failed_segment_number || recovery?.failed_index;
  const first = recovery ? recovery.failed_index - 1 : 0;
  const onlyIssue = recovery ? recoveryOutputIssueV116(node, recovery, first, first + 1) : '';
  const followingIssue = recovery ? recoveryOutputIssueV116(node, recovery, first, recovery.jobs.length) : '';
  const unavailable = Boolean(node.__v116QueueBusy || !recovery);
  only.disabled = unavailable || Boolean(onlyIssue);
  following.disabled = unavailable || Boolean(followingIssue);
  only.title = onlyIssue || '只重跑报错片段的二采；成功后结束本批次，不提交后续片段';
  following.title = followingIssue || '重跑报错片段的二采；成功后继续提交该批次后续片段';
  only.textContent = recovery ? `▶ 继续第 ${failedSegment} 段二采` : '▶ 继续二采';
  following.textContent = recovery
    ? `▶ 继续第 ${failedSegment} 段二采及后续批量`
    : '▶ 继续二采及后续批量';
}

async function assertEmptyQueueV116() {
  const response = await fetch('/queue', { cache: 'no-store' });
  if (!response.ok) throw new Error('无法读取 ComfyUI 队列');
  const q = await response.json();
  if (q.queue_running.length || q.queue_pending.length) throw new Error('队列中已有任务，请完成后再继续');
}

function buildReplayQueueV116(node, openOriginal) {
  const property = 'minimax_h3_v116_replay_queue';
  const items = () => node.properties[property] ||= [];
  const key = entry => entry.merge_id || entry.archive_id;
  const selected = new Set();
  const panel = document.createElement('section');
  panel.className = 'h3-v116-replay-queue';
  const title = document.createElement('strong');
  title.textContent = '二采队列';
  const controls = document.createElement('div');
  controls.className = 'h3-v116-replay-actions';
  const selectLabel = document.createElement('label');
  const selectAll = document.createElement('input');
  selectAll.type = 'checkbox';
  selectLabel.append(selectAll, ' 全选');
  const runAll = makeButton('全部二采', 'generate-all');
  const runSelected = makeButton('二采选中项', 'generate-all');
  const removeSelected = makeButton('删除选中项');
  controls.append(selectLabel, runAll, runSelected, removeSelected);
  const list = document.createElement('div');
  list.className = 'h3-v116-replay-list';
  const feedback = document.createElement('div');
  feedback.setAttribute('role', 'status');
  panel.append(title, controls, list, feedback);
  let running = false;

  function sync() {
    const total = items().length;
    selectAll.checked = total > 0 && selected.size === total;
    selectAll.indeterminate = selected.size > 0 && selected.size < total;
    selectAll.disabled = running || !total;
    runAll.disabled = running || !total;
    runSelected.disabled = removeSelected.disabled = running || !selected.size;
  }

  function renderQueue() {
    list.replaceChildren();
    if (!items().length) list.textContent = '从生成历史添加片段。二采使用当前工作流的设置。';
    for (const entry of items()) {
      const id = key(entry);
      const row = document.createElement('div');
      row.className = 'h3-v116-replay-item';
      const box = document.createElement('input');
      box.type = 'checkbox';
      box.checked = selected.has(id);
      box.disabled = running;
      row.title = 'Ctrl＋左键切换单条，Shift＋左键选取连续范围';
      row.dataset.archiveId = id;
      bindListSelection(row, box, id, () => items().map(key), selected,
        (id, checked) => { if (checked) selected.add(id); else selected.delete(id); },
        () => {
          for (const item of list.children) {
            const checked = selected.has(item.dataset.archiveId);
            item.classList.toggle('selected', checked);
            item.querySelector('input').checked = checked;
          }
          sync();
        });
      row.classList.toggle('selected', box.checked);
      const text = document.createElement('span');
      const date = new Date(entry.created_at).toLocaleString('zh-CN', { hour12: false });
      const prompt = Array.from(entry.prompt.replace(/\s+/g, ' ').trim());
      const preview = prompt.slice(0, 36).join('') + (prompt.length > 36 ? '…' : '');
      text.textContent = `${date} · ${entry.merge_id ? `合并 ${entry.segment_count} 段 · ` : ''}${entry.seconds} 秒 · ${preview}`;
      text.title = entry.prompt;
      box.setAttribute('aria-label', `选择 ${text.textContent}`);
      const generate = makeButton('生成', 'generate-all');
      generate.disabled = running;
      generate.onclick = () => run([entry]);
      const remove = makeButton('移除');
      remove.disabled = running;
      remove.onclick = () => removeItems(new Set([id]));
      const original = makeButton('查看 Latent 原片');
      original.onclick = () => openOriginal(entry.archive_id);
      original.hidden = Boolean(entry.merge_id);
      row.append(box, generate, remove, original, text);
      list.append(row);
    }
    sync();
  }

  function removeItems(ids) {
    node.properties[property] = items().filter(entry => !ids.has(key(entry)));
    for (const id of ids) selected.delete(id);
    renderQueue();
    markChanged(node);
  }

  async function run(entries) {
    if (running || node.__v116QueueBusy || !entries.length) return;
    running = node.__v116QueueBusy = true;
    node.__v116Stop = false;
    renderQueue();
    refreshGenerationButtonsV116(node);
    refreshSecondResumeButton(node);
    try {
      await assertEmptyQueueV116();
      syncRuntimeWidgets(node);
      const { output: graph } = await app.graphToPrompt();
      upgradeV116Prompt(graph);
      const { api } = await import('../../scripts/api.js');
      const failures = [];
      let completed = 0;
      let attempted = 0;
      for (const [index, entry] of entries.entries()) {
        if (node.__v116Stop) break;
        attempted++;
        feedback.textContent = `正在二采 ${index + 1}/${entries.length}…`;
        let chainId;
        try {
          const kind = entry.merge_id ? 'merged' : 'latent';
          const response = await fetch(`/minimax_h3/v116/history/${kind}/${encodeURIComponent(key(entry))}/replay`, {
            method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ graph, easy_id: String(node.id) }),
          });
          const data = await response.json();
          if (!response.ok || !data.ok) throw new Error(data.error || `HTTP ${response.status}`);
          chainId = data.chain_id;
          const prompts = data.prompts || [data.prompt];
          let clip = 0;
          for (const prompt of prompts) {
            if (node.__v116Stop) break;
            if (entry.merge_id) feedback.textContent = `正在二采合并记录 ${index + 1}/${entries.length} · 片段 ${clip + 1}/${prompts.length}`;
            await submitAndWaitV116(prompt, undefined, api.clientId);
            clip++;
          }
          if (clip === prompts.length) {
            completed++;
            chainId = null;
          }
        } catch (error) {
          failures.push(`第 ${index + 1} 条：${error.message || error}`);
        } finally {
          if (chainId) {
            try {
              await assertEmptyQueueV116();
              await clearStandaloneRecoveryV116(chainId, 1);
            } catch (_) { /* A submitted segment may still be saving its cache. */ }
          }
        }
      }
      const stopped = entries.length - attempted;
      feedback.textContent = `已完成 ${completed}/${entries.length} 条二采。${stopped ? ` ${stopped} 条未提交。` : ''}${failures.length ? ' ' + failures.join('；') : ''}`;
    } catch (error) {
      feedback.textContent = error.message || String(error);
    } finally {
      running = node.__v116QueueBusy = false;
      renderQueue();
      refreshGenerationButtonsV116(node);
      refreshSecondResumeButton(node);
    }
  }

  selectAll.onchange = () => {
    selected.clear();
    if (selectAll.checked) for (const entry of items()) selected.add(key(entry));
    renderQueue();
  };
  runAll.onclick = () => run(items().slice());
  runSelected.onclick = () => run(items().filter(entry => selected.has(key(entry))));
  removeSelected.onclick = () => removeItems(new Set(selected));
  renderQueue();

  return { panel, add(entries) {
    if (running) throw new Error('请等当前二采队列完成');
    const known = new Set(items().map(key));
    let added = 0;
    for (const { id, merged, archive_id, segment_count, created_at, seconds, prompt } of entries) {
      const item = { archive_id, created_at, seconds, prompt };
      if (merged) Object.assign(item, { merge_id: id, segment_count });
      if (known.has(key(item))) continue;
      known.add(key(item));
      items().push(item);
      added++;
    }
    renderQueue();
    if (added) markChanged(node);
    return added;
  } };
}

function configureSegmentGraphV116(graph, node, segment, runtime, mvAudio = null) {
  upgradeV116Prompt(graph);
  const inputs = graph[String(node.id)]?.inputs;
  if (!inputs) throw new Error('当前 API 图找不到 v1.16 提示词节点');
  const secondPassEnabled = secondPassEnabledValue(node);
  inputs.second_pass_enabled = secondPassEnabled;
  for (const item of Object.values(graph)) {
    if (item.class_type === SECOND_PASS_SWITCH_CLASS) item.inputs['开启二采'] = secondPassEnabled;
    if (item.class_type === FIRST_PASS_SAVE_CLASS) item.inputs['开启二采'] = secondPassEnabled;
    if (item.class_type === SECOND_PASS_SAVE_CLASS || item.class_type === LEGACY_SECOND_PASS_SAVE_CLASS) {
      item.class_type = SECOND_PASS_SAVE_CLASS;
      item.inputs.second_pass_enabled = secondPassEnabled;
      item.inputs['开启保存二采'] = secondPassEnabled && !!item.inputs['开启保存二采'];
    }
  }
  inputs.prompt = segment.prompt;
  inputs.seconds = segment.seconds;
  inputs.media_manifest = JSON.stringify(activeManifest(node, segment, mvAudio));
  if (mvAudio) {
    inputs.mode = currentMode(node);
    let nextId = Math.max(0, ...Object.keys(graph).map(Number).filter(Number.isFinite)) + 1;
    for (const item of Object.values(graph)) {
      const slot = item.class_type === FIRST_PASS_SAVE_CLASS ? '一采视频'
        : item.class_type === SECOND_PASS_SAVE_CLASS ? 'video' : null;
      if (!slot || !item.inputs[slot]) continue;
      const trimId = String(nextId++);
      graph[trimId] = { class_type: 'gosick_233_TrimMvV116',
        inputs: { video: item.inputs[slot], h3_context: [String(node.id), 1] } };
      item.inputs[slot] = [trimId, 0];
    }
  }
  if (runtime.archive_id) {
    const prepare = Object.entries(graph).find(([, item]) =>
      item.class_type === 'gosick_233_PrepareSecondV116' && item.inputs.h3_context?.[0] === String(node.id));
    if (!prepare?.[1].inputs.latent) throw new Error('找不到一采 Latent 连线');
    const id = String(Math.max(0, ...Object.keys(graph).map(Number).filter(Number.isFinite)) + 1);
    graph[id] = {
      class_type: 'gosick_233_ArchiveFirstV116',
      inputs: {
        latent: runtime.resume_second ? [prepare[0], 0] : prepare[1].inputs.latent,
        h3_context: prepare[1].inputs.h3_context,
        archive_id: runtime.archive_id,
      },
    };
  }
  inputs.continuation_config = JSON.stringify(runtime);
  return inputs;
}

function pruneFirstPassOutputsV116(graph) {
  for (const [id, item] of Object.entries(graph)) {
    if (item.class_type === 'gosick_233_MiniMaxH3ConditionalFirstPassSaveVideo') {
      delete graph[id];
      continue;
    }
    if (item.class_type === 'gosick_233_SaveChainV116' && item.inputs?.branch === 'first') delete graph[id];
  }
}

async function submitAndWaitV116(graph, workflow, clientId) {
  const response = await fetch('/prompt', {
    method: 'POST',
    headers: {'Content-Type':'application/json'},
    body: JSON.stringify({prompt:graph, client_id:clientId, extra_data:{extra_pnginfo:{workflow}}}),
  });
  const result = await response.json();
  if (!response.ok || result.error || !result.prompt_id) throw new Error(JSON.stringify(result.error || result));
  for (;;) {
    await new Promise(resolve => setTimeout(resolve, 2000));
    const historyResponse = await fetch(`/history/${result.prompt_id}`, { cache: 'no-store' });
    if (!historyResponse.ok) throw new Error(`无法读取生成状态。Prompt ID: ${result.prompt_id}`);
    const history = (await historyResponse.json())[result.prompt_id];
    if (!history) continue;
    if (history.status?.status_str !== 'success' || !history.status?.completed) {
      const error = new Error(`生成失败。Prompt ID: ${result.prompt_id}`);
      error.promptId = result.prompt_id;
      throw error;
    }
    return result.prompt_id;
  }
}

async function recoveryAvailableV116(chainId, index) {
  try {
    const response = await fetch(`/minimax_h3/v116/recovery/${encodeURIComponent(chainId)}/${index}`, { cache: 'no-store' });
    const data = await response.json();
    return Boolean(response.ok && data.ok && data.available && data.size > 0);
  } catch (_) {
    return false;
  }
}

async function clearStandaloneRecoveryV116(chainId, index) {
  try {
    await fetch(`/minimax_h3/v116/recovery/${encodeURIComponent(chainId)}/${index}`, { method: 'DELETE' });
  } catch (_) {}
}

function selectedJobsV116(snapshot, selection, track) {
  const last = snapshot.segments.length - 1;
  let start = snapshot.active;
  let end = snapshot.active;
  if (selection?.kind === "all") {
    start = 0;
    end = last;
  } else if (selection?.kind === "range") {
    start = Math.max(0, Math.min(last, Number(selection.start) || 0));
    end = Math.max(start, Math.min(last, Number(selection.end) || 0));
  }
  const ranges = track ? mvFrameRanges(snapshot.segments) : [];
  const jobs = snapshot.segments.slice(start, end + 1).map((segment, offset) => {
    const index = start + offset;
    // A selection without the predecessor starts a new chain at its first shot.
    if (track && start > 0 && offset === 0 && segment.continuation_mode === "previous") {
      segment = { ...segment, continuation_mode: "off" };
    }
    return { segment, segment_number: index + 1,
      ...(track ? { mvAudio: mvReferenceAsset(track, ranges[index]) } : {}) };
  });
  return { jobs };
}

function exactMergeTargets(jobs, config) {
  if (config.duration_mode !== EXACT_MERGE_DURATION) return [];
  let seconds = 0;
  return jobs.map(job => {
    seconds += (job.segment || job).seconds;
    return Math.ceil(seconds * 24 - 1e-7);
  });
}

function planSegmentJobsV116(jobs, config, supported) {
  const groups = [];
  for (const job of jobs) {
    if (supported && job.segment.continuation_mode === 'previous') groups.at(-1).push(job);
    else groups.push([job]);
  }
  return groups.flatMap(group => {
    const head = group[0].segment;
    const source = supported && head.continuation_mode === 'upload' ? head.continuation_source : undefined;
    const enabled = group.length > 1 || Boolean(source);
    const chainId = crypto.randomUUID();
    const targets = enabled ? exactMergeTargets(group, config) : [];
    return group.map((job, i) => ({
      ...job,
      continuation: {
        enabled,
        chain_id: chainId,
        index: i + 1,
        total: group.length,
        merge_target_frames: targets[i],
        ...(i === 0 && source ? { source_video: source } : {}),
      },
    }));
  });
}

function recoveryRuntimeV116(recovery, i, mergeTargets = []) {
  const job = recovery.jobs[i];
  if (job.continuation) return job.continuation;
  const segment = job.segment || job;
  const batch = recovery.batch ?? recovery.following;
  return {
    enabled: recovery.supported && ((batch && recovery.config.enabled) || !!segment.continuation_enabled),
    chain_id: recovery.chain_id,
    index: i + 1,
    total: recovery.total,
    merge_target_frames: mergeTargets[i],
    ...(segment.continuation_enabled ? { source_video: segment.continuation_source } : {}),
  };
}

function recoveryOutputIssueV116(node, recovery, start, end) {
  if (!secondPassEnabledValue(node)) return '请先开启二采';
  if (secondPassSaveWidget(node)?.control.value) return '';
  if (recovery.jobs.slice(start, end).some((_, offset) => {
    const runtime = recoveryRuntimeV116(recovery, start + offset);
    return recovery.config.merge_second_enabled && runtime.enabled && runtime.index === runtime.total;
  })) return '';
  return end < recovery.jobs.length
    ? '当前段没有可保存的二采视频，请开启二采独立保存，或选择继续二采及后续批量。'
    : '这次恢复没有可合并保存的二采续写组，请开启二采独立保存。';
}

async function runSegmentsV116(node, selection) {
  captureEditor(node);
  const snapshot = cloneWorkflowData(state(node));
  const selected = selectedJobsV116(snapshot, selection, appliedMvTrack(node));
  const issue = generationIssueV116(node, selected.jobs);
  if (issue) throw new Error(issue);
  const config = cloneWorkflowData(contSettings(node));
  const jobs = planSegmentJobsV116(selected.jobs, config, supportsContinuation(node));
  for (const job of jobs) {
    const error = validateSegment(node, job.segment);
    if (error) throw new Error(`片段 ${job.segment_number}：${error}`);
  }
  await assertEmptyQueueV116();
  setSecondResumeState(node, null);
  syncRuntimeWidgets(node);
  const { api } = await import('../../scripts/api.js');
  const template = await app.graphToPrompt();
  const secondPassEnabled = secondPassEnabledValue(node);
  node.__v116Stop = false;
  for (let i = 0; i < jobs.length; i++) {
    if (node.__v116Stop) throw new Error('已停止提交后续片段');
    const job = jobs[i];
    const s = job.segment;
    const graph = structuredClone(template.output);
    const runtime = {
      ...config,
      ...job.continuation,
      recovery_enabled: secondPassEnabled,
    };
    if (config.archive_first) runtime.archive_id = crypto.randomUUID().replaceAll('-', '');
    configureSegmentGraphV116(graph, node, s, runtime, job.mvAudio);
    status(node, `正在生成片段 ${job.segment_number}（本批次 ${i + 1}/${jobs.length}），完成后才提交下一段…`, 'loading');
    try {
      await submitAndWaitV116(graph, template.workflow, api.clientId);
      if (!runtime.enabled && runtime.recovery_enabled) await clearStandaloneRecoveryV116(runtime.chain_id, runtime.index);
    } catch (error) {
      if (secondPassEnabled && await recoveryAvailableV116(runtime.chain_id, runtime.index)) {
        setSecondResumeState(node, {
          chain_id: runtime.chain_id,
          failed_index: i + 1,
          failed_segment_number: job.segment_number,
          total: jobs.length,
          jobs,
          config,
          failed_prompt_id: error.promptId || '',
          archive_id: runtime.archive_id,
        });
        throw new Error(`片段 ${job.segment_number} 的一采检查点已保留；调整二采参数后可选择“继续二采”或“继续二采及后续批量”。${error.message || error}`);
      }
      throw error;
    }
  }
  const count = jobs.filter(({ continuation }) => continuation.enabled && continuation.index === continuation.total).length;
  const merges = [config.merge_first_enabled && '一采', secondPassEnabled && config.merge_second_enabled && '二采'].filter(Boolean).join('、');
  const rangeLabel = jobs.length > 1 ? `片段 ${jobs[0].segment_number}–${jobs.at(-1).segment_number}` : `片段 ${jobs[0].segment_number}`;
  const saved = count && merges ? `，已保存 ${count} 组${merges}合并视频` : "";
  status(node, `${rangeLabel} 生成完成${saved}`, 'success');
}

async function resumeSecondPassV116(node, continueFollowing) {
  const recovery = cloneWorkflowData(secondResumeState(node));
  if (!recovery) throw new Error('没有可继续的二采任务');
  const failed = recovery.failed_index - 1;
  const end = continueFollowing ? recovery.jobs.length : failed + 1;
  const issue = recoveryOutputIssueV116(node, recovery, failed, end);
  if (issue) throw new Error(issue);
  const mergeTargets = recovery.jobs[failed].continuation ? [] : exactMergeTargets(recovery.jobs, recovery.config);
  const checkpoint = recoveryRuntimeV116(recovery, failed, mergeTargets);
  await assertEmptyQueueV116();
  if (!await recoveryAvailableV116(checkpoint.chain_id, checkpoint.index)) {
    setSecondResumeState(node, null);
    throw new Error('一采恢复检查点不存在或已被清理，不能只继续二采');
  }
  syncRuntimeWidgets(node);
  const { api } = await import('../../scripts/api.js');
  const template = await app.graphToPrompt();
  node.__v116Stop = false;
  for (let i = failed; i < end; i++) {
    if (node.__v116Stop) throw new Error('已停止提交后续片段');
    const job = recovery.jobs[i];
    const segment = job?.segment || job;
    const segmentNumber = job?.segment_number || i + 1;
    const graph = structuredClone(template.output);
    const runtime = {
      ...recovery.config,
      ...recoveryRuntimeV116(recovery, i, mergeTargets),
      recovery_enabled: true,
      resume_second: i === failed,
    };
    if (recovery.config.archive_first) {
      runtime.archive_id = (runtime.resume_second && recovery.archive_id) || crypto.randomUUID().replaceAll('-', '');
    }
    configureSegmentGraphV116(graph, node, segment, runtime, job.mvAudio);
    if (runtime.resume_second) pruneFirstPassOutputsV116(graph);
    status(node, runtime.resume_second
      ? `正在从一采检查点继续片段 ${segmentNumber} 的二采…`
      : `二采恢复成功，正在继续批量片段 ${segmentNumber}…`, 'loading');
    try {
      await submitAndWaitV116(graph, template.workflow, api.clientId);
      if (!runtime.enabled && runtime.recovery_enabled) await clearStandaloneRecoveryV116(runtime.chain_id, runtime.index);
    } catch (error) {
      if (await recoveryAvailableV116(runtime.chain_id, runtime.index)) {
        recovery.chain_id = runtime.chain_id;
        recovery.failed_index = i + 1;
        recovery.failed_segment_number = segmentNumber;
        recovery.failed_prompt_id = error.promptId || '';
        recovery.archive_id = runtime.archive_id;
        setSecondResumeState(node, recovery);
      }
      throw new Error(`片段 ${segmentNumber} 仍未完成，批量继续保持暂停。${error.message || error}`);
    }
  }
  setSecondResumeState(node, null);
  if (!continueFollowing) {
    await clearStandaloneRecoveryV116(checkpoint.chain_id, checkpoint.index);
    status(node, `片段 ${recovery.failed_segment_number || recovery.failed_index} 二采恢复成功；未提交后续批量，本批次缓存已清理`, 'success');
    return;
  }
  const remaining = recovery.total - recovery.failed_index;
  status(node, `片段 ${recovery.failed_segment_number || recovery.failed_index} 二采恢复成功，并已继续完成后续 ${remaining} 个片段`, 'success');
}
