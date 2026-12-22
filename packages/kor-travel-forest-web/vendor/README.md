# 저장소에 넣어 둔 패키지

npm에 없는 공용 패키지와, 고친 버전을 써야 하는 외부 패키지의 압축 파일이다. 설치할 때 네트워크로 받지 않고 이 파일을 쓴다.

| 파일 | 출처 |
|---|---|
| `kor-travel-ui`, `kor-travel-tokens`, `kor-travel-toast` | `kor-travel-common`의 release. [COMMON-RELEASE.md](COMMON-RELEASE.md) |
| `vworld-map-core`, `vworld-map-web` | [maplibre-vworld-react](https://github.com/digitie/maplibre-vworld-react)(MIT) |
| `radix-ui-react-focus-scope`, `lightningcss` | 원본에 수정 사항을 더한 것. `kor-travel-common`의 release에 함께 있다 |

- 버전과 해시의 정본은 [common-artifacts.json](../common-artifacts.json)이다. `npm run check:dependencies`가 파일, 원장, `package-lock.json`을 대조한다.
- 여기서 다시 묶지 않는다. common이 발행한 파일을 그대로 복사한다.
- 버전을 올릴 때는 [연동 경로](../../../../docs/integration-map.md#common-갱신)의 순서를 따른다.
