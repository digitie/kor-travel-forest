import type { NextRequest } from "next/server";
import { relay, type KeyParams } from "../relay";

export const PATCH = (request: NextRequest, context: KeyParams) => relay(request, "PATCH", context);
export const DELETE = (request: NextRequest, context: KeyParams) => relay(request, "DELETE", context);
