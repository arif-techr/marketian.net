import { timingSafeEqual } from "node:crypto";
import { cookies } from "next/headers";
import { NextResponse, type NextRequest } from "next/server";
import { safeNextPath } from "@/features/auth/google";
import { MARKETIAN_CALLBACK_PATH, MARKETIAN_COOKIE, MARKETIAN_ERRORS, marketianErrorReason } from "@/features/auth/marketian";
import { startLaravelSession } from "@/lib/auth/session";
import { laravel } from "@/lib/laravel-api";
import type { LaravelIssuedSession } from "@/lib/laravel/session";

export const dynamic = "force-dynamic";

function sameState(a: string, b: string) {
  const x = Buffer.from(a);
  const y = Buffer.from(b);
  return x.length === y.length && timingSafeEqual(x, y);
}

function readCookie(value: string | undefined): { state?: unknown; verifier?: unknown; next?: unknown } {
  try {
    return value ? JSON.parse(value) : {};
  } catch {
    return {};
  }
}

/**
 * The Marketian account returns here (the same path on every Marketian product, so accounts'
 * `register_product` needs nothing special for SMS). Checks state, has the API exchange the code,
 * then starts the session.
 */
export async function GET(req: NextRequest) {
  const origin = process.env.APP_URL ?? req.nextUrl.origin;
  const back = (reason: keyof typeof MARKETIAN_ERRORS) => NextResponse.redirect(new URL(`/login?marketian=${reason}`, origin), 303);
  const params = req.nextUrl.searchParams;
  const jar = await cookies();
  const saved = readCookie(jar.get(MARKETIAN_COOKIE)?.value);
  jar.delete({ name: MARKETIAN_COOKIE, path: MARKETIAN_CALLBACK_PATH });

  if (params.get("error")) return back("cancelled");
  const code = params.get("code");
  const state = params.get("state");
  if (!code || !state || typeof saved.state !== "string" || typeof saved.verifier !== "string" || !sameState(saved.state, state)) return back("expired");

  let destination: string;
  try {
    const { data } = await laravel.post<LaravelIssuedSession & { created: boolean }>("auth/marketian", { code, codeVerifier: saved.verifier }, { auth: false });
    await startLaravelSession(data);
    destination = data.created ? "/dashboard?welcome=1" : (safeNextPath(saved.next) ?? "/dashboard");
  } catch (err) {
    return back(marketianErrorReason(err));
  }
  return NextResponse.redirect(new URL(destination, origin), 303);
}
