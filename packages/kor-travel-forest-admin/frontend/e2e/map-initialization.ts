import type { Page } from "@playwright/test";

export async function disableWebGL(page: Page) {
  await page.addInitScript(() => {
    const original = HTMLCanvasElement.prototype.getContext;
    Object.defineProperty(HTMLCanvasElement.prototype, "getContext", { value: function (contextId: string, ...args: unknown[]) {
      return contextId === "webgl" || contextId === "webgl2" ? null : Reflect.apply(original, this, [contextId, ...args]);
    } });
  });
}
