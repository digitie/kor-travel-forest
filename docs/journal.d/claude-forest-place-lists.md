## 2026-12-23 — PinVi가 추천 명단을 통째로 읽는 조회

- `GET /v1/service/exports/places/lists/{list_id}`를 만들었다. 명단 하나와 거기 든 숲·산 장소를 원래 순서대로 준다. 같은 명단의 나머지 장소는 Map에 있어, 명단 번호와 항목 번호, 순서를 Map과 같게 적었다.
- `0004_place_list_ids`가 그 번호의 열을 더한다. 배포한 뒤 `python -m app.deploy.place_extras --apply`를 한 번 더 실행해야 조회가 열린다. 그 전에는 503이다.
- 배포한 `0003_place_extras`를 배포 기록에 적었다.
- Map에서 숲·산을 지우기 직전에 볼 점검표를 [이관 계획](plans/forest-data-migration.md#이관-실행-계획)에 적었다.
- 다음: PinVi의 추천 여행 가져오기가 이 조회를 함께 읽게 한다.
