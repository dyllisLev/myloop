# Codex-Native 역할 격리형 AI 개발 루프 하네스 구축 마스터 프롬프트

> 현재 버전: Codex-native project harness v2

아래 요구사항을 만족하는 **Codex에 직접 결합되는 역할 격리형 멀티 에이전트 개발 루프 하네스**를 현재 저장소에 설계하고 구현하라.

이 프로젝트의 목적은 Codex를 대체하는 별도 AI 플랫폼을 만드는 것이 아니다. Codex가 이미 제공하는 모델 실행, 세션, subagent thread, 도구, sandbox, permission profile, custom agent, skill, hook 기능을 기반으로 다음을 제공하는 재사용 가능한 개발 하네스를 만드는 것이다.

```text
사용자 요청
→ OP가 통제하는 개발 Workflow
→ 역할별 Lead Agent와 제한된 하위 Agent
→ Skill 기반 작업
→ 구조화 Artifact 전달
→ 독립 Review/Test 검증 그룹
→ 결정적 Gate
→ 재작업 또는 완료
```

문서만 작성하고 끝내지 말라. 현재 저장소와 Codex 실행 환경을 조사하고, 동작 가능한 수직 슬라이스를 구현하고, 자동 테스트와 설치·실행 문서를 완성하라.

명시되지 않은 세부 설계는 가장 단순하고 안전한 기본값을 선택하고 ADR에 기록한다. 구현 전에 사용자에게 질문해야 하는 것은 제품 방향, 보안 경계, 되돌리기 어려운 선택처럼 결과를 실질적으로 바꾸는 결정뿐이다. 단순 구현 상세를 이유로 작업을 중단하지 않는다.

---

## 0. 구현 저장소와 배포·적용 대상

이 저장소는 MyLoop 하네스의 **구현·검증·릴리스 소스**다. 제품의 기본
배포·적용 대상은 현재 저장소나 특정 target repository가 아니라
**macOS Codex 데스크톱 앱의 사용자 전역 환경**이다.

완전한 사용자 전역 배포는 공식 Codex Plugin과 그 안에 포함된 구성요소를
제공해야 한다.

```text
myloop@myloop Plugin
├── OP Root Skill
├── MyLoop MCP server
└── versioned Harness runtime + workspace template
```

Codex 데스크톱의 새 작업은 어느 저장소에서 시작해도 설치된 Plugin의 Root
Skill을 발견하고 `$myloop`를 호출할 수 있어야 한다. 사용자에게 구현
저장소 clone, `uv tool install`, `~/.local/bin/myloop`, 또는
`~/.agents/skills/myloop` 심볼릭 링크를 요구하지 않는다.

공식 Codex 배포 채널을 위해 구현 저장소는 versioned `myloop` Plugin과
repo Marketplace catalog도 제공한다.

```text
.agents/plugins/marketplace.json
plugins/myloop/.codex-plugin/plugin.json
plugins/myloop/.mcp.json
plugins/myloop/mcp_server.py
plugins/myloop/skills/myloop*/SKILL.md
plugins/myloop/payload/...
```

Plugin version은 Python distribution version과 일치해야 하며 Plugin은 OP
Skill, 사용자 발견용 `myloop-init`/`myloop-goal` Skill, 모든 `myloop*` 역할
Skill을 노출해야 한다. 각 Plugin Skill은 저장소의 canonical
`.agents/skills/myloop*` Skill과 동일해야 한다.
`payload`는 현재 Harness CLI, Hook, Custom Agent, Policy, schema, 역할
Skill과 workspace template을 self-contained하게 포함해야 한다. Git
Marketplace snapshot과 설치된 Plugin은 사용자가 다음 공식 Codex 명령으로
명시적으로 갱신한다.

```bash
codex plugin marketplace upgrade myloop
codex plugin add myloop@myloop
```

Plugin 갱신은 작업 저장소 projection을 암묵적으로 변경하지 않는다.
갱신된 Skill과 MCP runtime은 새 Codex 세션에서 사용한다.

Plugin의 `myloop_initialize`와 `myloop_upgrade` MCP tool은 제품을 Codex
전역에 설치하는 명령이 아니다. 설치된 Plugin runtime이 선택한 작업
저장소에 Custom Agent, Hook, Policy, 역할 Skill, schema와 상태 저장소를
투영하고 갱신하는 workspace binding 도구다. 프로젝트별 Hook과 Custom
Agent를 사용자 전역 Codex 설정에 강제로 적용하지 않는다.

배포 인수 검증은 깨끗한 `CODEX_HOME`에 Marketplace와 Plugin을 설치하고,
프로젝트 밖에서 Plugin Skill과 MCP server가 발견되는지 확인한다. MCP
handshake, tool discovery, bundled runtime 명령, 새 Git 저장소의
`myloop_initialize`와 `myloop_validate`를 검증한다.

---

## 1. 제품 범위

### 1.1 만들어야 하는 것

이 하네스는 다음 Codex-native 구성요소의 조합이다.

```text
Codex Plugin에서 Main Agent를 OP로 만드는 Root Skill
Plugin-bundled MyLoop runtime과 MCP tools
Project-scoped Custom Agents
역할별 재사용 Skills
Workflow / Policy 설정
Artifact와 Context Envelope 스키마
결정적 상태·Gate 검증 CLI
Permission Profile과 lifecycle Hooks
로컬 실행 상태와 감사 이벤트
설치·초기화·검증 도구
```

### 1.2 만들지 않아야 하는 것

초기 버전에서 다음 독립 플랫폼 기능을 만들지 말라.

```text
별도 Web UI
FastAPI 또는 독립 REST API
React 관리 화면
PostgreSQL 또는 Alembic
독립 Job Queue / Worker 플랫폼
자체 LLM Provider 추상화
자체 Model Router
자체 Chat/Session 서비스
S3 Artifact 서비스
다중 사용자 RBAC 플랫폼
Codex와 별도로 동작하는 범용 Agent Runtime
```

Codex CLI/App/IDE가 실행 기반이다. 하네스 코드는 Workflow, 정책, 상태, Artifact, Gate, 권한 검증에만 집중한다.

엄격한 검증 환경을 위해 별도 작업 디렉터리, Git worktree, 로컬 process, container 또는 test-environment adapter가 필요할 수 있다. 이것은 Codex를 대체하는 범용 Runner가 아니라 검증 대상 격리를 위한 좁은 어댑터로 구현한다.

---

## 2. 핵심 개념을 분리하라

### 2.1 Codex Runtime

Codex가 담당한다.

- 모델 호출
- main/subagent session과 thread
- custom agent 로딩
- skill 발견과 적용
- 도구 호출
- permission profile과 sandbox 실행
- lifecycle hook 호출
- 사용자 상호작용

### 2.2 MyLoop Harness

하네스가 담당한다.

- 장기 Goal의 지속 상태와 Task 연결
- Workflow 상태
- 역할과 Agent Profile 등록
- 역할별 Skill binding
- Agent 실행 계획과 위임 예산
- Context Envelope 생성
- 검증 그룹 격리
- Artifact 저장과 digest
- Review/Test Criteria 고정
- Finding 적격성 검증
- Gate 계산
- retry, pause, cancel, rework
- 감사 이벤트

### 2.2.1 Goal

Goal은 여러 Task에 걸친 사용자 소유의 장기 목적과 실행 예산을 보존하는
상위 제어 객체다. Codex native Goal의 objective, 상태, 선택적 token budget,
경과·사용량 개념을 차용하되 MyLoop의 감사 가능한 로컬 원본으로 저장한다.
Codex native Goal은 같은 objective와 명시적 budget을 사용하는 실행 지속성
투영이며 MyLoop Goal이나 Task 상태의 권위 원본이 아니다.
Goal 원문은 `.myloop/private/goals`의 OP 전용 control data로 저장한다.

```yaml
goal:
  goal_id:
  objective:
  status: ACTIVE | PAUSED | BLOCKED | COMPLETED
  token_budget:
  token_usage:
  task_ids:
  blocked_reason:
  created_at:
  updated_at:
  completed_at:
```

워크스페이스에는 미완료 Goal을 하나만 둔다. Goal은 사용자가 명시적으로
요청했을 때만 생성하고 token budget도 명시된 경우에만 설정한다. Task는
`goal_id`를 명시했을 때만 Goal에 연결되며 Goal이 활성 상태라는 이유로 새
Task를 자동 연결하지 않는다.

Goal은 권한을 축소할 수만 있다. PAUSED/BLOCKED 상태나 소진된 budget은 새
Run scheduling을 막지만, Goal objective는 TaskBaseline requirement,
ReviewCriteria, TestCriteria, finding authority 또는 Workflow stage를
추가하지 않는다. Goal 완료가 후속 Task나 stage를 자동 생성하지도 않는다.

연결된 각 Task는 독립적인 Baseline, 입력 Artifact, Criteria, Context,
Review/Test 격리, Gate와 완료 조건을 유지한다. Reviewer나 Tester가 Goal의
넓은 목적을 근거로 새 기능을 요구하거나, finding에서 후속 개발 Task를
자동 생성하거나, 다른 연결 Task의 Artifact·보고서를 참조할 수 없다.

### 2.3 Workflow

Workflow는 요청한 산출물과 종료 조건에 맞춰 Role 실행을 조합하는 고정된
실행 계획이다. MyLoop 자체를 하나의 개발 파이프라인과 동일시하지 않는다.
전체 전달은 다음 기본 profile 중 하나일 뿐이다.

