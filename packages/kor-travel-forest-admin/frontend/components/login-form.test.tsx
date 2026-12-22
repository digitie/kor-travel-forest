// @vitest-environment jsdom
// SPDX-License-Identifier: GPL-3.0-or-later
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { renderToString } from "react-dom/server";
import { afterEach, describe, expect, it, vi } from "vitest";

import { LoginForm } from "./login-form";

const LOGIN_CONTROL_SLOTS = ["login-username", "login-password", "login-submit"] as const;

function loginControlsDisabled(root: ParentNode): (boolean | undefined)[] {
  return LOGIN_CONTROL_SLOTS.map(
    (slot) => root.querySelector<HTMLInputElement | HTMLButtonElement>(`[data-slot="${slot}"]`)?.disabled,
  );
}

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

describe("LoginForm", () => {
  it("공용 로그인 화면에 서비스 테마와 내부 콘솔 안내를 한 번만 표시한다", () => {
    render(<LoginForm nextPath="/" />);
    const main = screen.getByRole("main");
    expect(main.hasAttribute("data-kt-surface")).toBe(true);
    expect(main.classList.contains("map-common-surface")).toBe(true);
    expect(main.contains(screen.getByTestId("forest-common-login"))).toBe(true);
    expect(screen.getByText("내부 전용 관리 콘솔")).toBeTruthy();
    expect(screen.getByText("kor-travel-forest admin · 내부 전용 콘솔")).toBeTruthy();
  });

  it("submit uses current form values instead of stale React state", async () => {
    const fetchMock = vi.fn(async () => new Response("{}", { status: 401 }));
    vi.stubGlobal("fetch", fetchMock);

    render(<LoginForm nextPath="/" />);

    const passwordInput = screen.getByLabelText("비밀번호") as HTMLInputElement;
    passwordInput.value = "typed-secret";

    const button = screen.getByRole("button", { name: "로그인" });
    const form = button.closest("form");
    expect(form).not.toBeNull();
    fireEvent.submit(form as HTMLFormElement);

    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1));
    const [url, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe("/api/auth/login");
    expect(JSON.parse(String(init.body))).toEqual({
      username: "admin",
      password: "typed-secret",
      next: "/",
    });
  });
});

it("네트워크 실패는 오류를 표시하고 비밀번호를 지워 다시 제출할 수 있다", async () => {
  vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new Error("private network detail")));
  render(<LoginForm nextPath="/" />);
  const input = screen.getByLabelText("비밀번호") as HTMLInputElement;
  input.value = "synthetic-input";
  fireEvent.submit(screen.getByRole("button", { name: "로그인" }).closest("form") as HTMLFormElement);
  await screen.findByText("로그인하지 못했습니다. 잠시 후 다시 시도해 주세요.");
  expect(input.value).toBe("");
  expect(screen.queryByText("private network detail")).toBeNull();
});

it("서버 HTML은 hydration 전 입력·제출을 막고 client mount 뒤에만 연다", () => {
  const serverHtml = document.createElement("div");
  serverHtml.innerHTML = renderToString(<LoginForm nextPath="/" />);
  expect(loginControlsDisabled(serverHtml)).toEqual([true, true, true]);

  const { container } = render(<LoginForm nextPath="/" />);
  expect(loginControlsDisabled(container)).toEqual([false, false, false]);
});
