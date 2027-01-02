## 2027-01-02 — 공개 지도에 새 자료와 국립공원을 보임

- 공개 API의 응답 형식을 먼저 정했다. 상세에 `sections`, `controls`, `park`, `trails`, `lines`, `location_source`를 더했다. 예시는 `docs/design/2027-01-02-public-new-data-examples.json`에 있고 시험이 모델과 맞는지 본다.
- 공개 지도 화면에 종류 단추의 새 묶음, 상세의 새 칸, 통제 공지와 이력, 국립공원과 탐방로를 오가는 길을 넣었다. 새로 생긴 길은 [뒤로 가기 표](../design/back-navigation.md)의 FO-35부터 FO-41까지다.
- 공개 목록에 국립공원과 새 장소를 넣었다. 수가 많은 경관자원, 조망점, 봉우리, 숲길 시설은 확대해야 나온다. 내부 내보내기의 결과는 그대로다.
- 좌표가 없는 정원, 유아숲체험원, 명품숲은 VWorld 주소 좌표로 찾는다. 정확히 맞은 것만 지도에 올리고 나머지는 이유를 저장한다([규칙](../architecture/added-sources.md#주소로-위치-찾기)). 스키마는 `0007_address_positions`다.
