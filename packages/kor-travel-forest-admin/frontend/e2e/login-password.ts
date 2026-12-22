import { test } from "@playwright/test";

export const loginPassword = process.env.E2E_FOREST_UI_PASSWORD;

/** 로컬에서는 암호가 없으면 건너뛴다. CI에서 건너뛰면 아무것도 확인하지 않고 통과하므로 실패로 만든다. */
export function requireLoginPassword() {
  if (loginPassword) return;
  if (process.env.CI) throw new Error("CI에 E2E_FOREST_UI_PASSWORD가 없습니다.");
  test.skip(true, "E2E_FOREST_UI_PASSWORD가 필요합니다.");
}
