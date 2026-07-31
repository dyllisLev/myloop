# ADR-0002: Codex 데스크톱 사용자 전역 배포와 프로젝트 투영

## 상태

Superseded by [ADR-0003](0003-plugin-native-distribution.md)

## 배경

MyLoop 구현 소스는 Git 저장소에 있지만 제품은 이 저장소만을 위한
프로젝트 도구가 아니다. 사용자는 macOS Codex 데스크톱 앱의 어느
프로젝트에서도 `$myloop`로 하네스를 시작할 수 있어야 한다.

동시에 Hook, Custom Agent, Policy와 실행 상태를 모두 사용자 전역으로
강제하면 MyLoop를 선택하지 않은 Codex 작업에도 권한과 lifecycle 규칙이
적용될 수 있다.

## 결정

- 이 저장소는 MyLoop 하네스의 구현·검증·릴리스 소스다.
- 기본 배포·적용 대상은 macOS Codex 데스크톱 앱의 사용자 전역 환경이다.
- 사용자 전역 배포물은 `~/.local/bin/myloop` CLI와
  `~/.agents/skills/myloop/SKILL.md` Root Skill이다.
- Root Skill은 어느 저장소에서든 `$myloop` 진입점을 제공한다.
- `myloop init`과 `myloop upgrade`는 선택된 작업 저장소에 Custom Agent,
  Hook, Policy, 역할 Skill과 상태 저장소를 투영한다.
- 프로젝트 투영은 전역 배포의 대체물이 아니다. Codex 데스크톱 번들
  바이너리가 프로젝트 밖에서 Root Skill을 발견해야 배포가 완료된다.
- 프로젝트별 Hook과 Custom Agent는 사용자 전역 Codex 설정에 강제로
  병합하지 않는다.

## 검증

배포 검증은 현재 shell의 `PATH`만 검사하지 않는다.

1. 사용자 전역 `myloop` 실행 파일이 현재 구현을 가리키는지 확인한다.
2. `/Applications/Codex.app/Contents/Resources/codex debug prompt-input`을
   프로젝트 밖에서 실행한다.
3. model-visible `Available skills`에 `myloop`와 사용자 전역 Skill
   location이 포함되는지 확인한다.
4. wheel을 깨끗한 환경에 설치하고 새 Git 저장소에서 `init`과
   `validate-static`을 실행한다.

## 결과

긍정적 결과는 사용자가 저장소마다 Root Skill을 수동 복사하지 않고 Codex
데스크톱 전체에서 MyLoop를 시작할 수 있다는 점이다. 프로젝트별 권한과
Hook은 선택한 저장소에만 적용되어 비 MyLoop 작업의 동작을 바꾸지 않는다.

심볼릭 링크 방식의 전역 Skill은 구현 저장소 이동·삭제에 영향을 받는다.
운영자는 저장소 경로를 바꾸기 전에 링크를 갱신하거나 관리된 복사 방식으로
전환해야 한다.
