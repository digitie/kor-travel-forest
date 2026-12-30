## 2026-12-30 — 수집 주기 편집과 겹침 예측 개선 적용

- 수집 일정의 복원 상태를 다시 읽고, 편집 대상의 실행 기록으로 메모리 사용량을 예상한다.
- [Common #388](https://github.com/digitie/kor-travel-common/pull/388)의 Python 1.19.2 제작 커밋 `06c584f6d889920cc1ac115fda8741d6b702e321`과 [검사 기준](https://github.com/digitie/kor-travel-common/commit/9cc2902c0d8eb3f15f148e09b9aed5fdad452b30)을 적용한다. 화면 패키지는 1.18.1을 유지한다.
- DB 스키마와 기존 수집 주기는 변경하지 않는다.
