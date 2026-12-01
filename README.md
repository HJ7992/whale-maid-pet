# 小鲸女仆 (Whale Maid Pet)

<p align="center">
  <img src="assets/sprites/icon.png" width="128" alt="小鲸女仆图标" />
  <img src="assets/sprites/salute_goofy.png" width="128" alt="小鲸女仆敬礼" />
</p>

一个基于 **PySide6** 编写的轻量级 Windows 桌面宠物，已深度集成 **Pi (`@earendil-works/pi-coding-agent`) 原生终端工作台** —— 具备透明置顶、不顺拐 8 帧漫步、敬礼、盖小被子午睡（20 秒）等经典桌宠互动，以及双击直达的 **Windows 11 烟熏暗色磨砂毛玻璃 Pi 终端对话框**。

---

## 核心特性

### 1. 桌面宠物互动
- **自由漫步**：自主在屏幕左右巡游，采用 8 帧自然手脚摆动动画并自动随方向水平翻转，常规状态保持 5 秒。
- **盖被午睡**：随机或通过右键菜单进入睡觉状态，盖上专属红色星纹小被子并安稳睡满 20 秒（双击唤起终端时自动唤醒）。
- **多种姿态**：包含敬礼、呆萌待机眨眼、摸头、吃东西、学习思考与拎起眩晕等立绘动画。
- **鼠标操作**：
  - **左键短按**：戳一戳 / 随机开心互动
  - **左键双击**：直接打开或从最小化恢复 **Pi 磨砂毛玻璃终端**
  - **右键点击 / 托盘右键**：打开功能菜单（打开/恢复终端、切换目录、随机动作、午睡、自由走动、置顶、大小 180/240/300px、退出）
  - **鼠标拖拽**：普通模式下拎起移动；打开终端后，拖动标题栏或拖动大肥鱼均会**带着彼此 1:1 刚性同步整体移动**

### 2. Pi 原生毛玻璃终端（`xterm.js` + `pywinpty` ConPTY）
- **Win11 烟熏暗色磨砂毛玻璃**：调用原生 DWM 圆角与 `Acrylic` 实时背景模糊，搭配透明 `xterm.js` 与 1px 银白微光细边及同材质克制小尖角指向大肥鱼，透出桌面壁纸氛围。
- **大肥鱼刚性锚定**：展开终端时大肥鱼固定停靠在窗口右下外侧；最大化铺满工作区时自动隐藏大肥鱼让出完整视野，还原窗口后立刻回到固定位。
- **极简会话侧边栏**：
  - 自动扫描并合并本机 `PI_CODING_AGENT_DIR/sessions` 与 `~/.pi/agent/sessions/` 历史会话（双行标题 + 目录与相对时间）。
  - 支持 `+ 新建会话`、关键字实时搜索、`全部 / 当前目录` 筛选、一键恢复历史会话、右键打开目录或删除记录，以及左上角 `☰` 一键折叠侧边栏。
  - 侧边栏底部极简收纳 **工作目录切换** 与 **四档权限控制**：
    - `纯对话`（`--no-tools`，禁用工具）
    - `只读`（仅 `read, grep, find, ls`）
    - `需确认`（通过内置扩展 [whale_permission_gate.ts](assets/extensions/whale_permission_gate.ts) 在修改文件或执行命令前请求确认）
    - `全自动`（启用全部默认工具）
- **标准窗口控制 & 终端快捷键**：
  - 右上角提供 Windows 11 风格 **`—` 最小化**（终端进程在后台保活，再双击大肥鱼秒恢复）、**`□ / ❐` 最大化/还原**（支持双击标题栏切换）、**`×` 关闭**（有序退出终端并让大肥鱼恢复自由活动）。
  - 终端内支持 `Ctrl+C`（有选区时自动复制，无选区时发中断信号）、`Ctrl+V` / 右键粘贴，以及**拖入本地文件自动粘贴路径**。

---

## 直接下载使用（推荐）

