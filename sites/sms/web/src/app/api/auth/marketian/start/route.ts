import { NextResponse, type NextRequest } from "next/server";
import { safeNextPath } from "@/features/auth/google";
import { MARKETIAN_CALLBACK_PATH, MARKETIAN_COOKIE, marketianAuthRequest, marketianProvider } from "@/features/auth/marketian";

export const dynamic = "force-dynamic";

/** Sends the browser to the Marketian account, remembering state and the PKCE verifier in a short-lived cookie. */
export async function GET(req: NextRequest) {
  const origin = process.env.APP_URL ?? req.nextUrl.origin;
  const provider = await marketianProvider();
  if (!provider) return NextResponse.redirect(new URL("/login", origin), 303);

  const { url, state, verifier } = marketianAuthRequest(provider);
  const res = NextResponse.redirect(url, 303);
  res.cookies.set(MARKETIAN_COOKIE, JSON.stringify({ state, verifier, next: safeNextPath(req.nextUrl.searchParams.get("next")) }), {
    httpOnly: true,
    secure: process.env.NODE_ENV === "production",
    sameSite: "lax",
    path: MARKETIAN_CALLBACK_PATH,
    maxAge: 600,
  });
  return res;
}
