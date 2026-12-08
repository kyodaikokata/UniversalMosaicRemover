# Universal Mosaic Remover

[English](README.md) · [简体中文](README.zh-CN.md) · [日本語](README.ja.md) · [한국어](README.ko.md)

Universal Mosaic Remover is an open-source Windows x64 game modding tool for disabling runtime mosaic effects in supported Unity, Unreal Engine, Godot, RPG Maker and RPG Developer Bakin games. It can identify mosaic shaders, materials or overlays depending on the engine. Its interface supports English, Simplified Chinese, Japanese and Korean.

**What can it remove?** A separate shader, material, overlay or dedicated mesh can sometimes be disabled to reveal the artwork beneath it. If the mosaic is baked into a 2D illustration, sprite, video frame or 3D texture, the original pixels are unavailable. The tool also cannot reconstruct geometry omitted from a 3D model.

## Engine support

| Engine | Scope |
| --- | --- |
| Unity | Scans serialized assets and bundles for shaders and materials with supported edit rules. |
| Unreal Engine 4 / 5 | Inspects supported PAK and IoStore layouts. Available methods depend on the build and can include material redirects, component or mesh edits, and optional material lookups in verified executables. |
| Godot | Scans standalone PCK archives for supported 2D canvas shaders. |
| RPG Maker | MV and MZ support selected event and shader edits. XP, VX, VX Ace and 2000/2003 support engine detection only. |
| RPG Developer Bakin | Scans supported BKNPAK archives for separate PNG overlays. |

## Use

1. Drag the game folder into the path field and scan it.
2. Review the asset path and proposed edit. Select one or more available methods and click **Apply selected**. Name matches alone do not establish what an asset draws.
3. Check the same scene in the game. Close the game before applying or restoring changes. The tool keeps backups beside modified files and provides a restore action.

On startup the app checks this repository’s latest stable GitHub Release in the background. A newer version prompts you to open the Windows download or release page.

## Build from source

On Windows x64, install the .NET 10 SDK and 64-bit Python 3.13 with the Windows Python launcher. Run these commands from the repository root. Setup installs the Python dependencies into a local virtual environment.

~~~powershell
.\build.ps1
.\dist\runtime\Setup.cmd
& ".\dist\Universal Mosaic Remover.exe"
~~~

The project code uses the [MIT License](LICENSE). The bundled glTF material template has separate [CC BY 4.0 attribution](src/materials/NOTICE.txt).

## Acknowledgments

Thank you to trimmerpop for [Demosaic_colMask](https://github.com/trimmerpop/Demosaic_colMask). Its shader search keywords and its use of `colMask` to disable mosaic rendering informed the Unity support in Universal Mosaic Remover.

The author defined the requirements, chose the implementation approach, and tested the tool in practice. AI wrote and revised most of the code based on feedback from the author.
