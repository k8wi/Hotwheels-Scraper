-- Hot Wheels Stock Monitor: Supabase Postgres schema
-- Run in Supabase Dashboard -> SQL Editor.

create extension if not exists pgcrypto;

create table if not exists users (
  id         uuid primary key default gen_random_uuid(),
  username   text not null unique,
  password   text not null,
  created_at timestamptz not null default now()
);

create table if not exists addresses (
  id           uuid primary key default gen_random_uuid(),
  user_id      uuid not null references users(id) on delete cascade,
  label        text not null,                      -- e.g. Home, Office
  pincode      text not null,                      -- 6-digit pincode (used by FirstCry, BigBasket)
  address_line text,                               -- optional locality/street for quick-commerce
  lat          double precision,                   -- optional latitude for quick-commerce
  lng          double precision,                   -- optional longitude for quick-commerce
  is_default   boolean not null default false,
  created_at   timestamptz not null default now()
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
  address_id       uuid not null references addresses(id) on delete cascade,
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
  unique (address_id, site, product_id)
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
  address_id  uuid not null references addresses(id) on delete cascade,
  started_at  timestamptz not null default now(),
  finished_at timestamptz,
  status      text not null default 'running',     -- running, done, failed
  summary     jsonb                                -- per-site counts and errors
);

create table if not exists site_status (
  address_id           uuid not null references addresses(id) on delete cascade,
  site                 text not null,
  last_success_at      timestamptz,
  last_error           text,
  consecutive_failures int not null default 0,
  primary key (address_id, site)
);

create table if not exists site_sessions (
  site       text primary key,
  state_enc  text not null,                        -- encrypted Playwright storage_state JSON
  updated_at timestamptz not null default now()
);

create index if not exists idx_addresses_user on addresses (user_id, created_at);
create index if not exists idx_products_address_site_stock on products (address_id, site, in_stock);
create index if not exists idx_products_tier on products (tier);
create index if not exists idx_events_created_at on events (created_at desc);
create index if not exists idx_events_seen_created_at on events (seen, created_at desc);
create index if not exists idx_runs_address_started on runs (address_id, started_at desc);

-- Lock down all tables with Row Level Security; accessed server-side only via service_role.
alter table users enable row level security;
alter table addresses enable row level security;
alter table castings enable row level security;
alter table products enable row level security;
alter table events enable row level security;
alter table runs enable row level security;
alter table site_status enable row level security;
alter table site_sessions enable row level security;
