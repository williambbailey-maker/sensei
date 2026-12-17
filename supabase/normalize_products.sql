-- Deterministic product normalization (Block 2.5).
-- Populates clean_brand, clean_name, potency_tier, price_band, experience_level.
-- Incremental by default (only rows missing each field); full_refresh => all.
--
-- Two functions with the same rules:
--   normalize_products_batch()  what the pipeline calls (pipeline/lib/normalize.mjs,
--                               used by scrape.mjs, finish.mjs and `npm run
--                               normalize`): at most `batch_size` products per
--                               call, so every call stays far under the API's
--                               time limit however large the pull is.
--   normalize_products()        the original one-shot version, kept for the SQL
--                               editor. Through the API it timed out on a
--                               ~65,000-product pull (16 Dec 2026).
-- Applied to the Supabase project as migrations; kept here version-controlled.
--
-- A later enhancement can add a Haiku pass for true brand canonicalization
-- (merging variants, fixing acronym styling) and vibe tagging — this version is
-- deterministic and needs no API key.

create or replace function public.normalize_products(full_refresh boolean default false)
returns void
language plpgsql
as $$
begin
  -- clean_brand: collapse whitespace, strip trailing dots/spaces, and only
  -- title-case entirely-lowercase names (preserve accents, acronyms, styling).
  update products p
  set clean_brand = nullif(case when x.s = lower(x.s) then initcap(x.s) else x.s end, '')
  from (
    select id, regexp_replace(regexp_replace(trim(brand), '\s+', ' ', 'g'), '[.\s]+$', '') as s
    from products where brand is not null
  ) x
  where p.id = x.id and (full_refresh or p.clean_brand is null);

  -- One spelling per brand. Shops type the same brand as Wyld, WYLD and
  -- wyld; every row takes the spelling most listings use (ties: the first
  -- alphabetically, which puts mixed case before ALL CAPS). Runs on every
  -- call so a new shop's spelling never splits an existing brand.
  with v as (
    select clean_brand, lower(clean_brand) as k, count(*) as n
    from products where clean_brand is not null group by 1, 2
  ), canon as (
    select distinct on (k) k, clean_brand from v order by k, n desc, clean_brand
  )
  update products p set clean_brand = c.clean_brand
  from canon c
  where lower(p.clean_brand) = c.k and p.clean_brand <> c.clean_brand;

  -- clean_name: light tidy (heavier display cleanup still happens in the app).
  update products
  set clean_name = nullif(trim(regexp_replace(name, '\s+', ' ', 'g')), '')
  where name is not null and (full_refresh or clean_name is null);

  -- potency_tier: category-aware THC thresholds.
  update products set potency_tier = case
    when category in ('flower','pre-rolls') then
      case when thc_pct < 18 then 'mild' when thc_pct < 26 then 'medium' else 'strong' end
    when category in ('vaporizers','concentrates') then
      case when thc_pct < 70 then 'mild' when thc_pct < 85 then 'medium' else 'strong' end
  end
  where category in ('flower','pre-rolls','vaporizers','concentrates')
    and thc_pct is not null and thc_pct > 0
    and (full_refresh or potency_tier is null);

  -- price_band: per-category terciles of price_min (value / mid / premium).
  update products p set price_band = case
    when p.price_min <= b.p33 then 'value'
    when p.price_min <= b.p67 then 'mid'
    else 'premium' end
  from (
    select category,
      percentile_cont(0.33) within group (order by price_min) as p33,
      percentile_cont(0.67) within group (order by price_min) as p67
    from products where price_min > 0 group by category
  ) b
  where b.category = p.category and p.price_min > 0
    and (full_refresh or p.price_band is null);

  -- experience_level: derived from potency_tier.
  update products set experience_level = case potency_tier
    when 'mild' then 'beginner' when 'medium' then 'intermediate' when 'strong' then 'experienced' end
  where potency_tier is not null and (full_refresh or experience_level is null);
end;
$$;

-- The same rules, a batch at a time. Walks the products in id order: each call
-- takes the next `batch_size` products after `after_id` that still miss a
-- field (or simply the next `batch_size` products on a full refresh), fills
-- all five fields in one UPDATE, and returns where it stopped:
--   {"rows": 2000, "updated": 1987, "last_id": "...", "done": false}
-- The caller repeats with after_id = last_id until "done" is true. Walking by
-- id (not "until nothing is missing") means a product whose field can never be
-- filled, such as a brand that is only punctuation, cannot make it loop
-- forever. The last call also runs the one-spelling-per-brand pass and reports
-- how many rows it respelled.
create or replace function public.normalize_products_batch(
  after_id uuid default null,
  batch_size integer default 2000,
  full_refresh boolean default false
)
returns jsonb
language plpgsql
set search_path = public
set statement_timeout = '60s'
as $$
declare
  ids uuid[];
  n_rows integer;
  n_updated integer := 0;
  n_respelled integer := 0;
  finished boolean;
