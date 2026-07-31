# MyLoop 역할별 Skill 조합 보고서

조사일: 2026-07-31

## 선택 기준

1. 설치 수는 `skills.sh`의 누적 설치 텔레메트리를 참고한다.
2. 같은 capability를 제공하는 Skill은 하나만 선택한다.
3. MyLoop 내부 workflow와 중복되는 Skill은 설치하지 않는다.
4. 역할의 권한이나 frozen criteria를 확장하는 Skill은 제외한다.
5. 외부 Skill의 번들 스크립트는 기본 차단한다.
6. Agent Trust Hub, Socket, Snyk 결과와 실제 `SKILL.md`를 함께 검토한다.
7. 감사 경고가 있는 문서형 Skill은 원인을 확인하고 읽기 전용 역할에만 제한한다.

## 최종 조합

### Designer

| Capability | Skill | 조사 시 설치 수 | 선택 이유 |
| --- | --- | ---: | --- |
| 시스템 구조 | [`software-architecture-design`](https://skills.sh/vasilyu1983/ai-agents-public/software-architecture-design) | 약 926 | 구조 패턴과 품질 속성에 집중한다. |
| 결정 기록 | [`architecture-decision-records`](https://skills.sh/wshobson/agents/architecture-decision-records) | 약 12.1K | ADR 전용이며 구조 설계 Skill과 역할이 다르다. |
| 구조 시각화 | [`architecture-diagrams`](https://skills.sh/aj-geddes/useful-ai-prompts/architecture-diagrams) | 약 1.8K | Mermaid, PlantUML, C4 등 표현 방법에 집중한다. |
| 데이터 모델 | [`database-schema-designer`](https://skills.sh/softaworks/agent-toolkit/database-schema-designer) | 약 4K | DB가 있는 작업에서만 조건부로 사용한다. |

`grill-me`의 의도인 가정 압박과 빈틈 질문은 외부 Skill을 설치하지 않고 `myloop-design`의 bounded grill 단계로 구현한다. 확인된 후보 중 일부는 비공개이거나, 무제한 질문과 자동 하위 Agent 생성을 지시해 Agent 예산 정책과 충돌했다.

### Developer

| Capability | Skill | 조사 시 설치 수 | 선택 이유 |
| --- | --- | ---: | --- |
| 최소 구현 | 번들 [`ponytail`](https://github.com/DietrichGebert/ponytail) | project scope | MIT 원본과 LICENSE를 Plugin에 포함하여 가장 작은 변경을 우선한다. |
| React/Next 성능 | [`vercel-react-best-practices`](https://skills.sh/vercel-labs/agent-skills/vercel-react-best-practices) | 약 584.6K | UI 미학이 아니라 React/Next 성능 규칙을 담당한다. |
| TypeScript | [`typescript-best-practices`](https://skills.sh/0xbigboss/claude-code/typescript-best-practices) | 약 3K | 언어 수준 타입·오류 처리 규칙을 담당한다. |
| FastAPI | [`fastapi-python`](https://skills.sh/mindrally/skills/fastapi-python) | 약 11.6K | Python 전체가 아니라 FastAPI 작업에서만 사용한다. |
| 결함 분석 | [`systematic-debugging`](https://skills.sh/obra/superpowers/systematic-debugging) | 약 203.3K | 수정 전에 재현과 root cause를 요구한다. |
| 프론트 시각 설계 | 기존 `astryx`, `design-taste-frontend`, `gpt-taste`, `image-to-code` 중 하나 | 기설치 | 같은 Run에서 primary UI Skill은 하나만 선택한다. |

인기 `frontend-design`은 이미 설치된 프론트 디자인 Skill과 capability가 겹쳐 제거했다.

### Reviewer

| Capability | Skill | 조사 시 설치 수 | 선택 이유 |
| --- | --- | ---: | --- |
| 종합 코드 검토 | [`code-review-and-quality`](https://skills.sh/addyosmani/agent-skills/code-review-and-quality) | 약 19.5K | correctness, readability, architecture, security, performance를 함께 본다. |
| 과잉 구현 검토 | 기존 `ponytail-review` | 기설치 | 종합 검토와 달리 삭제·단순화 가능성에만 집중한다. |

두 Skill 모두 frozen criteria 밖의 요구사항을 만들 수 없다. `code-review-and-quality`의 Runlayer 경고는 실행 코드가 아닌 광범위한 검토 지침에서 발생한 것으로 확인했으며 Reviewer를 read-only로 제한한다.

### Tester

| Capability | Skill | 조사 시 설치 수 | 선택 이유 |
| --- | --- | ---: | --- |
| 테스트 계층 선택 | [`qa-testing-strategy`](https://skills.sh/vasilyu1983/ai-agents-public/qa-testing-strategy) | 약 423 | 위험에 맞는 최소 테스트 계층을 고른다. |
| 브라우저 E2E | 기존 `playwright` | 기설치 | 실행 중인 제품의 black-box 표면을 검증한다. |
| Python 테스트 | [`pytest-skill`](https://skills.sh/lambdatest/agent-skills/pytest-skill) | 약 213 | Python 작업에서만 조건부 사용한다. |
| API 계약 | [`api-contract-testing`](https://skills.sh/aj-geddes/useful-ai-prompts/api-contract-testing) | 약 797 | 서비스 간 계약이 있을 때만 사용한다. |

`test-driven-development`와 `verification-before-completion`은 MyLoop의 Development/Test contract와 deterministic Gate가 이미 담당하므로 설치하지 않았다.

### Security Analyst

| Capability | Skill | 조사 시 설치 수 | 선택 이유 |
| --- | --- | ---: | --- |
| 웹 AppSec | [`owasp-top-10`](https://skills.sh/nickcrew/claude-ctx-plugin/owasp-top-10) | 약 673 | 승인된 웹 보안 범위에서만 별도 source-aware 검토로 사용한다. |
| 바이너리 분석 | 기존 `ghidra-cli-analysis` | 기설치 | 바이너리 작업에서만 사용한다. |

`owasp-top-10`의 Runlayer 경고는 취약 코드 예시가 포함된 보안 교육 자료 특성에서 발생한 것으로 확인했다.

### Documentation Researcher

새 Skill을 설치하지 않는다.

- OpenAI/Codex: 기존 `openai-docs`
- 일반 기술 조사: 기존 `exa-web-search-free`

### Ops Worker

범용 DevOps Skill을 설치하지 않는다.

- Cloudflare 작업: 기존 `deploy-sites-to-cloudflare`
- 다른 플랫폼: 플랫폼이 확정된 뒤 좁은 전용 Skill을 별도 승인한다.

`devops-engineer`는 범위가 넓고 Runlayer에서 high-risk fail을 받아 제거했다. 대체 후보 `ci-cd-and-automation`도 모든 gate 강제와 raw CI 로그 재주입 지시가 MyLoop의 frozen criteria 및 입력 격리와 충돌해 설치하지 않았다.

## 번들 스크립트 정책

| Skill | 정책 | 이유 |
| --- | --- | --- |
| `architecture-diagrams` | 실행 금지 | 설치본의 보조 검증 스크립트는 핵심 diagram workflow에 필요하지 않다. |
| `api-contract-testing` | 실행 금지 | 설치본의 scaffold 스크립트는 미완성 placeholder다. |
| `systematic-debugging` | 사전 승인 | 테스트 실행 범위를 사용자가 검토한 뒤에만 사용한다. |

## 설치 결과

- 프로젝트 범위 Skill: 13개
- 설치 위치: `.agents/skills/`
- 출처와 content hash: `skills-lock.json`
- 역할 binding: `.myloop/skills/bindings.yaml`
- capability catalog: `.myloop/skills/catalog.yaml`
