import { notFound } from "next/navigation";

import { CollectionSchedules } from "@/components/collection-schedules";
import { OpsExtensionHeader } from "@/components/ops-navigation";

/** 수집 일정(`/ops/x/schedules`), 부하(`…/load?schedule=`), 수집 하나(`…/<일정 이름>`). */
export default async function CollectionSchedulesPage({ params, searchParams }: {
  params: Promise<{ view?: string[] }>; searchParams: Promise<{ schedule?: string | string[] }>;
}) {
  const [{ view = [] }, { schedule }] = await Promise.all([params, searchParams]);
  if (view.length > 1) notFound();
  const [name] = view;
  return <>
    <OpsExtensionHeader section="schedules" />
    <CollectionSchedules view={!name ? { name: "list" }
      : name === "load" ? { name: "load", schedule: typeof schedule === "string" ? schedule : undefined }
        : { name: "detail", schedule: name }} />
  </>;
}
