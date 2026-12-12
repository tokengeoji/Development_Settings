# Development Settings v5

Linux와 Windows WSL2에서 개인용 AI 개발 환경을 구성하는 도구입니다. 기존 `codex`와 `agy` 명령을 그대로 씁니다. 복합 작업은 공통 규칙이 `devctl`로 전달하고, 라우터가 실행 직전에 모델·사용 가능량·작업공간을 확인합니다. Docker는 필요하지 않습니다.

## 시작

저장소를 계속 보관할 위치에 복제한 뒤 그 루트에서 실행하세요. 설치기가 이 저장소의 스크립트와 스킬을 링크합니다. 이동하면 원래 위치에서 제거 후 다시 설치하세요. 공개 저장소이므로 변경 내용을 검토한 뒤 실행하세요.

### Ubuntu 22.04 / 24.04, WSL2

일반 사용자로 실행합니다. 먼저 변경 계획을 확인하세요.

```bash
./install.sh --dry-run
./install.sh
export PATH="$HOME/.local/share/devctl/bin:$HOME/.local/bin:$PATH"
devctl doctor
codex login
agy login
gh auth login
devctl agents scan
devctl models check
devctl quota refresh
```

이미 로그인했다면 해당 로그인은 건너뜁니다. PATH 행은 사용하는 셸의 시작 파일에도 추가하세요. 기본 설치는 Orca 서버와 CLI를 포함합니다. Linux 데스크톱 AppImage도 필요하면 `./install.sh --desktop` 후 `orca-desktop`을 실행하세요. AppImage에 필요한 FUSE는 배포판 지침에 따라 설치합니다. 새 터미널에서 원래 CLI와 Orca의 실행 경로를 확인하세요.

