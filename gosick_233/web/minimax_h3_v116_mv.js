import { closeOnOutsideClick } from "./minimax_h3_v116_dialog.js";

const MV_PROP = "minimax_h3_v116_mv";
const FPS = 24;
const EXAMPLE_URL = new URL("./minimax_h3_v116_mv_example.txt", import.meta.url);

export function parseMvScript(script, maxSegments) {
  const blocks = script.trim().split(/^\s*===[ \t]*$/m).map((block) => block.trim()).filter(Boolean);
  if (!blocks.length || blocks.length > maxSegments) throw new Error(`请输入 1–${maxSegments} 段剧本。`);
  return blocks.map((block, index) => {
    const match = /^&\s*(\d+(?:\.\d+)?|\.\d+)\s*&\s*@(cut|continue)@\s*([\s\S]+)$/i.exec(block);
    if (!match || !match[3].trim()) {
      throw new Error(`第 ${index + 1} 段请以 &秒数& @cut@ 或 &秒数& @continue@ 开头，并填写提示词。`);
    }
    const seconds = Number(match[1]);
    if (seconds < 5 / FPS || seconds > 30) {
      throw new Error(`第 ${index + 1} 段时长须在 0.21–30 秒之间。`);
    }
    const continuing = match[2].toLowerCase() === "continue";
    if (!index && continuing) throw new Error("第一段请使用 @cut@，从一组新镜头开始。");
    return { seconds, continuing, prompt: match[3].trim() };
  });
}

export function appliedMvTrack(node) {
  return node.properties?.[MV_PROP]?.appliedTrack;
}

export function clearAppliedMv(node) {
  if (node.properties?.[MV_PROP]) delete node.properties[MV_PROP].appliedTrack;
}

export function mvFrameRanges(segments) {
  let start = 0;
  return segments.map((segment) => {
    const frames = segment.seconds * FPS;
    const whole = Math.floor(frames);
    // Match the workflow's Python round(), including half-frame ties.
    const rounded = frames - whole === 0.5 ? whole + (whole % 2) : Math.round(frames);
    const end = start + Math.max(1, rounded);
    const range = { start, end };
    start = end;
    return range;
  });
}

function formatPlaybackTime(seconds) {
  const total = Math.floor(Number.isFinite(seconds) ? seconds : 0);
  const minutes = Math.floor(total / 60);
  return `${minutes}:${String(total % 60).padStart(2, "0")}`;
}

function buildMvPlayer(audio, makeButton) {
  const player = document.createElement("div");
  player.className = "h3-v116-mv-player";
  player.setAttribute("role", "group");
  player.setAttribute("aria-label", "试听 MV 音乐");
  const play = makeButton("", "h3-v116-mv-play");
  const makeRange = (label, max, step, className) => {
    const slider = document.createElement("input");
    slider.type = "range";
    slider.min = "0";
    slider.max = max;
    slider.step = step;
    slider.className = className;
    slider.title = label;
    slider.setAttribute("aria-label", label);
    return slider;
  };
  const seek = makeRange("试听进度", "1", "any", "h3-v116-mv-seek");
  const time = document.createElement("span");
  time.className = "h3-v116-mv-time";
  const volumeGroup = document.createElement("div");
  volumeGroup.className = "h3-v116-mv-volume";
  const mute = makeButton("静音");
  const volume = makeRange("试听音量", "1", "0.01", "h3-v116-mv-volume-level");
  volumeGroup.append(mute, volume);
  player.append(audio, play, seek, time, volumeGroup);

  const paintSlider = (slider, fraction) => slider.style.setProperty("--h3-mv-fill", `${fraction * 100}%`);
  const update = () => {
    const ready = Number.isFinite(audio.duration) && audio.duration > 0 && !audio.error;
    const playing = !audio.paused && !audio.ended;
    play.disabled = !ready;
    seek.disabled = !ready;
    play.dataset.playing = String(playing);
    play.title = playing ? "暂停试听" : "播放音乐";
    play.setAttribute("aria-label", play.title);
    seek.max = ready ? String(audio.duration) : "1";
    seek.value = ready ? String(audio.currentTime) : "0";
    time.textContent = audio.error ? "无法试听"
      : `${formatPlaybackTime(audio.currentTime)} / ${ready ? formatPlaybackTime(audio.duration) : "–:––"}`;
    seek.setAttribute("aria-valuetext", time.textContent);
    paintSlider(seek, ready ? audio.currentTime / audio.duration : 0);
  };
  const updateVolume = () => {
    mute.textContent = audio.muted ? "取消静音" : "静音";
    mute.setAttribute("aria-pressed", String(audio.muted));
    volume.value = String(audio.volume);
    paintSlider(volume, audio.volume);
  };
  for (const event of ["loadedmetadata", "durationchange", "emptied", "timeupdate", "play", "pause", "ended", "error"]) {
    audio.addEventListener(event, update);
  }
  audio.addEventListener("volumechange", updateVolume);
  play.onclick = async () => {
    if (!audio.paused) {
      audio.pause();
      return;
    }
    try {
      await audio.play();
    } catch (error) {
      if (error.name !== "AbortError") time.textContent = "无法试听";
    }
  };
  seek.oninput = () => { audio.currentTime = seek.valueAsNumber; update(); };
  mute.onclick = () => { audio.muted = !audio.muted; };
  volume.oninput = () => {
    audio.volume = volume.valueAsNumber;
    audio.muted = false;
  };
  for (const event of ["keydown", "keyup"]) player.addEventListener(event, (key) => key.stopPropagation());
  update();
  updateVolume();
  return player;
}

