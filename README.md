# MyLoop

MyLoop는 Codex가 실행 기반을 담당하고, 로컬 하네스가 역할, workflow,
artifact, 격리, 고정 기준과 결정적 gate를 관리하는 개발 루프다. 별도
Agent platform, API server, UI, DB, queue 또는 별도 model runtime service를
만들지 않는다. 모델 선택은 Codex가 지원하는 Run별 override만 사용한다.

## 요구 환경

- Python 3.11+
- Codex CLI
- 실제 strict validation에는 Git 저장소와 호환되는 Codex subagent 설정
- runtime Python dependency 없음

## 설치와 초기화

현재 저장소에서 바로 실행:

```bash
scripts/myloop init
scripts/myloop validate-static
scripts/myloop doctor
```

editable command 설치:

```bash
python3 -m pip install -e .
myloop init
```

다른 target repository 초기화:

```bash
myloop --root /path/to/target init --template /path/to/myloop
```

기존 파일은 덮어쓰지 않는다. runtime 상태와 private 검증 데이터는
`.gitignore` 대상이다.

## 기본 사용

```bash
myloop init
myloop task create --request request.md
myloop task status --task-id task-id
myloop criteria freeze-review --task-id task-id
myloop next --task-id task-id
```

모든 명령은 leaf command 뒤에 `--json`을 붙여 machine-readable 출력을
낼 수 있다.

여러 Task에 걸친 장기 목적이 사용자가 명시한 경우에만 Goal을 만든다.
Task 연결도 명시적이며, Goal objective는 Task의 요구사항이나 Review/Test
권한으로 전달되지 않는다.

```bash
myloop goal create \
  --goal-id goal-release \
  --objective "릴리스 준비를 완료한다" \
  --token-budget 200000

myloop task create \
  --request request.md \
  --goal-id goal-release

myloop goal status
```

Skill set을 고정한 뒤 Run을 등록한다.

```bash
myloop skills resolve \
  --run-id run-designer-1 \
  --role designer \
  --domain architecture \
  --json

myloop run register \
  --task-id task-id \
  --run-id run-designer-1 \
  --role designer \
  --profile-version designer-v1 \
  --isolation-group-id design-1 \
  --resolved-skill-set-digest sha256:... \
  --json

myloop run launch-config \
  --run-id run-designer-1 \
  --json
```

Role tier 0이 기본값이다. 복잡도, 보안 위험, 이전 Run 실패처럼 Policy가
허용한 사유가 있을 때만 OP가 특정 하위 Agent를 상향한다.

```bash
myloop run register \
  --task-id task-id \
  --run-id run-developer-1 \
  --role developer \
  --profile-version developer-v1 \
  --isolation-group-id development-1 \
  --resolved-skill-set-digest sha256:... \
  --target-artifact-digest sha256:... \
  --model-tier 1 \
  --escalation-reason complexity \
  --json
```

OP 자체의 project 기본값은 `gpt-5.6-sol` / `high`다. 하위 Agent는 역할별
기본 모델을 사용하며, custom agent TOML에 모델을 하드코딩하지 않는다.

Codex에서는 다음처럼 시작한다.

```text
$myloop 이 요구사항을 역할 격리형 개발 루프로 진행해줘
```

OP는 먼저 doctor와 static validation을 실행한다. 두 결과에 blocker가 있으면
실제 Agent를 시작하지 않는다.

## 주요 명령

```text
myloop init
myloop doctor
myloop validate-static
myloop goal create|status|list|pause|resume|block|complete|record-usage
myloop task create|status|pause|resume|cancel|complete
myloop next
myloop criteria freeze-review|freeze-test
myloop run register|status|launch-config
myloop context build
myloop artifact validate|seal
myloop finding evaluate
myloop gate evaluate
myloop retry
myloop skills resolve
myloop adapter prepare-strict
myloop audit
```

`adapter prepare-strict`는 Reviewer/Tester 입력만 별도 private cwd에 staging하고
Codex CLI launch plan을 만든다. `--execute`는 doctor가 모두 통과할 때만
실행된다.

## 테스트

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -t . -v
PYTHONPATH=src python3 -m compileall -q src tests
scripts/myloop validate-static --json
```

fixture 수직 슬라이스는 외부 API나 Agent 실행 없이
Baseline→Design→Review→Development→Test→Complete를 검증한다.

## 문서

- [아키텍처](docs/architecture.md)
- [Agent 계층](docs/agent-hierarchy.md)
- [데이터 격리](docs/data-isolation.md)
- [범위 통제](docs/scope-control.md)
- [Artifact 계약](docs/artifact-contracts.md)
- [운영과 문제 해결](docs/operations.md)
- [dry-run 결과](docs/dry-run-results.md)