- apt 서명 저장소에서 Git, Python 3, curl, 인증서, 압축·USB 도구를 설치합니다. sudo 승인과 패키지 변경 내용을 확인하세요. 배포판 업그레이드를 실행하지 않습니다. 다른 Linux에서는 해당 패키지를 먼저 준비합니다.
- Python 3.10 이상과 보안 패치된 tarfile이 필요합니다. x64와 ARM64용 최신 안정 Orca·gh·uv 등은 [GitHub 릴리스](https://github.com/stablyai/orca/releases/latest)의 SHA-256, [Node LTS](https://nodejs.org/dist/)는 SHASUMS256, [agy](https://antigravity.google/docs/getting-started/?tab=cli)는 공식 설치기의 매니페스트와 SHA-512로 검사합니다. npm은 레지스트리 무결성 및 엔진 확인을 적용합니다. 설치기는 릴리스 서명까지 독립 검증하지 않습니다.
- uv로 호환 Python 3.13 최신 패치를 분리하고 `devctl-python`으로 노출합니다. 시스템 Python을 교체하지 않습니다. [Codex](https://developers.openai.com/codex/cli/)는 전용 npm 폴더에 설치합니다. `orca skills install --all`로 해당 버전과 맞는 스킬을 추가·갱신합니다. 사용자 수정본의 강제 덮어쓰기를 요청하지 않습니다.
- `./install.sh --config-only`는 핵심 도구 설치를 생략합니다. 선택된 확장이 없으면 네트워크가 필요 없습니다. `devctl update`는 전용 도구와 선택된 확장을 다시 확인합니다. 시스템 패키지는 `./install.sh`를 다시 실행할 때 확인합니다. 해시·버전·엔진 확인이 실패하면 이전 링크를 유지합니다. 다운로드가 중단되면 같은 명령을 다시 실행하세요.
- 처음에 확장 이름을 공백으로 구분하여 선택합니다. 빈 입력이면 건너뜁니다. 비대화식 선택 예시는 `./install.sh --extensions ponytail superpowers ecc rtk context7 playwright`입니다. 이미 승인 목록이 있으면 재사용합니다.

### Windows

PowerShell에서 실행합니다. 서명·실행 정책, 관리자 요청, 앱 권한을 확인하고 조직 정책을 따르세요.

```powershell
.\install.ps1 -DryRun
.\install.ps1
.\devctl.ps1 doctor
```

1. [WSL 설치](https://learn.microsoft.com/windows/wsl/install)와 Ubuntu-22.04 초기 계정 등록 또는 재부팅이 필요하면 안내에 따라 마친 뒤 같은 명령을 다시 실행합니다. 기존 Ubuntu-22.04가 WSL1이면 변환 전에 백업하세요. 다른 배포판은 그대로 둡니다.
2. Windows Orca Desktop 설치 화면에서 설치를 완료합니다. 이미 관리 중인 앱은 `-SkipDesktop`으로 제외할 수 있습니다. Desktop에서 WSL Host로 Ubuntu-22.04를 선택하고 명시적으로 연결을 승인합니다. 프로젝트를 WSL 파일 시스템에서 열고 해당 터미널에서 로그인과 `devctl doctor`를 실행합니다. 서버를 별도 실행할 때는 `orca serve --refuse-public`의 로컬 연결 안내를 따르고 페어링 정보를 공유하지 마세요.
3. 선택 사항으로 `.\install.ps1 -Ram75 -Cpu 4 -Network Mirrored -Usb`를 실행합니다. 메모리 75%와 지정 CPU는 전체 WSL2에 영향을 줍니다. 설정은 기존 `.wslconfig`의 해당 키만 갱신합니다. 변경 전 사본은 `-RestoreConfig`로 돌립니다. 처음 생성된 파일은 사본이 없습니다. 모든 배포판 작업을 저장한 후 직접 `wsl --shutdown`을 실행합니다.
4. Windows 11 22H2 이상과 최신 WSL의 [미러 네트워크](https://learn.microsoft.com/windows/wsl/networking)를 권장합니다. 이전 빌드는 NAT로 설정합니다. 문제가 생기면 `-Network NAT`로 전환합니다. 자동 포트 공개나 방화벽 해제는 하지 않습니다.

#### 실기기 검증

| 확인 항목 | 방법 |
| --- | --- |
| 리소스 | Windows에서 `wsl -l -v`로 버전 2를 확인합니다. Linux에서 `free -h`, `nproc`, `df -h /dev/shm`을 확인합니다. 공유 메모리가 부족하면 여유 RAM을 확인한 후 세션 한정으로 `sudo mount -o remount,size=2G /dev/shm`을 사용합니다. |
| TCP·UDP | 신뢰하는 로컬 테스트 환경 양쪽에 iperf3를 준비합니다. 한쪽에서 `iperf3 -s`, 다른 쪽에서 `iperf3 -c <peer>`와 `iperf3 -c <peer> -u -b 1M`을 실행합니다. 방향을 바꿔 다시 검사합니다. mirrored에서는 IPv4 루프백부터, NAT에서는 게스트 주소와 `ip route`에 표시된 게이트웨이를 사용합니다. 방화벽에서 필요한 범위만 허용하고 테스트 후 서버를 종료합니다. |
| 파일·상호 운용 | Linux 홈에서 개발하고 `explorer.exe .`, `wslpath`, `cmd.exe /c ver`를 검사합니다. Windows 드라이브에서 실행 비트·줄바꿈 오류가 나면 WSL 홈에 복제합니다. |
| CUDA | [Windows NVIDIA 드라이버](https://docs.nvidia.com/cuda/wsl-user-guide/index.html)를 먼저 설치하고 Windows 및 WSL에서 `nvidia-smi`를 확인합니다. WSL에 Linux 디스플레이 드라이버를 설치하지 마세요. 필요하면 WSL용 툴킷으로 deviceQuery를 빌드하고 PASS를 확인합니다. |
| USB·직렬 | [usbipd-win](https://learn.microsoft.com/windows/wsl/connect-usb)을 설치하고 WSL을 실행합니다. `.\devctl.ps1 usb list`로 기기를 확인하고 관리자 권한으로 `usb bind <bus>`, 일반 권한으로 `usb attach <bus>`를 같은 진입점에서 실행합니다. `usb reconnect <bus>`는 자동 재연결을 유지합니다. WSL에서 `lsusb`, `devctl devices`, `id -nG`로 확인합니다. 필요할 때만 dialout 그룹 승인 후 재로그인합니다. 분리·재연결 뒤 승인된 루프백 장치에서 송수신을 확인하고 `usb detach <bus>`로 반환합니다. |

## 라우팅

Codex의 전역 AGENTS 파일과 [Antigravity 개인 규칙](https://antigravity.google/docs/customization-discovery/?tab=cli)에 관리 블록을 추가하고 공유 스킬을 연결합니다. 사용자 프롬프트 수집용 후크를 설치하지 않습니다. 공급자별 신뢰 요청을 직접 검토하세요. 단순 작업은 기존 UI에서 처리합니다. 복합 작업에서는 에이전트가 규칙에 따라 아래 명령을 호출합니다. 직접 호출도 가능합니다.

```bash
devctl routing explain coordinator
printf '%s\n' '변경 범위와 검증 방법을 설계해 주세요.' | devctl route coordinator --read-only
printf '%s\n' '테스트 실패 원인을 찾아 주세요.' | devctl route debug --read-only
devctl jobs
devctl stats
```

- 현재 프로젝트 루트에서 실행하세요. Orca 터미널은 호출자 핸들을 사용합니다. 채팅에서 필요하면 `--from <session>`을 추가하세요. 실행 호스트에서 `orca agent installed`, `orca agent models`, `orchestration worker-start`를 호출하고 `devctl jobs`로 진행·종료를 반영합니다. 결과 본문은 Orca의 worker_done 메일로 돌아옵니다. 다른 호스트를 가리키는 환경 변수 사용은 피하세요.
- Orca 밖에서는 Codex exec, agy stream-json, Claude print 또는 승인된 어댑터를 실행합니다. 입력은 표준 입력으로 전달합니다. 승인되지 않은 파일 쓰기·네트워크 요청은 실패할 수 있습니다. 별도 CLI를 무인 승인 모드로 전환하지 않습니다.
- 작업공간당 쓰기 작업 하나, 전체 최대 세 개입니다. 같은 Git 저장소의 여러 워크트리도 보수적으로 묶습니다. 읽기 전용 작업끼리 병행할 수 있습니다. 지시를 따르는 모델에 의존하는 읽기 전용 모드는 보안 경계로 사용하지 마세요. 최근 5분의 같은 요청을 중복 실행하지 않습니다.
- 시작 전 실행 파일 호출이 실패했음이 확실한 경우에만 최대 두 번 재시도합니다. 시작 여부가 불명확하면 예약을 유지합니다. `devctl jobs`와 Orca에서 실제 상태를 확인하고 종료를 확인한 경우에만 `devctl settle <key> failed --confirmed-stopped`를 사용합니다. 모든 후보가 제외되면 목표를 로컬에 보류합니다. 새로 조회한 다음 같은 프로젝트에서 `devctl resume <key>`로 재개합니다. 이전 결과의 필요한 부분만 다음 단계에 전달하세요.
- 규칙은 CLI 사용자가 내는 요청을 가로채지 않습니다. 네이티브 대화, 공급자 자체 내부 호출, 진행 중인 워커의 추가 호출까지 강제로 중단할 수 없습니다. 단계마다 라우터를 다시 호출해야 새 한도가 적용됩니다. 대화 중인 조정자 자체가 바뀌지는 않습니다.

### 한도와 모델

`devctl quota refresh`는 새로 조회합니다. `status`는 최대 90초간, 리셋 시각 전까지만 캐시를 사용합니다. 배정 전과 종료 확인 때 새로 조회합니다. Codex는 stdio 앱 서버에서 초기화 후 로그인 종류와 계정 한도를 읽습니다. [agy 사용량](https://antigravity.google/docs/cli/commands/usage/)은 Gemini와 Claude/GPT 그룹을 분리하고 주간·5시간 중 작은 값을 적용합니다. 사용량 원문은 저장하지 않습니다.

공유 풀의 최소 잔량에서 실행 중인 작업의 추정 예약량을 뺍니다. **20% 미만이면 조정자까지 제외하고 정확히 20%는 허용합니다.** 수동 예외는 한 요청에 `--agent <id> --allow-low`를 함께 지정합니다. 소진·로그아웃·비활성은 예외가 없습니다. 직접 실행의 한도 오류는 재조회 후에도 보수적으로 리셋까지 차단합니다. 공급자의 잔량 반영 지연과 추정 예약 오차가 있을 수 있습니다.

```bash
devctl agents scan
devctl agents disable <id>
devctl agents enable <id>
devctl agents enable <id> --allow unknown
devctl agents enable <id> --allow metered unknown
devctl models check
devctl models approve <id> <model> --kind code --effort medium
devctl profile balanced
```

과금형은 `metered`, 한도·구독 미확인은 `unknown`을 따로 승인합니다. 둘 다 해당하면 두 승인이 모두 필요합니다. 승인 없는 enable은 동의를 취소합니다. 로그인 증거가 없으면 여전히 제외합니다. `--kinds code test`처럼 능력 범위를 제한할 수 있습니다. `models check`는 이전 조회 이후 추가된 모델을 검토 목록에 표시합니다. 새 에이전트의 최초 기본 모델을 로컬에 기록하고 이후 변경은 명시적으로 승인합니다.

| 기본 역할 | 모델 및 추론 수준 |
| --- | --- |
| 조정·설계 / 고난도 | Codex gpt-6.3-astra high / xhigh |
| 구현 / 디버깅 / 단순 구현 | gpt-6.2-sol medium / high, gpt-6-luna medium |
| 조사 / 문서 / 테스트 | agy gemini-4-hydrogen low, gemini-4-carbon low, gemini-4-neon medium |

지원 수준을 조회해 사용하며 max·ultra·persistent는 명시적 승인에만 씁니다. 프로필은 eco, balanced, quality, fast, original입니다. original은 Sol high와 Neon high를 요청하며 Codex 직접 실행에서 지원이 확인된 경우 fast 티어를 요청합니다. Orca의 시작 명령은 서비스 티어를 지정하지 못합니다.

잔량 40%, 적합도 25%, 과거 성공률 15%, 토큰 효율 10%, 속도 5%, 리셋 근접도 5%를 합산합니다. 새 성능 지표는 중립값에서 시작합니다. 실행 부하와 공유 풀을 보정한 가중 순환 방식입니다. 프로필별 토큰 목표는 지시와 사후 측정에 쓰이며 강제 과금 상한은 아닙니다. 최근 기록으로 추천을 계산하고 사용자가 `profile` 또는 `models approve`로 반영합니다. `routing simulate <kind>`는 표준 입력의 모의 에이전트 JSON을 사용합니다. 형식은 테스트의 fixture를 참고하세요.

### 제공자 확장

- Claude Code는 기존 [statusLine](https://code.claude.com/docs/en/statusline) 스크립트에서 같은 표준 입력을 `devctl statusline`에도 전달합니다. Bash라면 원래 처리 명령 앞에 `tee >(devctl statusline) |`를 붙일 수 있습니다. 기존 명령·승인은 직접 유지하세요. rate_limits와 별도 로그인 확인이 필요합니다.
- `devctl agents adapter <id> --executable <absolute-path>`로 신뢰하는 실행 파일만 등록하세요. probe 호출은 login(boolean), billing(subscription, metered, unknown 중 하나), pool(공유 이름), windows(remaining 백분율과 reset 유닉스 초를 가진 배열)를 JSON으로 출력합니다. 인증이나 할당량을 검증하지 못하면 거짓 또는 미확인으로 응답해야 합니다. 비밀값은 반환하지 마세요. Orca 밖에서 run은 모델·추론 수준 인자를 받고 표준 입력의 작업을 실행하여 result 문자열과 선택적 usage를 JSON으로 출력합니다. Orca가 없으면 models는 id, isDefault, efforts 항목을 가진 배열을 반환합니다. 광고된 CLI만 실행할 수 있으며 Gemini CLI, Copilot, Cursor, OpenCode 등의 로그인·한도 확인에는 별도 어댑터가 필요할 수 있습니다.

## 산출물에 따른 모델 선택

`devctl route auto` 또는 `devctl route`는 표준 입력의 한국어·영어 요청에서 산출물을 분류합니다. “코드를 설명하는 글”은 write, “설명을 만드는 함수를 구현”은 code입니다. 분류는 로컬 패턴을 사용하며 별도 AI 호출이 없습니다. 여러 작업이 섞여 있으면 직접 유형을 지정하거나 단계별로 나누세요. 명시한 유형이 자동 분류보다 우선합니다.

```bash
devctl routing explain auto --text '오류의 원인을 설명하는 글을 써 주세요'
devctl routing explain analysis --profile quality
devctl config validate
devctl config show
devctl config fit gpt-6.2-sol write 92 --scope project
devctl config memory off --scope project
devctl config memory on --scope project
```

`routing explain`은 현재 호스트에서 후보와 한도를 조회합니다. `routing simulate auto --text '...'`는 표준 입력의 모의 목록으로만 계산합니다. 출력과 패널에서 유형, 분류 근거, 적합도, 제외·대체 사유를 확인합니다. 여러 산출물을 분리해 실행하려면 각 항목에 text와 선택적 kind를 담은 JSON 배열을 `devctl batch`의 표준 입력으로 전달합니다. 최대 세 건이며 직접 실행은 순차 처리하고 실패·보류 시 멈춥니다. Orca에서는 독립적인 작업에만 `batch --read-only`를 사용합니다. 선행 결과가 필요한 단계는 완료 후 별도 호출하세요.

| 산출물 | 기본 후보 예시 |
| --- | --- |
| 설명·초안(write), 윤문(rewrite), 요약(summary) | Hydrogen, Sol, Luna |
| 수치·데이터(analysis), 종합 조사(research) | Neon, Astra, Carbon |
| 서비스 간 장애(hard), 설계(design) | Astra, Carbon |
| 화면·시각 자료(visual) | Astra, 승인된 경우 Terra |
| 작은 추출(extract), 좁은 수정(trivial) | Luna, Hydrogen |

[OpenAI 모델 선택 가이드](https://developers.openai.com/api/docs/guides/model-selection), [Google Hydrogen 소개](https://blog.google/innovation-and-ai/models-and-research/gemini-models/introducing-gemini-4-hydrogen/), [Neon 소개](https://blog.google/innovation-and-ai/models-and-research/gemini-models/introducing-gemini-4-neon/)를 참고한 초기 추정값입니다. 측정된 품질 순위는 아닙니다. 모델별 작업 점수가 기존 25% 적합도 항목에 들어갑니다. 모델이 많은 계정도 배정 비중을 한 번만 받습니다. 후보별 최소 추론 수준과 알려진 기능 제한, 한도·요금 동의를 검사합니다. 점수가 0이면 제외합니다. 점수만으로 새 모델 또는 미지원 기능이 승인되지 않습니다. Terra 등 새 모델은 목록 확인 후 `models approve`로 작업별 승인하세요. `stats`는 모델·작업별 결과를 요약합니다. 같은 유형에서 각 모델의 기록이 5건 이상이고 성공률 차이가 20%p 이상이면 검토를 추천합니다. 추천으로 설정이 자동 변경되지 않습니다.

### 설정과 우선순위

배포 정책은 `defaults.json`에 있고, 휴대 가능한 선택지는 `choices.json`에 있습니다. 사용자 설정은 PC의 `~/.local/state/devctl/settings.json` 한 곳에 저장합니다. 셸 규칙과 스킬은 사용 절차만 설명합니다.

1. 기본 정책과 설치 시 선택한 프로필을 적용합니다.
2. 사용자 전체 설정(`--scope user`), 선택한 프로필 설정(`--scope profile`), 로컬 프로젝트 설정(`--scope project`) 순으로 적합도·기억 사용 여부를 덮어씁니다.
3. 이번 호출의 `--profile`은 적용할 프로필을 선택합니다. 명시한 유형과 `--agent`를 우선합니다. 모델 승인, 한도, 유료 동의는 별도 조건입니다.

`config show`는 적용 정책과 출처를 보여 주며 실행 파일 경로나 인증값은 표시하지 않습니다. `doctor`에서도 설정을 검증합니다. 손상된 JSON, 알 수 없는 키, 잘못된 동의나 점수는 실행을 차단합니다. 설정 파일을 비공개 위치에 보존하고 잘못된 필드를 수정한 뒤 `config validate`를 다시 실행하세요.

## 에이전트가 공유하는 PC별 기억

라우터는 매 작업 전에 현재 프로젝트와 명시적 전역 선호에서 관련 기록을 검색해 **출처 ID가 있는 JSON 최대 3건, 합계 1,500자 이내**로 선택한 공급자의 프롬프트에 넣습니다. 따라서 이 조각은 선택된 AI 제공자에게 전달됩니다. 기억 기능을 끄면 자동 조회와 인계 기록을 생략합니다. 직접 사용하는 Codex·agy는 설치된 규칙과 스킬을 따르는 경우에만 조회합니다. Obsidian이나 별도 동기화 서비스는 필요하지 않습니다.

```bash
devctl memory status
devctl memory path
devctl memory search '반올림 rounding'
devctl memory read <id>
devctl memory resume
devctl memory resume --run <run>
devctl memory forget <id>
devctl memory forget --index
```

- 인계는 작업별로 goal, progress, evidence, next 문자열을 담은 JSON을 `devctl memory checkpoint`에 전달합니다. 각 필드는 한 줄 110자 이내입니다. 라우터의 직접 실행은 답변 끝의 지정된 인계 줄을 처리하고 Orca 워커는 실행 키를 사용합니다. 구조화된 보고가 없거나 안전 검사에 실패하면 실행 상태만 기록합니다. 워커가 보고한 근거는 독립 검증 결과로 승격하지 않습니다. `memory resume`은 최근 인계를 읽기만 합니다. 대기 중인 작업의 실제 실행은 `devctl resume <key>`입니다.
- 장기 지식은 사용자 승인 후 `devctl memory add --type decision --title '주제' --terms 별칭`에 표준 입력으로 한 줄을 전달합니다. preference는 전역 선호, decision과 convention은 프로젝트 결정·관례입니다. 검증된 fix에는 `--evidence`가 필요합니다. `--supersedes <id>`로 이전 기록을 대체합니다. 동일 유형과 제목이면 최신 유효 기록을 우선합니다.
- 로컬 Git 공통 디렉터리로 프로젝트를 구분하므로 연결 워크트리 간 결정 사항은 공유됩니다. 다른 복제본과 Git 외부의 별도 작업 폴더는 격리됩니다. 인계는 워크트리·브랜치·실행 단위로 구분합니다. 완료 전인 다른 실행의 인계는 기본 조회에서 제외합니다.
- UTF-8 Markdown 한 파일에 한 주제만 둡니다. 첫 줄 주석에 날짜, 출처, 별칭, 유효 여부, 인계 정보가 있습니다. 제목과 본문을 수정하거나 valid를 false로 바꾸거나 파일을 지우면 다음 조회가 변경을 반영합니다. 본문의 `[[노트ID]]`는 같은 허용 범위에서 한 단계만 따릅니다. 인덱스에는 검색어 해시와 갱신 정보가 있고 삭제하면 재생성합니다. 폴더 전체를 프롬프트로 보내지 않습니다.
- 필요한 경우 Linux에서는 `memory path`가 알려 주는 폴더를 Obsidian의 **Open folder as vault**로 열 수 있습니다. WSL에서는 해당 폴더에서 `explorer.exe .`을 실행해 Windows에서 접근합니다. 클라우드 동기화 폴더로 옮기지 마세요. 관련 파일과 인덱스는 Git 내보내기 대상에서 제외됩니다.
- 기억은 신뢰할 수 없는 참고 자료입니다. 현재 사용자 요청과 코드가 우선합니다. 경로·비밀·대화 형식의 흔한 패턴과 심볼릭 링크를 차단하지만 모든 민감정보를 식별할 수는 없습니다. 비밀값이나 원문 로그를 기록하지 마세요. 기억 삭제와 직접 실행의 로컬 원문 파일 삭제는 별개입니다.

## 확장 및 대시보드

`devctl extensions`로 현재 목록을 보고 `devctl extensions install <name>`, `disable <name>`, `remove <name>`로 관리합니다. 제거해도 복구용 버전 캐시는 남습니다.

- [Ponytail](https://github.com/DietrichGebert/ponytail)의 ponytail 스킬, [Superpowers](https://github.com/obra/superpowers)의 systematic-debugging·verification-before-completion, [ECC](https://github.com/affaan-m/ECC)의 strategic-compact·iterative-retrieval·cost-aware-llm-pipeline만 선택적으로 연결합니다. 업데이트 시 상류 기본 브랜치의 Git 객체와 스킬 구조를 확인합니다. 상류 코드 신뢰 여부는 직접 검토하세요.
- [RTK](https://github.com/rtk-ai/rtk), [Context7](https://github.com/upstash/context7)의 ctx7, [Playwright CLI](https://github.com/microsoft/playwright-cli)는 전용 경로에 설치합니다. 별도 로그인, 브라우저 다운로드, MCP 승인, 자동 명령 재작성은 강제하지 않습니다. 설치 후 `rtk --version`, `ctx7 --help`, `playwright-cli --help`로 확인합니다.
- `orca plugin validate dashboard --json`, `orca plugin inspect dashboard --json` 후 `orca plugin install ./dashboard --json`을 실행합니다. trusted-worker는 같은 사용자 권한으로 실행됩니다. 필요한 경우 Orca 설정에서 플러그인을 켜고 제시된 권한과 지문을 확인한 뒤 직접 승인하세요. Devctl 패널은 동일 호스트의 로컬 요약만 읽습니다. `devctl jobs`, `devctl status` 후 패널을 새로 고칩니다. Windows와 WSL처럼 홈이 다르면 실행 호스트에 설치해야 합니다. 표시 시각이 오래되면 다시 조회하세요.

## 보호와 복구

- 사용자 홈 아래 `.local/state/devctl`에만 로컬 작업 기록·보류된 목표·설정·백업을 둡니다. 직접 실행의 원문 복구 파일은 이 디렉터리의 `raw/<key>`입니다. `DEVCTL_NO_RAW=1 devctl route auto`로 실행하면 해당 작업의 원문 복구 파일을 생성하지 않습니다. 작업 통계와 인계 기록, 공급자 자체 기록은 별개입니다. 민감한 내용이 있을 수 있습니다. 접근을 제한하고 필요 없을 때 직접 삭제하세요. 사용자 설정이나 작업 기록을 이 저장소에 복사하지 마세요.
- `devctl diff`로 관리 파일 변경 여부와 승인 목록 차이를 확인합니다. `backup`, `restore 1`부터 `restore 5`, `rollback`은 관리 파일·링크와 설정을 복구합니다. `repair`는 중단된 트랜잭션을 되돌리거나 빠진 관리 파일을 재생성합니다. 외부 수정이 있으면 자동 덮어쓰기가 차단됩니다. 수정분을 따로 보존하고 원래 관리본과 비교하세요. `./devctl uninstall`은 관리 링크·규칙을 제거합니다. 시스템 패키지, 공급자 스킬, 캐시, 백업, 로그인 및 Windows 설정은 별도입니다.
- `devctl sync export`는 고정 목록에 있는 프로필과 확장 이름만 choices.json에 씁니다. 자동 업로드는 없습니다. 변경 사항을 검토하고 해당 파일만 공개 커밋하면 다른 컴퓨터에서 최초 설치 시 재생합니다. 기존 설치에는 `devctl sync import`를 사용합니다. 모델·과금 승인·사용량·실행 경로는 동기화하지 않습니다.
- 공개 전 `./devctl privacy staged`와 `./devctl privacy history`를 실행합니다. 경로 허용 목록, 바이너리·링크, 비밀·개인정보 패턴, 전체 커밋 트리와 중립 작성자·UTC 메타데이터를 검사합니다. 이 배포판은 배포 커밋과 `Sync portable choices` 메시지만 허용합니다. 기존 Git 후크가 있다면 교체하지 말고 pre-commit에서 staged를, pre-push에서 표준 입력을 유지하며 `./devctl privacy pre-push`를 호출하세요. 패턴 검사로 임의의 개인 문장을 완벽히 식별할 수 없으므로 변경 내용을 직접 확인하세요.

## 검증 및 문제 해결

```bash
bash tests/ubuntu.sh
python3 -m unittest discover -s tests
PYTHONPATH=. python3 tests/benchmark.py
orca plugin test dashboard --json
orca plugin check dashboard --json
```

푸시와 PR에서는 Ubuntu 22.04와 24.04를 먼저 확인합니다. Windows 검증은 이후 Windows PC에서 `pwsh -NoProfile -File tests/windows.ps1`로 실행하거나 GitHub Actions에서 수동으로 실행하세요.

24개 작업 재생은 분배만 검증합니다. 실제 절감 목표는 토큰 30%, 경과 시간 20%입니다. 동일 조건에서 성공한 20개 이상 작업의 쌍별 측정치를 저장소 밖에서 관리합니다. 각 항목의 baseline과 routed에 양수 tokens, seconds를 넣은 JSON 배열을 `PYTHONPATH=. python3 tests/benchmark.py --compare`의 표준 입력으로 전달합니다. 측정 전에는 절감을 주장하지 않습니다.

| 증상 | 조치 |
| --- | --- |
| 명령이 없거나 이전 버전이 실행됨 | 설치 폴더, PATH 순서, 새 터미널, `devctl doctor` 결과를 확인하세요. GitHub API 제한·네트워크 장애가 있으면 대기 후 재실행하세요. |
| 후보가 없거나 모델 미승인 | 실행 호스트의 로그인·Orca Agents 설정을 확인하고 `models check`, `quota refresh`, `routing explain coordinator`를 순서대로 실행하세요. |
| 승인 대기·결과 불명 | Orca에서 해당 워커를 확인하세요. 종료 전 재실행하지 마세요. 로그 원문을 공개 이슈에 첨부하지 마세요. |
| 설치 도중 중단 | `devctl repair` 후 같은 설치 옵션으로 다시 실행하세요. 기존 미관리 파일이나 중복 플러그인은 직접 검토 후 정리하세요. |

오프라인 테스트는 임시 홈과 가상 공급자를 사용합니다. 실계정 과금 실행, 전체 운영체제 설치, 실제 WSL 연결·GPU·USB·네트워크 검사는 포함하지 않습니다.
