<?php

namespace Tests\Feature;

use App\Models\Session;
use App\Models\User;
use Database\Factories\UserFactory;
use Illuminate\Foundation\Testing\RefreshDatabase;
use Illuminate\Http\Client\Factory;
use Illuminate\Http\Client\Request;
use Illuminate\Support\Facades\Http;
use Tests\Concerns\BuildsTenants;
use Tests\TestCase;

/** One Marketian account for every product; SMS keeps its own email and password sign-in beside it. */
class MarketianAuthTest extends TestCase
{
    use BuildsTenants;
    use RefreshDatabase;

    private const BODY = ['code' => 'auth-code', 'codeVerifier' => 'vvvvvvvvvvvvvvvvvvvvvvvvvvvvvvvvvvvvvvvvvvvvvvvv'];

    private const CALLBACK = 'https://panel.test/accounts/oidc/marketian/login/callback/';

    protected function setUp(): void
    {
        parent::setUp();
        config([
            'services.marketian.accounts_url' => 'https://accounts.test',
            'services.marketian.client_id' => 'client-1',
            'services.marketian.client_secret' => 'secret-1',
            'smsflow.frontend_url' => 'https://panel.test',
        ]);
        $this->seedPlan();
    }

    /** @param array<string, mixed> $claims */
    private function fakeAccounts(array $claims = []): void
    {
        $payload = rtrim(strtr(base64_encode(json_encode($claims + [
            'iss' => 'https://accounts.test/o', 'aud' => 'client-1', 'exp' => now()->addHour()->getTimestamp(),
            'sub' => '7', 'email' => 'New.Person@Example.com', 'email_verified' => true, 'name' => 'New Person',
        ])), '+/', '-_'), '=');
        Http::fake(['accounts.test/*' => Http::response(['id_token' => "h.{$payload}.s"])]);
    }

    public function test_providers_hide_the_marketian_account_until_it_is_configured(): void
    {
        $this->getJson('/api/v1/auth/providers')->assertOk()
            ->assertJsonPath('data.marketian.clientId', 'client-1')
            ->assertJsonPath('data.marketian.authorizeUrl', 'https://accounts.test/o/authorize/')
            ->assertJsonPath('data.marketian.redirectUri', self::CALLBACK);

        config(['services.marketian.client_secret' => '']);
        $this->getJson('/api/v1/auth/providers')->assertOk()->assertJsonPath('data.marketian', null);
        $this->postJson('/api/v1/auth/marketian', self::BODY)->assertStatus(403);
    }

    public function test_signs_up_a_new_customer_with_an_organization(): void
    {
        $this->fakeAccounts();
        $res = $this->postJson('/api/v1/auth/marketian', self::BODY)->assertStatus(201)->assertJsonPath('data.created', true);

        $user = User::query()->where('email', 'new.person@example.com')->sole();
        $this->assertNotNull($user->emailVerifiedAt);
        $this->assertSame('New Person', $user->name);
        $this->assertNotNull($res->json('data.organizationId'));
        $this->getJson('/api/v1/auth/me', ['Authorization' => 'Bearer '.$res->json('data.token')])->assertOk();

        Http::assertSent(fn (Request $q) => $q->url() === 'https://accounts.test/o/token/' && $q['code'] === 'auth-code'
            && $q['client_secret'] === 'secret-1' && $q['code_verifier'] === self::BODY['codeVerifier'] && $q['redirect_uri'] === self::CALLBACK);
    }

    public function test_the_same_person_can_use_the_sms_password_or_the_marketian_account(): void
    {
        $t = $this->tenant('10', 'OWNER', [], ['email' => 'new.person@example.com', 'emailVerifiedAt' => now()]);
        $this->fakeAccounts();

        $this->postJson('/api/v1/auth/marketian', self::BODY)->assertOk()
            ->assertJsonPath('data.created', false)
            ->assertJsonPath('data.organizationId', $t['org']->id);
        // The SMS password still works, and there is still one SMS account for this email.
        $this->postJson('/api/v1/auth/login', ['identifier' => 'new.person@example.com', 'password' => UserFactory::PASSWORD])->assertOk();
        $this->assertSame(1, User::query()->where('email', 'new.person@example.com')->count());
    }

    public function test_refuses_staff_and_suspended_accounts(): void
    {
        $this->fakeAccounts();
        $staff = User::factory()->platformRole('SUPER_ADMIN')->create(['email' => 'new.person@example.com']);
        $this->postJson('/api/v1/auth/marketian', self::BODY)->assertStatus(403);
        $this->assertSame(0, Session::query()->where('userId', $staff->id)->count());

        $staff->forceFill(['platformRole' => 'USER', 'status' => 'SUSPENDED'])->save();
        $this->postJson('/api/v1/auth/marketian', self::BODY)->assertStatus(403);
    }

    public function test_rejects_tokens_the_marketian_account_did_not_vouch_for(): void
    {
        // An unverified email matters most: anyone can sign up on accounts with someone else's address.
        foreach ([['email_verified' => false], ['aud' => 'someone-else'], ['iss' => 'https://evil.example/o'], ['exp' => now()->subMinute()->getTimestamp()]] as $bad) {
            Http::swap(new Factory);
            $this->fakeAccounts($bad);
            $this->postJson('/api/v1/auth/marketian', self::BODY)->assertStatus(401);
        }
        $this->assertSame(0, User::query()->count());

        Http::swap(new Factory);
        Http::fake(['accounts.test/*' => Http::response(['error' => 'invalid_grant'], 400)]);
        $this->postJson('/api/v1/auth/marketian', self::BODY)->assertStatus(401);
    }

    public function test_respects_closed_registration(): void
    {
        config(['smsflow.features.registration_open' => false]);
        $this->fakeAccounts();
        $this->postJson('/api/v1/auth/marketian', self::BODY)->assertStatus(403);
        $this->assertSame(0, User::query()->count());
    }
}
