# ADR-0001: 표준 라이브러리 기반 로컬 파일 하네스

## 상태

Accepted

## 배경

명세는 Codex-native 하네스를 요구하며 별도 Web/API/DB/queue/runtime을
금지한다. 초기 저장소에는 구현이 없고 Python의 Pydantic, PyYAML, pytest도
설치되어 있지 않다. 외부 서비스나 API key 없이 fixture 수직 슬라이스가
동작해야 한다.

## 결정

- Python 3.11+ 표준 라이브러리만 runtime dependency로 사용한다.
- dataclass와 versioned JSON Schema 파일로 domain contract를 표현한다.
- `.yaml` workflow/policy/catalog/binding은 JSON 문법으로 저장한다. JSON은
  YAML 1.2의 유효한 부분집합이므로 별도 YAML parser가 필요 없다.
- mutable state는 atomic JSON, immutable artifact는 exclusive-create JSON,
  audit는 append-only JSONL로 저장한다.
- 구조화 digest는 float를 허용하지 않는 canonical JSON subset과 SHA-256을
  사용한다.
- CLI는 Agent/model을 직접 호출하지 않는다. doctor가 통과한 뒤 Codex가
  custom agent/session을 실행하도록 contract와 staged context만 준비한다.

## 대안

1. Pydantic + PyYAML + database: schema ergonomics는 좋지만 초기 설치와
   운영 복잡성이 늘고 DB는 명세의 초기 범위를 벗어난다.
2. 자체 YAML parser: dependency는 없지만 불완전한 parser가 안전성 문제를
   만든다.
3. 별도 orchestration service: 강한 격리를 제공할 수 있지만 Codex를
   대체하는 독립 Agent platform이 되어 금지 범위에 들어간다.

## 결과

긍정적 결과는 깨끗한 Python 환경에서 설치와 테스트가 가능하고, 파일을
직접 감사·복구하기 쉽다는 점이다. 부정적 결과는 JSON-compatible YAML만
지원하고, multi-process 규모 확장은 제한된다는 점이다. 이 제약은 초기
로컬 single-user harness 범위에 맞는다.

Strict validation의 실질적 filesystem/network 보안은 이 저장소의 파일
코드가 아니라 Codex permission profile, 별도 cwd/worktree/container에
의존한다. Hook은 보조 방어선으로만 취급한다.
