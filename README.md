# MiniMax-H3 自动分镜工作流（ComfyUI 节点包合集）

一套面向 **MiniMax-H3 文生视频 / 图生视频** 的本地短剧生产节点合集，核心能力是「**AI 自己决定分几段，再逐段写提示词**」，并让导演风格真正约束运镜。

版本：**v1.17**（基于 gosick_233 v1.16 深度增强）

---

## 包含内容

| 目录 | 说明 | 版本 |
|---|---|---|
| `gosick_233/` | H3 一体化节点（本次主要增强对象），含自动分镜与 UI | v1.16 + 本项目改造 |
| `ComfyUI-H3-Multishot/` | H3 多镜头连贯生成（身份/声音/构图跨镜头延续） | 2.7.2 |
| `ComfyUI-KJNodes/` | 通用工具节点（kijai 出品） | 随包 |
| `nanfeng_prompt_nodes/` | 南风分镜提示词规则（`storyboard-skill/SKILL.md` 被 gosick_233 读取） | 随包 |

> 注意：`gosick_233` 的 AI 分镜功能会读取 `nanfeng_prompt_nodes/storyboard-skill/SKILL.md`，**两个目录必须同时存在**，删除后者会导致 AI 生成直接报「找不到南风分镜规则」。

---

## 核心特性

### 1. 两阶段自动分镜
传统做法是「让模型一次输出 N 段」，段数固定、内容容易撞车。本项目改为：

```
剧情 + 图片分析
   ↓ 阶段 1：规划（决定段数 / 每段剧情节点 / 镜头调度 / 视觉母题）
   ↓ 阶段 2：逐段独立生成（每段只拿到自己的职责与前后边界）
```

段数**由剧情复杂度决定**，不需要你填。图片只识别一次，后续每段复用，不重复消耗识图费用。

### 2. 镜头语言约束
每段强制产出：镜头目的、情绪起止、景别、水平角度、机位高度、焦段、运镜方式。
并自动检查四类问题并在面板提示：对白超时、相邻段景别+角度撞车、连续情绪落点相同、运镜重复。

### 3. 导演风格驱动运镜
风格不只是「参考」，而是**约束**。系统按风格技法自动判定类型：

- 长镜头型（如毛边 Vlog）→ 优先固定或缓速跟拍，禁止轨道横移/环绕/升格；允许相邻段同机位
- 手持型 → 固定镜写成「固定（手持轻微呼吸）」
- 剪辑型 → 相邻段必须换景别或角度

画面风格只控制材质、光比与色彩，不覆盖运镜决策。

### 4. 中英双语一致性
面板上的语言按钮切换后，**所有段落的描述性正文强制同一种语言**，不会出现「前两段英文、最后一段中文」的漂移。

- 中文模式 → 全部简体中文
- English 模式 → 全部英文
- 对白始终保留你的原语言，不翻译

### 5. 篇幅与语速预算
每段中文正文目标约 **7000 汉字**；对白按 **每秒 3.5–4.5 字** 换算时长，并校验能否在段时长内说完。

### 6. 已修复的问题
- 模型只返回 1 段时，旧代码会把最后一段**复制填充**成 N 段（表现为「三段提示词一模一样」），现改为返回真实段数并明确报错
- 英文模式下完全没有语言约束导致的段间语言混用

---

## 安装

1. 下载本仓库，把四个文件夹整体放进：

```
ComfyUI/custom_nodes/
├── gosick_233/
├── ComfyUI-H3-Multishot/
├── ComfyUI-KJNodes/
└── nanfeng_prompt_nodes/
```

2. 安装 KJNodes 依赖（其余依赖由 ComfyUI 自带）：

```bash
pip install pillow color-matcher matplotlib mss opencv-python-headless
```

> 如果用的是 ComfyUI 整合包，请用其内置 Python，例如：
> `E:\python_embeded\python.exe -m pip install ...`

3. 重启 ComfyUI，硬刷新浏览器（Ctrl+F5）。

---

## 使用

1. 添加节点 `gosick_233_MiniMaxH3EasyV116`
2. 点开 **AI 输入** 面板 → 「AI 生成全部片段」
3. 勾选 **AI 自动分镜（段数由剧情决定）**
4. 填写剧情、选择导演/画面风格、切换输出语言
5. 点「AI 生成并写入全部片段」

生成过程中面板会显示规划结果（共几段、视觉母题、每段镜头），完成后会提示分镜自检结果。

### 需要准备的 API
AI 生成需要一个大模型接口，在「API 设置」中配置以下任一：

- OpenAI 兼容接口（DeepSeek / 豆包 / 通义等）
- Gemini
- Ollama
- 本地 GGUF 模型

Ref2VA（多图参考）还需要额外的**图片识别模型**。

---

## 目录说明

```
gosick_233/
├── h3_prompt_v116.py       # v116 提示词生成主逻辑（两阶段核心）
├── prompt_writer.py        # 共享工具：SKILL 加载、规划器、语言锁
├── web/minimax_h3_v116_ui.js  # 前端面板与自动分镜交互
├── prompt_guides/
│   ├── v116_official/      # H3 官方提示词指南
│   └── v116_styles/        # 54 个导演风格 + 30 个画面风格
└── web/minimax_h3_v113-116_ui.js  # 历史版本 UI
```

---

## 许可与致谢

本项目是多个开源节点包的整合与增强，**各目录版权归其原作者所有**：

| 项目 | 作者 | 许可 |
|---|---|---|
| ComfyUI-KJNodes | [kijai](https://github.com/kijai/ComfyUI-KJNodes) | **GPL-3.0** |
| ComfyUI-H3-Multishot | [jlucasmcrell](https://github.com/jlucasmcrell/ComfyUI-H3-Multishot) / RiftCast | MIT |
| gosick_233 | [gosick233-cloud](https://github.com/gosick233-cloud/ComfyUI-MiniMaxH3-Easy-Unified) / nkxx188 | MIT |
| nanfeng_prompt_nodes | 南风（社区作者） | 版权归原作者 |

因 `ComfyUI-KJNodes` 采用 GPL-3.0，**本仓库整体按 GPL-3.0 分发**，完整许可证见根目录 `LICENSE`。

`nanfeng_prompt_nodes` 未附带独立许可证文件，此处随包分发仅用于学习交流；如原作者有任何异议，请联系删除。

本项目对 `gosick_233` 的修改（自动分镜、运镜契约、双语锁、复制填充修复）同样以 GPL-3.0 释出。

---

## 免责声明

本项目仅供学习与个人创作使用。使用 AI 生成内容时请遵守所在地法律法规及各模型服务商的使用条款。生成内容的版权与合规责任由使用者自行承担。
