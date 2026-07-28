# 운영과 문제 해결

## Preflight

항상 다음 순서로 실행한다.

```bash
scripts/myloop validate-static --json
scripts/myloop doctor --json
```

static validation은 policy fan-out/depth/Agent limit, workflow, custom agent,
hook, project Skill digest와 role binding을 확인한다. doctor는 Python, Git,
Codex version/doctor, native spawned-thread cap을 추가로 확인한다.

blocker가 하나라도 있으면 `adapter prepare-strict --execute`는 실제 Codex
process를 시작하지 않는다.

## 모델 tier 운영

OP의 project 기본값은 `gpt-5.6-sol` / `high`다. 하위 Agent는
`.myloop/policies/strict.yaml`의 Role별 tier 0을 사용한다. 특정 Run을
상향하려면 등록 또는 retry 시 승인된 사유를 함께 지정한다.

```bash
scripts/myloop run register ... \
  --model-tier 1 \
  --escalation-reason complexity

scripts/myloop retry \
  --run-id run-blocked \
  --model-tier 1 \
  --escalation-reason prior_run_blocked
```

`scripts/myloop run launch-config --run-id ...`는 native spawn에 전달할
정확한 model, reasoning_effort와 `fork_turns=none`을 반환한다. Strict
Reviewer/Tester adapter는 등록된 Run에서 같은 값을 읽어 `codex exec`에
전달한다. custom agent TOML에는 모델을 하드코딩하지 않는다.

## Hook 설치와 trust

`.codex/hooks.json`은 SubagentStart, PreToolUse, SubagentStop, Stop에서
`scripts/myloop-hook`을 호출한다. repository를 신뢰한 뒤 Codex가 제시하는
hook trust prompt에서 파일과 command를 검토하고 승인한다. hook source나
command가 바뀌면 다시 검토한다. `--dangerously-bypass-hook-trust`를 기본
운영 방법으로 사용하지 않는다.

SubagentStart는 등록된 QUEUED Run과 Codex agent/turn을 연결한다.
PreToolUse는 Run의 tool allowlist와 role write ceiling을 검사한다.
SubagentStop은 structured RunOutcome을 요구한다. Stop은 non-terminal task의
완료 선언을 막는다.

## 복구

- `myloop task pause`: 새 Run scheduling을 멈춘다.
- `myloop task resume`: pause 전 상태로 복귀한다.
- `myloop task cancel`: active child에 CANCEL_REQUESTED를 전파한다.
- `myloop retry`: BLOCKED/FAILED/TIMED_OUT Run을 SUPERSEDED로 남기고 새
  run/session을 만든다.
- `myloop audit`: append-only 감사 이벤트를 확인한다.

immutable artifact conflict는 새 version 또는 새 artifact ID로 해결한다.
기존 파일을 덮어쓰지 않는다.

## 현재 Codex 호환성

조사 환경의 `codex-cli 0.144.1`은
`[agents] max_concurrent_threads_per_session = 19`를 AgentRoleToml map으로
해석해 config load를 실패시킨다. Desktop MultiAgentV2에서는 project
`.codex/config.toml`의 다음 설정을 사용한다.

```toml
[features.multi_agent_v2]
enabled = true
max_concurrent_threads_per_session = 20
```

이 값은 primary를 포함한 전체 slot 수다. `myloop doctor`는
`codex --strict-config doctor`의 config load와 `codex debug prompt-input
probe`의 `20 available concurrency slots ... including you` 문구를 모두
검증한다.

실제 strict worktree validation에는 먼저 target을 Git 저장소로 만들어야
한다. MyLoop는 사용자의 명시 없이 `git init`, push, merge, deploy를 하지
않는다.
