# ADR-0003: Plugin-native 배포와 bundled runtime

## 상태

Accepted

## 배경

ADR-0002는 MyLoop를 사용자 전역 CLI와 Root Skill 심볼릭 링크로 배포했다.
이 구조는 사용자가 구현 저장소를 clone하고 Python tool을 설치하며 고정된
로컬 경로를 유지해야 한다. Codex에서만 사용하는 제품인데도 Codex Plugin
설치와 별도의 수명주기를 요구했다.

Codex Plugin은 Skill과 bundled stdio MCP server를 함께 배포할 수 있고,
Plugin MCP 설정의 relative `cwd`는 설치된 Plugin root를 기준으로
해석된다. 따라서 Harness runtime과 workspace template을 Plugin에 포함하면
별도 clone이나 user-global CLI가 필요 없다.

## 결정

- 운영 설치 단위는 `myloop@myloop` Plugin 하나다.
- Plugin은 OP Skill, 사용자용 Init/Goal Skill, 모든 MyLoop 역할 Skill,
  `.mcp.json`, dependency-free Python stdio MCP bridge, Harness runtime과
  workspace template을 함께 포함한다. Developer 필수 `ponytail`은
  workspace template의 project Skill로 함께 배포한다.
- Plugin MCP server는 focused init, upgrade, validation tools와 전체 Harness
  command vocabulary를 위한 advanced tool을 제공한다.
- 기존 Python CLI는 Plugin MCP server, project Hook, 개발·테스트가 공유하는
  내부 엔진으로 유지하지만 user-global executable로 설치하지 않는다.
- workspace init과 upgrade는 Plugin에 포함된 immutable payload를 template
  root로 사용한다.
- payload는 `scripts/sync-plugin-payload`로 canonical repository source에서
  생성하고 source parity test로 drift를 차단한다.
- Plugin update는 공식 Marketplace upgrade와 Plugin reinstall로
  명시적으로 수행한다. Codex 시작 시 automatic update는 요구하지 않는다.
- 기존 workspace projection과 `.myloop` state contract는 유지한다.

## 결과

사용자는 다음 두 명령만으로 MyLoop를 설치할 수 있다.

```bash
codex plugin marketplace add dyllisLev/myloop --ref master
codex plugin add myloop@myloop
```

구현 저장소 clone, `uv tool install`, `~/.local/bin/myloop`,
`~/.agents/skills/myloop` symlink가 제거된다. Plugin package가 커지고
repository source와 generated payload가 중복되므로 release 전 payload sync와
parity test가 필수다. 현재 macOS 배포 계약은 Python 3.11+ executable을
요구하지만 외부 Python package dependency는 요구하지 않는다.
