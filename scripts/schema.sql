-- Hot Wheels Stock Monitor: Supabase Postgres schema
-- Run once in Supabase Dashboard -> SQL Editor.

create extension if not exists pgcrypto;

create table if not exists users (
  id         uuid primary key default gen_random_uuid(),
  username   text not null unique,
  password   text not null,
  created_at timestamptz not null default now()
);

create table if not exists castings (
  id               bigserial primary key,
  name             text not null,
  year             int,
  series           text,
  is_treasure_hunt boolean not null default false,
  is_super_th      boolean not null default false,
  car_type         text not null default 'real',   -- real | fantasy
  unique (name, year, series)
);

create table if not exists products (
  id               bigserial primary key,
  site             text not null,                  -- firstcry, bigbasket, blinkit, zepto, instamart
  product_id       text not null,                  -- stable id or URL slug from the site
  name             text not null,
  url              text not null,
  price            numeric,
  image_url        text,                           -- external retail CDN URL only (no blobs/storage)
  in_stock         boolean not null default false,
  casting_id       bigint references castings(id) on delete set null,
  tier             smallint not null default 2,    -- 1 high, 2 normal, 3 low
  first_seen_at    timestamptz not null default now(),
  last_seen_at     timestamptz not null default now(),
  last_in_stock_at timestamptz,
  unique (site, product_id)
);

create table if not exists events (
  id          bigserial primary key,
  product_id  bigint not null references products(id) on delete cascade,
  kind        text not null,                       -- NEW, RESTOCK, PRICE_DROP, OUT_OF_STOCK
  old_price   numeric,
  new_price   numeric,
  created_at  timestamptz not null default now(),
  seen        boolean not null default false
);

create table if not exists runs (
  id          bigserial primary key,
  started_at  timestamptz not null default now(),
  finished_at timestamptz,
  status      text not null default 'running',     -- running, done, failed
  summary     jsonb                                -- per-site counts and errors
);

create table if not exists site_status (
  site                 text primary key,
  last_success_at      timestamptz,
  last_error           text,
  consecutive_failures int not null default 0
);

create table if not exists site_sessions (
  site       text primary key,
  state_enc  text not null,                        -- encrypted Playwright storage_state JSON
  updated_at timestamptz not null default now()
);

create index if not exists idx_products_site_in_stock on products (site, in_stock);
create index if not exists idx_products_tier on products (tier);
create index if not exists idx_events_created_at on events (created_at desc);
create index if not exists idx_events_seen_created_at on events (seen, created_at desc);

-- Lock down all tables with Row Level Security; accessed server-side only via service_role.
alter table users enable row level security;
alter table castings enable row level security;
alter table products enable row level security;
alter table events enable row level security;
alter table runs enable row level security;
alter table site_status enable row level security;
alter table site_sessions enable row level security;
