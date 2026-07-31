# Codex Plugin 배포와 명시적 업데이트

MyLoop의 유일한 운영 설치 단위는 저장소 Marketplace의
`myloop@myloop` Plugin이다. Plugin은 OP Skill, 사용자용 Init/Goal Skill,
모든 MyLoop 역할 Skill, dependency-free stdio MCP server, Harness runtime과
workspace template을 한 패키지로 제공한다. Developer의 필수 `ponytail`
Skill도 workspace template에 포함하므로 별도 전역 설치가 필요하지 않다.
사용자는 구현 저장소를 clone하거나 별도 CLI·Skill symlink를 설치하지
않는다.

## 최초 설치

Git 기반 Marketplace를 Codex에 등록하고 Plugin을 설치한다.

```bash
codex plugin marketplace add dyllisLev/myloop --ref master
codex plugin add myloop@myloop
```

`codex plugin list --json`에서 `myloop@myloop`의 설치 버전을 확인하고 새
Codex 작업을 시작한다. `$myloop`를 호출하면 Plugin Skill이 bundled MCP
tools를 사용한다.

```bash
codex plugin list --json
```

## 명시적 업데이트

Codex 시작 시 Marketplace Plugin을 자동으로 갱신하는 공식 기능은 없다.
사용자가 Marketplace snapshot을 갱신하고 Plugin을 다시 설치한다.

```bash
codex plugin marketplace upgrade myloop
codex plugin add myloop@myloop
```

업데이트 후 `codex plugin list --json`으로 버전을 확인하고 새 Codex 작업을
시작한다. Plugin 갱신은 기존 작업 저장소의 versioned projection을
자동으로 변경하지 않는다. 새 runtime으로 `myloop_upgrade` dry-run을
확인한 뒤 별도로 적용한다.

## Runtime 구조

```text
plugins/myloop/
├── .codex-plugin/plugin.json
├── .mcp.json
├── mcp_server.py
├── skills/
│   ├── myloop/SKILL.md
│   ├── myloop-init/SKILL.md
│   ├── myloop-goal/SKILL.md
│   ├── myloop-design/SKILL.md
│   ├── myloop-review/SKILL.md
│   ├── myloop-implement/SKILL.md
│   ├── myloop-test/SKILL.md
│   ├── myloop-artifacts/SKILL.md
│   └── myloop-scope-control/SKILL.md
└── payload/
    ├── src/myloop/
    ├── scripts/
    ├── .codex/
    ├── .agents/
    └── .myloop/
```

Codex는 `.mcp.json`의 relative `cwd`를 설치된 Plugin root로 해석하고
`python3 mcp_server.py`를 stdio MCP server로 시작한다. 서버는 shell을
사용하지 않고 bundled `scripts/myloop`를 현재 Python interpreter로
호출한다. 외부 Python package dependency는 없다.

Plugin은 다음 tool surface를 제공한다.

- `myloop_initialize`: 새 workspace binding과 resumable init
- `myloop_upgrade`: managed-file upgrade plan/apply
- `myloop_validate`: static/doctor preflight
- `myloop_goal`: 명시적인 persistent Goal lifecycle과 usage 관리
- `myloop_command`: 나머지 Harness command vocabulary

## Release 계약

- `pyproject.toml`, `src/myloop/__init__.py`,
  `plugins/myloop/.codex-plugin/plugin.json`은 같은 semantic version을
  사용한다.
- Plugin의 모든 `myloop*` Skill은 `.agents/skills/myloop*` canonical
  source와 동일해야 한다.
- `scripts/sync-plugin-payload`로 Plugin payload를 다시 생성하고
  `.generated.json` digest와 source parity test를 통과시킨다.
- MCP initialize, tool discovery, bundled command 실행을 자동 테스트한다.
- 배포 변경마다 Plugin version을 올린다. 같은 version의 cache를 덮어쓰는
  것을 release 전략으로 사용하지 않는다.
- `master`는 현재 개발 배포 채널이다. 안정 배포가 필요해지면 검증된
  release만 이동시키는 `stable` branch로 Marketplace ref를 전환한다.
