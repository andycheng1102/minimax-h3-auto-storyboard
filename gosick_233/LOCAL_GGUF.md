# 本地 GGUF 通道（进程内推理）改造说明

> 改造日期：2026-12-05　基于：gosick_233 v116　llama-cpp-python 0.3.31

## 这次改了什么

给 gosick_233 的 API 设置新增了一种格式 **「本地 GGUF（进程内）」**，直接复用班长
（ComfyUI-Banzhang）那套挂载策略：模型在 ComfyUI 进程内加载，不经过 HTTP、不占端口、
不需要另起服务。原有的 openai / responses / gemini / ollama 四种格式一行未动，
随时可以切回云端。

提示词优化、分镜、媒体读取、历史记录全部保持原样——它们的入参出参没变，
只是「从哪拿回复」换了。

## 涉及文件

| 文件 | 改动 |
|---|---|
| `h3_local_llm.py` | **新增**，进程内推理后端（约 380 行） |
| `prompt_writer.py` | 3 处：格式白名单加 `local`、模型列表加本地分支、生成调用加 local 分支 |
| `web/minimax_h3_v116_ui.js` | 2 处：文本模型下拉加「本地 GGUF」、选中后禁用地址/Key 输入框 |
| `workflow/MiniMax_H3_Easy_本地GGUF版.json` | **新增**，带备注节点的新工作流 |

备份文件：`prompt_writer.py.bak_localgguf_20261205`、`web/minimax_h3_v116_ui.js.bak_localgguf_20261205`

## 顺带修好的环境问题

`llama-cpp-python 0.3.31` 原本是坏的：`import llama_cpp` 直接报

```
Could not find module 'ggml.dll' (or one of its dependencies)
```

真因不是缺 ggml，而是 `ggml-cuda.dll` 依赖两个不在它自己目录里的 DLL：

- `cublas64_13.dll` —— torch 自带，在 `site-packages/torch/lib`
- `nvcudart_hybrid64.dll` —— 显卡驱动自带，在 `DriverStore/FileRepository/nv_dispi*`

`h3_local_llm._prepare_dll_path()` 会在导入前把这两个目录加进 DLL 搜索路径，
**不复制、不修改任何文件**。这个修复对班长的翻译节点同样生效。

## 怎么用

1. 重启 ComfyUI（Python 改动必须重启）
2. 浏览器 Ctrl+F5 强制刷新
3. 打开提示词节点 → API 设置
4. 文本生成模型 → API 格式选「本地 GGUF（进程内）」
5. 点「拉取模型」→ 选 `Qwen3.5-9B/Qwen3.5-9B-Q8_0.gguf` → 保存

地址和 Key 会自动变灰，不用填。

## 环境变量

| 变量 | 默认 | 说明 |
|---|---|---|
| `H3_LOCAL_CTX` | 32768 | 上下文长度。32K 够日常分镜，调小可省显存 |
| `H3_LOCAL_GPU_LAYERS` | -1 | GPU 层数，-1 = 全部上卡。OOM 时改 24 / 12 |
| `H3_LOCAL_KEEP_LOADED` | 0 | 设 1 则用完不卸载，换速度换显存 |
| `H3_LOCAL_GGUF_DIRS` | 空 | 额外模型目录，多个用 `;` 分隔 |

## 挂载策略（移植自班长）

1. **两档构造**：先试 `flash_attn=True` + q8_0 量化 KV（显存约 f16 一半，能开近 2 倍
   上下文），失败自动回退 f16 KV 无 FA 的普通档。
2. **单模型缓存**：key = 模型路径 + 上下文 + 层数，换任一参数都会淘汰旧 key，
   保证只驻留一个模型。
3. **真卸载**：GGUF 的权重和 KV 在 C 层，只从字典 pop 拿不回显存，必须
   `close()` + 断引用 + `gc.collect()` + `cuda.empty_cache()`。
4. **mmproj 自动配对**：同目录优先、父目录兜底，视觉塔显式 `use_gpu=True`。
5. **枚举值不写死**：用 `getattr(llama_cpp, "GGML_TYPE_Q8_0", 8)`，因为 0.4.x 起
   不再导出这个常量名。

## 修订记录

### 2026-12-05 00:45　修复「请先设置提示词模型 API 地址和模型」

本地模式没有 API 地址，但校验层强制要求 `api_url`，导致 AI 输入面板点生成直接报错。
新增 `prompt_writer._prompt_api_ready(settings)` 统一判断：本地格式只看有没有模型，
其余格式仍要求地址 + 模型。替换了 6 处校验：

