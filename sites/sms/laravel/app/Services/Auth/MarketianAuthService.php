<?php

namespace App\Services\Auth;

use App\Exceptions\AppException;
use App\Models\User;
use App\Services\Platform\RateLimiter;
use App\Support\ErrorCode;
use Illuminate\Support\Facades\Http;
use Illuminate\Support\Facades\Log;

/**
 * Sign in and sign up with the Marketian account (accounts.marketian.net, OpenID Connect
 * authorization code flow with PKCE), the one login shared by every Marketian product. Works like
 * the Google sign-in: the Next.js server handles the browser redirects, the code is exchanged here,
 * and accounts are matched on the verified email (GoogleAuthService::signInVerified). People can
 * still register and sign in with an SMS email and password.
 */
class MarketianAuthService
{
    /** Registered by the accounts command `register_product sms <panel url>`. */
    private const CALLBACK_PATH = '/accounts/oidc/marketian/login/callback/';

    public function __construct(private readonly GoogleAuthService $accounts, private readonly RateLimiter $rateLimiter) {}

    public static function clientId(): ?string
    {
        $id = (string) config('services.marketian.client_id');

        return $id !== '' && (string) config('services.marketian.client_secret') !== '' && self::accountsUrl() !== '' ? $id : null;
    }

    public static function accountsUrl(): string
    {
        return rtrim((string) config('services.marketian.accounts_url'), '/');
    }

    /** Where this server reaches accounts; the browser always uses accountsUrl(). */
    private static function tokenUrl(): string
    {
        $internal = rtrim((string) config('services.marketian.internal_url'), '/');

        return ($internal !== '' ? $internal : self::accountsUrl()).'/o/token/';
    }

    public static function authorizeUrl(): string
    {
        return self::accountsUrl().'/o/authorize/';
    }

    public static function redirectUri(): string
    {
        return config('smsflow.frontend_url').self::CALLBACK_PATH;
    }

    /** @return array{user: User, organizationId: ?string, created: bool} */
    public function signIn(string $code, string $codeVerifier, ?string $ip, ?string $userAgent): array
    {
        if (self::clientId() === null) {
            throw new AppException(ErrorCode::FEATURE_DISABLED, 'Marketian account sign-in is not available.');
        }
        $limit = $this->rateLimiter->hit('login-ip:'.($ip ?? 'unknown'), RateLimiter::rule('login_per_ip'));
        if (! $limit['allowed']) {
            throw new AppException(ErrorCode::RATE_LIMITED, 'Too many sign-in attempts. Wait a few minutes and try again.');
        }
        $profile = $this->exchange($code, $codeVerifier);

        return $this->accounts->signInVerified($profile['email'], $profile['name'], 'marketian', $ip, $userAgent);
    }

    /** @return array{email: string, name: string} */
    private function exchange(string $code, string $codeVerifier): array
    {
        $failed = new AppException(ErrorCode::UNAUTHORIZED, 'Your Marketian account could not be confirmed. Please try again.');
        try {
            $res = Http::asForm()->acceptJson()->connectTimeout(5)->timeout(10)->post(self::tokenUrl(), [
                'grant_type' => 'authorization_code',
                'code' => $code,
                'code_verifier' => $codeVerifier,
                'client_id' => config('services.marketian.client_id'),
                'client_secret' => config('services.marketian.client_secret'),
                'redirect_uri' => self::redirectUri(),
            ]);
        } catch (\Throwable $e) {
            Log::warning('marketian token request failed', ['error' => $e->getMessage()]);
            throw new AppException(ErrorCode::INTERNAL_ERROR, 'Could not reach the Marketian account. Please try again.');
        }
        if (! $res->successful()) {
            Log::warning('marketian rejected the sign-in code', ['status' => $res->status(), 'error' => $res->json('error')]);
            throw $failed;
        }

        // Received directly from our own accounts server, so the signature check can be skipped.
        // Only a verified email counts: anyone can sign up there with somebody else's address.
        $parts = explode('.', (string) $res->json('id_token'));
        $claims = count($parts) === 3 ? json_decode((string) base64_decode(strtr($parts[1], '-_', '+/')), true) : null;
        $audience = is_array($claims) ? (array) ($claims['aud'] ?? []) : [];
        $valid = is_array($claims)
            && rtrim((string) ($claims['iss'] ?? ''), '/') === self::accountsUrl().'/o'
            && in_array(config('services.marketian.client_id'), $audience, true)
            && (int) ($claims['exp'] ?? 0) > now()->getTimestamp()
            && ! empty($claims['sub'])
            && filter_var($claims['email'] ?? null, FILTER_VALIDATE_EMAIL)
            && ($claims['email_verified'] ?? false) === true;
        if (! $valid) {
            Log::warning('marketian id token failed validation');
            throw $failed;
        }

        return ['email' => $claims['email'], 'name' => trim((string) ($claims['name'] ?? ''))];
    }
}
