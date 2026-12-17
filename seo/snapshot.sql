-- SEO snapshot: the source for seo/data/site.json.
--
-- One read-only function, public.seo_snapshot(), that returns the whole
-- snapshot as one JSON object. It stages in-stock products at live shops in
-- indexed temp tables that exist only for the call (`on commit drop`), so it
-- runs unattended with nothing to clean up: no drop, delete, truncate, update
-- or insert against any table. Uses the same definitions as the app, via
-- live_stores and site_stats(): a shop is an active store with at least one
-- item in stock.
--
-- Call it with the service key:
--   seo/snapshot.py                       (writes seo/data/site.json; the
--                                          refresh-publish workflow runs this)
--   POST /rest/v1/rpc/seo_snapshot        (the same call by hand)
--   select public.seo_snapshot();         (SQL editor)
-- Applied to the Supabase project as the migration `seo_snapshot_function`;
-- this file is the version-controlled copy. After changing it, apply it again
-- (create or replace).
--
-- Page sets: every live shop gets a dispensary entry; the deal pages are the
-- `dealpages` list below; neighborhoods, brands
-- and categories are the lists below (pages exist only where editorial copy
-- exists in seo/data/copy/). Keep these lists in step with the copy files.

drop function if exists public.seo_snapshot();
create or replace function public.seo_snapshot(product_min_shops integer default 20)
returns jsonb
language plpgsql
set search_path = public, pg_temp
set statement_timeout = '120s'
as $fn$
declare
  snap jsonb;