begin
  batch_size := greatest(1, least(coalesce(batch_size, 2000), 10000));

  ids := array(
    select p.id from products p
    where (after_id is null or p.id > after_id)
      and (full_refresh
        or (p.brand is not null and p.clean_brand is null)
        or (p.name is not null and p.clean_name is null)
        or (p.category in ('flower','pre-rolls','vaporizers','concentrates')
            and p.thc_pct is not null and p.thc_pct > 0 and p.potency_tier is null)
        or (p.price_min > 0 and p.category is not null and p.price_band is null)
        or (p.potency_tier is not null and p.experience_level is null))
    order by p.id
    limit batch_size
  );
  n_rows := coalesce(array_length(ids, 1), 0);
  finished := n_rows < batch_size;

  if n_rows > 0 then
    with bands as (
      -- price_band: per-category terciles of price_min (value / mid / premium).
      select category,
        percentile_cont(0.33) within group (order by price_min) as p33,
        percentile_cont(0.67) within group (order by price_min) as p67
      from products where price_min > 0 group by category
    ), src as (
      select p.id,
        regexp_replace(regexp_replace(trim(p.brand), '\s+', ' ', 'g'), '[.\s]+$', '') as s,
        (p.category in ('flower','pre-rolls','vaporizers','concentrates')
          and p.thc_pct is not null and p.thc_pct > 0
          and (full_refresh or p.potency_tier is null)) as set_tier,
        b.p33, b.p67, (b.category is not null) as has_band
      from products p left join bands b on b.category = p.category
      where p.id = any(ids)
    ), calc as (
      select p.id,
        -- clean_brand: collapse whitespace, strip trailing dots/spaces, and only
        -- title-case entirely-lowercase names (preserve accents, acronyms, styling).
        case when p.brand is not null and (full_refresh or p.clean_brand is null)
          then nullif(case when x.s = lower(x.s) then initcap(x.s) else x.s end, '')
          else p.clean_brand end as clean_brand,
        -- clean_name: light tidy (heavier display cleanup still happens in the app).
        case when p.name is not null and (full_refresh or p.clean_name is null)
          then nullif(trim(regexp_replace(p.name, '\s+', ' ', 'g')), '')
          else p.clean_name end as clean_name,
        -- potency_tier: category-aware THC thresholds.
        case when x.set_tier then
          case when p.category in ('flower','pre-rolls') then
            case when p.thc_pct < 18 then 'mild' when p.thc_pct < 26 then 'medium' else 'strong' end
          else
            case when p.thc_pct < 70 then 'mild' when p.thc_pct < 85 then 'medium' else 'strong' end
          end
          else p.potency_tier end as potency_tier,
        case when x.has_band and p.price_min > 0 and (full_refresh or p.price_band is null)
          then case when p.price_min <= x.p33 then 'value' when p.price_min <= x.p67 then 'mid' else 'premium' end
          else p.price_band end as price_band
      from products p join src x on x.id = p.id
    ), upd as (
      update products p set
        clean_brand = c.clean_brand,
        clean_name = c.clean_name,
        potency_tier = c.potency_tier,
        price_band = c.price_band,
        -- experience_level: derived from potency_tier.
        experience_level = case
          when c.potency_tier is not null and (full_refresh or p.experience_level is null) then
            case c.potency_tier when 'mild' then 'beginner' when 'medium' then 'intermediate' when 'strong' then 'experienced' end
          else p.experience_level end
      from calc c
      where p.id = c.id
        and (p.clean_brand, p.clean_name, p.potency_tier, p.price_band, p.experience_level)
            is distinct from
            (c.clean_brand, c.clean_name, c.potency_tier, c.price_band,
             case
               when c.potency_tier is not null and (full_refresh or p.experience_level is null) then
                 case c.potency_tier when 'mild' then 'beginner' when 'medium' then 'intermediate' when 'strong' then 'experienced' end
               else p.experience_level end)
      returning 1
    )
    select count(*)::int into n_updated from upd;
  end if;

  if finished then
    -- One spelling per brand (see normalize_products above), once the walk is over.
    with v as (
      select clean_brand, lower(clean_brand) as k, count(*) as n
      from products where clean_brand is not null group by 1, 2
    ), canon as (
      select distinct on (k) k, clean_brand from v order by k, n desc, clean_brand
    ), upd as (
      update products p set clean_brand = c.clean_brand
      from canon c
      where lower(p.clean_brand) = c.k and p.clean_brand <> c.clean_brand
      returning 1
    )
    select count(*)::int into n_respelled from upd;
  end if;

  return jsonb_build_object(
    'rows', n_rows,
    'updated', n_updated,
    'last_id', case when n_rows > 0 then ids[n_rows] end,
    'done', finished,
    'respelled', n_respelled
  );
end;
$$;

-- Pipeline-only, like the other pipeline functions (supabase/pipeline_functions.sql).
revoke execute on function public.normalize_products_batch(uuid, integer, boolean) from public, anon, authenticated;
grant execute on function public.normalize_products_batch(uuid, integer, boolean) to service_role;

notify pgrst, 'reload schema';
