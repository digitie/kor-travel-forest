import { notFound } from "next/navigation";

import { CollectionStatus } from "@/components/collection-status";
import { OpsExtensionHeader } from "@/components/ops-navigation";

export default async function OpsExtension({ params }: { params: Promise<{ section: string }> }) {
  const { section } = await params;
  if (section !== "collections") notFound();
  return <>
    <OpsExtensionHeader section={section} />
    <CollectionStatus />
  </>;
}
