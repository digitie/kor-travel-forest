import type { Metadata } from "next";

import { PAGE_HEADINGS } from "@/components/admin-nav";
import { PageHeader } from "@/components/admin-shell";
import { SettingsClient } from "../settings-client";

export const metadata: Metadata = { title: "로그인·관리자 감사" };

export default function SettingsPage() {
  return (
    <>
      <PageHeader {...PAGE_HEADINGS["/settings/audit"]} />
      <SettingsClient view="audit" />
    </>
  );
}
