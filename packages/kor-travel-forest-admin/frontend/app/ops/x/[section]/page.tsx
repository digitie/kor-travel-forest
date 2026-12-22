import { notFound } from "next/navigation";

import { AddressRefresh } from "@/components/address-refresh";
import { CollectionStatus } from "@/components/collection-status";
import { OpsExtensionHeader } from "@/components/ops-navigation";

export default async function OpsExtension({ params }: { params: Promise<{ section: string }> }) {
  const { section } = await params;
  if (section !== "collections" && section !== "address-refresh") notFound();
  return <>
    <OpsExtensionHeader section={section} />
    {section === "collections" ? <CollectionStatus /> : <AddressRefresh />}
  </>;
}