```text
Baseline
→ Design
→ Review
→ Development
→ Test
→ Complete
```

최소 기본 profile은 다음을 포함한다.

- `concept-design`: 아이디어 상세화와 개념 설계에서 종료
- `implementation-design`: 구현용 설계와 검증 계약에서 종료
- `review-existing`: 정확히 가져온 기존 산출물의 독립 검토에서 종료
- `development-only`: 승인된 입력을 구현한 산출물에서 종료
- `test-only`: 가져온 구현 대상의 독립 테스트에서 종료
- `full-delivery`: Design→Review→Development→Test 전체 흐름

Task 생성 시 profile, 입력 Artifact, 요청 산출물을 고정한다. 선택하지 않은
단계는 실행하거나 그 단계의 기준을 생성하지 않는다. 한 단계가 끝났다는
이유만으로 다음 profile을 암묵적으로 시작하지 않는다. Workflow는 어떤
단계가 어떤 Role을 호출하는지 정의하고, 실행 인스턴스 수와 Gate 정족수는
Policy가 정의한다.

Role은 고정된 단계 번호가 아니라 capability다. Workflow stage는 문자열 Role
이름을 참조하며, 새 전문 Role은 versioned Agent Profile, model route, Skill
binding, permission policy를 등록한 뒤 Workflow에 조합할 수 있어야 한다.
core 상태 머신 코드를 수정해야만 새 Role을 넣을 수 있는 구조를 만들지 않는다.

외부 문서나 기존 산출물을 대상으로 하는 profile은 원본 바이트의 digest와
내용을 immutable `ImportedArtifact`로 저장한다. TaskBaseline의 요청 문장으로
검토 대상을 대체하지 않는다.

### 2.4 Role

Role은 책임과 절대 권한 상한을 정의한다.

초기 상위 Role:

```text
OP
Designer
Reviewer
Developer
Tester
```

필요한 보조 Role:

```text
Repository Explorer
Documentation Researcher
Security / Architecture Analyst
Implementation Worker
Test Worker
```

`Reviewer A`, `Reviewer B`, `Tester A`, `Tester B`를 별도 Role로 만들지 않는다. 하나의 Role/Profile에서 독립 실행 인스턴스를 만든다.

### 2.5 Agent Profile

Agent Profile은 실행 가능한 전문 에이전트 정의다.

```text
AgentProfileVersion
= RoleDefinitionVersion
+ Developer Instructions
+ Prompt Version
+ Skill Bindings
+ Permission Profile
+ Sandbox / MCP 제한
+ 기본 모델·추론 설정(선택)
+ Delegation Policy
```

### 2.6 Agent Run

특정 Agent Profile을 한 번 수행하는 독립 실행이다.

```yaml
agent_run:
  run_id:
  agent_profile_version:
  role:
  parent_run_id:
  isolation_group_id:
  attempt:
  supersedes_run_id:
  context_envelope_digest:
  workflow_version:
  policy_version:
  resolved_skill_digests:
  target_artifact_digest:
  model:
  model_reasoning_effort:
  model_tier:
  model_selection_source: role_default | op_escalation
  model_escalation_reason:
  status:
```

Run 등록 시 실제 모델, 추론 레벨과 선택 근거를 Policy에서 resolve하여
고정한다. retry는 기존 Run을 변경하지 않고 새로운 Run을 생성하며 모델
tier를 유지하거나 OP가 상향할 수 있지만 하향할 수 없다.

### 2.7 Skill

Skill은 Agent가 반복 작업을 수행하는 방법이다. Skill은 Agent가 아니며 별도 실행 주체도 아니다.

Skill은 다음을 포함한다.

```text
SKILL.md
입력·출력 계약
작업 절차
체크리스트
필요 도구
선택적 scripts/references/templates
```

Agent는 여러 Skill을 사용할 수 있고 하나의 Skill은 여러 Agent가 재사용할 수 있다.

### 2.8 Isolation Group

Lead Agent와 그 하위 Agent가 공유할 수 있는 정보 경계다.

```text
Review Group A
├── Reviewer A Lead
└── A의 하위 조사 Agent

Review Group B
├── Reviewer B Lead
└── B의 하위 조사 Agent
```

같은 그룹 안에서는 허용된 정보를 부분적으로 공유할 수 있다. 서로 다른 검증 그룹 사이에는 transcript, scratchpad, 보고서, 자격증명, 임시 파일을 공유하지 않는다.

### 2.9 Artifact

Agent 간 공식 전달 단위다. 전체 대화, private chain-of-thought, scratchpad를 다음 단계로 전달하지 않는다.

### 2.10 Policy

Policy는 다음을 정의한다.

- 역할 실행 수
- 위임 예산
- 격리 수준
- Criteria와 Gate
- finding severity
- rework 경로
- retry와 반복 제한
- 비용·시간 제한

Policy는 Role의 절대 권한 상한을 넓힐 수 없고 축소만 할 수 있다.

### 2.11 Gate

Gate는 Reviewer/Tester의 의견이 아니라 Harness가 계산하는 결정적 판정이다.

Reviewer와 Tester는 증거와 권고를 제출한다. 최종 통과 여부는 Artifact digest, Criteria coverage, 적격 finding, Policy를 기준으로 Harness가 계산한다.

---

## 3. 최종 동작 흐름

기본 strict Workflow는 다음과 같다.

```text
사용자가 $myloop Skill로 작업 요청
  ↓
OP가 의도, 요청 산출물, 종료 조건에 맞는 Workflow profile을 선택
  ↓
OP가 요청을 TaskBaseline으로 정규화하고 입력 Artifact와 함께 고정
  ↓
선택된 stage만 아래 전체 전달 흐름의 필요한 부분을 실행
  ↓
Review stage가 있으면 ReviewCriteria를 실행 전에 고정
  ↓
Designer Lead 1회 실행
  ├── Repository Explorer
  ├── Documentation Researcher
  └── Security/Architecture Analyst 선택 실행
  ↓
DesignArtifact + VerificationContract 생성
  ↓
Reviewer Profile 2회 독립 실행
  ├── Review Group A
  └── Review Group B
  ↓
각 ReviewReport를 peer에게 공개하지 않고 봉인
  ↓
Harness가 finding 적격성과 Review Gate 계산
  ↓
통과 시 TestCriteria와 비공개 TestPlanSeed를 개발 전에 고정
  ↓
Developer Lead 1회 실행
  ├── Backend/Frontend/Module Worker
  └── Build/Test Worker
  ↓
제품 코드 변경 + ImplementationManifest 생성
  ↓
Tester Profile 2회 독립 실행
  ├── Test Group A + 독립 환경 A
  └── Test Group B + 독립 환경 B
  ↓
각 TestReport를 peer에게 공개하지 않고 봉인
  ↓
Harness가 finding 적격성과 Test Gate 계산
  ↓
통과 또는 분류된 rework
  ↓
선택된 profile의 요청 산출물 목록으로 CompletionReport 생성
```

위 흐름은 `full-delivery` profile이다. 다른 profile은 자신이 요청한 산출물이
완성되면 구현이나 테스트로 자동 진행하지 않고 완료된다.

Review 실패는 현재 Workflow에 Design 단계가 있을 때만 Design 단계로
돌아간다. 독립 검토 profile은 rework 제안을 별도 Artifact로 남기고 현재
Task를 임의의 개발 profile로 확장하지 않는다.

Test 실패는 결함 분류에 따라 다음으로 라우팅한다.

```yaml
rework_routing:
  design_defect: design
  implementation_defect: development
  test_environment_failure: retry_test_environment
  capability_blocked: pause
  scope_change: change_request
```

모든 test failure를 무조건 Design으로 보내지 않는다.

---

## 4. 계층형 위임과 에이전트 수 제한

하위 에이전트 사용을 금지하지 않는다. 무제한 재귀 생성만 금지한다.

### 4.1 깊이

```text
Depth 0: OP
Depth 1: Designer / Reviewer / Developer / Tester Lead
Depth 2: 역할별 Worker / Researcher
Depth 3 이상: 금지
```

### 4.2 동시 실행 한도

전체 활성 Agent는 main을 포함하여 20개를 넘지 않는다.

Codex 설정 키는 설치된 CLI의 실제 schema를 preflight에서 확인한 뒤 선택한다. Codex CLI `0.144.1`의 Desktop MultiAgentV2에서는 다음 설정을 사용한다. 이 값은 main을 포함한 전체 concurrency slot 수다.

```toml
[features.multi_agent_v2]
enabled = true
max_concurrent_threads_per_session = 20
```

향후 CLI에서 공식 `[agents].max_concurrent_threads_per_session` schema가 실제로 지원되는 경우에는 main을 제외한 spawned thread 상한 `19`를 사용할 수 있다. 문서만 보고 키를 선택하지 말고 `codex --strict-config doctor`와 `codex debug prompt-input probe`로 설정 로드 및 `"20 available concurrency slots ... including you"` 문구를 확인한다. 두 형식을 동시에 설정하지 않는다.

기본 운용 목표는 전체 활성 10개 이하다. 20개는 hard limit이지 목표치가 아니다.

### 4.3 위임 정책

```yaml
delegation:
  hard_max_active_agents_including_primary: 20
  default_max_active_agents: 10
  max_delegation_depth: 2
  default_max_children_per_agent: 3
  child_agents_may_delegate: true
  require_bounded_subtask: true
  require_remaining_budget: true
  close_completed_agents_before_next_stage: true

  role_limits:
    designer:
      instances: 1
      max_helpers_per_instance: 3
    reviewer:
      instances: 2
      max_helpers_per_instance: 1
    developer:
      instances: 1
      max_helpers_per_instance: 4
    tester:
      instances: 2
      max_helpers_per_instance: 2
```

