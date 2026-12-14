# Connect a Supabase OAuth test account

ReelMind can serve an email-and-password sign-in page and a consent screen at `/oauth/consent`. Use an existing, confirmed Supabase test user. This flow does not create accounts or reset passwords. The page sends the password directly to Supabase and keeps the browser session in memory until the OAuth response. Use the project's publishable key, which is public by design.

## Deploy the consent route

Keep the OAuth server and dynamic registration enabled in Supabase. Set **Authentication → URL Configuration → Site URL** to the Render HTTPS origin and **OAuth Server → Authorization Path** to `/oauth/consent`.

In the ChatGPT custom MCP connection settings, copy the exact OAuth redirect URL for this connection. Use the same ChatGPT connection during setup because dynamic registration can assign a new client ID to a new connection.

Set the following Render variables, then redeploy.

| Variable | Value |
| --- | --- |
| `REELMIND_MCP_URL` | The Render HTTPS URL ending in `/mcp` |
| `REELMIND_OAUTH_ISSUER` | The Supabase Auth HTTPS URL ending in `/auth/v1` |
| `REELMIND_JWKS_URL` | The issuer URL followed by `/.well-known/jwks.json` |
| `REELMIND_OAUTH_ALGORITHM` | `ES256` if that is the active Supabase signing algorithm |
| `REELMIND_SUPABASE_PUBLISHABLE_KEY` | The project's `sb_publishable_` key |
| `REELMIND_OAUTH_CALLBACK_URL` | The exact HTTPS redirect shown by ChatGPT |
| `REELMIND_BIND_HOST` | `0.0.0.0` on Render |

## Authorize the test connection

1. Start authorization from ChatGPT and sign in to the consent page with the test account. With no client ID configured, the page shows the client UUID and approval is disabled. Verify the UUID belongs to the connection you started using the Supabase OAuth Apps list.
2. In [the hook SQL](../deploy/supabase_reelmind_hook.sql), replace the client UUID and MCP URL placeholders. Run it in the Supabase SQL editor. If the project already uses a custom access token hook, merge the conditional block with that hook so its existing behavior stays intact.
3. In Supabase **Authentication → Hooks (Beta)**, configure the **Custom Access Token** hook to use `public.reelmind_access_token_hook`. The function adds the resource audience and `reelmind_access` claim only for the selected OAuth client. Its execution is limited to Supabase Auth and the function owner.
4. Set `REELMIND_OAUTH_CLIENT_ID` to that same UUID in Render and redeploy. Retry authorization on the same ChatGPT connection. Approve access and ask ChatGPT to list saved reels in the test account.

The MCP endpoint advertises `openid` for this configuration. ReelMind's verifier authorizes access based on the signed `reelmind_access` grant, exact client ID, exact resource audience, issuer, and token expiry. The initial test configuration binds one OAuth client registration. New ChatGPT connections may require a new client registration and a reviewed client enrollment policy before public use.

A complete integration test checks authorization and denial, an authenticated tool call, and a fresh token after refresh. Hosting on a Render Free service still leaves the SQLite library on an ephemeral filesystem.

See the [Supabase authorization flow](https://supabase.com/docs/guides/auth/oauth-server/oauth-flows), [token customization](https://supabase.com/docs/guides/auth/oauth-server/token-security), and [ChatGPT OAuth configuration](https://developers.openai.com/plugins/build/auth).