function openMvFormat(opener, makeButton) {
  const dialog = document.createElement("dialog");
  dialog.className = "h3-v116-mv-format-dialog";
  dialog.setAttribute("aria-label", "MV 剧本格式说明");
  const title = document.createElement("h2");
  title.textContent = "MV 剧本格式说明";
  const close = makeButton("关闭");
  const header = document.createElement("header");
  header.append(title, close);

  const rules = `# 格式说明：

# 用&X& 开头，X代表该段时长

# 接 @cut@ 代表该段不续接，使用新分镜

# 接 @continue@ 代表该段续接上一段视频

# 每一段用===隔开

# 所以格式分为：

# 第一种：

# ===

# &10&

# @continue@

# 第二种：

# ===

# &10&

# @cut@`;
  const feedback = document.createElement("span");
  feedback.setAttribute("role", "status");
  async function copy(text, label) {
    try {
      await navigator.clipboard.writeText(text);
      feedback.textContent = `已复制${label}`;
    } catch {
      feedback.textContent = "剪贴板暂不可用，可选中文本后按 Ctrl+C。";
    }
  }

  const fields = document.createElement("div");
  fields.className = "h3-v116-mv-format-fields";
  function addField(label, buttonText, value, rows) {
    const field = document.createElement("section");
    const heading = document.createElement("div");
    const name = document.createElement("strong");
    name.textContent = label;
    const button = makeButton(buttonText);
    const box = document.createElement("textarea");
    box.rows = rows;
    box.readOnly = true;
    box.spellcheck = false;
    box.value = value;
    box.setAttribute("aria-label", label);
    button.onclick = () => copy(box.value, label);
    heading.append(name, button);
    field.append(heading, box);
    fields.append(field);
    return { box, button };
  }
  addField("编写规则", "复制说明", rules, 6);
  const example = addField("完整示例", "复制示例", "", 14);
  example.box.placeholder = "正在加载示例…";
  example.button.disabled = true;

  const footer = document.createElement("footer");
  const copyAll = makeButton("复制说明和示例");
  copyAll.disabled = true;
  copyAll.onclick = () => copy(`${rules}\n\n完整示例\n\n${example.box.value}`, "说明和示例");
  const hint = document.createElement("span");
  hint.className = "h3-v116-mv-format-hint";
  hint.textContent = "可复制给 AI 学习，按此格式编写提示词。";
  footer.append(copyAll, hint, feedback);
  dialog.append(header, fields, footer);
  close.onclick = () => dialog.close();
  closeOnOutsideClick(dialog, () => dialog.close(), event => {
    if (event.target !== dialog) return false;
    const rect = dialog.getBoundingClientRect();
    return event.clientX < rect.left || event.clientX > rect.right ||
      event.clientY < rect.top || event.clientY > rect.bottom;
  });
  dialog.addEventListener("close", () => {
    dialog.remove();
    opener.focus();
  }, { once: true });
  document.body.append(dialog);
  dialog.showModal();
  close.focus();

  fetch(EXAMPLE_URL).then(response => {
    if (!response.ok) throw new Error();
    return response.text();
  }).then(text => {
    example.box.value = text;
    example.button.disabled = copyAll.disabled = false;
  }).catch(() => {
    example.box.placeholder = "示例加载失败，请重新打开。";
  });
}