### 4.4 하위 Agent 권한

```text
child effective permission
= parent isolation-group permission
∩ child profile permission
∩ current run envelope permission
```

하위 Agent가 생성되어도 권한이나 데이터 공개 범위가 넓어지지 않는다.

### 4.5 병렬 쓰기

Developer 하위 Agent가 병렬로 코드를 수정할 때 다음을 강제한다.

- 동일 파일을 둘 이상의 Agent가 동시에 수정하지 않는다.
- 경로 또는 모듈 소유권을 Run 시작 전에 할당한다.
- 충돌 가능 작업은 별도 Git worktree를 사용한다.
- Worker는 직접 통합하거나 다음 Workflow Role을 호출하지 않는다.
- Developer Lead가 통합, 빌드, 테스트, 최종 manifest를 책임진다.

### 4.6 모델과 추론 레벨 라우팅

OP는 project 기본값으로 `gpt-5.6-sol`과 `high` 추론을 사용한다. 하위
Agent가 모두 OP와 같은 모델을 상속하도록 두지 않는다. 각 Role은 Policy에
순서가 있는 승인 tier 목록을 가지며 tier 0을 기본값으로 사용한다.

OP만 개별 하위 Agent Run의 tier를 상향할 수 있다. 상향 시 Policy가 허용한
사유를 기록해야 하고, 하위 Agent 자신이나 Worker는 모델을 변경할 수 없다.
임의 모델 문자열 대신 승인 tier를 선택한다.

```yaml
model_routing:
  op:
    model: gpt-5.6-sol
    reasoning_effort: high
  roles:
    developer:
      tiers:
        - {model: gpt-5.6-terra, reasoning_effort: medium}
        - {model: gpt-5.6-sol, reasoning_effort: high}
        - {model: gpt-5.6-sol, reasoning_effort: xhigh}
    reviewer:
      tiers:
        - {model: codex-auto-review, reasoning_effort: high}
        - {model: gpt-5.6-sol, reasoning_effort: high}
  escalation:
    authorized_role: op
    require_reason: true
```

Native subagent는 등록된 Run의 선택값을 explicit spawn override로 받는다.
데이터 격리를 위해 full parent history를 전달하지 않는다. Strict
Reviewer/Tester session은 같은 값을 `codex exec --model`과
`model_reasoning_effort` override로 받는다. 실제 선택값은 AgentRun과 감사
로그에 저장한다.

---

## 5. 역할별 책임

## 5.1 OP / Harness Orchestrator

OP는 현재 main Codex Agent가 `$myloop` Skill을 적용하여 수행한다.

### 책임

- 사용자 요청을 TaskBaseline으로 정규화
- Harness CLI를 통해 현재 상태 확인
- Policy가 허용한 다음 Role 실행
- Agent Run과 Isolation Group 생성 요청
- Context Envelope 발급
- 보고서 봉인과 Gate 평가 요청
- rework 분류와 다음 단계 요청
- 에이전트 평가와 감사 기록

### 금지

- DesignArtifact 직접 작성
- 제품 코드 직접 작성
- Reviewer/Tester 대신 finding 작성
- raw finding 삭제 또는 내용 변경
- Policy가 거부한 Gate를 임의 통과
- 제품 경로 직접 수정

OP는 raw finding을 보존하면서 Harness의 적격성 결과를 사용할 수 있다. 적격하지 않은 finding을 Gate에서 제외하는 것은 finding 삭제가 아니라 별도 `FindingEligibilityEvaluation`을 기록하는 것이다.

## 5.2 Designer Lead

### 입력

- TaskBaseline
- 읽기 전용 제품 저장소
- ReviewCriteria
- 고정된 조직 Policy
- 필요한 공식 문서 또는 commit-pinned 참조
- 재작업 시 적격 finding만 포함한 ReworkRequest

### 책임

- 요구사항 추적 가능한 설계 작성
- 가장 단순한 준수 설계 선택
- 비필수 복잡성의 근거 명시
- VerificationContract 작성
- 구현과 테스트가 추측 없이 가능한 수준으로 계약 정의
- 필요한 경우 제한된 조사 하위 Agent 사용

### 출력

- DesignArtifact
- VerificationContract
- ReferenceManifest

### 금지

- 제품 코드 수정
- 자기 설계 승인
- 비공개 TestPlanSeed 추측
- 미래 요구를 위한 투기적 추상화 추가

## 5.3 Reviewer

동일 Reviewer Profile로 독립 Run을 생성한다.

### 입력

- TaskBaseline
- 정확한 DesignArtifact digest
- ReviewCriteria digest
- 고정된 Policy version
- DesignArtifact가 사용한 고정 참조 자료

### 받지 않는 정보

- Designer transcript와 scratchpad
- Designer 자체 평가
- 다른 Reviewer 보고서
- 다른 Reviewer helper 결과
- 모델 이름
- Developer/Tester 정보

### 책임

- 요구사항 완전성과 추적성 검증
- 구현 가능성, 오류, 상태 전이, 동시성, 보안, 운영 검토
- VerificationContract의 완전성과 검증 가능성 검토
- evidence와 authority reference가 있는 finding 제출
- 해결 방법이 아니라 correction condition만 제출

### 금지

- 새 요구사항 추가
- 선호 아키텍처 강요
- 구현 라이브러리, 패턴, 코드 조각 강요
- 미래 확장을 이유로 현재 Gate 차단
- 대체 설계 작성
- 제품 코드 수정
- peer report 열람

Reviewer의 `recommendation`은 참고 정보다. 최종 Gate 권한이 아니다.

## 5.4 Developer Lead

### 입력

- 승인된 최신 DesignArtifact
- VerificationContract의 공개 부분
- 정확한 DesignArtifact digest
- 적격성이 확인되고 `target_stage: development`로 라우팅된 ReworkRequest
- 제품 저장소와 빌드 환경
- 역할별 경로 소유권

### 받지 않는 정보

- Reviewer/Tester transcript와 scratchpad
- ReviewReport 원문
- Reviewer/Tester 모델 또는 프롬프트
- 비공개 TestPlanSeed
- 다른 Developer 실행의 private reasoning

### 책임

- 승인된 설계를 만족하는 최소 구현
- 필요 이상의 로직과 추상화 방지
- 하위 구현 Worker의 경로와 worktree 조정
- 빌드, lint, 정적 분석, 단위 테스트
- ImplementationManifest 생성
- 부당한 finding에는 FindingChallenge 제출

### 금지

- 비공개 테스트 탐색
- Reviewer가 선호한 구현을 근거 없이 채택
- 테스트 전용 production branch, hook, API 추가
- 승인되지 않은 기능 추가
- 설계가 모호한 부분 임의 결정

## 5.5 Tester

동일 Tester Profile로 독립 Run과 독립 환경을 생성한다.

### 입력

- TaskBaseline
- 공개 동작 계약
- 승인된 VerificationContract
- 개발 전에 고정된 TestCriteria와 group 전용 TestPlanSeed
- 정확한 Implementation digest
- 실행 endpoint 또는 CLI contract
- 독립 TestEnvironmentManifest
- 그룹 전용 일회성 자격증명

### 받지 않는 정보

- 제품 소스코드
- Git diff와 commit message
- Developer transcript와 디버깅 과정
- Developer 자체 테스트 결과
- ReviewReport
- 다른 Tester의 계획과 보고서

### 책임

- TestCriteria에서 독립 TestPlan 작성
- 정상, 오류, 경계값, 상태 전이, 중복, 동시성, 권한, 복구 검증
- expected와 actual을 증거와 함께 기록
- 모든 차단 가능한 test case를 authority reference에 연결
- 제품을 수정하지 않고 외부 동작만 검증

### 금지

- 테스트 기준 추가
- 기준 없는 성능 임계값 생성
- 테스트 편의를 위한 제품 코드 요구
- 제품 코드, 설정, expected 결과 변경
- peer report 열람

## 5.6 선택적 Implementation Auditor

black-box Tester와 분리된 선택 Role이다.

다음 작업에만 사용한다.

- 정적 보안 분석
- 의존성 및 라이선스 검사
- source-aware concurrency 검토
- 코드 커버리지 또는 내부 계측 검토

이 Role의 보고서는 black-box TestReport와 별도 Artifact로 저장한다.

---

## 6. Skill 구조

최소 다음 project skill을 구현한다.

```text
.agents/skills/myloop/SKILL.md
.agents/skills/myloop-design/SKILL.md
.agents/skills/myloop-review/SKILL.md
.agents/skills/myloop-implement/SKILL.md
.agents/skills/myloop-test/SKILL.md
.agents/skills/myloop-artifacts/SKILL.md
.agents/skills/myloop-scope-control/SKILL.md
```

### Root Skill

`myloop` Skill은 OP workflow를 정의한다.

- 작업 초기화
- 현재 상태 확인
- 다음 Role 선택
- 위임 예산 확인
- Context Envelope 발급
- Artifact 수집
- Gate 평가
- rework 또는 완료

### 역할 Skill

역할 Prompt는 책임, 금지, 권한 상한만 정의한다.

구체적인 작업 방법은 Skill에 둔다.

```text
Role Prompt: 누구이며 무엇을 하면 안 되는가
Skill: 작업을 어떤 절차로 수행하는가
Policy: 몇 번 실행하고 무엇을 통과로 보는가
```

