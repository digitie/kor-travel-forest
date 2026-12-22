import type { Metadata } from "next";

import { PAGE_HEADINGS } from "@/components/admin-nav";
import { PageHeader } from "@/components/admin-shell";
import { SettingsClient } from "../settings-client";

export const metadata: Metadata = { title: "비밀번호·키" };

export default function SettingsPage() {
  return (
    <>
      <PageHeader {...PAGE_HEADINGS["/settings/credentials"]} />
      <SettingsClient view="credentials" />
    </>
  );
}
