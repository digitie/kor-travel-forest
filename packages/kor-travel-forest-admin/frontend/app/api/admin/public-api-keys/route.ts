import type { NextRequest } from "next/server";
import { relay } from "./relay";

export const GET = (request: NextRequest) => relay(request, "GET");
export const POST = (request: NextRequest) => relay(request, "POST");
