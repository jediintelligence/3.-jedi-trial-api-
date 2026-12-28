-- Keep-awake: Supabase pings the Render service every 10 minutes. Applied once by hand.
-- Stop it with: select cron.unschedule('jedi-keepawake');
create extension if not exists pg_net;
create extension if not exists pg_cron;
select cron.schedule('jedi-keepawake', '*/10 * * * *',
  $$select net.http_get(url := 'https://jedi-trial-api.onrender.com/health', timeout_milliseconds := 60000)$$);
