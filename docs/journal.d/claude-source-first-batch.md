## 2027-01-02 — 숲·산 보강 자료 첫 묶음

- 제공기관 자료 27건을 데이터셋 23종으로 더했다. 14종은 이미 있는 장소에 붙이고 9종은 새 장소다. 목록과 규칙은 [숲·산 보강 자료](architecture/added-sources.md)에 있다.
- 호출과 해석은 python-knps-api [#31](https://github.com/digitie/python-knps-api/pull/31)·[#33](https://github.com/digitie/python-knps-api/pull/33)·[#35](https://github.com/digitie/python-knps-api/pull/35), python-krforest-api [#22](https://github.com/digitie/python-krforest-api/pull/22)·[#23](https://github.com/digitie/python-krforest-api/pull/23), python-krmount-api [#5](https://github.com/digitie/python-krmount-api/pull/5)에서 했다.
- 붙인 짝을 적는 표 `source_feature_supplements`(`0006`)를 더했다. 이름이 비슷하다고 붙이지 않고, 붙이지 못한 수를 실행 기록에 남긴다.
- 탐방로 통제만 날마다 받고 나머지는 한 달에 한 번 받는다. 일정은 모두 정지 상태이고 재시도 센서는 두지 않았다.
- 공개 파일과 API 표본을 시험 DB에 넣어 23종 가운데 20종의 저장과 짝을 확인했다. 공개 파일로 셀 수 있는 수는 위 문서의 `확인한 값`에 있다.
- 운영에 배포된 `0005_public_api_keys`를 배포 기록에 적었다.
- 100대 명산 봉우리는 같은 봉우리가 여러 번호로 온다. 모두 저장하고 대표를 `duplicate_of`로 가리킨다. 덜 온 쪽은 그 쪽만 다시 부른다.
- 리뷰에서 나온 것을 고쳤다. 괄호가 다른 산과 시군구가 다른 산을 붙이지 않는다. 탐방로를 찾지 못한 통제도 국립공원에 나온다. 개수와 요금의 0을 지킨다. 같은 이름이 늘어도 먼저 있던
  곳의 번호가 바뀌지 않는다. 짝이 크게 줄면 거절하거나 이전 짝임을 적어 남긴다. 탐방로 통제만은 막지 않고 저장한 뒤 경보로 알린다. 원천이 번호를 겹쳐 써도 수집이 멈추지 않는다.
- 숲길 시설은 07:10에 시작해 한 시간씩 나눠 받는다. 그 사이에 산사태 예보가 돈다.
- 한 번도 받지 않은 자료를 오래된 자료와 따로 센다(배포 뒤 확인, 관리 첫 화면).
- 둘레길 구간(15158968)은 승인 전이라 실제 응답을 확인하지 못했다.
- 지도 화면 시험의 오래된 불안정도 고쳤다. 상세를 불러오는 동안의 닫기 단추를 재다가 상세로 바뀌면 단추가 사라져 실패했다. 상세가 다 뜬 뒤에 재고, 확대 시험은 지도가 멈춘 값만 쓴다.
- 다음: 승인 난 자료부터 한 번씩 받아 붙인 수를 확인하고 일정을 켠다.
- 2027-01-02: 66c3590을 배포했다. `0006_source_feature_supplements`를 배포 기록에 적었다.