각 Skill은 version과 content digest를 가지며 Agent Run에 고정한다.

### 설치와 Binding 원칙

Skill을 Agent마다 복사 설치하지 않는다.

- OP Root Skill은 `myloop@myloop` Plugin에 한 번 설치한다.
- project skill은 `.agents/skills/`에 한 번 설치한다.
- Developer 필수 `ponytail`은 Plugin payload에 포함하고 workspace 초기화와
  upgrade에서 project skill로 투영한다. 별도 user-global 설치를 요구하지 않는다.
- user 또는 plugin skill은 Codex가 발견한 원본을 재사용한다.
- Custom Agent는 Role과 Task Domain에 따라 허용된 Skill만 binding한다.
- 하위 Worker는 자신을 호출한 Lead의 resolved Skill 범위를 넘을 수 없다.
- Agent TOML이 `skills.config`를 생략하여 부모의 전체 Skill 설정을 무심코 상속하지 않게 한다.
- 역할별로 금지된 MyLoop Skill은 명시적으로 `enabled = false` 처리한다.
- Skill 가시성만 데이터 격리로 간주하지 않는다. Context Envelope, sandbox, readable roots가 실제 데이터 경계를 만든다.

다음 원칙을 사용한다.

```text
한 번 설치
→ 역할별 기본 Skill Pack
→ Task Domain별 조건부 Skill Pack
→ 충돌 검사
→ ResolvedSkillSet 고정
→ Agent Run 시작
```

### 역할별 기본 Skill Pack

다음 binding을 기본값으로 제공한다.

| Role | 항상 허용되는 Skill | 기본적으로 금지되는 Skill |
| --- | --- | --- |
| OP | `myloop`, `myloop-artifacts`, `myloop-scope-control` | 역할 실행용 Skill의 직접 사용 |
| Designer | `myloop-design`, `myloop-artifacts`, `myloop-scope-control` | `myloop-implement`, `myloop-review`, `myloop-test` |
| Reviewer | `myloop-review`, `myloop-artifacts`, `myloop-scope-control` | `myloop-design`, `myloop-implement`, `myloop-test` |
| Developer | `myloop-implement`, `myloop-artifacts`, `myloop-scope-control`, `ponytail` | `myloop-review`, `myloop-test` |
| Tester | `myloop-test`, `myloop-artifacts`, `myloop-scope-control` | `myloop-design`, `myloop-implement`, `myloop-review` |
| Documentation Researcher | `myloop-artifacts`, `openai-docs` 또는 승인된 검색 Skill | 구현·판정 Skill |
| Security Analyst | `myloop-artifacts`, 승인된 보안 분석 Skill | black-box Test 판정 Skill |

`ponytail`은 Developer의 기본 구현 원칙으로 사용하여 실제 요구사항을 충족하는 가장 작은 변경을 우선한다. Reviewer가 구현 과잉만 별도로 점검할 때는 `ponytail-review`를 조건부로 사용할 수 있지만, 이것으로 새로운 요구사항을 만들거나 Gate 기준을 확장할 수 없다.

### Task Domain별 조건부 Skill Pack

OP는 TaskBaseline을 기준으로 Task Domain을 분류하고 다음 Skill Pack 중 필요한 것만 추가한다.

| Task Domain | 담당 Role | 우선 후보 Skill | 규칙 |
| --- | --- | --- | --- |
| 요구사항 압박 질문·가정 제거 | Designer | `myloop-design`의 bounded grill 단계 | 질문 수와 반복 횟수를 Policy로 제한하고 하위 Agent를 자동 생성하지 않는다. |
| 시스템·소프트웨어 구조 설계 | Designer | `software-architecture-design` | 구조, 경계, 데이터 흐름과 품질 속성을 담당한다. |
| Architecture Decision Record | Designer | `architecture-decision-records` | 실제 선택이 발생했을 때만 ADR을 작성한다. |
| 구조도·흐름도·개념 시각화 | Designer | `architecture-diagrams` | 구현 UI가 아니라 설계 전달용 시각화에만 사용한다. |
| 데이터 모델·DB schema | Designer | `database-schema-designer` | 영속 데이터가 TaskBaseline에 있을 때만 활성화한다. |
| 일반 프론트엔드 구현 | Developer | `design-taste-frontend`, `gpt-taste`, `image-to-code` | 한 Run에서 주 프론트 디자인 Skill은 하나만 선택한다. |
| 기존 프론트엔드 개선 | Developer | `redesign-existing-projects` | 기존 동작 보존이 우선이다. |
| 웹 디자인 레퍼런스 생성 | Developer | `imagegen-frontend-web` | 생성된 레퍼런스는 구현 요구사항이 아니라 보조 Artifact다. |
| 모바일 UI 구현 | Developer | `imagegen-frontend-mobile`과 승인된 모바일 구현 Skill | 플랫폼과 현재 기술 스택이 일치할 때만 사용한다. |
| Astryx/XDS UI | Developer | `astryx` | Astryx가 언급되면 다른 일반 UI Skill보다 우선한다. |
| React/Next.js 성능 | Developer | `vercel-react-best-practices` | React 또는 Next.js가 실제 stack일 때만 활성화한다. |
| TypeScript | Developer | `typescript-best-practices` | TypeScript 파일을 수정할 때만 활성화한다. |
| Python/FastAPI 백엔드 | Developer | `fastapi-python` | FastAPI가 실제 stack일 때만 활성화한다. |
| 결함 원인 분석 | Developer | `systematic-debugging` | 수정 전에 재현과 root cause가 필요한 결함 작업에서만 활성화한다. |
| 종합 코드 검토 | Reviewer | `code-review-and-quality` | frozen criteria와 변경 범위 안에서만 finding을 만든다. |
| 과잉 구현 검토 | Reviewer | `ponytail-review` | 삭제·단순화 가능성을 보되 새 요구사항을 만들지 않는다. |
| 테스트 전략 | Tester | `qa-testing-strategy` | frozen TestCriteria를 가장 작은 유효 테스트 계층으로 실행한다. |
| 브라우저·E2E 검증 | Tester | `playwright` | 제품 source가 아니라 실행 가능한 제품 표면을 검증한다. |
| Python 단위·통합 테스트 | Tester | `pytest-skill` | Python 제품일 때만 활성화한다. |
| API 계약 검증 | Tester | `api-contract-testing` | 외부 또는 서비스 간 API 계약이 있을 때만 활성화한다. |
| 웹 AppSec | Security Analyst | `owasp-top-10` | security scope가 승인된 경우에만 source-aware 별도 검토로 실행한다. |
| OpenAI/Codex 공식 API 조사 | Documentation Researcher | `openai-docs` | 공식 문서를 우선하고 결과에 출처를 포함한다. |
| 일반 기술 자료 조사 | Documentation Researcher | `exa-web-search-free` 또는 승인된 검색 Skill | 조사 결과는 근거 Artifact이며 요구사항이 아니다. |
| Cloudflare 배포 | Developer 또는 Ops Worker | `deploy-sites-to-cloudflare` | 배포가 TaskBaseline에 포함될 때만 활성화한다. |
| 일반 CI/CD·컨테이너·IaC | Ops Worker | 기본 외부 Skill 없음 | 대상 플랫폼과 frozen criteria가 확정된 후 좁은 전용 Skill만 승인한다. |
| 바이너리 역공학 | Security Analyst | `ghidra-cli-analysis` | 일반 코드 리뷰에 자동 적용하지 않는다. |

`그릴미`는 그림 생성 Skill이 아니라 설계안의 가정과 빈틈을 질문으로 압박하는 workflow 계열로 취급한다. 외부 `grill-me` 후보가 무제한 질문, 자동 하위 Agent 생성 또는 별도 승인 흐름을 강제하면 설치하지 않는다. MyLoop는 이를 `myloop-design` 안의 bounded grill 단계로 제공하고 질문 수, round 수, 사용자 승인 지점을 Policy로 제한한다.

프론트 디자인, 스타일, UI 프레임워크 Skill은 지시가 충돌하기 쉽다. 다음 조합 규칙을 강제한다.

- 한 Agent Run에는 primary UI design Skill을 최대 하나만 지정한다.
- `astryx`처럼 기술 스택이 명시된 Skill이 있으면 일반 미학 Skill보다 우선한다.
- `minimalist`, `industrial-brutalist`, `high-end-visual-design` 같은 스타일 Skill은 TaskBaseline이 해당 스타일을 요구할 때만 하나를 선택한다.
- 이미지 레퍼런스 생성 Skill과 코드 구현 Skill은 구분하여 Artifact provenance를 기록한다.
- 설치되어 있다는 이유만으로 Skill을 활성화하지 않는다.

### Skill Registry와 사전 설정

다음 파일을 구현한다.

```text
.myloop/skills/catalog.yaml
.myloop/skills/bindings.yaml
```

`catalog.yaml`은 발견된 Skill의 논리 capability, 실제 이름, 위치, version, digest, 허용 Role, 충돌 그룹을 기록한다.

`bindings.yaml`은 역할별 기본 Pack과 Task Domain별 조건부 Pack을 정의한다.

