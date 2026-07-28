# 데이터 격리

Context Envelope는 allowlist다. role, task, run, isolation group, artifact
ID/digest, criteria digest, tool, readable/writable root, network target,
credential ref, 금지 정보 class, output schema와 위임 예산만 포함한다.

## Review

Review group A/B는 같은 TaskBaseline, DesignArtifact digest, ReviewCriteria와
고정 참조만 받는다. peer report, transcript, scratch, helper output,
credential은 공유하지 않는다. `SealedReportVault`는 모든 expected group이
봉인하기 전 peer release를 거부한다.

## Test

Test group A/B는 같은 implementation digest와 initial-state digest를
사용하되 environment, credential, reset namespace, scratch와 evidence
경로는 다르다. private TestPlanSeed도 group별로 생성한다.

Tester Context에는 source, diff, commit message, Developer transcript/self
test, ReviewReport 또는 peer 계획이 없다. strict adapter는 sealed artifact
projection만 private cwd에 복사하고 `source_mounted: false` launch plan을
만든다.

## 격리 수준

- Native mode: 별도 subagent thread/Run/context, read-only profile, report
  지연 공개. 개인용 신뢰 환경을 위한 기본 guardrail이다.
- Strict mode: 별도 Codex session/cwd, staged input, filesystem 기본 deny,
  group별 credential/network/scratch/environment. 실제 sandbox와 별도 실행
  환경이 보안 경계다.

Hook은 tool 호출을 추가로 점검하지만 유일한 보안 경계가 아니다.
transcript, scratchpad와 private chain-of-thought는 artifact로 저장하지 않는다.
