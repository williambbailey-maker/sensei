-- Shop details for the shop pages (SEO phase 2): hours, phone, the shop's own
-- website, and whether it offers pickup and/or delivery. Applied to the
-- Supabase project as the migration `store_details_columns`.
--
-- How they are filled: the scraper saves each menu platform's own store
-- record (the hours/contact/ordering parts only) in info_raw, during the
-- normal refresh for Blaze/Dispense/Jane shops and with
-- pipeline/refresh-details.command for Dutchie shops. The five page fields
-- are then mapped from info_raw in the database once the real shape of each
-- platform's record has been read, so no field is ever guessed. A field the
-- platform does not give stays empty.
alter table public.stores
  add column if not exists hours jsonb,            -- [{"day": "Monday", "open": "10:00", "close": "21:00"}, …]
  add column if not exists phone text,
  add column if not exists website text,
  add column if not exists pickup boolean,
  add column if not exists delivery boolean,
  add column if not exists info_raw jsonb,         -- the platform's own record, as sent
  add column if not exists info_checked_at timestamptz;

comment on column public.stores.info_raw is 'Menu platform store record (hours/contact/ordering keys only), saved by the scraper. Source for hours, phone, website, pickup, delivery.';
