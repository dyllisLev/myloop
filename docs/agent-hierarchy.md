# Agent 계층과 위임

```text
Depth 0  OP (현재 main Codex)
         |
Depth 1  Designer  Reviewer x2  Developer  Tester x2
         |
Depth 2  bounded Worker / Explorer / Researcher
```

Depth 3 이상은 거부한다. 전체 활성 수는 main 포함 hard limit 20, 기본 목표
10이다. Codex spawned thread cap은 19여야 한다. 역할별 helper 상한은
Designer 3, Reviewer 1, Developer 4, Tester 2이다.

같은 Reviewer/Tester profile로 독립 Run을 만든다. A/B를 별도 Role로
하드코딩하지 않는다. 각 Run은 profile, policy, workflow, resolved Skill,
target artifact와 Context Envelope digest를 고정한다.

child effective permission은 parent group, child profile, current envelope의
교집합이다. child Skill 집합도 Lead의 허용 집합을 넘을 수 없다. Worker는
직접 통합하거나 다음 Workflow Role을 호출하지 않는다.

Developer 병렬 쓰기는 Run 등록 전에 disjoint path ownership을 정한다.
충돌 가능 작업은 별도 worktree를 사용하고 Lead가 통합한다. 다음 단계 전에
모든 활성 child를 종료하거나 cancel한다.