| 文件 | 位置 | 对应功能 |
|---|---|---|
| `prompt_writer.py` | `_call_zen` | 生成当前片段提示词 |
| `prompt_writer.py` | `_storyboard_generate` | AI 生成全部片段（旧路径） |
| `h3_prompt_v116.py` | `_generate` | AI 生成全部片段（v116 路径） |
| `h3_prompt_v115.py` | `_generate` | 同上 |
| `h3_prompt_v114.py` | `_generate` | 同上 |
| `h3_prompt_v113.py` | `_generate` | 同上 |

改完必须**重启 ComfyUI** 才生效。

### 2026-12-05 00:52　修复「生成太慢」

实测瓶颈不在推理，在**每次重新加载 9.5GB 模型**：加载 13–15 秒，生成只要 1–3 秒。
原来的 `keep_loaded=False` 让每次调用都完整重载一遍。

改成三级策略：

1. **生成后不卸载**，模型留在显存里复用
2. **空闲 10 分钟自动卸载**（`H3_LOCAL_IDLE_MINUTES`，设 0 恢复立即卸载）
3. **视频采样前主动释放** —— `h3_memory_v116.ReleaseBeforeSamplingV116.release()`
   里调了 `h3_local_llm.release_all()`，不会和视频生成抢显存

效果：第一次 13–15 秒，之后每次 1–3 秒。设 `H3_LOCAL_KEEP_LOADED=1` 可完全常驻不卸载。

### 2026-12-05 01:15　修复「生成成功但输入框是空的」

`_validate_segments` 有三道硬校验，任何一条不过就抛 `StoryboardParseError`，
整个任务被标记为 failed，前端直接 `throw`，**一个字都不会写进输入框**：

1. 不许出现全局提示词
2. 字段名与顺序必须与 `FIELDS` 逐项完全一致（`headings != list(fields)`）
3. 每段必须有 `[Shot 1]`

云端大模型能过，9B 本地模型经常过不了（漏字段、换顺序、把 `[Shot 1]` 写成中文）。
所以症状是「模型明明生成了，但输入框还是空的，只显示格式报错」。

改成**校验失败不弃稿**：

- 新增 `_split_segments()`：先按 `---` 切，再按 `段N` 切，都不行整篇当一段
- 新增 `_lenient_segments()`：保留模型原文，剥掉 `段N` 前缀和代码围栏
- `_validate_segments()` 三道校验全部改为「失败就降级」，并在结果里回传 `warnings`
- 前端 `generateCurrentAiPrompt` 读到 `warnings` 时照常写入，状态栏显示
  「已写入下方文本框（⚠ …），请核对字段」

严格路径仍然保留：模型输出合规时走原逻辑，不加任何警告。

### 2026-12-05 01:30　打通识图 + 可挂载本地 SKILL

**识图（重要更正）**：之前判断"0.3.31 没有 MTMD、识图不可用"是**错的** ——
那条结论抄自班长代码里的注释，实际探测结果是：

```
HANDLERS: [..., 'MTMDChatHandler', 'Qwen35ChatHandler', 'Qwen3VLChatHandler', ...]
HAS_MTMD: True
```

0.3.31 已带 MTMD，而且有 Qwen3.5 专用 handler。实测（造图 + 读字）：

```
输入：一张带红框、蓝圆、两行文字的图
输出：红色矩形边框；左侧实心蓝色圆形；两行灰色文字
      第一行 "H3-2026"，第二行 "RAINY NIGHT"      ← 文字与颜色全部正确
耗时：16.2s（含加载）
```

改动：
- `_build_chat_handler` 优先用 `Qwen35ChatHandler` → `Qwen3VLChatHandler` → `MTMD`，
  并传入两个关键参数：
  - `enable_thinking=False`（`H3_LOCAL_THINKING=1` 可打开）—— Qwen3.5 默认开思考，
    会把"用户要求我…"这类复述混进正文
  - `image_min_tokens=1024 / image_max_tokens=4096` —— llama.cpp 提示 Qwen-VL
    至少 1024 图像 token 才能正确 grounding
- 新增 `_local_vision_model()` + `_analyze_one_image_local()`，识图走本地时
  按 `local::模型名` 单独做缓存，不和云端缓存混用
- UI 里「图片识别模型」也放开「本地 GGUF」选项
- `_storyboard_vision_settings` 不再强制要求 `vision_api_url`

**本地 SKILL 挂载**：`H3_SKILL_DIR` 指向含 `SKILL.md` 的目录即可覆盖默认的
南风分镜规则，目录结构需与原来一致：

