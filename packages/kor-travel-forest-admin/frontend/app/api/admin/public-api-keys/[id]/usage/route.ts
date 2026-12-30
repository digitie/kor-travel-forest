import type { NextRequest } from "next/server";
import { relay, type KeyParams } from "../../relay";

export const GET = (request: NextRequest, context: KeyParams) => relay(request, "GET", context, true);
