"use client";

import { OpsCollectionsScreen, type OpsCollectionsScreenProps, type OpsCollectionsView } from "@kor-travel/ui/ops-collections";

import { checkOpsAction, query, readOps, submitOpsAction } from "@/lib/ops-console-client";
import { COLLECTION_SCHEDULES } from "./admin-nav";

const list = COLLECTION_SCHEDULES.href;
const links = { list, load: `${list}/load`, detail: (schedule: string) => `${list}/${encodeURIComponent(schedule)}` };
// 바꿀 수 있는지는 서버가 수집마다 내려 준다.
const actions = { run: submitOpsAction, checkStatus: checkOpsAction };
const read: OpsCollectionsScreenProps["read"] = (signal, path, params = {}) => readOps(path.slice(1) + query(params), signal);

export function CollectionSchedules({ view }: { view: OpsCollectionsView }) {
  return <OpsCollectionsScreen view={view} links={links} read={read} actions={actions} />;
}
