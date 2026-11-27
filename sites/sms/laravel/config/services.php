<?php

return [

    /*
    |--------------------------------------------------------------------------
    | Third Party Services
    |--------------------------------------------------------------------------
    |
    | This file is for storing the credentials for third party services such
    | as Mailgun, Postmark, AWS and more. This file provides the de facto
    | location for this type of information, allowing packages to have
    | a conventional file to locate the various service credentials.
    |
    */

    'google' => [
        'client_id' => env('GOOGLE_CLIENT_ID', ''),
        'client_secret' => env('GOOGLE_CLIENT_SECRET', ''),
    ],

    // The Marketian account (accounts.marketian.net). The client id and secret come from the
    // accounts command `register_product sms <panel url>`.
    'marketian' => [
        'accounts_url' => env('ACCOUNTS_URL', ''),
        // Only where this server can't reach ACCOUNTS_URL itself (http://accounts.localhost on a PC:
        // PHP sends every *.localhost name to itself). Empty = ACCOUNTS_URL.
        'internal_url' => env('ACCOUNTS_INTERNAL_URL', ''),
        'client_id' => env('MARKETIAN_CLIENT_ID', ''),
        'client_secret' => env('MARKETIAN_CLIENT_SECRET', ''),
    ],

    'postmark' => [
        'key' => env('POSTMARK_API_KEY'),
    ],

    'resend' => [
        'key' => env('RESEND_API_KEY'),
    ],

    'ses' => [
        'key' => env('AWS_ACCESS_KEY_ID'),
        'secret' => env('AWS_SECRET_ACCESS_KEY'),
        'region' => env('AWS_DEFAULT_REGION', 'us-east-1'),
    ],

    'slack' => [
        'notifications' => [
            'bot_user_oauth_token' => env('SLACK_BOT_USER_OAUTH_TOKEN'),
            'channel' => env('SLACK_BOT_USER_DEFAULT_CHANNEL'),
        ],
    ],

];
