# MyLoop 아키텍처

## 목적과 경계

MyLoop는 Codex를 대체하는 Agent runtime이 아니다. Codex가 session, model,
tool, custom agent, skill, sandbox와 hook을 실행하고, 이 패키지는 그 위에서
workflow 상태, 고정된 기준, artifact, 격리 envelope, gate와 감사 이벤트를
결정적으로 관리한다.

이 저장소는 하네스 구현 소스이고, 기본 제품 배포 대상은 **macOS Codex
데스크톱 앱의 사용자 전역 환경**이다. 설치된 `myloop@myloop` Plugin의
Root Skill과 MCP server가 제품 진입점이며, 특정 저장소의 `.codex`,
`.agents`, `.myloop` 파일은 선택된 작업 저장소에 대한 실행 투영이다.
프로젝트 투영만 존재하고 Codex Plugin이 발견되지 않는 상태는 배포 완료로
보지 않는다.

초기 구현은 단일 로컬 Python 프로세스와 파일 저장소를 사용한다. Web UI,
REST API, DB, queue, 자체 model runtime은 만들지 않는다. Role tier resolver는
Codex가 지원하는 model/reasoning override를 선택할 뿐 모델을 직접 실행하지
않는다.

## 배포 계층

```text
macOS Codex Desktop 사용자 전역
└── myloop@myloop Plugin
    ├── skills/myloop*/SKILL.md
    ├── .mcp.json -> mcp_server.py
    └── payload/{src,scripts,.codex,.agents,.myloop,...}
                |
                | $myloop / Plugin MCP tools
                v
선택된 작업 저장소
├── .codex/{config.toml,hooks.json,agents/...}
├── .agents/skills/myloop-*
└── .myloop/{workflows,policies,schemas,state,artifacts,...}
```

전역 계층은 어느 저장소에서든 MyLoop를 발견하고 시작하게 한다. 작업
저장소 계층은 해당 저장소에서만 적용되는 Agent, Hook, Policy, Skill
binding과 실행 상태를 보유한다. 전역 배포는 모든 Codex 작업에 Hook이나
Custom Agent를 강제하는 것을 의미하지 않는다. Plugin의 Root Skill과
runtime만 전역이고, 권한·격리 실행 경계는 사용자가 선택한 저장소에
명시적으로 투영한다.

## 구성요소

```text
Codex Desktop main / myloop@myloop Skill
        |
        v
Plugin MCP server -> bundled scripts/myloop -> myloop.cli
        |
        +-- doctor/static validation
        +-- explicit Goal persistence + restrictive budget gate
        +-- workflow/state machine
        +-- immutable artifact store + canonical digest
        +-- policy/delegation/skill resolver
        +-- context envelope + isolation checks
        +-- finding eligibility + deterministic gates
        +-- retry/pause/cancel + audit JSONL
        |
        v
.myloop/{state,artifacts,runs,audit,private}
```

Goal은 여러 Task를 묶는 OP 제어 객체지만 authority source가 아니다. Task는
명시적인 `goal_id`로만 연결되고 Goal objective는 TaskBaseline이나 역할별
Context에 투영되지 않는다. Goal 상태와 budget은 새 Run을 제한할 수만 있으며
Workflow, Criteria, Artifact 또는 finding 범위를 넓힐 수 없다.
Goal 원문은 `.myloop/private/goals`에 저장하며 역할별 staged input에
포함하지 않는다.

Codex lifecycle hooks는 같은 package의 정책 함수를 호출한다. Hook은 추가
guardrail이며 보안 경계의 전부가 아니다. strict validation에서는 group별
별도 cwd, staged allowlist 입력, 별도 scratch와 test environment descriptor를
사용해야 한다.

## 신뢰 경계

- OP는 `.myloop` control 영역만 변경한다.
- Designer는 제품 저장소를 읽되 제품 파일을 쓰지 않는다.
- Reviewer group은 staged artifact만 읽고 peer group 경로를 받지 않는다.
- Developer는 할당된 경로만 쓰고 private test plan을 받지 않는다.
- Tester는 source path를 받지 않고 공개 CLI/endpoint만 받는다.
- child permission과 skill은 parent의 집합을 넘을 수 없다.
- 하위 Agent 모델은 Role 기본 tier로 고정하고 OP만 근거를 남겨 상향한다.

Context envelope는 allowlist이고 transcript, scratchpad, private
chain-of-thought를 artifact로 저장하지 않는다.

## 결정적 데이터

구조화 데이터는 UTF-8, 정렬된 key, 최소 separator를 사용하는 canonical
JSON subset으로 정규화한 뒤 SHA-256을 계산한다. 부동소수점 값은
플랫폼별 표현 차이를 피하기 위해 거부한다. Artifact 본문은 생성 후
불변이며 승인과 gate 결과는 별도 artifact로 기록한다.

상태 변경은 lock 아래에서 임시 파일을 같은 filesystem에 기록한 뒤
`os.replace`로 교체한다. 불변 artifact는 exclusive create로 저장한다.
감사 로그는 append-only JSONL이다.

## Workflow

```text
CREATED -> BASELINE_READY -> DESIGN_RUNNING -> DESIGN_READY
       -> REVIEW_RUNNING -> REVIEW_PASSED | REVIEW_FAILED | REVIEW_BLOCKED
       -> DEVELOPMENT_RUNNING -> IMPLEMENTATION_READY
       -> TEST_RUNNING -> TEST_PASSED | TEST_FAILED | TEST_BLOCKED
       -> COMPLETED
```

실패는 policy에 따라 design, development, environment retry, pause 또는
change request로 분류한다. retry는 기존 Run을 변경하지 않고 새 run과
`supersedes_run_id`를 만든다.

## 성공 조건

- Codex 데스크톱이 프로젝트 밖의 새 작업에서 `myloop@myloop` Skill과 MCP
  tools를 발견한다.
- 설치된 Plugin MCP server가 manifest와 동일한 bundled runtime 버전을
  실행한다.
- 같은 입력과 policy로 같은 digest와 gate 결과를 낸다.
- main 포함 활성 Agent 20개 hard limit, 기본 목표 10개, depth 2를 지킨다.
- 두 Reviewer/Tester group이 서로 다른 run, session, group과 private root를
  가진다.
- criteria는 검증 대상 단계 전에 freeze된다.
- authority 없는 finding, 선택 개선, 새 요구사항, 구현 처방은 gate를 막지
  않는다.
- blocked 환경은 product fail로 계산하지 않는다.
- OP는 Sol/high를 기본으로 사용하고 하위 Agent는 Run에 고정된 역할별
  model/reasoning tier를 사용한다.

## 현재 환경 제약

조사 시점의 `codex-cli 0.144.1`은
`[agents] max_concurrent_threads_per_session = 19`를 custom-agent map으로
해석해 설정 로드를 실패시켰다. 이 버전의 Desktop MultiAgentV2에는
`[features.multi_agent_v2] enabled = true`와
`max_concurrent_threads_per_session = 20`을 사용한다. 이 값은 primary를
포함한다. MyLoop doctor는 유효한 TOML이라는 사실뿐 아니라 model-visible
prompt에 총 20 slot이 반영됐는지도 확인한다.

현재 디렉터리가 Git 저장소가 아니면 worktree 기반 strict validation은
준비할 수 없다. fixture 기반 수직 슬라이스는 Git 없이 실행할 수 있지만
실제 Agent dry-run은 doctor blocker가 해소되어야 한다.
