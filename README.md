# MyLoop

MyLoop는 Codex가 실행 기반을 담당하고, 로컬 하네스가 역할, workflow,
artifact, 격리, 고정 기준과 결정적 gate를 관리하는 개발 루프다. 별도
Agent platform, API server, UI, DB, queue 또는 별도 model runtime service를
만들지 않는다. 모델 선택은 Codex가 지원하는 Run별 override만 사용한다.

## 제품과 배포 대상

이 저장소는 **MyLoop 하네스의 구현 소스**다. 완성된 하네스의 기본
배포·적용 대상은 이 저장소 자체나 개별 target repository가 아니라
**macOS Codex 데스크톱 앱의 사용자 전역 환경**이다.

전역 배포는 공식 Codex Plugin 하나를 설치한다.

- OP Root Skill
- MyLoop Init과 MyLoop Goal 사용자 기능 Skill
- MyLoop Design, Review, Implement, Test, Artifacts, Scope Control 역할 Skill
- Developer 기본 구현 원칙인 Ponytail Skill
- stdio MCP server
- versioned Harness runtime과 workspace template

Codex 데스크톱의 새 작업은 어느 저장소에서 시작하더라도 Plugin Root
Skill을 발견하고 `$myloop`를 호출할 수 있어야 한다. Plugin의
`myloop_initialize`와 `myloop_upgrade` tool은 전역 제품을 다시 배포하는
도구가 아니다. 선택한 작업 저장소에 versioned Custom Agent, Hook, Policy,
역할 Skill과 상태 디렉터리를 투영하는 workspace binding 도구다.

Custom Agent와 Hook을 사용자 전역 설정에 강제로 추가하지 않는다. Plugin
Root Skill이 OP 진입점을 제공하고, 각 작업 저장소가 명시적으로 초기화될
때만 그 저장소에 필요한 실행 경계를 설치한다.

## 요구 환경

- Python 3.11+
- macOS Codex 데스크톱 앱
- Codex CLI 또는 데스크톱 앱 번들 Codex 바이너리
- 실제 strict validation에는 Git 저장소와 호환되는 Codex subagent 설정
- Plugin runtime의 외부 Python package dependency 없음

## Codex 데스크톱 전역 설치와 업데이트

Codex의 공식 Git Marketplace를 등록하고 Plugin을 설치한다. 구현 저장소를
clone하거나 `uv tool install`, `curl | sh`, Skill 심볼릭 링크를 만들 필요가
없다.

```bash
codex plugin marketplace add dyllisLev/myloop --ref master
codex plugin add myloop@myloop
```

Codex 시작 시 Plugin을 자동 갱신하는 공식 기능은 없다. 사용자가 다음
명령으로 Marketplace snapshot과 설치본을 명시적으로 갱신한다.

```bash
codex plugin marketplace upgrade myloop
codex plugin add myloop@myloop
```

설치 버전을 확인한 뒤 새 Codex 작업을 연다.

```bash
codex plugin list --json
```

이미 열려 있던 작업은 Plugin Skill과 MCP tool 목록을 캐시할 수 있으므로
업데이트 후 새 작업을 열거나 Codex 데스크톱 앱을 재시작한다.

## 작업 저장소 초기화

Plugin 설치 후 대상 저장소에서 `$myloop`를 호출하면 Root Skill이
`myloop_initialize`로 실행 구성을 투영하고 `myloop_validate`의 static과
doctor 모드를 실행한다. 다른 target repository도 tool의 `root`에 그
저장소의 absolute path를 넘길 뿐 별도 template 경로가 필요하지 않다.

`init`은 먼저 README, manifest, 문서와 source layout을 제한적으로 조사해
프로젝트 목적, 의도한 결과, 작업 제약, 운영 명령의 근거를 찾는다. 발견된
명령은 실행하지 않는다. 근거가 부족하면 질문별 `needs_input` 결과와 resume
session을 남기며 `AGENTS.md`를 만들지 않는다. JSON 모드는 절대 prompt하지
않고 이 경우 exit 2를 반환한다.

`myloop_initialize`의 `answers`는 `purpose`, `outcomes`, `constraints`,
`commands` 문자열 키를 포함하는 object다. 완료된 session은 재실행해도
쓰지 않고 같은 결과를 반환한다. 취소는 같은 tool에 `session_id`와
`cancel=true`를 넘긴다. 취소된 session은 `AGENTS.md`를 생성하지 않는다. 기존
`AGENTS.md`, `.gitignore`, 기타 사용자 경로는 보존된다. 새 `AGENTS.md`는
충분한 근거가 있을 때만 마지막에 원자적으로 생성하며, 근거 위치를 Evidence
섹션에 기록한다. runtime 상태와 private 검증 데이터는 `.gitignore` 대상이다.

