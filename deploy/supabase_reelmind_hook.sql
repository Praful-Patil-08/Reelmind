-- Replace both placeholders before enabling the Custom Access Token hook.
create or replace function public.reelmind_access_token_hook(event jsonb)
returns jsonb
language plpgsql
stable
set search_path = ''
as $$
declare
    claims jsonb := event -> 'claims';
    authorized_client constant text := 'REPLACE_WITH_CHATGPT_OAUTH_CLIENT_UUID';
    resource_url constant text := 'REPLACE_WITH_HTTPS_MCP_URL';
begin
    if claims ->> 'client_id' = authorized_client
       and claims ->> 'is_anonymous' = 'false' then
        claims := claims || jsonb_build_object('aud', resource_url, 'reelmind_access', true);
    end if;
    return jsonb_set(event, '{claims}', claims);
end;
$$;

grant usage on schema public to supabase_auth_admin;
revoke all on function public.reelmind_access_token_hook(jsonb) from public, anon, authenticated;
grant execute on function public.reelmind_access_token_hook(jsonb) to supabase_auth_admin;
