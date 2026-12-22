// SPDX-License-Identifier: GPL-3.0-or-later
"use client";

import { AdminLoginPage } from "@kor-travel/ui/login-form";

/** 인증 정책은 앱의 BFF에 두고 제출·오류 처리·성공 후 이동은 공용 화면에 맡긴다. */
export function LoginForm({ nextPath }: { nextPath: string }) {
  return (
    <AdminLoginPage
      surfaceClassName="map-common-surface"
      brand="kor-travel-forest admin"
      defaultUsername="admin"
      nextPath={nextPath}
      timeoutMs={15_000}
      testId="forest-common-login"
    />
  );
}