```
<你的技能目录>/
  SKILL.md
  references/
    ref-en.txt      # Ref2VA 用
    base-en.txt     # T2VA/I2VA/FL2VA/L2VA 用
```

### 2026-12-05 01:33　「优化后卸载」开关对本地生效

原来这个开关只对 Ollama 有意义，走本地 GGUF 时完全没人读它，勾着也不会有任何变化。
现在接上了，并改成通用语义：

| 界面文案 | 勾选 | 不勾（默认） |
|---|---|---|
| 优化后立即卸载本地模型（下次需重新加载） | 生成完立刻释放显存，下次重载 9.5GB | 空闲 10 分钟才释放，连续出稿快 |

默认改为**不勾**：本地重载要十几秒，默认"立即卸载"会让每次生成都很慢；
而且跑视频前 `ReleaseBeforeSamplingV116` 已经会自动释放，不需要靠这个开关兜底。

对应实现：`generate_chat(immediate_unload=...)`，由 `_local_prompt_api` 从
`settings["unload_ollama_after_optimize"]` 传入。

### 2026-12-05 01:41　修复「保存按钮点了没反应」

`save.onclick` 第一行就是 `if (!url || !model) 拦截`，本地模式没有 URL，
所以**保存永远被拦下**，界面一直显示"请先完整配置文本生成模型"。
识图那栏同样有这个问题（`visionStarted && !url` → 报配置不完整）。

改成按格式区分：

```js
const textIsLocal = textProvider.format.value === "local";
if ((!textIsLocal && !url) || !model) { ... }
```

同时把 mmproj 配对关系显示出来：`models/fetch` 在本地模式下多回传一个 `note`
字段（如 `Qwen3.5-9B-Q8_0.gguf ← mmproj-BF16.gguf`），状态栏会显示
「已拉取 1 个模型（已配对：…）」。

## 已知限制

- **识图已打通**（2026-12-05 01:30 起）。走的是进程内多模态 handler，配对同目录
  mmproj 即可。识图前模型要整份加载，首次会慢十几秒。
- **主线程阻塞**：加载模型时 ComfyUI 界面会卡住 5–15 秒，这是进程内加载的固有代价。
- **显存竞争**：9B Q8 约占 10–11GB，与 H3 视频生成共用一张卡。默认用完即卸载，
  如果同时跑视频生成，建议先把提示词生成完再排队。
- **上游更新会覆盖**：`prompt_writer.py` 和 UI 文件是作者在迭代的。更新节点后，
  把上面的 5 处改动按本文件重新应用一遍；`h3_local_llm.py` 是独立文件，不受影响。

## 验证记录

### 端到端（真实调用 `_generate`，桩替换 ComfyUI server）

| 链路 | 输入 | 结果 |
|---|---|---|
| 文本生成 | 巨龙 + 修仙者，t2va，5s | 1 段 1026 字，`warnings: []`，官方六段格式合规 |
| 识图（任务路径） | ref2va + 真图（蓝圆/红框/H3-2026/RAINY NIGHT） | 1 段 872 字，`warnings: []`，画面要素全部读对 |
| 识图（节点直跑路径） | 直接调 `_analyze_one_image` | 918 字描述，文字与颜色正确 |
| 解析降级 | 4 种畸形输出 | 全部保留原文，不弃稿 |

### 单元

```
MODELS: ['Qwen3.5-9B/Qwen3.5-9B-Q8_0.gguf']     # 去重生效
LOAD: 13–15s  →  RUN: 1–3s                      # 常驻后不再重载
推理后显存: 30347MB → 30671MB 空闲               # 自动归还
```

### 尚未验证（需要真人操作）

- 浏览器点「生成当前片段提示词」→ 文本落进输入框的最后一环
- 跑一次完整视频，确认 `ReleaseBeforeSamplingV116` 会释放本地模型

```
MODELS: ['Qwen3.5-9B/Qwen3.5-9B-Q8_0.gguf']
STATUS: llama-cpp-python: 0.3.31 | GGUF 目录: E:\ComfyUI\models\llm\GGUF, E:\ComfyUI\models\llm
        | 可用模型: 1 个 | 上下文: 2048 | GPU 层数: 0 | 用完保留: 否
ELAPSED: 23.3s   （CPU 模式，max_tokens=48）
OUTPUT: 雨夜霓虹街道，一人撑伞缓行，镜头缓慢跟随。
```

GPU 模式未测：测试时 ComfyUI 占用 27GB，仅剩 5GB 显存，强行加载会 OOM。
按官方数据，5090 32GB 跑 9B Q8 单流约 100–150 tok/s。
