# Inimerse 图标集（v1 设计稿）

一套用于 **Inimerse 引擎本体** 与 **项目文件类型** 的 SVG 图标。风格沿用 `icon_spec.md` 的「深空方块空间站 + 节点网络」，为文件类型扩展出统一的「折角数据卡」家族。

直接打开 [`preview.html`](preview.html) 可查看全部图标、尺寸检查、浅/深底色与映射表。

## 设计概念

- **本体**：深蓝紫星空中一座等轴方块空间站（青色 `#4dd0e1`），四枚金色节点（`#ffd75e`）通过细线连接成网络。无文字，强轮廓，16px 仍可读。
- **文件类型**：64×64 网格的折角数据卡，统一顶部短条、2px 描边、底部「连线 + 节点」细节；每种格式一个身份色 + 一个中央符号。
- **家族关系**：所有图标共享深空底色、青/金主色与网络节点记号；文件图标在浅色底上也保持轮廓清晰。

## 文件清单

### 本体 / 应用

| 文件 | 用途 | 尺寸 |
|---|---|---|
| `inimerse.svg` | 主母版：exe、安装器、应用/商店图标、桌面入口 | 512×512 |
| `inimerse-small.svg` | 16–32px 简化版：任务栏、托盘、favicon | 64×64 |
| `inimerse-cli.svg` | 命令行 / 终端快捷方式 / 开发工具 | 64×64 |
| `inimerse-mono.svg` | 单色变体：内联 SVG、按钮、系统 mask（`currentColor`） | 64×64 |
| `png/inimerse-{16,24,32,48,64,128,256,512}.png` | 主母版的 PNG 栅格导出（RGBA，透明圆角外区域） | 16–512px |
| `inimerse.ico` | 主母版多尺寸 Windows 图标（内嵌 16/24/32/48/64/128/256 PNG 条目） | ICO 多尺寸 |
| `png/file-<类型>-{16,24,32,48,64,128,256}.png` | 各文件类型的 PNG 栅格导出 | 16–256px |
| `file-<类型>.ico` | 各文件类型的多尺寸 Windows ICO（`file-im`、`file-inim`、`file-params`、`file-imbuild`、`file-vverse`、`file-st`、`file-imt`、`file-data`、`file-generic`） | ICO 多尺寸 |

### 文件类型

| 文件 | 对应类型 | 身份色 | 符号 |
|---|---|---|---|
| `file-im.svg` | `.im` 源码 | `#4dd0e1` 青 | `im` |
| `file-inim.svg` | `.inim` 字节码 / 归档包 | `#a78bfa` 紫 | `01` |
| `file-params.svg` | `.params` 配置 | `#34d399` 绿 | 滑杆 |
| `file-imbuild.svg` | `.imbuild` 构建工程 | `#fb923c` 橙 | 锤子 |
| `file-vverse.svg` | `.vverse` 宇宙包 | `#ffd75e` 金 | 叠层菱形 |
| `file-st.svg` | `.st` 模组描述符 | `#f472b6` 粉 | 芯片 |
| `file-imt.svg` | `.imt` 测试夹具 | `#60a5fa` 蓝 | 烧瓶 |
| `file-data.svg` | `.prof` / `.symbols` / manifest / lock 等数据与元数据 | `#94a3b8` 灰蓝 | 柱状图 |
| `file-generic.svg` | 未知 / 通用项目文件 | `#94a3b8` 灰蓝 | 品牌立方体 |
| `folder.svg` | 项目 / 包 / 示例目录 | 深蓝 + 青/金 | 文件夹 + 立方体 |

> `.inim` 在 Inimerse 中同时承担「编译字节码」与「`inim pack` 归档包」两种后缀用途；本设计用同一枚紫色文件图标，以文件实际内容区分，不另外造扩展名。`--emit-inimbc` 是编译输出模式，不是新的文件扩展名，因此不为 `.inimbc` 单独设图标。

## 色板

| 颜色 | 色值 | 用途 |
|---|---|---|
| 深空底色 | `#0d1130` → `#1a1d3f` | 本体背景渐变 |
| 引擎青 | `#4dd0e1` | 空间站、`.im`、连线高光 |
| 节点金 | `#ffd75e` | 网络节点、`.vverse` |
| 字节码紫 | `#a78bfa` | `.inim` |
| 配置绿 | `#34d399` | `.params` |
| 构建橙 | `#fb923c` | `.imbuild` |
| 模组粉 | `#f472b6` | `.st` |
| 测试蓝 | `#60a5fa` | `.imt` |
| 中性灰蓝 | `#94a3b8` | 数据/通用文件 |

## 使用建议

1. 应用、安装包、桌面入口使用 `inimerse.svg`；16–32px 图标位优先 `inimerse-small.svg`。
2. CLI 与终端场景使用 `inimerse-cli.svg`；需要跟随文字颜色或系统主题时使用 `inimerse-mono.svg`。
3. 文件图标建议以 16 / 24 / 32 / 48 / 64px 渲染，SVG 背景透明，直接贴合文件管理器或 IDE 底色。
4. 浅色背景上建议优先保持身份色不变；不要随意改色或去掉折角数据卡轮廓。
5. `inimerse-mono.svg` 在作为 `<img>` 引用时 `currentColor` 无法从外部继承，默认显示为黑色；请内联 SVG 或作为 CSS mask 使用。

## 状态

- 本目录是图标的唯一来源。`export_icons.py` 从 SVG 重新生成 PNG/ICO，并可用 `--check` 校验尺寸、透明角与 ICO 目录（依赖本机 Chromium/Chrome；`CHROME` 可指定路径）。
- 仓库根 `icon.ico` 已替换为 `assets/icons/inimerse.ico`；Windows 版 `inimerse.exe` 通过 `assets/icons/inimerse.rc.in` 嵌入主图标；`installer.iss` 使用本目录图标并提供 `.im` / `.inim` / `.imbuild` / `.vverse` / `.st` 的 ProgID 与 shell 命令。
- Linux 安装规则（`CMakeLists.txt`）安装 `packaging/linux/*.desktop`、`inimerse-mime.xml` 与 hicolor 图标；`.inim` / `.imbuild` 由引擎 CLI 打开；`.im` / `.vverse` / `.st` 的 MIME 类型与图标已登记，编辑器入口由 Infiverse 工作台打包提供。
- Infiverse 工作台（`Infiverse_standard/src-tauri/tauri.conf.json`）的打包图标直接引用 `assets/icons/`，并为 `.im` / `.vverse` / `.st` 声明 `fileAssociations`；工作台界面图标由 `workbench_icon` 从同一目录读取。
- `preview.html` 仅用于设计验收，不进入安装包。
- 如需 ICNS 或 macOS 打包图标，可在 `export_icons.py` 中扩展导出。
