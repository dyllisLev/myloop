# Artifact 계약

모든 공식 전달은 다음 envelope를 사용한다.

```json
{
  "artifact": {
    "artifact_id": "review-a",
    "logical_artifact_id": "task-1:review",
    "artifact_type": "ReviewReport",
    "version": 1,
    "producer_kind": "agent",
    "producer_role": "reviewer",
    "producer_run_id": "run-review-a",
    "content_digest": "sha256:...",
    "parent_artifact_ids": [],
    "target_artifact_id": "design-artifact",
    "target_artifact_digest": "sha256:...",
    "schema_version": 1,
    "created_at": "..."
  },
  "content": {}
}
```

Artifact content는 불변이다. 같은 ID/version에 다른 content를 seal하면
실패한다. 승인과 gate는 target artifact를 수정하지 않고 새 artifact로
기록한다.

Canonical digest는 float를 금지한 JSON subset을 UTF-8, key 정렬, 최소
separator로 직렬화한 SHA-256이다. file bundle은 정렬된 relative path와 각
파일 SHA-256 manifest를 digest한다.

지원 content contract는
[artifacts.schema.json](../.myloop/schemas/artifacts.schema.json)에 모여 있고,
finding, AgentRun, policy schema는 같은 디렉터리에 있다. runtime validator는
필수 필드, enum과 content digest를 다시 확인한다.

AgentRun은 Skill과 Policy뿐 아니라 `model`, `model_reasoning_effort`,
`model_tier`, 선택 출처와 OP 상향 사유를 고정한다. Native/Strict 실행기는
이 필드를 다시 선택하지 않고 그대로 사용한다.

RunOutcome은 completed, blocked, failed, cancelled 중 하나와 target digest,
output artifact IDs, blocking reason, denied capability, recommendation을
구조화해 반환한다. bare `BLOCKED` 문자열은 허용하지 않는다.
