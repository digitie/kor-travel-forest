import { defineConfig, devices } from "@playwright/test";

// `npm run image:up`으로 띄운 배포용 이미지를 연다. 공개 API와 지도 타일은 시험이 대신 답한다.
export default defineConfig({
  testDir: "./e2e",
  timeout: 45_000,
  forbidOnly: Boolean(process.env.CI),
  reporter: [["list"]],
  use: { ...devices["Desktop Chrome"], baseURL: "http://127.0.0.1:12408", trace: "retain-on-failure", locale: "ko-KR", launchOptions: { args: ["--use-angle=swiftshader", "--enable-unsafe-swiftshader"] } },
});