```yaml
skill_bindings:
  designer:
    required:
      - myloop-design
      - myloop-artifacts
      - myloop-scope-control
    conditional:
      architecture:
        choose_one:
          - software-architecture-design
      architecture-decision:
        choose_one:
          - architecture-decision-records
      architecture-visualization:
        choose_one:
          - architecture-diagrams
      database-schema:
        choose_one:
          - database-schema-designer

  developer:
    required:
      - myloop-implement
      - myloop-artifacts
      - myloop-scope-control
      - ponytail
    conditional:
      frontend:
        choose_one:
          - astryx
          - design-taste-frontend
          - gpt-taste
          - image-to-code
      react-performance:
        choose_one:
          - vercel-react-best-practices
      typescript:
        choose_one:
          - typescript-best-practices
      fastapi:
        choose_one:
          - fastapi-python
      debugging:
        choose_one:
          - systematic-debugging

  reviewer:
    required:
      - myloop-review
      - myloop-artifacts
      - myloop-scope-control
    conditional:
      code-quality:
        choose_one:
          - code-review-and-quality
      overengineering:
        choose_one:
          - ponytail-review

  tester:
    required:
      - myloop-test
      - myloop-artifacts
      - myloop-scope-control
    conditional:
      browser-e2e:
        choose_one:
          - playwright
      python-testing:
        choose_one:
          - pytest-skill
      api-contract:
        choose_one:
          - api-contract-testing
      test-strategy:
        choose_one:
          - qa-testing-strategy
```

위 이름은 logical preference다. 실제 실행 전 설치된 Skill을 조회하여 exact name과 path로 resolve한다.

각 Agent Run은 다음 Artifact를 가져야 한다.

```yaml
resolved_skill_set:
  run_id:
  role:
  task_domains:
  required_skills:
  conditional_skills:
  selected_skills:
    - logical_capability:
      exact_name:
      source_scope:
      source_path:
      version:
      content_digest:
      activation_reason:
  disabled_conflicting_skills:
  unresolved_capabilities:
  resolution_policy_version:
  resolved_skill_set_digest:
```

required capability가 resolve되지 않으면 Run을 시작하지 않는다. optional capability가 resolve되지 않으면 명시적 degraded 상태로 기록한다.

실행 중 Agent가 외부 Skill을 검색하거나 설치해서는 안 된다. Skill 추가는 별도의 catalog maintenance 작업으로 수행하고 다음 절차를 거친다.

1. 후보 검색
2. 출처와 내용 검토
3. 설치 승인
4. project 또는 user scope 설치
5. digest 기록
6. Role binding 갱신
7. Skill preflight 테스트

외부 Skill을 찾았다는 이유만으로 자동 설치하거나 기본 Skill을 교체하지 않는다.

---

## 7. Context와 데이터 격리

### 7.1 Context Envelope

모든 Agent Run은 allowlist 기반 Context Envelope를 받는다.

```yaml
context_envelope:
  envelope_id:
  run_id:
  role:
  agent_profile_version:
  isolation_group_id:
  task_id:
  workflow_stage:
  input_artifact_ids:
  input_artifact_digests:
  criteria_digest:
  allowed_tools:
  readable_roots:
  writable_roots:
  network_allowlist:
  credential_refs:
  forbidden_information_classes:
  expected_output_schema:
  delegation_budget:
  envelope_digest:
```

이전 Agent의 전체 transcript를 포함하지 않는다.

`goal_id`, Goal objective, 다른 연결 Task 목록과 그 Artifact는 Context
Envelope의 암묵적 입력이 아니다. 특정 값이 현재 TaskBaseline 또는 고정
Artifact에 별도 권한 근거로 포함되지 않았다면 Developer, Reviewer,
Tester와 그 하위 helper를 포함한 모든 비-OP Role에 전달하지 않는다.

### 7.2 Review 격리

Reviewer A와 B는 다음을 동일하게 받는다.

- TaskBaseline
- DesignArtifact digest
- ReviewCriteria
- 고정 참조 자료

다음은 공유하지 않는다.

- peer report
- peer scratch
- peer helper 결과
- peer credential
- peer transcript

먼저 끝난 ReviewReport는 다른 그룹이 종료할 때까지 private/sealed 상태로 저장한다.

### 7.3 Test 격리

Tester A와 B는 동일한 Implementation digest와 동일한 초기 상태의 서로 다른 환경을 받는다.

```text
Implementation digest X
├── Test Environment A + Account A + Test Group A
└── Test Environment B + Account B + Test Group B
```

DB/schema, cache namespace, port, account, scratch, evidence 저장소를 그룹별로 분리한다.

Tester에게 제품 파일을 mount하지 않는다. Harness가 별도 대상 환경에 구현물을 실행하고 Tester에는 endpoint 또는 공개 CLI만 제공한다.

### 7.4 Codex-native 격리 수준

두 모드를 지원한다.

#### Native Mode

- Codex native subagent thread
- 별도 context와 Run
- read-only Role 설정
- peer report 지연 공개
- 개인용 신뢰 환경의 기본 개발 모드

#### Strict Validation Mode

- 검증 그룹별 별도 Codex session과 cwd
- Codex CLI 또는 App Server를 통해 session을 시작하고 direct model API를 호출하지 않음
- permission profile로 filesystem 기본 deny
- 허용된 입력만 staging
- 그룹별 MCP, network, credential 제한
- Tester별 독립 실행 환경

Codex subagent thread만으로 filesystem 격리가 완성된다고 가정하지 않는다.

### 7.5 자식 격리

하위 Agent는 부모 Isolation Group에 속한다.

- cross-group delegation 금지
- parent envelope 밖의 데이터 금지
- child output은 parent Lead에게만 반환
- child permission은 부모보다 넓을 수 없음

---

## 8. 기준 생성과 블라인드 검증

### 8.1 기준의 출처

Review/Test 기준은 Harness가 다음을 조합해 제공한다.

```text
ReviewCriteria
= TaskBaseline
+ versioned mandatory Policy

TestCriteria
= TaskBaseline
+ 승인된 VerificationContract
+ versioned mandatory Policy
```

Reviewer와 Tester가 기준을 임의로 추가하지 않는다.

### 8.2 ReviewCriteria

TaskBaseline과 선택한 Workflow의 필수 입력이 고정된 뒤, Review stage 실행
전에 고정한다. `full-delivery`처럼 Design stage가 앞에 있는 profile에서는
Reviewer가 설계 결과를 보기 전인 Design 실행 전에 고정한다.
`review-existing`처럼 Review에서 시작하는 profile에서는 ImportedArtifact가
고정되고 Review가 시작되기 전에 고정한다. Review stage가 없는 profile에는
ReviewCriteria를 생성하지 않는다.

필수 범주:

- requirement completeness
- traceability
- feasibility
- interface and error contract
- state transition
- concurrency and idempotency
- security boundary
- deployment and rollback
- observability
- verification completeness
- reference and license
- minimality

### 8.3 TestCriteria

선택한 Workflow에서 TestCriteria를 처음 요구하는 stage가 시작되기 전에
고정한다. `full-delivery`에서는 Review Gate 통과 후 Development 시작 전에
고정한다. `test-only`에서는 ImportedArtifact와 승인된 VerificationContract가
고정되고 Test가 시작되기 전에 고정한다. TestCriteria를 요구하는 stage가
없는 profile에는 TestCriteria를 생성하지 않는다.

```text
Public Acceptance Contract
+ Private TestPlanSeed
```

Developer는 공개 계약과 VerificationContract를 볼 수 있다. 구체적인 경계값, fuzz seed, 공격 입력, 동시성 순서, Tester의 탐색 계획은 볼 수 없다.

### 8.4 Test case authority

차단 가능한 모든 test case는 다음 중 하나를 참조해야 한다.

- TaskBaseline requirement ID
- VerificationContract ID
- 작업 시작 전에 고정된 mandatory Policy rule ID

참조가 없는 exploratory test는 현재 Gate를 차단하지 않는다.

---

## 9. 리뷰·테스트로 인한 불필요한 구현 증가 방지

Reviewer와 Tester는 새 요구사항을 만들 수 없다.

### 9.1 Blocking finding 적격성

```text
blocking_eligible =
  valid authority reference
  AND demonstrated violation
  AND within frozen scope
  AND outcome-based correction condition
  AND severity at or above policy threshold
```

적격성 검증은 Harness가 수행한다.

### 9.2 Finding 분류

```yaml
finding_type:
  - requirement_violation
  - mandatory_policy_violation
  - contract_ambiguity
  - implementation_defect
  - environment_blocked
  - exploratory_observation
  - optional_improvement
  - scope_change_request
```

`exploratory_observation`, `optional_improvement`, `scope_change_request`는 현재 Gate를 차단하지 않는다.

### 9.3 Finding 필수 필드

```yaml
finding:
  finding_id:
  finding_type:
  authority_refs:
  target_artifact_digest:
  artifact_locations:
  severity:
  confidence:
  evidence:
  demonstrated_violation:
  impact:
  correction_condition:
  scope_delta: none | required | optional | new_requirement
  blocking_recommendation:
```

`correction_condition`은 결과 상태만 요구해야 한다.

다음은 금지한다.

```text
특정 library 사용 강요
특정 design pattern 강요
코드 조각이나 patch 제시
미래 확장만을 위한 추상화 강요
테스트 편의를 위한 production logic 요구
근거 없는 성능·보안 요구 생성
```

### 9.4 새 요구사항

새 동작이 필요하다고 판단하면 finding으로 현재 Gate를 막지 않고 ChangeRequest를 만든다.

```yaml
change_request:
  request_id:
  source_finding_id:
  proposed_requirement:
  rationale:
  impact:
  blocks_current_scope: false
  status: proposed | approved | rejected
```

승인된 ChangeRequest만 다음 TaskBaseline version에 포함한다.

### 9.5 Developer 이의 제기

