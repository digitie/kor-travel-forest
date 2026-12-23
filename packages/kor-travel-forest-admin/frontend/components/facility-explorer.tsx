// SPDX-License-Identifier: GPL-3.0-or-later
// SPDX-FileCopyrightText: 2026 Youn-sok Choi (digitie)
"use client";

import { useState } from "react";
import { Field, FieldLabel } from "@/components/ui/field";
import { NativeSelect } from "@/components/ui/native-select";
import { NativeSelectOption } from "@/components/ui/native-select-option";
import { FACILITY_DATASETS, SOURCE_FEATURE_VIEWS } from "@/lib/source-features";
import { SourceFeatureExplorer } from "./source-feature-explorer";

/** 규모가 작은 시설 자료를 한 화면에서 골라 본다. 자료를 바꾸면 검색과 선택을 처음부터 시작한다. */
export function FacilityExplorer() {
  const [dataset, setDataset] = useState<(typeof FACILITY_DATASETS)[number]>(FACILITY_DATASETS[0]);
  return <div className="flex min-w-0 flex-col gap-4">
    <Field className="sm:max-w-64"><FieldLabel htmlFor="facility-dataset">시설 종류</FieldLabel>
      <NativeSelect id="facility-dataset" value={dataset} onChange={(event) => {
        const next = FACILITY_DATASETS.find((name) => name === event.target.value);
        if (next) setDataset(next);
      }}>
        {FACILITY_DATASETS.map((name) => <NativeSelectOption key={name} value={name}>{SOURCE_FEATURE_VIEWS[name].noun}</NativeSelectOption>)}
      </NativeSelect></Field>
    <SourceFeatureExplorer key={dataset} dataset={dataset} />
  </div>;
}