前往本仓库的 [Releases](https://github.com/HJ7992/whale-maid-pet/releases) 页面下载最新打包好的单文件版可执行程序：

- `WhaleMaidPet-v1.1.0-win64.exe`（Windows 64 位单文件免安装，内置全部透明贴图、离线 `xterm.js`、`pywinpty` 与权限扩展资源；双击即用，无黑框控制台）
- `WhaleMaidPet-v1.0.0-win64.exe`（轻量经典纯桌宠版）

---

## 从源码运行

### 环境要求

- Windows 10 / 11（Win11 支持原生 `Acrylic` 毛玻璃与圆角合成）
- Python 3.10+
- 如需使用内置 AI 终端能力，请提前安装并配置 [pi CLI](https://www.npmjs.com/package/@earendil-works/pi-coding-agent)（`npm i -g @earendil-works/pi-coding-agent`）；未安装 `pi` 时桌宠本体仍可正常运行。

### 安装依赖并启动

```bash
git clone https://github.com/HJ7992/whale-maid-pet.git
cd whale-maid-pet
pip install -r requirements.txt
python app/whale_pet.py
```

也可以直接双击项目根目录的 `Start-WhalePet.bat` 启动（自动查找系统 `pythonw`）。

---

## 本地重新打包 EXE

如需自行打包为单文件 Windows EXE（注意需附带 `sprites`、`extensions` 与离线 `terminal` 前端资源）：

```bash
pip install pyinstaller
python -m PyInstaller --noconfirm --clean --onefile --windowed ^
  --name "WhaleMaidPet-v1.1.0-win64" ^
  --icon "assets/sprites/whale_pet.ico" ^
  --paths "app" ^
  --hidden-import winpty ^
  --hidden-import PySide6.QtWebEngineWidgets ^
  --hidden-import PySide6.QtWebChannel ^
  --collect-all winpty ^
  --add-data "assets/sprites;assets/sprites" ^
  --add-data "assets/extensions;assets/extensions" ^
  --add-data "assets/terminal;assets/terminal" ^
  "app/whale_pet.py"
```

打包产物会输出至 `dist/WhaleMaidPet-v1.1.0-win64.exe`（智能体终端功能需本机已安装并配置 `pi` CLI；未安装时桌宠仍可独立运行）。

---

## 目录结构

```text
whale-maid-pet/
├── app/
│   ├── whale_pet.py              # 桌宠主程序、状态机与系统托盘（PySide6）
│   ├── agent_controller.py       # 桌宠与终端刚性绑定、最小化/最大化及会话编排
│   ├── thought_bubble_window.py  # Win11 烟熏毛玻璃主窗、会话侧边栏与微光尖角
│   ├── terminal_widget.py        # QWebEngineView + xterm.js + pywinpty ConPTY 桥接
│   ├── session_store.py          # Pi JSONL 会话扫描、解析与管理
│   ├── pi_client.py              # Pi CLI 参数构建、无黑窗路径探测与 RPC 协议工具
│   ├── agent_models.py           # 权限档位、数据模型与本地配置持久化
│   └── ui_theme.py               # 暗色磨砂毛玻璃色板与极简 QSS 样式
├── assets/
│   ├── sprites/                  # 透明 PNG 贴图、8 帧走路序列与 .ico/.png 图标
│   ├── terminal/                 # 离线 xterm.js / addon-fit.js / 透明终端页
│   └── extensions/
│       └── whale_permission_gate.ts  # 「需确认」模式下的 Pi 工具确认扩展
├── tests/
│   └── test_agent_integration.py # 会话扫描、TUI 参数与刚性联动自动化测试
├── scripts/
│   └── cutout_sprites.py         # 贴图抠图、步态生成与图标导出脚本
├── Start-WhalePet.bat            # Windows 便捷启动脚本
├── requirements.txt
├── LICENSE
└── README.md
```

---

## 开源协议

本项目基于 [MIT License](LICENSE) 开源。
