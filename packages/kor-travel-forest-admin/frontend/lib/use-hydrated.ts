import { useSyncExternalStore } from "react";

// 서버와 첫 hydration 렌더는 같은 값을 쓰고, 이벤트가 연결된 뒤 클라이언트 값을 읽는다.
const subscribe = () => () => undefined;

export function useHydrated() {
  return useSyncExternalStore(subscribe, () => true, () => false);
}
