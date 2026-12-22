## 2026-12-14 — 공식 여객터미널 수집 복구

- 공공데이터포털 15148558에서 JSON-LD의 distribution이 비어 첨부 파일이 있어도 SchemaError가 남았다.
- python-vadahub-api #22 병합본 f4dbb0e7로 고정했다. 해당 데이터셋의 공식 다운로드 버튼과 파일 식별자가 검증되는 경우만 대체 경로를 허용한다.
- 실패한 원천만 재확인하고 같은 CSV면 원래 보관 시각을 유지하면서 오류를 해제하는 회귀 시험을 추가했다. uv 0.11.21로 잠금 파일을 재생성했다.
- 다음: API와 코드 서버 교체 뒤 vadahub_reference_collection_job의 성공과 official_terminals의 last_attempt_at 갱신, last_error 해제 및 행 수를 확인한다. DB 변경은 없다.
