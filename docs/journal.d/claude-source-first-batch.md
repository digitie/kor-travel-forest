## 2027-01-02 — 숲·산 보강 자료 첫 묶음

- 제공기관 자료 27건을 데이터셋 23종으로 더했다. 14종은 이미 있는 장소에 붙이고 9종은 새 장소다. 목록과 규칙은 [숲·산 보강 자료](architecture/added-sources.md)에 있다.
- 호출과 해석은 python-knps-api [#31](https://github.com/digitie/python-knps-api/pull/31)·[#33](https://github.com/digitie/python-knps-api/pull/33), python-krforest-api [#22](https://github.com/digitie/python-krforest-api/pull/22), python-krmount-api [#5](https://github.com/digitie/python-krmount-api/pull/5)에서 했다.
- 붙인 짝을 적는 표 `source_feature_supplements`(`0006`)를 더했다. 이름이 비슷하다고 붙이지 않고, 붙이지 못한 수를 실행 기록에 남긴다.
- 탐방로 통제만 날마다 받고 나머지는 한 달에 한 번 받는다. 일정은 모두 정지 상태이고 재시도 센서는 두지 않았다.
- 공개 파일과 API 표본을 시험 DB에 넣어 23종 가운데 20종의 저장과 짝을 확인했다. 붙은 수와 못 붙은 수는 위 문서의 `확인한 값`에 있다.
- 운영에 배포된 `0005_public_api_keys`를 배포 기록에 적었다.
- 100대 명산 봉우리는 같은 봉우리가 여러 번호로 온다. 모두 저장하고 대표를 `duplicate_of`로 가리킨다. 덜 온 쪽은 그 쪽만 다시 부른다.
- 둘레길 구간(15158968)은 승인 전이라 실제 응답을 확인하지 못했다.
- 지도 화면 시험의 오래된 불안정도 고쳤다. 상세를 불러오는 동안의 닫기 단추를 재다가 상세로 바뀌면 단추가 사라져 실패했다. 상세가 다 뜬 뒤에 재고, 확대 시험은 지도가 멈춘 값만 쓴다.
- 다음: 승인 난 자료부터 한 번씩 받아 붙인 수를 확인하고 일정을 켠다.
