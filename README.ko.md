# Universal Mosaic Remover

[English](README.md) · [简体中文](README.zh-CN.md) · [日本語](README.ja.md) · [한국어](README.ko.md)

Universal Mosaic Remover는 Windows x64용 오픈 소스 게임 모자이크 제거 도구입니다. Unity, Unreal Engine(언리얼 엔진), Godot, RPG Maker(쯔꾸르), RPG Developer Bakin으로 만든 일부 게임에서 엔진에 따라 셰이더, 머티리얼 또는 오버레이를 찾아 실행 중에 덧씌워지는 모자이크 효과를 끌 수 있습니다. 한국어, 중국어 간체, 일본어, 영어 UI를 제공합니다.

**어떤 모자이크를 제거할 수 있나요?** 별도의 셰이더, 머티리얼, 오버레이 이미지 또는 전용 메시로 가린 경우에는 해당 효과를 꺼서 아래의 원본을 볼 수 있습니다. 2D 일러스트, 스프라이트, 동영상 프레임이나 3D 모델의 텍스처 자체에 모자이크가 들어 있으면 원래 픽셀을 복원할 수 없습니다. 모델에 처음부터 없는 형상도 복원할 수 없습니다.

## 지원 엔진

| 엔진 | 지원 범위 |
| --- | --- |
| Unity | 직렬화된 에셋과 AssetBundle을 검사하고 지원 규칙에 맞는 셰이더와 머티리얼을 수정합니다. |
| Unreal Engine 4 / 5 | 지원되는 PAK 및 IoStore 형식을 검사합니다. 빌드에 따라 머티리얼 경로 변경, 컴포넌트 및 메시 수정, 검증된 EXE의 선택적 머티리얼 로드 비활성화를 지원합니다. |
| Godot | 독립 PCK 파일에 들어 있는 일부 2D 캔버스 셰이더를 처리합니다. |
| RPG Maker | MV와 MZ는 일부 이벤트 및 셰이더 수정을 지원합니다. XP, VX, VX Ace, 2000/2003은 엔진 식별만 지원합니다. |
| RPG Developer Bakin | 지원되는 BKNPAK 내부의 독립 PNG 오버레이를 처리합니다. |

## 사용 방법

1. 게임 폴더를 경로 입력란에 끌어다 놓고 스캔합니다.
2. 에셋 경로와 처리 방식을 확인하고 사용할 방식을 하나 이상 선택한 뒤 적용합니다. 이름이 일치해도 실제 용도가 다를 수 있습니다.
3. 게임을 실행해 같은 장면에서 결과를 확인합니다. 변경을 적용하거나 복원하기 전에는 게임을 종료하세요. 수정한 파일과 같은 폴더에 백업이 생성되며 도구에서 복원할 수 있습니다.

시작할 때 백그라운드에서 이 저장소의 최신 GitHub 정식 릴리스를 확인합니다. 새 버전이 있으면 알림을 표시하고, 확인을 누르면 Windows 다운로드 링크 또는 릴리스 페이지가 열립니다.

## 소스에서 빌드

Windows x64에 .NET 10 SDK와 Windows Python 런처가 포함된 64비트 Python 3.13을 설치합니다. 저장소 루트에서 아래 명령을 실행하면 필요한 Python 패키지가 로컬 가상 환경에 설치됩니다.

~~~powershell
.\build.ps1
.\dist\runtime\Setup.cmd
& ".\dist\Universal Mosaic Remover.exe"
~~~

프로젝트 코드는 [MIT 라이선스](LICENSE)를 따릅니다. 포함된 glTF 머티리얼 템플릿에는 CC BY 4.0이 적용됩니다. [저작자 표시](src/materials/NOTICE.txt)

## 감사의 글

[Demosaic_colMask](https://github.com/trimmerpop/Demosaic_colMask)를 개발한 trimmerpop 님께 감사드립니다. Universal Mosaic Remover의 Unity 지원 기능에는 이 프로젝트의 셰이더 검색 키워드를 사용했으며, `colMask`를 변경해 모자이크 렌더링을 끄는 방식도 참고했습니다.

개발자는 요구 사항을 정하고 구현 방식을 선택했으며 도구를 직접 테스트했습니다. AI는 개발자의 피드백을 바탕으로 코드 대부분을 작성하고 수정했습니다.