## 기본 사용

Codex에서 자연어로 시작한다.

```text
$myloop 이 요구사항을 역할 격리형 개발 루프로 진행해줘
```

Root Skill은 일반 Harness 연산을 `myloop_command`의 argument array로
호출한다. 예를 들어 workflow 조회는 `["workflow", "list"]`, Task 상태
조회는 `["task", "status", "--task-id", "task-id"]`다. 내부 CLI는 JSON
output을 사용하지만 사용자가 전역 실행 파일을 설치할 필요는 없다.

초기화·upgrade·검증은 `$myloop-init`, 명시적인 장기 Goal 생성과 상태 관리는
`$myloop-goal`로 직접 발견하고 실행할 수 있다. Goal 작업은 전용
`myloop_goal` MCP tool을 사용한다.

여러 Task에 걸친 장기 목적이 사용자가 명시한 경우에만 Goal을 만든다.
Task 연결도 명시적이며, Goal objective는 Task의 요구사항이나 Review/Test
권한으로 전달되지 않는다.

```bash
myloop goal create \
  --goal-id goal-release \
  --objective "릴리스 준비를 완료한다" \
  --token-budget 200000

myloop task create \
  --request request.md \
  --goal-id goal-release

myloop goal status
```

Skill set을 고정한 뒤 Run을 등록한다.

```bash
myloop skills resolve \
  --run-id run-designer-1 \
  --role designer \
  --domain architecture \
  --json

myloop run register \
  --task-id task-id \
  --run-id run-designer-1 \
  --role designer \
  --profile-version designer-v1 \
  --isolation-group-id design-1 \
  --resolved-skill-set-digest sha256:... \
  --json

myloop run launch-config \
  --run-id run-designer-1 \
  --json
```

Role tier 0이 기본값이다. 복잡도, 보안 위험, 이전 Run 실패처럼 Policy가
허용한 사유가 있을 때만 OP가 특정 하위 Agent를 상향한다.

```bash
myloop run register \
  --task-id task-id \
  --run-id run-developer-1 \
  --role developer \
  --profile-version developer-v1 \
  --isolation-group-id development-1 \
  --resolved-skill-set-digest sha256:... \
  --target-artifact-digest sha256:... \
  --model-tier 1 \
  --escalation-reason complexity \
  --json
```

OP 자체의 project 기본값은 `gpt-5.6-sol` / `high`다. 하위 Agent는 역할별
기본 모델을 사용하며, custom agent TOML에 모델을 하드코딩하지 않는다.

Codex에서는 다음처럼 시작한다.

```text
$myloop 이 요구사항을 역할 격리형 개발 루프로 진행해줘
```

OP는 먼저 doctor와 static validation을 실행한다. 두 결과에 blocker가 있으면
실제 Agent를 시작하지 않는다.

## `myloop_command` 명령 vocabulary

```text
myloop doctor
myloop validate-static
myloop goal create|status|list|pause|resume|block|complete|record-usage
myloop task create|status|pause|resume|cancel|retry-test-environment|complete
myloop next
myloop criteria freeze-review|freeze-test
myloop run register|status|launch-config
myloop context build
myloop artifact validate|seal
myloop finding evaluate
myloop gate evaluate
myloop retry
myloop skills resolve
myloop adapter prepare-strict
myloop audit
```

`init`, `upgrade`, `doctor`, `validate-static`은 각각 focused Plugin tool을
사용한다. 위 목록은 `myloop_command.arguments`에서 사용하는 내부 CLI
vocabulary이며 별도 전역 CLI 설치 명령이 아니다.

`adapter prepare-strict`는 Reviewer/Tester 입력만 별도 private cwd에 staging하고
Codex CLI launch plan을 만든다. `--execute`는 doctor가 모두 통과할 때만
실행된다.

## 테스트

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -t . -v
PYTHONPATH=src python3 -m compileall -q src tests
scripts/myloop validate-static --json
```

fixture 수직 슬라이스는 외부 API나 Agent 실행 없이
Baseline→Design→Review→Development→Test→Complete를 검증한다.

## 문서

- [아키텍처](docs/architecture.md)
- [Plugin-native 배포 ADR](docs/adr/0003-plugin-native-distribution.md)
- [Codex Plugin 배포와 업데이트](docs/plugin-distribution.md)
- [Agent 계층](docs/agent-hierarchy.md)
- [데이터 격리](docs/data-isolation.md)
- [범위 통제](docs/scope-control.md)
- [Artifact 계약](docs/artifact-contracts.md)
- [운영과 문제 해결](docs/operations.md)
- [dry-run 결과](docs/dry-run-results.md)
