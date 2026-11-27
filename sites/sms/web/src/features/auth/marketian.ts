import "server-only";
import { createHash, randomBytes } from "node:crypto";
import { isLaravelApiError, laravelData } from "@/lib/laravel-api";
import { laravelEnabled } from "@/lib/laravel/flags";
import { logger } from "@/lib/logger";

/**
 * Sign in with the Marketian account (accounts.marketian.net), the one login shared by every
 * Marketian product. Built like the Google sign-in: this server handles the browser redirects and
 * the state check; the API exchanges the code, so the client secret stays there. Without the
 * Marketian settings on the API, `marketianProvider` is null and the button is not shown.
 */
export const MARKETIAN_COOKIE = "sf_marketian";
/** The address the accounts command `register_product sms <panel url>` registers. */
export const MARKETIAN_CALLBACK_PATH = "/accounts/oidc/marketian/login/callback";

export interface MarketianProvider {
  clientId: string;
  authorizeUrl: string;
  redirectUri: string;
}

export async function marketianProvider(): Promise<MarketianProvider | null> {
  if (!laravelEnabled("auth")) return null;
  try {
    const { marketian } = await laravelData<{ marketian?: MarketianProvider | null }>("auth/providers", undefined, { auth: false });
    return marketian ?? null;
  } catch (err) {
    logger.warn({ err: (err as Error).message }, "sign-in providers unavailable");
    return null;
  }
}

export function marketianAuthRequest(provider: MarketianProvider) {
  const state = randomBytes(32).toString("base64url");
  const verifier = randomBytes(48).toString("base64url");
  const url = new URL(provider.authorizeUrl);
  url.search = new URLSearchParams({
    client_id: provider.clientId,
    redirect_uri: provider.redirectUri,
    response_type: "code",
    scope: "openid email profile",
    state,
    code_challenge: createHash("sha256").update(verifier).digest("base64url"),
    code_challenge_method: "S256",
  }).toString();
  return { url: url.toString(), state, verifier };
}

/** Reason shown on the login page. A fixed list, so the URL cannot put arbitrary text on the page. */
export const MARKETIAN_ERRORS = {
  cancelled: "Marketian account sign-in was cancelled.",
  expired: "That sign-in attempt expired. Please try again.",
  refused: "This account can't sign in with the Marketian account. Use your password, or contact support.",
  unverified: "We could not confirm your Marketian account. If its email is not verified yet, verify it there first, then try again.",
  limited: "Too many attempts. Wait a few minutes and try again.",
  failed: "We couldn't sign you in with your Marketian account. Please try again.",
} as const;

export function marketianErrorReason(err: unknown): keyof typeof MARKETIAN_ERRORS {
  if (!isLaravelApiError(err)) return "failed";
  if (err.kind === "forbidden") return "refused";
  if (err.kind === "unauthenticated") return "unverified";
  return err.kind === "rate_limited" ? "limited" : "failed";
}
