import { CollectionStatus } from "@/components/collection-status";
import { OpsExtensionHeader } from "@/components/ops-navigation";

export default function Page() {
  return <><OpsExtensionHeader section="collections" /><CollectionStatus /></>;
}
