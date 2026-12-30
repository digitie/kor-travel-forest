## 2026-12-30 — 숲 지도 상세 조작과 수집 품질 보고서

- 좁은 화면에서 숲 지도에서 장소를 바꾸면 이전 상세를 밀던 동작을 취소한다. 관리자 입력 칸은 글자 크기에 맞춰 높이를 늘리고, 운영 오류 목록의 실시간 연결과 재조회는 공용 훅에 맡긴다.
- 필드 채움률 보고서는 공용 형식으로 저장하고 수집 중단 판단과 시각 변환은 Forest에 둔다. CI 변경 경로와 시험 분할, 단일 플랫폼 이미지와 배포 전 실행 상태 검사에 공용 도구를 쓴다.
- [Common #371](https://github.com/digitie/kor-travel-common/pull/371)과 [#372](https://github.com/digitie/kor-travel-common/pull/372)를 통합한 Python 1.19.0과 UI·tokens·toast 1.18.0을 채택했다. 제작 커밋은 `87faca4454f0f3561c6d56c869acbaf27477e60c`이고 중앙 정책과 카탈로그는 [Common #376](https://github.com/digitie/kor-travel-common/pull/376)의 `27b878aba72911037e67d093e4f17a7f1b2ff7be`에 고정했다.
- WSL Ubuntu 26.04에서 `python3 -B ../common/tools/fragments.py --root . check`로 문서 조각을 검사했다(종료 코드 0).
- Ubuntu 26.04 WSL2 ext4에서 프론트엔드 단위 시험 444건과 의존성·타입·lint 검사를 통과했다. 공개 웹 48건, 관리자 77건으로 브라우저 125건이 통과했다. backend 변경 범위 176건이 통과했다.
