## 2026-12-23 — 갱신이 멈춘 데이터셋 경보

- 데이터셋이 45일 넘게 갱신되지 않으면 알리는 `KorTravelForestSourceStale`과, 그 나이를 읽지 못할 때 알리는 `KorTravelForestSourceStateUnknown`을 더했다. 둘 다 주의 등급이다.
- promtool 시험으로 45일 경계, 한 시간 지속, 다른 job 제외, 회복, 백엔드가 멈춘 때의 제외를 확인했다. 기준값과 지속 시간, job 이름을 바꾸면 시험이 실패한다.
- 다음: Manager가 이 규칙을 복사하고 forest의 지표를 수집해야 실제로 알린다.
