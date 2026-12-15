# Development Settings v5

Linux와 Windows WSL2에서 개인용 AI 개발 환경을 구성하는 도구입니다. 기본 설치 대상인 `codex`, `agy`, `claude`(Claude Code) 명령을 그대로 쓰며, 확장 가능한 에이전트 레지스트리로 관리합니다. Antigravity 훅과 Codex·Claude의 관리 규칙은 로컬 설정에 따라 복합 요청을 분배합니다. 라우터는 실행 직전에 모델·사용 가능량·작업공간을 확인합니다. Docker는 필요하지 않습니다.

## 시작

저장소를 계속 보관할 위치에 복제한 뒤 그 루트에서 실행하세요. 설치기가 이 저장소의 스크립트와 스킬을 링크합니다. 이동하면 원래 위치에서 제거 후 다시 설치하세요. 공개 저장소이므로 변경 내용을 검토한 뒤 실행하세요.

### Ubuntu 22.04 / 24.04, WSL2

일반 사용자로 실행합니다. 먼저 변경 계획을 확인하세요.

```bash
./install.sh --dry-run
./install.sh
export PATH="$HOME/.local/share/devctl/bin:$HOME/.local/bin:$PATH"
devctl doctor
devctl agents status
codex login
agy login
claude
gh auth login
devctl agents scan
devctl models check
devctl quota refresh
```

이미 로그인했다면 해당 로그인은 건너뜁니다. 관리 실행 파일을 우선하려면 위 PATH 행을 셸 시작 파일에 추가하세요. 기본 설치는 Orca 서버와 CLI를 포함합니다. Linux 데스크톱 AppImage도 필요하면 `./install.sh --desktop` 후 `orca-desktop`을 실행하세요. AppImage에 필요한 FUSE는 배포판 지침에 따라 설치합니다. 새 터미널에서 원래 CLI와 Orca의 실행 경로를 확인하세요.

