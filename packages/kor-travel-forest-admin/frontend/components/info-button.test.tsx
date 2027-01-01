// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { BackDismissRoot } from "@kor-travel/ui/back-dismiss";
import { afterEach, expect, it } from "vitest";

import { InfoButton } from "./info-button";

if (typeof ResizeObserver === "undefined") {
  globalThis.ResizeObserver = class {
    observe() {}
    unobserve() {}
    disconnect() {}
  };
}

afterEach(cleanup);

it("뒤로 가기는 화면을 옮기지 않고 안내만 닫는다", async () => {
  const path = location.pathname;
  render(<><BackDismissRoot /><InfoButton label="수집 주기">설명</InfoButton></>);
  fireEvent.click(screen.getByRole("button", { name: "수집 주기 안내" }));
  expect(await screen.findByText("설명")).toBeTruthy();
  await waitFor(() => expect(history.state?.ktBack?.above).toBe(1));
  history.back();
  await waitFor(() => expect(screen.queryByText("설명")).toBeNull());
  expect(location.pathname).toBe(path);
  expect(history.state?.ktBack?.above).toBe(0);
});
