-- Cliper Instagram OAuth, Creator Registry, Audit Log & Public Media Storage Bucket
-- Uses dedicated cliper_ig_* tables so existing project tables are untouched.

CREATE TABLE IF NOT EXISTS public.cliper_ig_accounts (
    account_key TEXT PRIMARY KEY,
    ig_user_id TEXT NOT NULL UNIQUE,
    username TEXT NOT NULL DEFAULT '',
    name TEXT NOT NULL DEFAULT '',
    account_type TEXT NOT NULL DEFAULT 'BUSINESS',
    profile_picture_url TEXT NOT NULL DEFAULT '',
    followers_count INTEGER NOT NULL DEFAULT 0,
    media_count INTEGER NOT NULL DEFAULT 0,
    login_type TEXT NOT NULL DEFAULT 'instagram',
    page_id TEXT NOT NULL DEFAULT '',
    access_token TEXT NOT NULL,
    token_type TEXT NOT NULL DEFAULT 'bearer',
    scopes JSONB NOT NULL DEFAULT '[]'::jsonb,
    token_expires_at BIGINT,
    last_refreshed_at BIGINT,
    status TEXT NOT NULL DEFAULT 'active',
    last_error TEXT NOT NULL DEFAULT '',
    niche TEXT NOT NULL DEFAULT '',
    tags JSONB NOT NULL DEFAULT '[]'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_cliper_ig_accounts_status ON public.cliper_ig_accounts(status);
CREATE INDEX IF NOT EXISTS idx_cliper_ig_accounts_expires ON public.cliper_ig_accounts(token_expires_at);

CREATE TABLE IF NOT EXISTS public.cliper_ig_oauth_states (
    state TEXT PRIMARY KEY,
    account_key TEXT NOT NULL DEFAULT '',
    niche TEXT NOT NULL DEFAULT '',
    tags JSONB NOT NULL DEFAULT '[]'::jsonb,
    login_type TEXT NOT NULL DEFAULT 'instagram',
    redirect_uri TEXT NOT NULL DEFAULT '',
    return_to TEXT NOT NULL DEFAULT '',
    expires_at TIMESTAMPTZ NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_cliper_ig_oauth_states_expires ON public.cliper_ig_oauth_states(expires_at);

CREATE TABLE IF NOT EXISTS public.cliper_ig_audit_log (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    account_key TEXT NOT NULL DEFAULT '',
    ig_user_id TEXT NOT NULL DEFAULT '',
    action TEXT NOT NULL,
    status TEXT NOT NULL,
    detail TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_cliper_ig_audit_created ON public.cliper_ig_audit_log(created_at DESC);

-- Lock down all tables via RLS; only service_role (Edge Functions / Cliper backend) can access tokens.
ALTER TABLE public.cliper_ig_accounts ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.cliper_ig_oauth_states ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.cliper_ig_audit_log ENABLE ROW LEVEL SECURITY;

-- Public HTTPS media bucket for Instagram Images, Carousels, Stories & Reels URLs
INSERT INTO storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
VALUES (
    'cliper-ig-media',
    'cliper-ig-media',
    true,
    104857600,
    ARRAY['image/jpeg', 'image/png', 'image/webp', 'video/mp4']
)
ON CONFLICT (id) DO UPDATE SET public = true;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_policies
        WHERE schemaname = 'storage'
          AND tablename = 'objects'
          AND policyname = 'Public read cliper-ig-media'
    ) THEN
        CREATE POLICY "Public read cliper-ig-media"
            ON storage.objects FOR SELECT
            USING (bucket_id = 'cliper-ig-media');
    END IF;
END $$;
