import { afterEach, describe, expect, it, vi } from "vitest";

import { adminSession } from "./session";

/** 공용 UI 1.9.0이 시험용 비밀(`s` 32자)로 2026-12-23 09:00 UTC에 발급한 값. */
const PREVIOUS_COOKIE = [
  "eyJhdWQiOiJrb3ItdHJhdmVsLWZvcmVzdC1hZG1pbi11aSIsImV4cCI6MTc5ODA0NTIwMCwiZnAiOiI3UUZGazNNNkFUb1J5TWc0V1VZX2pnendrNkYtZzVkbEhrSlhSbDRWZU1VIiwiaWF0IjoxNzk4MDE2NDAwLCJzaWQiOiI1SEptcG5zQnhDdXRScEllUDFNbk9GX2Z6OVNRQnltOEV0eDRRSzhuYTNBIiwic3ViIjoiYWRtaW4iLCJ2IjoxfQ",
  "fG-usUrhMcSmTux_ALhaallP2WDwgeZIY5d9kkzqHes",
].join(".");

afterEach(() => {
  vi.unstubAllEnvs();
  vi.useRealTimers();
});

describe("관리 UI 세션", () => {
  it("서명된 현재 사용자 세션만 승인한다", async () => {
    vi.stubEnv("FOREST_UI_USER", "operator");
    vi.stubEnv("FOREST_UI_SESSION_SECRET", "x".repeat(32));
    const value = await adminSession().issue("operator");
    expect(await adminSession().verify(value)).toMatchObject({ status: "valid", subject: "operator" });
    expect((await adminSession().verify(`${value}tampered`)).status).toBe("invalid");
    vi.stubEnv("FOREST_UI_USER", "other");
    expect((await adminSession().verify(value)).status).toBe("invalid");
  });
  it("이전 버전이 발급한 쿠키를 그대로 받는다", async () => {
    vi.useFakeTimers({ now: new Date("2026-12-23T10:00:00Z") });
    vi.stubEnv("FOREST_UI_USER", "admin");
    vi.stubEnv("FOREST_UI_SESSION_SECRET", "s".repeat(32));
    // 세션은 처음 만들 때의 시계를 계속 쓴다. 고정한 시각을 보게 새로 불러온다.
    vi.resetModules();
    const { adminSession: freshSession } = await import("./session");
    expect((await freshSession().verify(PREVIOUS_COOKIE)).status).toBe("valid");
    vi.setSystemTime(new Date("2026-12-23T17:00:01Z"));
    expect((await freshSession().verify(PREVIOUS_COOKIE)).status).not.toBe("valid");
  });
  it("운영에서 짧은 세션 비밀은 설정 오류로 처리한다", async () => {
    vi.stubEnv("NODE_ENV", "production");
    vi.stubEnv("FOREST_UI_SESSION_SECRET", "short");
    expect((await adminSession().verify(undefined)).status).toBe("misconfigured");
  });
});