begin
  create temp table _st on commit drop as select * from public.live_stores;
  create temp table _ip on commit drop as
    select p.id, p.store_id, p.name, p.brand, p.category, p.strain_type, p.thc_pct, p.price_min, p.image_url, p.url,
           s.slug store_slug, s.name store_name, s.neighborhood, s.borough,
           -- sale price columns, and the cleaned names the app shows (deal pages use these)
           p.price_was, (p.on_sale and p.price_was > p.price_min) marked_down,
           coalesce(p.clean_brand, p.brand) cbrand, coalesce(p.clean_name, p.name) cname
    from public.products p join _st s on s.id = p.store_id where p.in_stock;
  create index on _ip (store_id); create index on _ip (neighborhood); create index on _ip (brand); create index on _ip (category);
  create temp table _item on commit drop as
    select _ip.*, jsonb_build_object('name', name, 'brand', brand, 'category', category, 'strain_type', strain_type,
      'thc_pct', round(thc_pct::numeric, 2), 'price_min', round(price_min::numeric, 2), 'image_url', image_url, 'url', url) j
    from _ip where price_min > 0 and image_url is not null;
  create index on _item (store_id); create index on _item (neighborhood); create index on _item (brand); create index on _item (category);
  -- Deals, by the same rule as refresh_deals() (supabase/deals.sql): marked
  -- down 20-75% from the menu's regular price, $5 or more, with a photo.
  create temp table _deal on commit drop as
    select *, round((1 - price_min / price_was) * 100)::int pct, price_was - price_min saved
    from _ip
    where marked_down and price_min >= 5 and image_url is not null
      and round((1 - price_min / price_was) * 100) between 20 and 75
      and category in ('flower','pre-rolls','vaporizers','edibles','concentrates','tinctures','topicals');
  -- Shop details (hours, phone, website, pickup/delivery). live_stores is a
  -- fixed column list, so they come from stores itself.
  create temp table _sd on commit drop as
    select s.id, s.hours, s.phone, s.website, s.pickup, s.delivery
    from public.stores s join _st on _st.id = s.id;
  -- Starting price per shop and category (cheapest item above $0), and how
  -- many items it has there; the price lines on shop pages compare it with
  -- the median starting price of the other shops in its neighborhood, or its
  -- borough when the neighborhood has fewer than three.
  create temp table _cs on commit drop as
    select store_id, neighborhood, borough, category, count(*) n, min(price_min) filter (where price_min > 0) start
    from _ip where category is not null group by 1, 2, 3, 4;
  create index on _cs (store_id);
  create temp table _hc on commit drop as
    select neighborhood, category, count(*) shops, percentile_cont(0.5) within group (order by start) med
    from _cs where start is not null and neighborhood is not null group by 1, 2;
  create temp table _bc on commit drop as
    select borough, category, count(*) shops, percentile_cont(0.5) within group (order by start) med
    from _cs where start is not null and borough is not null group by 1, 2;
  -- Products: the same item on several menus. Same product = same cleaned
  -- brand, cleaned name and category (case aside); sizes are in the names.
  -- Each shop counts once, at its cheapest listing.
  create temp table _pl on commit drop as
    select distinct on (lower(cbrand), lower(cname), category, store_id)
      lower(cbrand) bk, lower(cname) nk, category, store_id, store_slug, store_name, neighborhood, borough,
      cbrand, cname, price_min, thc_pct, image_url, url
    from _ip where cbrand is not null and cname is not null and category is not null and price_min > 0
    order by lower(cbrand), lower(cname), category, store_id, price_min, id;
  create temp table _pg on commit drop as
    select bk, nk, category, count(*) shops from _pl group by 1, 2, 3;
  create index on _pl (bk, nk, category);
  analyze _st; analyze _ip; analyze _item; analyze _deal; analyze _cs; analyze _pl; analyze _pg;

  with
  hoods18(neighborhood, ord) as (select * from unnest(array[
    'Astoria','East & West Village','Harlem & Washington Heights','Upper East Side','Coney Island',
    'Gramercy & Union Square','Upper West Side','Jackson Heights','Chelsea & Flatiron','FiDi','Midtown',
    'Bushwick','Chinatown & LES','SoHo','Brooklyn Heights & Downtown','Williamsburg','Sheepshead Bay','Park Slope'
  ]) with ordinality),
  -- Every neighborhood with a live shop: the original 18 in their order, then
  -- the rest A to Z. build.py decides which get a page (copy + release list).
  hoods(neighborhood, ord) as (
    select neighborhood, ord from hoods18
    union all
    select neighborhood, 100 + row_number() over (order by neighborhood)
    from (select distinct neighborhood from _st where neighborhood is not null
          and neighborhood not in (select neighborhood from hoods18)) x
  ),
  brands(brand, ord) as (select * from unnest(array[
    'ayrloom','Camino','Off Hours','Wyld','MFNY','Ruby Farms','Grön','Eaton Botanicals','Fernway',
    'Dank By Definition.','Jetty Extracts','Jaunty','Florist Farms','Cannabals','Good Tide'
  ]) with ordinality),
  cats(category, ord) as (select * from unnest(array[
    'concentrates','edibles','flower','pre-rolls','tinctures','topicals','vaporizers'
  ]) with ordinality),
  -- The static deal pages (/deals/<key>/): one per borough, one per product
  -- type, one by price. build.py skips a page with fewer than eight deals.
  dealpages(key, kind, label, borough, category, max_price, ord) as (values
    ('manhattan','borough','Manhattan','Manhattan',null,null::numeric,1),
    ('brooklyn','borough','Brooklyn','Brooklyn',null,null,2),
    ('queens','borough','Queens','Queens',null,null,3),
    ('flower','category','Flower',null,'flower',null,4),
    ('pre-rolls','category','Pre-Rolls',null,'pre-rolls',null,5),
    ('vaporizers','category','Vapes',null,'vaporizers',null,6),
    ('edibles','category','Edibles',null,'edibles',null,7),
    ('concentrates','category','Concentrates',null,'concentrates',null,8),
    ('tinctures','category','Tinctures',null,'tinctures',null,9),
    ('topicals','category','Topicals',null,'topicals',null,10),
    ('under-20','price','Under $20',null,null,20,11)
  )
  select jsonb_build_object(
   'stats', public.site_stats()::jsonb,
   'last_scrape', (select max(last_seen) from public.products where in_stock),
   'dispensaries', (select jsonb_agg(jsonb_build_object(
      'slug', s.slug, 'name', s.name, 'address', s.address, 'borough', s.borough, 'neighborhood', s.neighborhood,
      'lat', round(s.lat::numeric, 3), 'lng', round(s.lng::numeric, 3),
      'in_stock', (select count(*) from _ip where _ip.store_id = s.id),
      'on_sale', (select count(*) from _ip where _ip.store_id = s.id and marked_down),
      'brands', (select count(distinct brand) from _ip where _ip.store_id = s.id),
      'min_price', (select round(min(price_min)::numeric, 2) from _ip where _ip.store_id = s.id and price_min > 0),
      'categories', (select jsonb_object_agg(category, n) from (select category, count(*) n from _ip where _ip.store_id = s.id and category is not null group by 1) x),
      'top_brands', (select jsonb_agg(jsonb_build_object('brand', brand, 'n', n) order by n desc, brand) from (select brand, count(*) n from _ip where _ip.store_id = s.id and brand is not null group by 1 order by 2 desc, 1 limit 6) x),
      'featured', (select jsonb_agg(j order by price_min, name) from (select * from _item where _item.store_id = s.id order by price_min, name limit 4) x),
      'details', (select jsonb_strip_nulls(jsonb_build_object('hours', hours, 'phone', phone, 'website', website, 'pickup', pickup, 'delivery', delivery))
                  from _sd where _sd.id = s.id),
      -- The shop's two largest categories; a line only where it has 10+ items
      -- there and 3+ shops in its neighborhood (else borough) stock it.
      'price_lines', (select jsonb_agg(jsonb_build_object('category', c.category, 'start', round(c.start::numeric, 2), 'items', c.n,
                        'scope', case when h.shops >= 3 then 'neighborhood' else 'borough' end,
                        'area', case when h.shops >= 3 then c.neighborhood else c.borough end,
                        'shops', case when h.shops >= 3 then h.shops else b.shops end,
                        'median', round((case when h.shops >= 3 then h.med else b.med end)::numeric, 2)) order by c.n desc, c.category)
                      from (select * from _cs where _cs.store_id = s.id order by n desc, category limit 2) c
                      left join _hc h on h.neighborhood = c.neighborhood and h.category = c.category
                      left join _bc b on b.borough = c.borough and b.category = c.category
                      where c.n >= 10 and c.start is not null and (h.shops >= 3 or b.shops >= 3))
     ) order by s.slug) from _st s),
   'neighborhoods', (select jsonb_agg(jsonb_build_object(
      'neighborhood', h.neighborhood,
      'borough', (select borough from _st where _st.neighborhood = h.neighborhood group by 1 order by count(*) desc limit 1),
      'stores', (select count(*) from _st where _st.neighborhood = h.neighborhood),
      'in_stock', (select count(*) from _ip where _ip.neighborhood = h.neighborhood),
      'categories', (select jsonb_object_agg(category, n) from (select category, count(*) n from _ip where _ip.neighborhood = h.neighborhood and category is not null group by 1) x),
      'stores_list', (select jsonb_agg(jsonb_build_object('slug', slug, 'name', name, 'address', address, 'in_stock', n) order by n desc, slug) from (select _st.slug, _st.name, _st.address, (select count(*) from _ip where _ip.store_id = _st.id) n from _st where _st.neighborhood = h.neighborhood) x),
      'featured', (select jsonb_agg(j order by lower(brand)) from (select * from (select distinct on (lower(brand)) * from _item where _item.neighborhood = h.neighborhood and brand is not null order by lower(brand), price_min, name) y order by lower(brand) limit 4) x)
     ) order by h.ord) from hoods h),
   'categories', (select jsonb_agg(jsonb_build_object(
      'category', c.category,
      'in_stock', (select count(*) from _ip where _ip.category = c.category),
      'stores', (select count(distinct store_id) from _ip where _ip.category = c.category),
      'brands', (select count(distinct brand) from _ip where _ip.category = c.category),
      'min_price', (select round(min(price_min)::numeric, 2) from _ip where _ip.category = c.category and price_min > 0),
      'top_brands', (select jsonb_agg(jsonb_build_object('brand', brand, 'n', n) order by n desc, brand) from (select brand, count(*) n from _ip where _ip.category = c.category and brand is not null group by 1 order by 2 desc, 1 limit 8) x),
      'neighborhoods', (select jsonb_agg(jsonb_build_object('neighborhood', neighborhood, 'n', n) order by n desc, neighborhood) from (select neighborhood, count(*) n from _ip where _ip.category = c.category and neighborhood is not null group by 1 order by 2 desc, 1 limit 12) x),
      'featured', (select jsonb_agg(j - 'category' order by lower(brand)) from (select * from (select distinct on (lower(brand)) * from _item where _item.category = c.category and brand is not null order by lower(brand), price_min, name) y order by lower(brand) limit 6) x)
     ) order by c.ord) from cats c),
   'brands', (select jsonb_agg(jsonb_build_object(
      'brand', b.brand,
      'stores', (select count(distinct store_id) from _ip where _ip.brand = b.brand),
      'in_stock', (select count(*) from _ip where _ip.brand = b.brand),
      'min_price', (select round(min(price_min)::numeric, 2) from _ip where _ip.brand = b.brand and price_min > 0),
      'avg_price', (select round(avg(price_min)) from _ip where _ip.brand = b.brand and price_min > 0),
      'categories', (select jsonb_object_agg(category, n) from (select category, count(*) n from _ip where _ip.brand = b.brand and category is not null group by 1) x),
      'stores_list', (select jsonb_agg(jsonb_build_object('slug', store_slug, 'name', store_name, 'neighborhood', neighborhood, 'borough', borough, 'n', n, 'min_price', mp) order by n desc, store_slug) from (select store_slug, store_name, neighborhood, borough, count(*) n, round(min(price_min) filter (where price_min > 0)::numeric, 2) mp from _ip where _ip.brand = b.brand group by 1,2,3,4 order by 5 desc, 1 limit 12) x),
      'featured', (select jsonb_agg(j - 'brand' order by price_min, name) from (select * from (select distinct on (name) * from _item where _item.brand = b.brand order by name, price_min) y order by price_min, name limit 6) x)
     ) order by b.ord) from brands b),
   'coords', (select jsonb_object_agg(slug, jsonb_build_array(round(lat::numeric, 4), round(lng::numeric, 4))) from _st where lat is not null),
   -- Boroughs with live shops: their neighborhoods, cheapest starting price
   -- by category, and the brands with the most items on their shelves.
   'boroughs', (select jsonb_agg(jsonb_build_object(
      'borough', bo.borough,
      'shops', (select count(*) from _st where _st.borough = bo.borough),
      'in_stock', (select count(*) from _ip where _ip.borough = bo.borough),
      'neighborhoods', (select jsonb_agg(jsonb_build_object('neighborhood', neighborhood, 'shops', n,
                          'in_stock', (select count(*) from _ip where _ip.neighborhood = x.neighborhood)) order by n desc, neighborhood)
                        from (select neighborhood, count(*) n from _st where _st.borough = bo.borough and neighborhood is not null group by 1) x),
      'cat_min', (select jsonb_object_agg(category, jsonb_build_object('min', round(m::numeric, 2), 'n', n, 'shops', sh))
                  from (select category, min(price_min) filter (where price_min > 0) m, count(*) n, count(distinct store_id) sh
                        from _ip where _ip.borough = bo.borough and category is not null group by 1) x),
      'top_brands', (select jsonb_agg(jsonb_build_object('brand', cbrand, 'n', n, 'shops', sh) order by n desc, cbrand)
                     from (select cbrand, count(*) n, count(distinct store_id) sh from _ip where _ip.borough = bo.borough and cbrand is not null
                           group by 1 order by 2 desc, 1 limit 10) x)
     ) order by bo.shops desc, bo.borough)
     from (select borough, count(*) shops from _st where borough is not null group by 1) bo),
   -- Products on product_min_shops or more menus: every shop with its price,
   -- cheapest first, and the brand's other widely stocked products.
   'products', (select jsonb_agg(jsonb_build_object(
      'brand', (select cbrand from _pl l where (l.bk, l.nk, l.category) = (g.bk, g.nk, g.category) group by 1 order by count(*) desc, 1 limit 1),
      'name', (select cname from _pl l where (l.bk, l.nk, l.category) = (g.bk, g.nk, g.category) group by 1 order by count(*) desc, 1 limit 1),
      'category', g.category,
      'shops', g.shops,
      'low', (select round(min(price_min)::numeric, 2) from _pl l where (l.bk, l.nk, l.category) = (g.bk, g.nk, g.category)),
      'high', (select round(max(price_min)::numeric, 2) from _pl l where (l.bk, l.nk, l.category) = (g.bk, g.nk, g.category)),
      'median', (select round((percentile_cont(0.5) within group (order by price_min))::numeric, 2) from _pl l where (l.bk, l.nk, l.category) = (g.bk, g.nk, g.category)),
      'thc_pct', (select round((percentile_cont(0.5) within group (order by thc_pct))::numeric, 2) from _pl l where (l.bk, l.nk, l.category) = (g.bk, g.nk, g.category) and thc_pct > 0),
      'image_url', (select image_url from _pl l where (l.bk, l.nk, l.category) = (g.bk, g.nk, g.category) and image_url is not null group by 1 order by count(*) desc, 1 limit 1),
      'spellings', (select count(distinct cname) from _pl l where (l.bk, l.nk, l.category) = (g.bk, g.nk, g.category)),
      'at', (select jsonb_agg(jsonb_build_object('slug', store_slug, 'name', store_name, 'neighborhood', neighborhood, 'borough', borough,
                'price', round(price_min::numeric, 2)) order by price_min, store_slug)
             from _pl l where (l.bk, l.nk, l.category) = (g.bk, g.nk, g.category)),
      'others', (select jsonb_agg(jsonb_build_object('name', nm, 'category', category, 'shops', shops) order by shops desc, nm)
                 from (select o.category, o.shops,
                         (select cname from _pl l where (l.bk, l.nk, l.category) = (o.bk, o.nk, o.category) group by 1 order by count(*) desc, 1 limit 1) nm
                       from _pg o where o.bk = g.bk and (o.nk, o.category) <> (g.nk, g.category) and o.shops >= 3
                       order by o.shops desc, o.nk limit 6) y)
     ) order by g.shops desc, g.bk, g.nk)
     from _pg g where g.shops >= product_min_shops),
   -- Per page: how many deals, at how many shops, how deep, and the 24 biggest
   -- markdowns (one per product name, at most three per shop).
   'deals', jsonb_build_object(
     'total', (select jsonb_build_object('n', count(*), 'shops', count(distinct store_id), 'avg_pct', round(avg(pct))) from _deal),
     'pages', (select jsonb_agg(jsonb_build_object(
        'key', pg.key, 'kind', pg.kind, 'label', pg.label,
        'n', st.n, 'shops', st.shops, 'avg_pct', st.avg_pct, 'max_pct', st.max_pct, 'min_price', st.min_price,
        'by_cat', (select jsonb_object_agg(category, n) from (select category, count(*) n from _deal g where (pg.borough is null or g.borough = pg.borough) and (pg.category is null or g.category = pg.category) and (pg.max_price is null or g.price_min < pg.max_price) group by 1) c),
        'by_borough', (select jsonb_object_agg(borough, n) from (select borough, count(*) n from _deal g where (pg.borough is null or g.borough = pg.borough) and (pg.category is null or g.category = pg.category) and (pg.max_price is null or g.price_min < pg.max_price) and borough is not null group by 1) c),
        'top_shops', (select jsonb_agg(jsonb_build_object('slug', store_slug, 'name', store_name, 'n', n) order by n desc, store_slug) from (select store_slug, store_name, count(*) n from _deal g where (pg.borough is null or g.borough = pg.borough) and (pg.category is null or g.category = pg.category) and (pg.max_price is null or g.price_min < pg.max_price) group by 1,2 order by 3 desc, 1 limit 5) c),
        'items', (select jsonb_agg(jsonb_build_object('id', id, 'name', cname, 'brand', cbrand, 'category', category, 'strain_type', strain_type,
                    'thc_pct', round(thc_pct::numeric, 2), 'price_min', round(price_min::numeric, 2), 'price_was', round(price_was::numeric, 2), 'pct', pct,
                    'image_url', image_url, 'url', url, 'store_slug', store_slug, 'store_name', store_name, 'neighborhood', neighborhood, 'borough', borough) order by rk)
                  from (select *, row_number() over (order by per_shop, pct desc, saved desc, cname) rk
                        from (select *, row_number() over (partition by store_id order by pct desc, saved desc, cname) per_shop
                              from (select distinct on (lower(cbrand), lower(cname)) * from _deal g
                                    where (pg.borough is null or g.borough = pg.borough) and (pg.category is null or g.category = pg.category) and (pg.max_price is null or g.price_min < pg.max_price)
                                    order by lower(cbrand), lower(cname), pct desc, saved desc) d) e
                        where per_shop <= 3) f where rk <= 24)
       ) order by pg.ord)
       from dealpages pg
       cross join lateral (select count(*) n, count(distinct store_id) shops, round(avg(pct)) avg_pct, max(pct) max_pct, round(min(price_min)::numeric, 2) min_price
                           from _deal g where (pg.borough is null or g.borough = pg.borough) and (pg.category is null or g.category = pg.category) and (pg.max_price is null or g.price_min < pg.max_price)) st))
  ) into snap;
  return snap;
end;
$fn$;

-- The snapshot is for the build only (service key).
revoke execute on function public.seo_snapshot(integer) from public, anon, authenticated;
grant execute on function public.seo_snapshot(integer) to service_role;

notify pgrst, 'reload schema';
