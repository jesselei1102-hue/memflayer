# memflayer

[English](./README.md) | **简体中文**

[![checks](https://github.com/jesselei1102-hue/memflayer/actions/workflows/checks.yml/badge.svg)](https://github.com/jesselei1102-hue/memflayer/actions/workflows/checks.yml)

MIT · 支持 Cursor、Codex、Claude Code 和 Antigravity

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/hero-dark.gif">
    <img src="docs/assets/hero-light.gif" width="560" alt="中间一个枢纽，周围八块：一份记忆，连着你打开的每个 agent">
  </picture>
</p>

memflayer 让 AI 助手**记住你的项目**，并**复用你认可过的工作方式**——不需要你再去做一个新的 agent 产品。

它用各个 harness 的 hook 把每次会话记录到你的项目文件夹里，每个 agent 启动时读的规则文件（`AGENTS.md` 或 `CLAUDE.md`）会让它加载这个文件夹里的 Memory 和 Skills，所以你在这里打开的任何 agent，都从上一个 agent 知道的地方开始。

你继续用手边已经有的聊天工具。memflayer 只是一个约定文件夹，加上一层很薄的适配器：打开这个文件夹，用日常语言说话，事实不对就纠正，助手提出要保留什么时，你回答"是"或"不是"。

任务做到一半可以换工具：Codex 额度用完了，就在同一个文件夹里打开 Claude Code、Cursor 或 Antigravity，说"继续"。下一个 agent 能看到上一个 agent 被要求做什么、做了什么、留下了哪些文件，然后接着做。

## 它是什么样子

*仅为示意，具体措辞取决于你用的模型。*

```text
你：    这个项目全部用毫米，客户是 Acme。
助手：  已记住："项目使用毫米。"
        已记住："客户是 Acme。"

        …… 下周，新开一个对话 ……

你：    帮我总结一下墙体明细表。
助手：  （先读取 Memory）按你说的，全部用毫米，结果如下……
        我注意到 Acme 偏好 PDF 格式的报告。要把它记成项目事实吗？
你：    要。
```

以上过程都不需要你改任何文件。你亲口说的会立刻被记住；助手只是*猜*的，要等你说"是"才会保留。

## 快速开始

需要 Python 3.11+，并装有 PyYAML（`python3 -m pip install pyyaml`）。

**用 npm。** 为这份工作建一个文件夹，进到里面，在那里运行 memflayer。例如，给一个小设计工具建一个工作区：

```bash
mkdir ~/palette-tool && cd ~/palette-tool
npx memflayer
```

它会问三个问题。这台机器上装了 Claude Code 和 Codex，所以它们已经勾上，按回车就行：

```text
> Set up this folder: ~/palette-tool
  Add /setup-memflayer to your agents, to set up any folder from a session
  Quit

Which agents will you open here? (arrows, space to tick, a for all, enter)
> [x] Claude Code
  [x] Codex
  [ ] Cursor  (not found here)
  [ ] Antigravity  (not found here)
  [ ] Other agent (rules only)

What is this workspace for? (Enter to decide later) 做一个从照片生成配色方案的网页应用

== Claude Code
preflight ~/palette-tool
  [ok  ] hook round trip: probe event sequence produced a Trace (claude)
  ...
== Codex
  ...
Done. Start a new session here in each of: Claude Code, Codex, so the rules load.
```

现在 `~/palette-tool` 里有你给的目标（`Goal.md`）、每个 agent 都读的规则（`AGENTS.md`，Claude Code 另有 `CLAUDE.md`）、Memory（`memory/`）和 `./mem`。在那里启动你的 agent：

```bash
cd ~/palette-tool && claude      # 或者：codex
```

告诉它一次，比如"用 pnpm，不用 npm"，下一个会话里 Codex 也知道。Claude Code 做到一半额度用完了，就在 `~/palette-tool` 里打开 Codex，说"继续"。

- **其他 agent。** 最后一项 *Other agent (rules only)* 给任何读 `AGENTS.md` 的 agent：目标、Memory 和 Skills 在那里都能用，但它的会话不会被记录。
- **以后。** 在这个文件夹里再运行一次 `npx memflayer`，可以加一个 agent，或者把文件夹更新到最新。
- **还没有文件夹？** 选 *Add /setup-memflayer to your agents*。它会运行下面的 skill 安装，之后在任何文件夹里开会话就能设置。memflayer 不会设置你的主目录或磁盘根目录，在这两处只提供这个选项。

**作为 skill。** 装一次，所有文件夹都能用：

```bash
npx skills add jesselei1102-hue/memflayer -g
```

它会把 `setup-memflayer` skill 装进你选的 agent。之后在任何文件夹里开一个会话，运行 `/setup-memflayer`（或者说"在这里设置 memflayer"）：agent 会问这个工作区是用来做什么的，然后设置会话所在的文件夹。不加 `-g` 的话，skill 只装进当前文件夹。任何 agent 都可以。在 Claude Code、Codex、Cursor 和 Antigravity 里，memflayer 还会用钩子记录每个会话，下一个 agent 可以接着做。其他 agent 只拿到规则：Goal、Memory 和 Skills 通过 `AGENTS.md` 生效，但它的会话不会被记录。这个 skill 用 `npx` 获取运行时，所以需要 Node.js。

**作为插件。** 把它加到你的 agent 里，打开要工作的文件夹，在那里运行 setup skill：

```text
Claude Code   /plugin marketplace add jesselei1102-hue/memflayer
              /plugin install memflayer@memflayer
Codex         codex plugin marketplace add jesselei1102-hue/memflayer
              codex plugin add memflayer@memflayer
Cursor        用本仓库的地址添加插件
```

然后在这个文件夹里运行 `/setup-memflayer`（或者说"在这里设置 memflayer"）。它会问这个工作区是用来做什么的，把回答写进 `Goal.md`，并为你当前用的 agent 接好钩子。换一个 agent 再运行一次，就把那个 agent 也接上。最后开一个新会话，让钩子生效。

**作为命令。** 不用插件也能做同样的设置（`pipx install` 和 `uv tool install` 用法一样）：

```bash
uv tool install git+https://github.com/jesselei1102-hue/memflayer
memflayer setup ~/my-workspace --harness claude --goal "它是用来做什么的"
```

`--harness` 可选 `claude`、`codex`、`cursor`、`antigravity` 或 `other`（其他读 `AGENTS.md` 的 agent：只有规则，会话不记录）。Codex、Cursor 和 Antigravity 读生成的 `AGENTS.md`；Claude Code 通过 `CLAUDE.md` 读取同一份。`setup` 会把新文件夹变成工作区（`memflayer init`），已经设置过的就更新到最新（`memflayer materialize`）。每次结束时都会跑一遍 **preflight**，确认这个工作区真的能运行，缺什么会给出要运行的命令（随时可以用 `memflayer preflight <目录>` 再检查）。

升级之后，要为所有工具刷新一个工作区：`memflayer materialize <目录> --harness all`。

你的 Goal、Memory、`work/` 和学到的 Skills 都不会被覆盖。setup 也能用在已有项目的文件夹里：它只在你的 `AGENTS.md`、`CLAUDE.md` 和 `.gitignore` 里加一个带标记的区块，保留你自己的 hook；如果还有别的文件冲突，它会停下来，什么都不写。用 AgentRoot（本项目以前的名字）建的工作区可以原地升级，见 [CHANGELOG](./CHANGELOG.md)（英文）。

在本仓库的副本里，`python3 -m pip install -e .` 会装上同一个 `memflayer` 命令；`PYTHONPATH=src python3 -m adapter <命令>` 不安装也能运行。Windows 上用 `python` 或 `py` 代替 `python3`，用 `mem.cmd` 代替 `./mem`。

然后在你的工具里打开这个工作区文件夹，开始工作。日常用法：

1. 用日常语言布置任务。
2. 用日常语言说明项目事实（"我们用毫米""客户是 X"）。助手会记录下来，并告诉你它写了什么。想撤回时说"忘掉那个"。
3. 有事情等你判断时，`./mem memory review` 会把它们列成一句句话；用 `--confirm <id>` 或 `--reject <id>` 回答。助手也会在一次运行开始和结束时，主动把待确认的事拿给你看。
4. 把参考资料（标准、法规、模板）交给助手，它会登记下来，之后的对话也能用；`./mem knowledge list` 查看已有哪些。
5. 想看现有哪些做事方法：`./mem skills list`。
6. 想看每次运行做了什么、花了多少：`./mem traces list` 列出最近的运行和它们的 token 数（Codex 还有用掉的额度比例）；`./mem traces chart` 把每天的 token 数和运行次数画成一个 HTML 页面（只算“运行”，普通问答不计入，所以不是全部用量）。
7. 想看每个 agent 被要求做什么、留下了什么：先运行 `./mem journal list`，再运行 `./mem journal show <session>`。你说"继续"时，下一个 agent 就是从这里接着做的。

`./mem help` 列出所有命令，每个一行。

如果某个 session 没有被记录（hook 没被信任，或者运行失败），hot set 会发出警告，助手会告诉你怎么修。

## Brain 模式

一个工作区里配置了不止一个 agent 时，可以让其中一个带着其他 agent 跑一个 sprint。在 Claude Code 里说 `/brain`，或在任何 agent 里说"开始 brain 模式"，再描述要做的事。

<p align="center">
  <img src="docs/assets/brain-board.gif" width="860" alt="终端里的软件工厂，展示任务矩阵、像素工位、看板和 agent 分工">
</p>

在另一个终端运行 `./mem brain board`，默认只读查看最近的 sprint。窗口宽度达到 110 列时，左侧显示任务矩阵和像素工位，右侧按 **待办 → 进行中 → 已完成** 分栏。窗口更窄时，按 **Tab** 在两个面板间切换。上图使用演示任务。

- 用 **← →** 换列，**↑ ↓** 选任务，**b** 跳到受阻任务，**f** 切换筛选条件，**Enter** 查看验收条件、运行记录和失败原因。
- 每张卡片都标明负责人和阶段。等待检查、正在审核、等待合并和正在合并分别显示。点击卡片或矩阵中的方块，像素工位就会跟着切换。
- 按 **a** 或运行 `./mem brain board --agents` 查看分工树。同一个 agent 的不同任务和重试分别显示，子 agent 挂在发起它的那次运行下面。
- 按 **空格** 暂停画面和自动刷新，**r** 手动刷新，**?** 看帮助，**q** 退出。加 `--sprint <主题>` 查看指定 sprint，加 `--dump` 输出一帧纯文本。

筛选卡片时，汇总数字和任务矩阵仍覆盖整个 sprint。子 agent 数量包含已结束的记录。三分钟趋势图只统计看板打开后观察到的从进行中转为已合并的任务，累计合并数也包含之前的合并。

子 agent 信息来自 worker 的 hook。sprint 在 `_sprint/runs/<run>.children.jsonl` 里记录收到的子 agent ID、名称、状态和任务描述首行。没有上报的信息会留空。旧 sprint 仍可查看已有的任务和运行记录。

1. **计划。** 你正在对话的这个 agent 就是 brain，它写出计划和任务清单。每个任务都有在写代码之前就定好的验收标准、一个 coder、一个由另一个 agent 担任的 auditor，以及一个备用 agent。你说"可以"之前，什么都不会运行。
2. **编码。** 每个 coder 在后台工作，用你仓库旁边属于它自己的文件夹（`<仓库>.brain/<agent>-coder`），在自己的分支上。
3. **检查。** coder 完成后，memflayer 自己运行安装和测试，不花模型 token。
4. **审核。** 另一个 agent 担任的 auditor 按验收标准审读改动。不通过就带着要修的内容退回给 coder；失败两次就交回 brain。
5. **合并。** 通过的改动合并进 sprint 分支 `brain/<主题>`。所有任务都合并后，brain 会给你一条命令，由你把这个 sprint 并入主分支。

你只和 brain 对话。coder 用完额度时，会把它的分支交给备用 agent 接着做。worker 和 brain 记录到同一份 Journal 和 Memory，但它们的会话标记为自动：不会变成你的 Fact。worker 提出的内容要等确认；brain 可以确认其中一部分，`./mem memory review --confirmed-by brain` 会把这些列出来供你核对。不会推送任何东西，也不会动你的主分支。

`./mem brain status` 显示每个任务和每个 agent 用了多少 token；`./mem brain stop` 停止 worker。`./mem brain try-auditors` 先让每个 auditor 审核一个很小的示例，这样在 sprint 开始前就知道哪些能用。完整流程在你工作区的 `skills/builtin/brain.md`。

## 为什么要有它

大多数 agent 对话在会话之间会忘掉一切。把提示词一股脑塞进去、或者手工改 YAML，都是想解决这个问题，最后往往变成别人的维护负担。

memflayer 把使用者真正关心的三件事分开：

| 你关心的 | memflayer 怎么存 |
|----------|------------------|
| 关于*这个项目*什么是真的 | **Memory**（记忆）——简短的一句话事实 |
| *这类活*我们通常怎么做 | **Skills**（技能）——只有你确认后才保留的做法 |
| 工作区用来做什么 | **Goal**（目标）——做什么、从什么视角做，在设置时就问；不是一步步的操作手册 |

没有你的确认，任何东西都不会变成被保留的做法。猜测出来的内容会一直处于 *proposed*（待确认）状态，直到你接受。

## 适合你吗？

**适合，如果你是 agent 的使用者（operator）**：你用日常语言布置工作、判断结果、纠正项目事实，并批准（或否决）可复用的做法。你**不需要** MCP 工具或评分也能得到价值——这些都是可选的升级。只做协作也是一等路径（贴入导出的数据、一起过一遍检查清单、起草报告）。

**它不是：**

- **不是新的 agent 运行时。** LLM 的循环仍然留在 Cursor / Codex / Claude Code / Antigravity 里。
- **不是以 SDK 为先的产品。** 文件和对话才是界面；程序员可以深入 `src/`，使用者不必。

## 工作区里有什么

```text
System.md          # 可移植的运行规则（唯一的源头）
Goal.md            # 这个工作区用来做什么（设置时就问）
knowledge.yaml     # 可选：指向文档 / 索引的指针
knowledge/         # 助手为你整理好的参考资料（如逐条款的 YAML）
skills/builtin/    # Research、Analyze、Brainstorm、Report、Brain
skills/            # 你确认过的做法
memory/            # 事实、可选的图谱、episodes、scores、traces、journal（traces 和 journal 只留在本地）
work/              # 你要求保留的报告和笔记
audit/             # 可选：评分运行用的 Answer key
src/               # 上面这些命令所依赖的运行时；由 init 复制，无需编辑
AGENTS.md, CLAUDE.md, .agents/, .claude/, .cursor/, .codex/   # 由 System.md 为你的工具生成
OPERATOR.md        # 出问题时给实施者用的检查清单
```

`adapter init` **不会**复制别的项目的 Memory、已学到的 Skills、Scores 或 Answer key。

## 能力如何叠加

你可以一级级往上加，而不用换产品。缺了某一级，只会削弱那一级。

| 层级 | 开启后得到什么 |
|------|----------------|
| 内置技能 + `work/` | 开箱即用的 Research / Analyze / Brainstorm / Report |
| Memory | 项目事实在会话之间保留 |
| 已确认的 Skills | 你明确批准过的、可重复的做法 |
| MCP 工具 | 可选的实时工具；每次运行重新发现 |
| Trace + Score | 可选的可衡量闭环：用 **Answer key**（一份已签署的、已知正确结果的清单）给每次运行打分 |

## 学习循环（简版）

1. **发现（Discover）**——Goal、Knowledge、Memory 热集合、当前已连接的工具
2. **执行（Execute）**——有匹配的已确认 Skill 就用它，否则用内置技能
3. **记住（Remember）**——使用者亲口说的事实立即生效；推断出来的保持待确认
4. **确认（Confirm）**——`memory review` 是关卡；任何 Skill 都不会自动生效
5. **复用（Reuse）**——下次运行时加载 Memory 和 Skill；按*当前*连接的工具重新绑定

在可衡量（有评分）的工作上，之后某次运行得分更低，这个 Skill 就会退回 proposed。

## 仓库结构

| 路径 | 用途 |
|------|------|
| `template/` | 工作区里的每一个文件：`init` 复制、`materialize` 更新的内容 |
| `src/` | `adapter`、`brain`、`journal`、`knowledge`、`memory`、`skills`、`score`、`traces`；由 `adapter sync-template` 复制到 `template/src` |
| `plugin/skills/` | 插件的 `setup-memflayer` skill |
| `plugin.json`、`.claude-plugin/`、`.codex-plugin/`、`.cursor-plugin/`、`.agents/plugins/` | 插件清单和 marketplace |
| `tests/` | 测试 |

## 设计原则

1. **约定优先于运行时**——适配到现有工具上，不自己掌控 agent 循环。
2. **先确认再保留**——你说"是"之前一直是 proposed；复用时不能悄悄变差。
3. **使用者看得见的文件**——扁平的 YAML/Markdown，可以直接审阅；没有隐藏的控制面。
4. **与领域无关的内核**——第一个验证不等于产品的边界。
5. **各层独立降级**——没有 MCP、没有评分，内置技能 + Memory 依然有用。

## 深入阅读

| 文档 | 什么时候打开 |
|------|--------------|
| [OPERATOR.md](./template/OPERATOR.md) | 安装与排错清单（英文） |
| [CHANGELOG.md](./CHANGELOG.md) | 每个版本改了什么（英文） |

## 许可证

MIT——见 [LICENSE](./LICENSE)。
