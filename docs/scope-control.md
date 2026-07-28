# 범위 통제와 Gate

차단 적격 finding은 다음을 모두 만족해야 한다.

```text
frozen authority reference
AND demonstrated in-scope violation
AND outcome-only correction condition
AND policy blocking severity
AND blocking recommendation
```

exploratory observation, optional improvement, scope change, environment
block, 구현 처방, 테스트 전용 production logic 요구는 현재 Gate를 막지
않는다. 새 동작은 `blocks_current_scope: false` ChangeRequest로 바꾼다.

FindingEligibilityEvaluation과 FindingChallenge는 원본 finding을 수정하지
않는 별도 artifact다. 변경되지 않은 범위의 신규 blocker는 changed-artifact
causality, previously unavailable evidence 또는 critical security justification
없이는 anti-churn 규칙이 거부한다.

Review/Test report의 recommendation은 Gate 입력 중 참고 필드일 뿐이다.
Harness는 report 수, 같은 target digest, completed 상태, mandatory criteria
coverage/test pass와 적격 finding을 계산한다. blocked Run은 pass나 product
fail로 합산하지 않는다.

Rework routing:

- contract/design defect → Design
- implementation defect → Development
- environment blocked → test environment retry
- scope change → ChangeRequest
- capability blocked → pause
