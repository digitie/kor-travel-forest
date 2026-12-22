import { connection } from "next/server";

import { OpsConsole } from "@/components/ops-console";
import { opsLiveUrl } from "@/lib/ops-admin";

export default async function OpsPage({ searchParams }: {
  searchParams: Promise<{ view?: string; id?: string }>;
}) {
  await connection();
  const { view, id } = await searchParams;
  return <OpsConsole view={typeof view === "string" ? view : "overview"} id={typeof id === "string" ? id : ""} liveUrl={opsLiveUrl()} />;
}
