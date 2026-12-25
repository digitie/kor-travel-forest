"use client";

import { AppErrorPanel } from "@/components/app-error-panel";

export default function ErrorPage({ error, reset }: { error: Error & { digest?: string }; reset: () => void }) {
  return <main className="h-dvh overflow-y-auto"><AppErrorPanel error={error} reset={reset} standalone /></main>;
}
