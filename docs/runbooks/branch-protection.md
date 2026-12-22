# main 병합 규칙

`main`에는 GitHub ruleset `main-required-checks`가 켜져 있다. 아래 검사가 모두 성공해야 병합된다. 관리자도 건너뛸 수 없다.

## 필수 검사

| 검사 이름 | workflow | 막는 것 |
|---|---|---|
| `changes` | `ci.yml` | 이미 배포한 migration 파일을 고침. 백엔드 시험을 돌릴지도 여기서 정한다 |
| `backend` | `ci.yml` | 백엔드 시험 실패, 일부 시험 누락 |
| `gateway-probe` | `ci.yml` | 바깥에 열면 안 되는 경로가 열림, gateway 설정 오류 |
| `forest-admin` | `ci.yml` | 관리 화면의 형식·단위 시험·빌드 실패. 공용 프런트엔드 정책(`common-policy`)이 실패해도 막힌다 |
| `dependencies` | `common-adoption.yml` | common과 다른 버전이나 고친 복사본 |
| `migrations / migration-contract` | `common-adoption.yml` | migration 규칙 위반 |
| `docs / documentation-policy` | `common-adoption.yml` | 문서 규칙 위반, 문서에 남은 비밀값 |

`forest-web`과 `isolated-e2e`도 필수로 쓸 수 있게 만들었다. ruleset에는 아직 없다. `forest-web`은 공개 지도의 형식·단위 시험과, 배포하는 이미지를 열어 보는
화면 시험이다. `isolated-e2e`는 관리 화면 시험(`isolated-e2e (1/2)`, `(2/2)`)과 실제 이미지 확인(`admin-image`)의 집계다.
어느 경로가 바뀌면 도는지는 `scripts/ci/backend_ci.py`의 `E2E_PATTERNS`가 정한다.

## 지킬 것

- **이름을 바꾸지 않는다.** ruleset은 이름으로 찾는다. 작업 이름, 재사용 workflow에 넘기는 `name`을 바꾸면 옛 이름의 검사를 끝없이 기다려 모든 PR이 막힌다.
  꼭 바꿔야 하면 ruleset을 먼저 고친다.
- **PR에서 workflow를 경로로 거르지 않는다.** `paths`에 걸리지 않은 PR에는 검사가 생기지 않아 역시 막힌다. 대신 판정 작업이 바뀐 경로를 보고, 집계 작업이
  늘 결과를 낸다. `backend`와 `isolated-e2e`가 이 방식이다.
- **필수 검사가 건너뛰어지게 두지 않는다.** GitHub는 건너뛴 작업을 성공으로 친다. 앞 작업(`needs`)이 있는 필수 검사는 `if: always()`로 늘 돌고, 앞 작업의
  결과를 스스로 확인한다.
- **나눠 도는 작업은 집계만 필수로 둔다.** `backend-tests (1/4)`나 `isolated-e2e (1/2)`는 건너뛸 때가 있고 개수도 바뀐다. 집계는 판정이 실패하거나 하나라도
  성공하지 못하면 실패한다.
- **실패를 삼키지 않는다.** 필수 검사의 workflow에는 `continue-on-error`, 명령의 `||`, `bash`가 아닌 `shell`을 쓰지 않는다. CI에서 로그인 암호가
  없거나 `test.only`가 남아 있으면 관리 화면 시험은 실패한다.

`backend/tests/test_required_checks.py`가 이름, 작업과 단계의 조건, 집계의 판정, `ci.yml`과 관리 화면 시험의 주요 명령을 확인한다. `package.json`의 명령과
Playwright 설정까지 보지는 않는다. common의 재사용 workflow 안은 common이 맡는다. common의 `gate`로 옮기면 `gate`가 모든 작업을 기다리는지와 경로 필터는
common의 `policy`가 맡고, 단계의 명령과 조건은 이 시험이 계속 맡는다. 필수 검사를 더하거나 빼면 ruleset, 이 표, 이 시험을 함께 고친다.

## 병합 순서

1. 기능 브랜치에서 draft PR을 연다. `main`에 직접 push하지 않는다. 급한 수정도 같다.
2. 필수가 아닌 검사도 모두 통과했는지 본다. 자동으로 막지는 않는다.
3. 리뷰의 `P0`와 `P1`을 모두 고친 뒤 병합한다.

## 확인

```bash
gh pr checks <PR 번호> --repo digitie/kor-travel-forest
gh api repos/digitie/kor-travel-forest/rulesets --jq '.[] | [.id, .name, .enforcement] | @tsv'
gh api repos/digitie/kor-travel-forest/rulesets/<id> --jq '.rules[].parameters.required_status_checks[].context'
```