Developer는 부당한 finding에 대해 구조화된 challenge를 제출할 수 있다.

```yaml
finding_challenge:
  challenge_id:
  finding_id:
  reason:
    - no_authority
    - out_of_scope
    - already_satisfied
    - implementation_prescription
    - disproportionate_complexity
    - test_only_requirement
  evidence:
  simpler_compliant_alternative:
```

원래 Reviewer가 자기 finding의 최종 판정자가 되지 않는다. 명백한 적격성은 Harness가 계산하고, 실제 scope 변경은 사용자가 승인한다.

### 9.6 Finding churn 방지

```yaml
finding_churn:
  preserve_finding_id_across_iterations: true
  reopen_resolved_finding_requires_new_evidence: true
  new_blocker_after_first_review_requires:
    - changed_artifact_causality
    - previously_unavailable_evidence
    - or_critical_security_justification
```

변경되지 않은 영역에 사소한 새 blocker를 반복 추가하여 통과를 무한히 지연시키지 못하게 한다.

### 9.7 Agent 평가

Reviewer/Tester 평가에 다음을 포함한다.

- valid finding rate
- false positive rate
- scope expansion rate
- finding churn rate
- evidence quality
- reproducibility
- unnecessary complexity induced

Finding 수가 많다는 이유로 높은 평가를 주지 않는다.

---

## 10. Artifact 모델

### 10.1 공통 metadata

```yaml
artifact:
  artifact_id:
  logical_artifact_id:
  artifact_type:
  version:
  producer_kind: system | agent
  producer_role:
  producer_run_id:
  content_digest:
  parent_artifact_ids:
  target_artifact_id:
  target_artifact_digest:
  schema_version:
  created_at:
```

Artifact 내용은 immutable이다. 승인 상태는 Artifact를 수정하지 않고 별도 GateEvaluation으로 기록한다.

### 10.2 Digest

구현 시 하나의 canonical digest 규칙을 선택하고 ADR에 기록한다.

기본 권장값:

- 구조화 JSON: RFC 8785 JCS 후 SHA-256
- YAML: schema parsing 후 canonical JSON으로 변환
- file bundle: 정렬된 path manifest와 각 파일 SHA-256

`content_hash`, `artifact_digest`, `source_digest`를 혼용하지 말고 `content_digest`를 표준 이름으로 사용한다.

### 10.3 필수 Artifact

```text
TaskBaseline
DesignArtifact
VerificationContract
ReviewCriteria
ReviewAssignment
ReviewReport
FindingEligibilityEvaluation
FindingChallenge
ChangeRequest
ReworkRequest
TestCriteria
TestAssignment
ImplementationManifest
TestEnvironmentManifest
TestReport
GateEvaluation
CompletionReport
AgentRunEvaluation
AuditEvent
```

### 10.4 ImplementationManifest

제품 구현과 검증 대상의 정확한 정체성을 연결한다.

```yaml
implementation_manifest:
  source_base_digest:
  design_artifact_digest:
  changed_file_manifest:
  source_content_digest:
  build_commands:
  build_output_digest:
  executable_target_type:
  entrypoint_or_endpoint_contract:
  implemented_requirement_ids:
  unit_test_summary:
  static_analysis_summary:
  known_deviations:
```

Tester는 이 manifest 전체를 읽지 않는다. Harness는 여기서 source 내부 정보를 제외한 `TestTargetDescriptor`를 생성한다.

### 10.5 TestEnvironmentManifest

```yaml
test_environment_manifest:
  environment_id:
  isolation_group_id:
  target_implementation_digest:
  endpoint_or_cli_contract:
  initial_state_digest:
  credential_ref:
  reset_strategy:
  allowed_network_targets:
  environment_digest:
```

### 10.6 System-produced Artifact

TaskBaseline, Criteria, GateEvaluation, CompletionReport처럼 Agent 한 명의 창작물이 아닌 Artifact는 다음 provenance를 사용한다.

```yaml
producer_kind: system
producer_role: harness
producer_run_id: null
```

### 10.7 공통 RunOutcome

모든 역할 출력은 공통 envelope를 사용한다.

```yaml
run_outcome:
  run_id:
  run_status: completed | blocked | failed | cancelled
  target_artifact_digest:
  output_artifact_ids:
  blocking_reason:
  capability_denied:
  recommendation:
```

대문자 bare string `BLOCKED` 같은 비구조화 결과를 사용하지 않는다.

---

## 11. Gate 판정

### 11.1 Reviewer/Tester의 권한

Reviewer와 Tester는 `recommendation`을 제출할 수 있지만 Gate를 직접 변경하지 않는다.

### 11.2 Review Gate

기본 strict 조건:

```text
필요한 ReviewReport 수가 모두 존재
AND 모든 Report가 같은 DesignArtifact digest를 검증
AND 모든 Run이 completed
AND 모든 필수 ReviewCriteria가 coverage됨
AND 적격 blocker/critical/major finding이 없음
```

### 11.3 Test Gate

기본 strict 조건:

```text
필요한 TestReport 수가 모두 존재
AND 모든 Report가 같은 Implementation digest를 검증
AND 모든 Run이 completed
AND 모든 필수 TestCriteria가 실행됨
AND 모든 필수 test case가 pass
AND 적격 blocker/critical/major finding이 없음
```

### 11.4 blocked 처리

`blocked`는 제품 실패가 아니다.

- 필요한 입력 누락
- 권한 부족
- endpoint unavailable
- test environment 오류
- 외부 서비스 장애

이 경우 Gate는 pass/fail을 계산하지 않고 Policy에 따라 retry, pause 또는 환경 복구를 요청한다.

### 11.5 fan-out과 quorum

다음 불변식을 검증한다.

```text
required_passes
≤ required_completed_reports
≤ instances_per_input
```

기본 strict Policy에서는:

```text
required_completed_reports = instances_per_input
required_passes = instances_per_input
```

모든 독립 실행이 완료되기 전에 조기 통과하지 않는다.

---

## 12. 상태, retry, pause, cancel

Task-level 상태:

```text
CREATED
BASELINE_READY
DESIGN_RUNNING
DESIGN_READY
REVIEW_RUNNING
REVIEW_PASSED
REVIEW_FAILED
REVIEW_BLOCKED
DEVELOPMENT_RUNNING
DEVELOPMENT_BLOCKED
IMPLEMENTATION_READY
TEST_RUNNING
TEST_PASSED
TEST_FAILED
TEST_BLOCKED
REWORK_REQUIRED
PAUSING
PAUSED
CANCELLING
COMPLETED
CANCELLED
FAILED
```

Run-level 상태:

```text
QUEUED
RUNNING
COMPLETED
BLOCKED
FAILED
CANCEL_REQUESTED
CANCELLED
SUPERSEDED
TIMED_OUT
```

필수 규칙:

- retry는 새 run_id, 새 session, 새 context envelope를 만든다.
- retry Run은 `supersedes_run_id`를 기록한다.
- superseded 또는 cancelled Run의 늦은 결과는 Gate에 포함하지 않는다.
- pause 기본 의미는 새 Run scheduling 중지다.
- 실행 중인 Agent를 강제 suspend하지 못하면 완료 또는 cancel 정책을 명시한다.
- task cancel은 활성 child Run에 전파한다.
- 반복 한도 초과 시 FAILED와 원인을 기록한다.

---

## 13. 권한과 Hook

### 13.1 권한 합성

```text
effective permission
= Role ceiling
∩ Agent Profile
∩ Policy
∩ Context Envelope
```

deny가 항상 우선한다.

### 13.2 기본 권한

```text
OP:
  .myloop control/artifact 영역만 쓰기
  제품 코드 쓰기 금지

Designer:
  제품 저장소 읽기
  제품 코드 쓰기 금지

Reviewer:
  staged input 읽기 전용
  peer 영역 접근 금지

Developer:
  할당된 제품 경로 또는 worktree 쓰기
  비공개 검증 데이터 접근 금지

Tester:
  제품 소스 접근 금지
  test scratch 쓰기
  허용된 target endpoint만 네트워크 접근
```

### 13.3 Hook

최소 다음 lifecycle hook을 구현한다.

- `SubagentStart`
  - `turn_id`, `agent_id`, `agent_type`를 Run과 연결
  - isolation group과 delegation budget context 주입
- `PreToolUse`
  - Run mapping을 조회
  - 역할 밖 도구, 경로, 네트워크 요청 거부
  - 제품 쓰기는 Developer 계열만 허용
- `SubagentStop`
  - 출력 schema와 필수 coverage 검증
  - 불완전하면 제한된 continuation 요청
- `Stop`
  - Workflow가 terminal이 아닌데 OP가 완료 선언하지 못하게 검증

Hook은 유용한 guardrail이지만 유일한 보안 경계로 간주하지 않는다. filesystem과 network의 실제 경계는 Codex permission profile, 별도 cwd/worktree, test-environment isolation으로 강제한다.

---

## 14. Codex 파일 구조

현재 저장소가 비어 있다면 다음 구조를 기본으로 사용한다.

