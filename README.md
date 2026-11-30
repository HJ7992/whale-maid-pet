# 小鲸女仆 (Whale Maid Pet)

<p align="center">
  <img src="assets/sprites/icon.png" width="128" alt="小鲸女仆图标" />
  <img src="assets/sprites/salute_goofy.png" width="128" alt="小鲸女仆敬礼" />
</p>

一个基于 **PySide6** 编写的轻量级 Windows 桌面宠物，支持透明置顶、桌面自由漫步（不顺拐 8 帧步态 + 左右镜像）、敬礼、盖小被子睡觉、摸头/戳一戳/拎起交互、自动物理落回地面与系统托盘控制。

---

## 直接下载使用（推荐）

前往本仓库的 [Releases](https://github.com/HJ7992/whale-maid-pet/releases) 页面下载最新打包好的单文件版可执行程序：

- `WhaleMaidPet-v1.0.0-win64.exe`（Windows 64 位单文件免安装，内置全部透明贴图资源，双击即用，无黑框控制台）

---

## 交互与行为说明

- **自由漫步**：自主在屏幕左右移动，使用 8 帧自然手脚摆动动画，自动随方向水平翻转，每次状态切换保持 5 秒。
- **盖被睡觉**：随机或通过右键菜单进入睡觉状态，盖上专属风格小被子，并强制安稳睡满 20 秒（除非手动唤醒/拎起）。
- **敬礼待机**：包含专属“敬礼”与多种待机/工作/吃东西表情动作。
- **鼠标交互**：
  - **左键短按**：戳一戳 / 开心互动
  - **右键点击 / 托盘右键**：打开功能菜单（切换状态、静音/取消互动、置顶切换、退出）
  - **鼠标拖拽**：拎起小鲸女仆移动位置，松手后自动沿重力回落桌面边缘
  - **滚轮 / 菜单缩放**：调整桌宠显示大小

---

## 从源码运行

### 环境要求

- Python 3.10+
- Windows（支持 PySide6 透明无边框置顶窗口）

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

如需自行修改代码并重新打包为单文件 Windows EXE：

```bash
pip install pyinstaller
python -m PyInstaller --noconfirm --clean --onefile --windowed ^
  --name "WhaleMaidPet-v1.0.0-win64" ^
  --icon "assets/sprites/whale_pet.ico" ^
  --add-data "assets/sprites;assets/sprites" ^
  "app/whale_pet.py"
```

打包产物会输出至 `dist/WhaleMaidPet-v1.0.0-win64.exe`。

---

## 目录结构

```text
whale-maid-pet/
├── app/
│   └── whale_pet.py          # 桌宠主程序（PySide6）
├── assets/
│   └── sprites/              # 透明 PNG 贴图、8 帧走路序列与 .ico 图标
├── scripts/
│   └── cutout_sprites.py     # 贴图抠图、补全与图标生成脚本
├── Start-WhalePet.bat        # Windows 便捷启动脚本
├── requirements.txt
├── LICENSE
└── README.md
```

---

## 开源协议

本项目基于 [MIT License](LICENSE) 开源。
