import { NextResponse, type NextRequest } from "next/server";
import { rendersWithheld } from "@/lib/calls-delivery/mode";
import { servePrepared } from "@/lib/calls-delivery/read";

export const config = {
  matcher: [
    "/earnings",
    "/earnings.rsc",
    "/earnings.segments/:path*",
    "/companies/:slug/calls/:path*",
    "/companies/:slug/calls.rsc",
    "/companies/:slug/calls.segments/:path*",
  ],
};

export function proxy(request: NextRequest) {
  // An ordinary build renders these pages itself; so does the worker's authenticated, loopback renderer.
  if (!rendersWithheld()) return NextResponse.next();
  return servePrepared(request);
}
