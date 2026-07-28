# Agent 계층과 위임

```text
Depth 0  OP (현재 main Codex)
         |
Depth 1  Designer  Reviewer x2  Developer  Tester x2
         |
Depth 2  bounded Worker / Explorer / Researcher
```

Depth 3 이상은 거부한다. 전체 활성 수는 main 포함 hard limit 20, 기본 목표
10이다. 현재 Codex MultiAgentV2의 전체 slot 20은 primary와 최대 19개
subagent를 포함한다. 역할별 helper 상한은 Designer 3, Reviewer 1,
Developer 4, Tester 2이다.

같은 Reviewer/Tester profile로 독립 Run을 만든다. A/B를 별도 Role로
하드코딩하지 않는다. 각 Run은 profile, policy, workflow, resolved Skill,
target artifact와 Context Envelope digest를 고정한다.

child effective permission은 parent group, child profile, current envelope의
교집합이다. child Skill 집합도 Lead의 허용 집합을 넘을 수 없다. Worker는
직접 통합하거나 다음 Workflow Role을 호출하지 않는다.

Developer 병렬 쓰기는 Run 등록 전에 disjoint path ownership을 정한다.
충돌 가능 작업은 별도 worktree를 사용하고 Lead가 통합한다. 다음 단계 전에
모든 활성 child를 종료하거나 cancel한다.

## 모델 라우팅

OP의 project 기본 모델은 `gpt-5.6-sol`, 기본 추론은 `high`다. 하위
Agent는 Role별 tier 0으로 시작하며 모두 Sol을 상속하지 않는다. OP만
Policy가 허용한 사유로 특정 Run의 tier를 올릴 수 있다. Worker가 자신의
모델을 바꾸거나 retry에서 낮은 tier로 되돌리는 것은 금지한다.

Native spawn은 `myloop run launch-config`가 반환한 model,
reasoning_effort와 `fork_turns=none`을 사용한다. 이 방식은 모델 상향과
부모 transcript 비공개를 동시에 유지한다.
