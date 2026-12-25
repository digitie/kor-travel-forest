"use client";

import { createAppErrorPanel } from "@kor-travel/ui/app-error-panel";
import { Button } from "@kor-travel/ui/button";
import { createErrorRecovery, useErrorRecovery } from "@kor-travel/ui/error-recovery";

const recovery = createErrorRecovery({ storagePrefix: "kor-travel-forest-web:error-reload" });

/** 화면이 깨졌을 때의 안내. 호출 위치(stack)는 보이지 않는다. */
export const AppErrorPanel = createAppErrorPanel({
  Button,
  useRecovery(error, reset) {
    return { ...useErrorRecovery(error, reset, recovery), details: `${error.name}: ${error.message}` };
  },
});