export function buildMvPanel(node, { maxSegments, makeButton, uploadOne, assetUrl, onApply, onChange }) {
  const data = () => (node.properties[MV_PROP] ||= {});
  const panel = document.createElement("section");
  panel.className = "h3-v116-ai-panel h3-v116-mv-panel";
  const header = document.createElement("header");
  const title = document.createElement("strong");
  title.textContent = "导入 MV 剧本";
  const collapse = makeButton("展开");
  collapse.classList.add("h3-v116-ai-collapse");
  header.append(title, collapse);

  const body = document.createElement("div");
  body.className = "h3-v116-ai-body";
  const label = document.createElement("label");
  label.textContent = "MV 剧本";
  const script = document.createElement("textarea");
  script.className = "h3-v116-ai-idea";
  script.rows = 6;
  script.spellcheck = false;
  script.placeholder = "粘贴完整剧本";
  label.append(script);

  const format = makeButton("格式说明", "subtle h3-v116-mv-format-trigger");
  format.setAttribute("aria-haspopup", "dialog");
  format.onclick = () => openMvFormat(format, makeButton);

  const music = document.createElement("div");
  music.className = "h3-v116-ai-actions h3-v116-mv-track";
  const upload = makeButton("上传音乐");
  const input = document.createElement("input");
  input.type = "file";
  input.accept = "audio/*,.mp3,.wav,.flac,.m4a,.ogg,.opus,.aac";
  input.hidden = true;
  const filename = document.createElement("span");
  filename.className = "h3-v116-mv-filename";
  const audio = document.createElement("audio");
  audio.hidden = true;
  audio.preload = "metadata";
  const player = buildMvPlayer(audio, makeButton);
  music.append(upload, input, filename);

  const actions = document.createElement("div");
  actions.className = "h3-v116-ai-actions";
  const apply = makeButton("应用到全部片段");
  const exit = makeButton("退出 MV");
  const active = document.createElement("span");
  actions.append(apply, exit, active);
  const feedback = document.createElement("div");
  feedback.className = "h3-v116-ai-status";
  feedback.setAttribute("aria-live", "polite");
  body.append(label, format, music, player, actions, feedback);
  panel.append(header, body);

  const message = (text, kind = "") => {
    feedback.textContent = text;
    feedback.dataset.kind = kind;
  };
  let uploading = false;
  const refresh = () => {
    const saved = data();
    const collapsed = saved.collapsed !== false;
    panel.classList.toggle("collapsed", collapsed);
    collapse.textContent = collapsed ? "展开" : "折叠";
    collapse.setAttribute("aria-expanded", String(!collapsed));
    title.textContent = saved.appliedTrack ? "导入 MV 剧本 · 已应用" : "导入 MV 剧本";
    if (script.value !== (saved.script || "")) script.value = saved.script || "";
    filename.textContent = saved.track?.filename || "尚未上传音乐";
    filename.title = saved.track?.filename || "";
    const source = saved.track ? assetUrl(saved.track) : "";
    if (source && audio.getAttribute("src") !== source) audio.src = source;
    if (!source && audio.hasAttribute("src")) {
      audio.removeAttribute("src");
      audio.load();
    }
    player.hidden = !source;
    exit.hidden = !saved.appliedTrack;
    active.textContent = saved.appliedTrack
      ? `各段参考音频 1 · ${saved.appliedTrack.filename} · 续接 5 帧`
      : "应用后替换主界面的片段。";
    upload.disabled = uploading;
    apply.disabled = uploading || !!node.__v116QueueBusy;
    exit.disabled = !!node.__v116QueueBusy;
  };
  collapse.onclick = () => {
    data().collapsed = data().collapsed === false;
    if (data().collapsed) audio.pause();
    refresh();
    onChange();
  };
  script.oninput = () => { data().script = script.value; onChange(); };
  for (const event of ["keydown", "keyup"]) script.addEventListener(event, (key) => key.stopPropagation());
  upload.onclick = () => input.click();
  input.onchange = async () => {
    const file = input.files[0];
    if (!file) return;
    uploading = true;
    refresh();
    message("正在上传音乐…", "loading");
    try {
      data().track = await uploadOne(file);
      onChange();
      message("音乐已上传，可以试听。", "success");
    } catch (error) {
      message(`上传失败：${error.message}`, "error");
    } finally {
      uploading = false;
      input.value = "";
      refresh();
    }
  };
  apply.onclick = () => {
    try {
      const { track } = data();
      if (!track) throw new Error("请先上传音乐。");
      const entries = parseMvScript(script.value, maxSegments);
      const seconds = entries.reduce((sum, entry) => sum + entry.seconds, 0);
      if (Number.isFinite(audio.duration) && audio.duration + 1 / FPS < seconds) {
        throw new Error(`剧本共 ${seconds.toFixed(2)} 秒，音乐只有 ${audio.duration.toFixed(2)} 秒。`);
      }
      onApply(entries);
      data().appliedTrack = { ...track };
      refresh();
      onChange(true);
      message(`已写入 ${entries.length} 段，配乐已按剧本分配到各段参考音频 1。`, "success");
    } catch (error) {
      message(error.message, "error");
    }
  };
  exit.onclick = () => {
    clearAppliedMv(node);
    refresh();
    onChange(true);
    message("已退出 MV，主界面的片段可继续编辑和生成。");
  };
  refresh();
  return { panel, refresh, pause: () => audio.pause() };
}