```text
.
├── AGENTS.md
├── .codex/
│   ├── config.toml
│   ├── hooks.json
│   └── agents/
│       ├── designer.toml
│       ├── reviewer.toml
│       ├── developer.toml
│       ├── tester.toml
│       ├── repository_explorer.toml
│       ├── documentation_researcher.toml
│       ├── security_analyst.toml
│       ├── implementation_worker.toml
│       └── test_worker.toml
├── .agents/
│   └── skills/
│       ├── myloop/
│       ├── myloop-design/
│       ├── myloop-review/
│       ├── myloop-implement/
│       ├── myloop-test/
│       ├── myloop-artifacts/
│       └── myloop-scope-control/
├── .myloop/
│   ├── workflows/
│   │   └── default.yaml
│   ├── policies/
│   │   └── strict.yaml
│   ├── skills/
│   │   ├── catalog.yaml
│   │   └── bindings.yaml
│   ├── schemas/
│   ├── state/
│   ├── artifacts/
│   ├── runs/
│   └── audit/
├── src/
│   └── myloop/
│       ├── cli/
│       ├── domain/
│       ├── workflow/
│       ├── policy/
│       ├── artifacts/
│       ├── context/
│       ├── isolation/
│       ├── gates/
│       ├── scope_control/
│       └── hooks/
├── scripts/
│   └── myloop
├── tests/
│   ├── unit/
│   ├── integration/
│   └── fixtures/
├── docs/
│   ├── architecture.md
│   ├── agent-hierarchy.md
│   ├── data-isolation.md
│   ├── scope-control.md
│   ├── artifact-contracts.md
│   └── operations.md
├── pyproject.toml
└── README.md
```

runtime state, private artifacts, credentials, transcripts, test evidence는 적절히 `.gitignore` 처리한다. versioned workflow, policy, schema, agent, skill은 Git에 저장한다.

### 14.1 기존 프로젝트 Upgrade

`myloop init`은 프로젝트 파일을 덮어쓰지 않는 최초 설치 명령이다. 이미
초기화된 프로젝트에 새 Harness 버전을 반영할 때 `init`을 재사용하지 않고
`myloop upgrade`를 사용한다.

여기서 설치는 Plugin 배포가 아니라 선택한 작업 저장소에 대한 최초
workspace binding을 뜻한다. Codex Plugin 배포는 별도 공식 설치 절차와
인수 검증을 가진다.

Upgrade는 다음 계약을 지킨다.

- 기본 실행은 dry-run이며 파일을 변경하지 않는다.
- MyLoop가 소유한 versioned 파일만 갱신한다.
- `AGENTS.md`, `.gitignore`, `pyproject.toml`, `.codex/config.toml` 같은
  프로젝트 소유 파일은 자동으로 덮어쓰지 않는다.
- init 또는 이전 upgrade가 기록한 digest와 현재 파일이 일치할 때만
  `--apply`로 자동 갱신한다.
- 설치 manifest가 없거나 로컬 수정이 감지된 파일은 conflict로 분류한다.
- conflict 교체는 명시적인 `--apply --force`가 있어야 하며 교체 전에
  `.myloop/private/upgrades/` 아래에 원본을 백업한다.
- symlink 또는 target 밖으로 해석되는 경로는 `--force`로도 갱신하지 않는다.
- runtime task, artifact, run, audit state는 삭제하거나 변환하지 않는다.
- 기존 Task의 고정 Workflow plan은 변경하지 않는다. 새 Workflow를
  사용하려면 upgrade 후 새 Task를 생성한다.

---

## 15. Custom Agent 파일

각 custom agent TOML은 최소 다음을 포함한다.

```toml
name = "reviewer"
description = "고정된 설계 산출물을 독립적으로 검토한다."
developer_instructions = """
현재 역할의 책임만 수행한다.
새 요구사항을 만들지 않는다.
모든 차단 finding은 authority reference와 evidence를 포함한다.
peer report와 transcript를 요구하지 않는다.
구현 방법이 아니라 correction condition만 반환한다.
"""
sandbox_mode = "read-only"
```

역할에 따라 permission profile, MCP, Skill 설정을 좁힌다.

custom agent 파일에 실제 모델명을 하드코딩하지 않는다. 모델을 파일에
고정하면 OP의 Run별 상향 선택보다 우선할 수 있기 때문이다. OP는
ModelRoutingPolicy로 선택한 값을 Agent 생성 시 명시적으로 전달한다.

---

## 16. 기본 Policy

```yaml
policy:
  id: codex-native-strict
  version: 2

  execution:
    design:
      instances_per_input: 1
    review:
      instances_per_input: 2
      required_completed_reports: 2
      required_passes: 2
    development:
      instances_per_input: 1
    test:
      instances_per_input: 2
      required_completed_reports: 2
      required_passes: 2

  delegation:
    hard_max_active_agents_including_primary: 20
    default_max_active_agents: 10
    max_depth: 2
    default_max_children_per_agent: 3
    role_limits:
      designer:
        max_helpers_per_instance: 3
      reviewer:
        max_helpers_per_instance: 1
      developer:
        max_helpers_per_instance: 4
      tester:
        max_helpers_per_instance: 2

  model_routing:
    op:
      model: gpt-5.6-sol
      reasoning_effort: high
    roles:
      designer:
        tiers:
          - {model: gpt-5.6-sol, reasoning_effort: high}
          - {model: gpt-5.6-sol, reasoning_effort: xhigh}
      developer:
        tiers:
          - {model: gpt-5.6-terra, reasoning_effort: medium}
          - {model: gpt-5.6-sol, reasoning_effort: high}
    escalation:
      authorized_role: op
      require_reason: true

  isolation:
    review_groups_share_data: false
    test_groups_share_data: false
    peer_reports_visible_before_seal: false
    share_transcripts: false
    share_scratchpads: false
    child_permission_mode: intersection
    strict_validation_mode: true

  blinding:
    freeze_test_criteria_before_development: true
    developer_can_read_public_contract: true
    developer_can_read_private_test_plan: false
    tester_can_read_source: false
    tester_can_read_developer_transcript: false
    tester_can_read_developer_self_tests: false

  gates:
    review:
      fail_on_severity: [blocker, critical, major]
      require_all_pass: true
    test:
      fail_on_severity: [blocker, critical, major]
      require_all_pass: true

  scope_control:
    reviewer_may_add_requirements: false
    tester_may_add_requirements: false
    unreferenced_findings_block_gate: false
    implementation_prescriptions_allowed: false
    test_only_product_logic_allowed: false
    speculative_abstraction_blocks_gate: false

  rework:
    review_failure_target: design
    design_defect_target: design
    implementation_defect_target: development
    environment_failure_target: retry_test_environment
    max_design_iterations: 5
    max_development_iterations: 5
    max_test_retries: 3
```

---

## 17. 결정적 Harness 엔진과 Plugin MCP surface

작은 로컬 CLI 엔진을 구현하고 Plugin의 dependency-free stdio MCP server가
그 엔진을 호출한다. CLI는 개발·Hook·내부 호환 surface이며 사용자 전역
설치 entrypoint가 아니다. MCP server와 CLI는 모델을 호출하거나 별도 Agent
Runtime을 만들지 않는다.

최소 명령:

```text
myloop init
myloop upgrade
myloop task create
myloop task status
myloop task pause
myloop task resume
myloop task cancel
myloop next
myloop run register
myloop run launch-config
myloop context build
myloop artifact validate
myloop artifact seal
myloop finding evaluate
myloop gate evaluate
myloop retry
myloop audit
```

CLI는 JSON output 모드를 지원하여 MCP server와 Hook이 안정적으로 사용할
수 있게 한다. Plugin은 최소 `myloop_initialize`, `myloop_upgrade`,
`myloop_validate`, `myloop_goal`, `myloop_command` tool을 제공하고 absolute
workspace root를 명시적으로 받는다.

필수 책임:

- 상태 전이 검증
- 설치 manifest 기반 versioned 파일 upgrade, conflict 감지와 백업
- Policy와 version pinning
- Role 기본 model tier resolve와 OP 상향 사유 검증
- AgentRun에 실제 model/reasoning 선택값 고정
- Agent/Skill/Criteria digest 기록
- Artifact schema와 digest 검증
- finding blocking eligibility 계산
- Gate 계산
- retry/supersession
- delegation budget 확인
- 감사 이벤트 기록

---

## 18. 구현 순서

다음 순서로 구현한다.

1. 현재 저장소, Codex version, config, hook, permission 지원 조사
2. `docs/architecture.md`와 핵심 ADR 작성
3. Python package와 CLI scaffold
4. domain model과 JSON/Pydantic schema
5. Artifact digest와 immutable storage
6. Workflow state machine
7. Policy와 delegation budget
8. Criteria compiler와 freeze
9. finding eligibility와 scope-control
10. deterministic Gate
11. Context Envelope와 isolation group
12. project custom agents
13. project skills, Skill catalog, 역할·Task Domain binding
14. permission profiles와 hooks
15. native subagent dry-run
16. strict validation workspace/session adapter
17. test-environment adapter
18. 통합·인수 테스트
19. 설치·운영 문서

각 단계에서 관련 테스트를 추가하고 통과시킨 뒤 다음 단계로 진행한다.

먼저 Mock Artifact와 fixture Agent output을 이용한 수직 슬라이스를 완성한다. 이후 실제 Codex subagent dry-run을 수행한다.

---

## 19. 필수 자동 테스트

### 개념과 Profile

1. Role, AgentProfileVersion, AgentRun, SkillVersion이 별도 객체다.
2. 같은 Reviewer Profile로 두 독립 Run을 생성한다.
3. Agent Run은 resolved Skill digest와 Policy version을 고정한다.

### Goal 경계

