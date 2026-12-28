-- Run in the Supabase SQL editor. Shows one new invite code once; only its hash is kept.
with new as (select upper(substr(replace(gen_random_uuid()::text, '-', ''), 1, 16)) as code),
saved as (insert into bettruth.invite_code (code_hash, created_at_utc)
  select encode(sha256(convert_to(code, 'UTF8')), 'hex'), now()::text from new)
select code as invite_code from new;