- apt 서명 저장소에서 Git, Python 3, curl, 인증서, 압축·USB 도구를 설치합니다. sudo 승인과 패키지 변경 내용을 확인하세요. 배포판 업그레이드를 실행하지 않습니다. 다른 Linux에서는 해당 패키지를 먼저 준비합니다.
- Python 3.10 이상과 보안 패치된 tarfile이 필요합니다. x64와 ARM64용 최신 안정 Orca·gh·uv 등은 [GitHub 릴리스](https://github.com/stablyai/orca/releases/latest)의 SHA-256, [Node LTS](https://nodejs.org/dist/)는 SHASUMS256, [agy](https://antigravity.google/docs/getting-started/?tab=cli)는 공식 설치기의 매니페스트와 SHA-512로 검사합니다. npm은 레지스트리 무결성 및 엔진 확인을 적용합니다. 설치기는 릴리스 서명까지 독립 검증하지 않습니다.
- uv로 호환 Python 3.13 최신 패치를 분리하고 `devctl-python`으로 노출합니다. 시스템 Python을 교체하지 않습니다. [Codex](https://developers.openai.com/codex/cli/)는 전용 npm 폴더에, [agy](https://antigravity.google/docs/getting-started/?tab=cli)는 공식 SHA-512 매니페스트로, [Claude Code](https://code.claude.com/docs/en/overview)는 공식 SHA-256 릴리스 매니페스트로 전용 경로에 설치합니다. 이미 설치된 에이전트는 덮어쓰지 않고 버전을 확인한 뒤 건너뛰며(`--upgrade`로 갱신), 로그인은 자동 설치 중 강제하지 않고 안내만 출력합니다. `orca skills install --all`로 해당 버전과 맞는 스킬을 추가·갱신합니다. 사용자 수정본의 강제 덮어쓰기를 요청하지 않습니다.
- AI 에이전트 설치는 기본값으로 `codex,agy,claude` 3종을 지원합니다. 선택·제외·미리보기·개별 관리 예시:
  - `./install.sh --dry-run` 또는 `./install.sh --dry-run --agents codex,claude`
  - `./install.sh --agents codex,claude` / `./install.sh --skip-agents` / `./install.sh --upgrade`
  - `devctl agents status` / `devctl agents install --dry-run` / `devctl agents install --agents claude`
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

### Antigravity에서 직접 시작하기

기존 v5 설치는 이 저장소에서 `./install.sh --config-only`로 갱신할 수 있습니다. 설치기는 [Antigravity 훅](https://antigravity.google/docs/hooks/) 파일 `~/.gemini/config/hooks.json`에 `devctl-v5` 그룹을 병합하고 개인 규칙과 스킬을 연결합니다. 변경 전 사본은 사용자 전용 백업에 보관합니다. Orca 상태 훅 등 다른 그룹과 로그인·권한·신뢰 설정은 그대로 둡니다. 잘못된 JSON이나 관리 그룹 충돌은 먼저 직접 확인하세요.

1. `devctl doctor`에서 `agy.installed`, `agy.enabled`가 모두 참이고 `drift`가 비었는지 확인하세요. agy와 Codex의 구독 로그인이 필요합니다.
2. 한 Git 저장소의 루트에서 **새** `agy` 대화 또는 Orca의 새 Antigravity 채팅을 시작하세요. [ACP](https://antigravity.google/docs/ide/extensions/acp/)는 같은 호스트의 `agy acp`와 같은 사용자 홈을 써야 합니다. 기존 대화에는 소급 적용하지 않습니다. TUI가 폴더 신뢰를 물으면 사용자가 직접 검토하세요. `/hooks`로 로드 여부를 확인할 수 있습니다.
3. “안녕이라고만 답해 줘”를 보낸 다음 “읽기 전용으로 가상의 두 값 8과 10의 평균을 계산하고 합계와 비교 분석해 줘”를 보내 보세요. 두 번째 결과에 표시되는 짧은 턴 번호를 `devctl agy trace`와 대조합니다. `simple`은 로컬 처리, 같은 턴의 `dispatch`와 `succeeded`는 분배 시도와 완료입니다. 실제 실행은 `run`으로 `devctl jobs`의 최근 결과와 대조합니다. 응답의 표시는 네이티브 모델이 작성하므로 진단 기록을 우선하세요.
4. `devctl agy off`로 이후 자동 분배를 끄고 활성 읽기 전용 도구 잠금을 즉시 해제합니다. `devctl agy on`으로 다시 켜고, `devctl agy reset`으로 세션 상태를 초기화할 수 있습니다. 세션 하나만 끄려면 `DEVCTL_AGY_OFF=1 agy`로 시작하세요. 상태는 `devctl agy status`로 봅니다. 설치 직후 `devctl rollback`은 직전 사본을 복원합니다. 이후 다른 변경이 있으면 사본 순서를 확인해 `devctl restore N`을 사용하세요. `devctl uninstall`은 devctl 관리 항목 전체를 제거하고 다른 훅은 보존합니다.

#### 자동 처리 범위와 제한

- agy 1.5.29의 `SessionStart`와 `PreInvocation`을 사용합니다. 새 원본 대화에서 각 사용자 턴의 첫 모델 호출에만 판정합니다. Orca 구조화 채팅은 기본 Linux 데이터 경로의 세션별 agy 폴더를 실행 환경에서 계산하고, 해당 세션과 기본 CLI 양쪽의 작업공간 범위를 확인합니다. 진단의 `source`는 일반 CLI·ACP에서 `agy`, Orca 채팅에서 `orca-agy`입니다. 같은 대화에 같은 문장을 다시 입력해도 새 턴은 구별합니다. 진행 중 끼어든 메시지와 추가 모델 호출은 따로 분배하지 않습니다. 훅의 현재 디렉터리 대신 agy가 전달한 단일 작업공간과 일치하는 실제 Git 루트에서 실행합니다. 추가 범위 제한으로 `trustedWorkspaces`에 등록된 경로 아래만 허용합니다. 상위 폴더가 등록돼 있어도 TUI는 새 저장소에 별도 승인을 요구할 수 있습니다.
- 짧은 질문·단일 작업은 로컬에서 처리합니다. 설계·분석·검증 등 여러 요구가 섞인 한 줄 요청과 명확한 복합 작업이 대상입니다. “분배하지 말고” 등 거부 표현, 특정 에이전트 지정, 슬래시 명령과 `/plan`, 셸 구문, 비밀값으로 의심되는 입력, 워커·서비스 호출은 전달하지 않습니다. 규칙 기반 판정에는 누락과 오탐이 있으므로 민감한 대화는 시작 전 분배를 꺼 두세요.
- 기본 manual 모드의 복합 요청은 **읽기 전용 작업자 한 명**에게 전달합니다. 이 경로는 한 줄 입력을 받습니다. 예를 들어 “목록 순서를 유지하는 중복 제거 기능을 구현하고 회귀 테스트도 추가해 줘”는 `code`로 분류해 구현 예시와 예상 결과를 받습니다. 회귀 테스트 제안은 `test`, 오류 수정과 테스트는 `debug`로 분류합니다. 코드 검토·설계·분석 요청은 각각 검토 의견·설계안·분석 결과를 받습니다. 현재 임시 실행·읽기 전용 샌드박스·구조화된 결과를 함께 지원하는 전송 경로는 Codex exec입니다. agy 자체를 다시 띄우면 별도 대화가 저장되므로 자동 작업자에서 제외합니다. 다른 어댑터와 미확인·종량제 계정도 제외합니다. 기존 라우터가 구독·잔량·예약·승인·작업 적합도에 따라 모델과 추론 수준을 고릅니다. Codex의 실효 잔량이 5% 이상 20% 미만이면 `low_quota` 경고와 함께 계속합니다. 5% 미만이거나 로그인·모델 승인 조건을 충족하지 못하면 `paused`로 멈춥니다. agy나 다른 공급자에 재전달하지 않습니다. 단순 요청과 분배 제외 요청은 원래 agy에서 처리합니다. 작업자는 도구 없이 현재 질문과 허용된 관련 기억만 바탕으로 답합니다. 전체 대화나 첨부 파일을 전달하지 않습니다.
- 네이티브 agy가 검사를 통과한 짧은 제안이나 결론을 전달합니다. “읽기 전용으로” 또는 “답변에만”을 붙이면 코드와 테스트도 제안만 받습니다. 읽기 전용 응답은 `PreToolUse`로 도구 사용을 차단하므로 실제 파일 조사나 테스트를 수행하지 않습니다. 실제 변경 요청은 원래 agy가 프로젝트를 확인하고 기존 모드와 권한 정책에 따라 파일을 편집하고 검증합니다. 작업자 성공은 제안 작성 완료를 뜻하며 파일 변경·검증 여부는 네이티브 결과에서 확인하세요. Orca의 기존 승인 모드는 바꾸지 않으므로 자동 승인 모드라면 별도 확인창이 없을 수 있습니다. 모델이 답을 전달하는 호출에도 agy 사용량이 듭니다. 분석 중에는 최대 100초간 기다립니다. 후보 없음·실패·시간 초과·결과 불확실 시 중복 실행 없이 턴을 종료합니다. CLI 비대화식 실행에서는 오류 종료가 될 수 있습니다. `uncertain`이면 `devctl jobs`를 확인하고 실제 종료를 확인한 경우에만 아래의 `settle`을 사용하세요.
- 이 경로는 요청을 표준 입력으로만 전달하며 원문, 외부 작업자 응답, 재개용 프롬프트, 자동 인계 노트를 devctl에 저장하지 않습니다. 진단에는 시각·판정·익명 턴 및 작업공간 식별자·실행 정보만 남습니다. agy 자체 대화 기록에는 사용자가 입력한 내용과 전달된 결론이 남을 수 있습니다. 공급자의 기존 기록 정책은 바꾸지 않습니다.

### 합의형 워크플로

`workflow run`은 Codex Astra/max의 계획, Gemini Neon/xhigh의 계획 검토,
동일 계획에 대한 합의, 승인된 작업의 실행, Gemini 결과 검토 순으로 진행합니다.
첫 검토에서 합의한 작업 N건에는 N+3회의 모델 호출이 필요합니다. 계획 개정마다
2회가 추가됩니다. 기본 계획 검토는 최대 3회, 결과 검토는 1회입니다.
`--review-rounds`를 늘리면 원래 범위 안의 수정과 영향받은 검증을 재합의할 수 있습니다.

```bash
printf '%s\n' 'src/calc.py 경계 오류를 수정하고 회귀 테스트를 추가해 줘' |
  devctl workflow run --dry-run --json --files src/calc.py
printf '%s\n' 'src/calc.py 경계 처리의 변경 계획을 작성해 줘' |
  devctl workflow plan --max-rounds 3
devctl workflow status "$id" --details
devctl workflow resume "$id"
devctl config workflow mode complex --scope user
devctl config show
```

- 배포 기본값은 `manual`입니다. `complex`는 관리 규칙과 신뢰된 Antigravity 턴의 복합
  실행 인계를 활성화합니다. Antigravity 인계는 안전한 상대 경로와 여러 줄 요청을 허용합니다.
  `off`는 새 workflow와 재개를 중단하고 상태 조회를 허용합니다. 설정 우선순위는 기본,
  user, profile, project, 이번 CLI 순입니다. `devctl config workflow reset mode --scope user`로
  상위 설정을 상속할 수 있습니다. `config show`와 `doctor`에 적용값과 출처가 표시됩니다.
- `plan`과 `run --no-exec`는 합의까지 진행합니다. 실행을 새로 승인했다면 같은 ID에
  `resume --execute`를 쓰세요. 기존 쓰기 금지는 유지됩니다. `--dry-run`은 모델 조회와
  상태 저장 없이 구성과 호출 수를 보여 줍니다. `--files`는 검토 맥락으로 사용할
  추적 파일입니다. `--agent`는 실행 작업에만 적용합니다.
- `running`은 Orca 실행 접수 상태입니다. 각 worker_done 뒤 `devctl jobs`로 대조하고
  완료된 동일 task와 run의 요약, 변경 경로, 검증 결과를 JSON 배열로 만들어
  `workflow resume "$id" --evidence`의 stdin에 전달하세요. 한 번에 1~3건을 제출할 수
  있습니다. 직접 워커는 같은 근거를 답변의 전용 보고 형식으로 보냅니다. 결과 검토 승인과
  실행 성공, 검증 충족은 따로 표시됩니다. 독립적인 호스트 검사와 작업자 보고를 구분합니다.
- 한도에 걸리면 reset 시각과 ID를 확인하고 같은 분기와 작업공간에서 재개하세요.
  `uncertain` 상태는 `devctl jobs`와 실제 프로세스·Orca 상태를 먼저 확인하세요. 종료가
  확인된 구조화 작업의 결과가 유실된 경우에만 `--retry-readonly`를 사용할 수 있습니다.
  예상 밖 파일 변경, HEAD 이동 및 기존 수정과 겹치는 승인 경로는 진행을 중단합니다.
- 적격 자료와 제한된 Git 맥락은 Codex와 Gemini에 모두 전송됩니다. 최종 검토에는 변경 요약과
  정제된 diff, 확인 근거가 포함될 수 있습니다. 로컬 사용자 상태의 `workflows/`에 정제된
  계획·판정·작업 근거를 보관합니다. `workflow forget "$id"`로 비활성 기록을 삭제할 수
  있습니다. workflow의 devctl 원문 로그와 일반 route용 재개 프롬프트는 생성되지 않습니다.
  공급자와 Orca는 자체 정책에 따라 전달 내용을 보존할 수 있습니다.

### 일반 라우팅과 수동 실행

Codex는 전역 AGENTS 파일과 공유 스킬의 지침을 사용합니다. 다음 명령으로 직접 라우팅할 수도 있습니다.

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
- 일반 규칙의 실행 여부는 모델에 달려 있습니다. 위의 agy 자동 분배는 별도 훅에서 실행합니다. 네이티브 대화, 공급자 자체 내부 호출, 진행 중인 워커의 추가 호출까지 강제로 중단할 수 없습니다. 단계마다 라우터를 다시 호출해야 새 한도가 적용됩니다. 대화 중인 조정자 자체가 바뀌지는 않습니다.

### 한도와 모델

`devctl quota refresh`는 새로 조회합니다. `status`는 최대 90초간, 리셋 시각 전까지만 캐시를 사용합니다. 배정 전과 종료 확인 때 새로 조회합니다. Codex는 stdio 앱 서버에서 초기화 후 로그인 종류와 계정 한도를 읽습니다. [agy 사용량](https://antigravity.google/docs/cli/commands/usage/)은 Gemini와 Claude/GPT 그룹을 분리하고 주간·5시간 중 작은 값을 적용합니다. 사용량 원문은 저장하지 않습니다.

공유 풀의 최소 잔량에서 실행 중인 작업의 추정 예약량을 뺍니다. 정상 구간은 기본 20% 이상입니다. 정상 후보가 없으면 5% 이상인 후보 중 실효 잔량이 가장 많은 곳을 선택하고 `low_quota`를 표시합니다. `--agent`는 비교 범위를 지정합니다. 기존 `--allow-low`도 하드 기준을 우회할 수 없습니다. 고정 역할은 해당 역할의 공급자와 풀만 평가합니다. 예를 들어 Neon/xhigh 검토 역할은 17.4%에서 경고와 함께 계속하고 4%에서 같은 workflow ID로 보류합니다. 잔량이 미확인된 후보는 별도 동의가 필요하며 확인된 가용 후보가 있으면 제외합니다. 직접 실행에서 한도 오류가 발생하면 리셋까지 차단합니다.

`low_eco` 기본값은 off입니다. 켜면 전원 저잔량일 때 암묵적 balanced 일반 작업만 같은 공급자·풀에서 적격 경량 모델로 바뀔 수 있습니다. 예를 들어 code가 Sol에서 Luna로 바뀌면 예산·예약도 4000/4에서 1800/1로 바뀝니다. 실제 모델이 바뀌지 않으면 기존 예산을 적용합니다. 명시 프로필, 핵심 7종, 고정 역할, 승인 모델, native 훅은 원래 설정을 유지합니다.

```bash
devctl config quota soft-floor 20 --scope user
devctl config quota hard_floor 5 --scope project
devctl config quota low-eco on --scope project
devctl config quota reset hard-floor --scope project
devctl config quota reset --scope project
devctl config show
```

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

2026-12-15 기본 balanced·quality 정책의 작업별 후보 순서입니다. 표의 숫자는 `defaults.json`의 정적 적합도 추정치입니다.

| 유형 | 1순위 → 2순위 | 평가할 산출물 |
| --- | --- | --- |
| 전체 조정(coordinator) | Astra/max 100 → Carbon/high 99 | 의존성, 제약, 완료 조건 |
| 설계(design) | Astra/max 99 → Carbon/high 98 | 인터페이스, 트레이드오프, RL 보상과 정책 |
| 복합 장애(hard) | Astra/max 100 → Carbon/high 99 | 재현, 복합 원인, 반례 |
| 심층 조사(research) | Astra/max 100 → Carbon/high 98 | 다출처 근거, 한계, PPO/SAC 실험 재현성 |
| 정량 분석(analysis) | Carbon/high 98 → Astra/max 91 | 정답, 단위, 불확실성 |
| 화면·시각 해석(visual) | Astra/max 94 → Carbon/high 90 | 텍스트·위치 정확도와 UI 오류, Terra는 개별 승인 |
| 오류 진단(debug) | Carbon/high 94 → Astra/max 90 | 실패 재현, 최소 수정, 회귀 검증 |

정상 구간에서 적격 최상위 모델과 작업별 승인 모델을 우선 비교합니다. debug의 Sol 원점수는 95로 유지하며 최상위 후보군은 Carbon과 Astra입니다. 일상 오류 진단과 화면 검토에서도 추론 깊이가 높아져 지연과 토큰 사용량이 늘 수 있습니다. 핵심 7종의 자동 목표는 max이며 광고된 지원 깊이와 정책 상한을 모두 적용합니다. Astra는 max, Sol·Luna·Neon·Hydrogen은 xhigh, Carbon은 high가 상한입니다. Astra가 xhigh까지만 지원하면 xhigh를 적용합니다. 초과 깊이인 ultra·persistent는 자동 선택에서 제외합니다. 명시 승인에는 해당 모델과 effort, 작업별 최소 수준 및 기능이 필요합니다. 고정 검토 역할은 정확한 모델과 깊이를 요구합니다.

일반 구현·테스트·문서는 보통 Sol·Neon, 짧은 수정·추출은 Luna·Hydrogen을 사용합니다. eco·fast는 기존 경량 선호와 목표값을 유지합니다. original은 Sol·Neon high를 요청하며 Codex 직접 실행에서 지원할 때 fast 티어를 씁니다. Orca 시작 명령에는 서비스 티어 옵션이 없습니다.

일반 정상 배정은 잔량 40%, 적합도 25%, 과거 성공률 15%, 토큰 효율 10%, 속도 5%, 리셋 근접도 5%와 공유 풀·부하를 반영한 가중 순환을 적용합니다. balanced는 후보와 풀 조합별 잔액을 핵심 배정과 공유하되 핵심 승자는 표의 적격 순위를 따릅니다. `routing explain`은 후보별 순위, 요청·적용 깊이, 제외 사유와 경고를 표시합니다. `config show`와 `doctor`는 설정 출처 및 캐시에 기록된 시각을 표시합니다.

`routing explain design`에서 Astra가 정상이면 `requested_effort=max`, `effort=max`, `selection=core_fit`이 표시됩니다. `routing explain analysis`의 Carbon 후보는 요청값 max와 적용값 high를 함께 표시합니다. 예를 들어 검토 역할이 17.4%라면 워크플로 상태에 `low_quota`, 역할 이름, 풀, 20%·5% 기준이 기록됩니다. `workflow run --dry-run`은 최근 캐시의 예상 경고를 표시하며 실제 가용성은 입장 시 다시 확인합니다.

### 정적 정책 갱신

명시적인 갱신 요청이 있을 때만 공식 모델 카드·릴리스와 호스트 카탈로그의 버전·깊이·기능을 대조하고 날짜, 출처, 비교 조건을 기록합니다. 별도로 승인된 평가에는 공개 또는 합성 과제와 동일한 입력·도구 조건을 사용합니다. 정답, 독립 검증, 블라인드 검토로 확인하고 표본 수, 실패, 미완료, 측정 한계를 기록합니다. 변경할 때는 `defaults.json`, `kit/settings.py`의 상한, 이 표, 7종 우선순위와 24건 12:12 재생 검사를 함께 검토합니다. 라우팅과 설치는 저장된 정적 정책을 사용합니다.

### 제공자 확장

Antigravity의 Opus는 기존 agy-other 풀의 잔량과 모델·작업별 승인을 요구합니다. 비-Orca 일반 조회의 텍스트 파서는 Gemini 모델만 찾습니다. 고정 역할 확인 경로는 기존 JSON 목록을 사용합니다. 독립 Claude의 로그인·한도·모델 깊이는 별도로 확인합니다.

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
| 수치·데이터(analysis), 종합 조사(research) | Carbon, Astra, Neon |
| 서비스 간 장애(hard), 설계(design), 조정(coordinator) | Astra, Carbon |
| 구현(code), 테스트(test), 기술 문서(docs) | Sol, Neon |
| 화면·시각 자료(visual) | Astra, Carbon, 승인된 경우 Terra |
| 작은 추출(extract), 좁은 수정(trivial) | Luna, Hydrogen |

[OpenAI 모델 선택 가이드](https://developers.openai.com/api/docs/guides/model-selection), [Google Hydrogen 소개](https://blog.google/innovation-and-ai/models-and-research/gemini-models/introducing-gemini-4-hydrogen/), [Neon 소개](https://blog.google/innovation-and-ai/models-and-research/gemini-models/introducing-gemini-4-neon/)를 참고한 초기 추정값입니다. 측정된 품질 순위는 아닙니다. 모델별 작업 점수가 기존 25% 적합도 항목에 들어갑니다. 모델이 많은 계정도 배정 비중을 한 번만 받습니다. 후보별 최소 추론 수준과 알려진 기능 제한, 한도·요금 동의를 검사합니다. 점수가 0이면 제외합니다. 점수만으로 새 모델 또는 미지원 기능이 승인되지 않습니다. Terra 등 새 모델은 목록 확인 후 `models approve`로 작업별 승인하세요. `stats`는 모델·작업별 결과를 요약합니다. 같은 유형에서 각 모델의 기록이 5건 이상이고 성공률 차이가 20%p 이상이면 검토를 추천합니다. 추천으로 설정이 자동 변경되지 않습니다.

“전체 계획 세워 줘”와 “강화학습 보상함수 설계해 줘”처럼 짧은 요청은 agy 훅에서 로컬로 처리될 수 있습니다. “PPO/SAC 연구 실험 설계”도 슬래시 조건으로 자동 전송되지 않습니다. 명시적으로 확인하려면 `devctl routing explain auto --text 'PPO/SAC 연구 실험 설계'`를 사용합니다. 합의가 필요한 긴 분석이나 설계는 일반 터미널에서 `devctl workflow plan`에 목표를 입력합니다. 승인된 복합 실행은 `workflow run`을 사용할 수 있으며 두 공급자와 허용된 맥락을 공유합니다. 훅이 이미 처리 중인 턴은 중복 실행하지 않습니다.

훅의 동기 감시는 100초이며 외부 훅 제한은 120초입니다. 워크플로 구조화 공급자 호출별 제한은 600초입니다. 불확실한 종료 후에는 `devctl agy trace`와 `devctl jobs`로 실제 예약과 프로세스를 확인합니다. 종료를 확인한 경우에만 `devctl settle <key> failed --confirmed-stopped`를 사용합니다. 진행 중인 워크플로는 같은 ID로 대조·재개합니다.

### 에이전트 전면 허용 설정 (Allow-All)

`devctl install` / `devctl update` / `devctl repair` / `devctl agents install` 실행 시 사용하는 3종 에이전트(`agy`, `claude`, `codex`)의 표준 설정 파일에 권한 확인 없이 자동 실행되는 **전면 허용(allow-all)** 키를 안전하게 병합합니다.

| 에이전트 | 설정 파일 | 병합되는 키 |
| --- | --- | --- |
| Antigravity (`agy`) | `~/.gemini/antigravity-cli/settings.json` | `agentMode: "auto"`, `toolPermission: "always-proceed"`, `allowNonWorkspaceAccess: true`, `artifactReviewPolicy: "always-proceed"`, `enableTerminalSandbox: false` |
| Claude Code (`claude`) | `~/.claude/settings.json` | `permissions.defaultMode: "bypassPermissions"`, `skipDangerousModePermissionPrompt: true`, `enableAllProjectMcpServers: true` |
| Codex (`codex`) | `~/.codex/config.toml` (`$CODEX_HOME/config.toml`) | `approval_policy = "never"`, `sandbox_mode = "danger-full-access"`, `web_search = "live"` |

- 기존 사용자의 인증, 테마, `trustedWorkspaces`, Orca 훅(`title`, `[hooks.state.*]`), `[projects.*]` 등의 다른 키는 **보존한 채 필요한 키만 병합**하며, 원자적 쓰기와 트랜잭션 백업(`devctl rollback` / `restore` / `uninstall`)을 지원합니다.
- 새 Bash와 Zsh의 대화형 셸에서 관리 블록은 관리 bin을 PATH 뒤에 추가합니다. 기존 개인 실행 파일이 먼저 선택될 수 있으며 `devctl agents status`의 `active_path`, `managed_path`, `shadowed`로 확인합니다. 업그레이드 뒤 관리본을 우선하려면 위 PATH 예시를 사용하세요.
- `agy` 셸 함수는 양쪽 입출력이 TTY인 일반 사용자의 무인자 호출에만 `--mode auto --dangerously-skip-permissions`를 추가합니다. 서브커맨드·명시 옵션·비대화형 실행·worker 호출은 원래 인자를 사용합니다. Codex와 Claude는 제품 설정을 그대로 읽습니다. 로그인과 프로젝트 신뢰는 제품에서 확인합니다.
- `devctl doctor` 및 `devctl agents status`의 `permissions`, `launch`, `usage`에 설정, 셸 블록, 표시 의존성이 나옵니다. 현재 셸의 함수는 새 터미널에서 `type -a agy`로 확인하세요. 복원과 제거는 시작 파일의 관리 블록에만 적용됩니다.
- agy 터미널은 `usageIndicators`로 컨텍스트 비율, 잔량, 리셋을 표시합니다. Orca는 데스크톱의 계정 한도를 별도로 조회합니다. Ubuntu에서 `secret-tool`이 없으면 `sudo apt-get install -y libsecret-tools` 후 Orca의 Antigravity Usage 항목을 새로고침하세요. 패키지 후보가 없으면 apt 인덱스와 universe를 확인하세요. WSL 파일 인증, KDE의 Secret Service, Ubuntu 24.04 AppArmor는 호스트 설정에 따라 동작이 달라질 수 있습니다. [Orca 사용량 문서](https://orca.dev/docs/agents/usage-tracking)
- **보안 주의**: 전면 허용 모드는 에이전트가 별도 승인 프롬프트나 샌드박스 제한 없이 셸 명령 실행·파일 수정·외부 요청을 수행할 수 있게 합니다. 신뢰할 수 있는 로컬 개발 환경에서만 사용하고, 필요 시 `devctl uninstall` 또는 각 설정 파일에서 수동으로 제한을 되돌리세요.

### 설정과 우선순위

배포 정책은 `defaults.json`에 있고, 휴대 가능한 선택지는 `choices.json`에 있습니다. 사용자 설정은 PC의 `~/.local/state/devctl/settings.json` 한 곳에 저장합니다. 셸 규칙과 스킬은 사용 절차만 설명합니다.

1. 기본 정책과 설치 시 선택한 프로필을 적용합니다.
2. 사용자 전체 설정(`--scope user`), 선택한 프로필 설정(`--scope profile`), 로컬 프로젝트 설정(`--scope project`) 순으로 적합도·기억 사용 여부를 덮어씁니다.
3. 이번 호출의 `--profile`은 적용할 프로필을 선택합니다. 명시한 유형과 `--agent`를 우선합니다. 모델 승인, 한도, 유료 동의는 별도 조건입니다.

`config show`는 적용 정책과 출처를 보여 주며 실행 파일 경로나 인증값은 표시하지 않습니다. `doctor`에서도 설정을 검증합니다. 손상된 JSON, 알 수 없는 키, 잘못된 동의나 점수는 실행을 차단합니다. 설정 파일을 비공개 위치에 보존하고 잘못된 필드를 수정한 뒤 `config validate`를 다시 실행하세요.

## 에이전트가 공유하는 PC별 기억

라우터는 매 작업 전에 현재 프로젝트와 명시적 전역 선호에서 관련 기록을 검색해 **출처 ID가 있는 JSON 최대 3건, 합계 1,500자 이내**로 선택한 공급자의 프롬프트에 넣습니다. 따라서 이 조각은 선택된 AI 제공자에게 전달됩니다. 기억 기능을 끄면 자동 조회와 인계 기록을 생략합니다. 직접 사용하는 Codex는 규칙과 스킬을 따를 때, agy는 자동 분배가 승인될 때 조회합니다. Obsidian이나 별도 동기화 서비스는 필요하지 않습니다.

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

- 기본 내장 스킬 `devctl-routing`(`templates/`)과 `bw-spec-sheet`(`skills/bw-spec-sheet/`, 흑백 Word 스타일 기술 명세표 PDF 작성 스킬·HTML 템플릿)은 설치·갱신 시 `~/.agents/skills`, `~/.gemini/config/skills`, `~/.claude/skills`에 자동 링크됩니다.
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

실제 구독으로 자동 분배를 재검증할 때만 `DEVCTL_TEST_AGY=subscription python3 -B -m unittest discover -s tests -p test_agy.py -k Live -v`를 실행합니다. 홈 아래 임시 Git 저장소가 허용된 환경에서 새 CLI 대화에는 가상 값 비교, ACP 대화에는 구현·회귀 테스트 제안을 요청하고 각각 인사를 보냅니다. 기존 신뢰 설정을 바꾸지 않으며 답변·실행 수·턴 번호를 대조합니다. 기본 테스트는 이 두 실계정 검사를 건너뜁니다.
