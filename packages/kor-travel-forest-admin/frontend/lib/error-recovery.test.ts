import { expect, it, vi } from "vitest";

import { errorRecovery } from "./error-recovery";

it("Forest의 경로별 표시를 저장할 수 없으면 자동 복구하지 않는다", () => {
  const storage = {
    getItem: () => null,
    setItem: vi.fn(() => { throw new Error("저장소 차단"); }),
    removeItem: vi.fn(),
  };
  expect(errorRecovery.claimErrorReloadAttempt("/ops", storage)).toBe(false);
  expect(storage.setItem).toHaveBeenCalledWith("kor-travel-forest:error-reload:/ops", "1");
});
