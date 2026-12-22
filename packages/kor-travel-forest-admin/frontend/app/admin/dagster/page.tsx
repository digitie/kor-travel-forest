import { redirect } from "next/navigation";

export default function DagsterPage() {
  redirect("/ops?view=dagster");
}