G1. 사용자가 명시하지 않은 Goal을 생성하지 않는다.
G2. Task는 명시된 `goal_id`가 있을 때만 Goal에 연결된다.
G3. Goal objective가 TaskBaseline 또는 Agent Context에 암묵적으로 들어가지 않는다.
G4. Goal은 새 Run을 제한할 수 있지만 Role 권한이나 Workflow stage를 추가하지 않는다.
G5. 같은 Goal의 Task들도 ReviewCriteria, TestCriteria, Artifact와 Gate를 공유하지 않는다.
G6. Reviewer/Tester finding이 Goal 범위의 새 기능이나 후속 Task를 자동 생성하지 않는다.
G7. 미완료 Goal이 있으면 다른 Goal 생성이 거부된다.
G8. Goal budget이 소진되면 연결 Task의 새 Run scheduling이 거부된다.

### 위임 제한

4. 전체 활성 Agent 수가 main 포함 20을 넘지 않는다.
5. delegation depth 3 요청이 거부된다.
6. 자식 권한이 부모 권한보다 넓어질 수 없다.
7. 완료된 Agent를 다음 단계 전에 정리한다.

### 격리

8. Reviewer A/B는 별도 session, run, isolation group을 가진다.
9. Tester A/B는 별도 session, environment, account, scratch를 가진다.
10. peer report는 모든 peer Run이 봉인되기 전에 공개되지 않는다.
11. Tester는 제품 source path를 읽을 수 없다.
12. 하위 Agent는 부모 group 밖의 Artifact를 읽을 수 없다.

### 블라인드 기준

13. ReviewCriteria가 Review 실행 전에 고정된다.
14. TestCriteria가 Development 실행 전에 고정된다.
15. Developer Context에 private TestPlanSeed가 포함되지 않는다.
16. Tester Context에 Developer transcript와 self-test가 포함되지 않는다.

### 범위 통제

17. authority reference가 없는 finding은 Gate를 막지 않는다.
18. optional improvement는 non-blocking이다.
19. 새 요구사항은 ChangeRequest가 되며 현재 Gate를 막지 않는다.
20. 구현 방법을 강요하는 finding은 blocking eligibility를 얻지 못한다.
21. 테스트 전용 production logic 요구는 차단 finding이 되지 않는다.
22. FindingChallenge가 원본 finding을 수정하지 않고 별도 기록된다.
23. 변경되지 않은 영역의 반복 신규 blocker가 churn 정책에 의해 거부된다.

### Gate

24. 두 Report가 같은 target digest를 검증해야 한다.
25. 필요한 Report 수가 부족하면 다음 단계로 전환하지 않는다.
26. blocked Run은 pass 또는 product fail로 집계되지 않는다.
27. 적격 major 이상 finding이 있으면 strict Gate가 실패한다.
28. Reviewer/Tester recommendation과 관계없이 Harness 계산 결과가 최종이다.

### retry와 복구

29. retry는 새 run_id와 supersedes_run_id를 만든다.
30. superseded Run의 늦은 결과는 Gate에 포함되지 않는다.
31. pause는 새 Run scheduling을 중지한다.
32. cancel은 활성 child Run에 전파된다.

### 전체 흐름

33. fixture만으로 Baseline→Design→Review→Development→Test→Complete가 통과한다.
34. Review failure가 적격 finding을 포함한 ReworkRequest를 만든다.
35. implementation defect가 Design이 아닌 Development로 라우팅된다.
36. environment failure가 제품 failure로 오판되지 않는다.
37. 실제 Codex dry-run에서 Agent 수와 격리 정책을 준수한다.
38. concept-design은 DesignArtifact에서 완료되고 Development를 예약하지 않는다.
39. review-existing은 ImportedArtifact를 target으로 사용하고 검토에서 완료된다.
40. development-only와 test-only는 서로 또는 전체 전달 flow를 암묵적으로 시작하지 않는다.
41. Workflow stage 순서와 Role은 versioned profile에서 resolve되며 core 상태 분기표에 고정되지 않는다.

### Skill 라우팅

42. project skill을 Agent별로 복사하지 않고 한 위치에서 재사용한다.
43. Designer의 시각화 Skill이 프론트엔드 production code를 수정할 수 없다.
40. frontend Developer Run은 `ponytail`과 정확히 하나의 primary UI design Skill을 resolve한다.
41. Python backend capability가 필요한데 승인된 Skill이 없으면 자동 설치하지 않고 preflight가 실패한다.
42. Tester Run은 Developer 전용 Skill을 활성화할 수 없다.
43. 같은 catalog, binding, Task Domain 입력은 같은 `ResolvedSkillSet` digest를 만든다.
44. 충돌 그룹에 속한 UI style Skill 두 개를 동시에 선택하면 Run 시작이 거부된다.
45. 하위 Worker의 resolved Skill 집합이 Lead의 허용 범위를 초과할 수 없다.

### 모델 라우팅

46. OP project 기본 모델은 `gpt-5.6-sol`이고 기본 추론은 `high`다.
47. 하위 Agent Role 기본값이 모두 `gpt-5.6-sol`로 고정되지 않는다.
48. OP는 허용된 사유와 tier를 사용해 특정 하위 Agent Run을 상향할 수 있다.
49. 사유 없는 상향과 승인 범위를 넘는 tier가 거부된다.
50. retry는 기존 model tier보다 하향할 수 없다.
51. Native spawn과 Strict launch는 AgentRun에 고정된 모델·추론값을 사용한다.
52. custom agent TOML은 OP의 Run별 선택을 막는 모델값을 하드코딩하지 않는다.

---

## 20. 최종 산출물

작업 완료 시 최소 다음을 제공한다.

- 동작 가능한 Codex-native Harness engine과 Plugin MCP server
- `AGENTS.md`
- project `.codex/config.toml`
- custom agent TOML 파일
- project skill 폴더와 `SKILL.md`
- lifecycle hook과 trust/설치 문서
- default Workflow YAML
- strict Policy YAML
- 모든 Artifact/Context/Gate schema
- fixture 기반 자동 테스트
- 실제 Codex dry-run 절차와 결과
- clone이나 별도 CLI 설치가 없는 Codex Plugin 설치·업데이트·검증 명령
- Codex Plugin manifest와 repo Marketplace catalog
- Codex Marketplace 명시적 갱신·Plugin 재설치 명령
- target repository 초기화·upgrade 명령
- README
- Architecture와 ADR
- Agent hierarchy 문서
- Data isolation 문서
- Scope-control 문서
- 운영·문제 해결 문서

README에는 Plugin 설치 명령과 `myloop_initialize`, `myloop_upgrade`,
`myloop_validate`, `myloop_goal`, `myloop_command`을 통해 init, upgrade,
Goal 관리, task create, task status를 실제로 수행하는 절차를 제공한다.
개발 저장소의 내부 CLI 검증 명령은 별도로 구분한다.

Codex에서는 다음과 같이 시작할 수 있어야 한다.

```text
$myloop 이 요구사항을 역할 격리형 개발 루프로 진행해줘
```

---

## 21. 금지되는 구현

다음 방식으로 구현하지 말라.

- 별도 웹 기반 Agent 플랫폼 구축
- Reviewer A/B 또는 Tester A/B를 별도 Role로 하드코딩
- Agent 수를 코드 상수로만 고정
- delegation depth 무제한 허용
- 하위 Agent가 부모보다 넓은 권한 획득
- 모든 Agent가 같은 conversation history 또는 memory 사용
- peer Review/Test 결과 조기 공개
- Tester에게 제품 source 또는 Developer self-test 제공
- Reviewer/Tester recommendation을 그대로 Gate 결과로 사용
- authority reference가 없는 finding으로 Gate 차단
- Reviewer가 새 요구사항이나 구현 방식을 강요
- 테스트 편의를 위한 production logic 추가
- 변경되지 않은 영역에 반복 blocker 추가
- Artifact 변경 후 이전 검증 결과 재사용
- retry에서 기존 AgentRun mutation
- Hook만으로 보안 경계가 완성된다고 가정
- private chain-of-thought 저장 또는 전달
- 문서만 작성하고 실제 CLI, Agent, Skill, Policy, Hook을 만들지 않음

---

## 22. 작업 수행 방식

1. 현재 저장소와 Codex 환경을 먼저 조사한다.
2. 기존 파일과 사용자 변경을 보존한다.
3. 실제 요구 충돌과 구현 선택을 구분한다.
4. 실제 충돌은 해결하고, 구현 선택은 안전한 기본값과 ADR로 처리한다.
5. 작고 실행 가능한 수직 슬라이스부터 완성한다.
6. 각 단계에서 테스트를 실행하고 실패를 수정한다.
7. 외부 서비스나 별도 API key가 없어도 fixture와 현재 Codex session으로 진행한다.
8. 파괴적인 원격 작업, push, merge, 배포는 명시적 요청 없이 수행하지 않는다.
9. 최종 보고에는 구현 기능, 실행 방법, 테스트 결과, 격리 수준, 남은 제한을 사실대로 적는다.

가장 중요한 원칙:

```text
Codex는 실행 기반이다.
MyLoop Harness는 역할, Workflow, Policy, Artifact와 Gate를 제공한다.
OP는 프로세스를 통제하지만 설계·코드·리뷰·테스트를 대신하지 않는다.
Lead Agent는 Skill과 제한된 하위 Agent를 사용한다.
검증 그룹은 peer 데이터로부터 격리한다.
기준은 개발 전에 고정하고 Tester는 개발 과정으로부터 블라인드한다.
Reviewer와 Tester는 새 요구사항을 만들 수 없다.
Gate는 근거가 있는 적격 finding만 반영한다.
품질을 위해 필요한 검증은 엄격하게 하고, 검증을 위한 불필요한 제품 로직은 만들지 않는다.
```
