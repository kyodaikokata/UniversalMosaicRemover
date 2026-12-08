# Universal Mosaic Remover

[English](README.md) · [简体中文](README.zh-CN.md) · [日本語](README.ja.md) · [한국어](README.ko.md)

Universal Mosaic Remover 是一款适用于 Windows x64 的开源游戏去马赛克工具，可在部分 Unity、Unreal Engine（虚幻引擎）、Godot、RPG Maker 和 RPG Developer Bakin 游戏中关闭运行时马赛克效果。工具可按引擎识别对应的着色器、材质或遮罩。界面支持简体中文、日语、英语和韩语。

**哪些马赛克能去掉？** 如果遮挡来自独立的着色器、材质、覆盖图或专用网格，关闭它有机会显示底下的原画。若马赛克已经画进 2D 插画、精灵图、视频帧或 3D 模型贴图，文件里就没有可供还原的原始像素。模型制作时省略的几何细节也无法补回。

## 支持引擎

| 引擎 | 支持范围 |
| --- | --- |
| Unity | 扫描序列化资源和 AssetBundle，支持修改符合规则的着色器与材质。 |
| Unreal Engine 4 / 5 | 检查支持的 PAK 和 IoStore 格式。按游戏版本提供材质重定向、组件或网格调整，以及已验证 EXE 的可选材质加载修改。 |
| Godot | 扫描独立 PCK 包中的特定 2D 画布着色器。 |
| RPG Maker | MV、MZ 支持部分事件和着色器修改。XP、VX、VX Ace、2000/2003 仅支持引擎识别。 |
| RPG Developer Bakin | 在支持的 BKNPAK 资源包里识别并处理独立 PNG 遮罩。 |

## 使用

1. 将游戏文件夹拖入目录栏并扫描。
2. 核对资源路径和处理方式，勾选一项或多项可用方式，再点「应用所选」。名称匹配只能作为线索。
3. 启动游戏，在相同场景对照效果。应用或还原前请退出游戏。工具会在被修改文件旁保留备份，可通过还原按钮撤销。

启动时会在后台检查本仓库的 GitHub 正式版。发现新版后会弹窗，经你确认后打开 Windows 下载链接或发布页。

## 从源码构建

在 Windows x64 上安装 .NET 10 SDK 和带 Windows Python 启动器的 64 位 Python 3.13。在仓库根目录执行以下命令，安装脚本会将 Python 依赖装入本地虚拟环境。

~~~powershell
.\build.ps1
.\dist\runtime\Setup.cmd
& ".\dist\Universal Mosaic Remover.exe"
~~~

项目代码采用 [MIT 许可证](LICENSE)。内置 glTF 材质模板单独采用 CC BY 4.0，详见[署名说明](src/materials/NOTICE.txt)。

## 鸣谢

感谢 trimmerpop 的开源项目 [Demosaic_colMask](https://github.com/trimmerpop/Demosaic_colMask)。Universal Mosaic Remover 的 Unity 支持沿用了该项目的 Shader 搜索关键词，也参考了它通过修改 `colMask` 关闭马赛克渲染的做法。

作者负责需求、方案取舍和实际测试，大部分代码由 AI 根据作者的反馈编写和修改。
