-- =====================================================================
-- Kullanıcı girişi, roller ve işlem kaydı
--
-- Uygulama kendi kullanıcı tablosunu kullanır (Supabase Auth / auth.users
-- kullanılmaz). Şifreler uygulamada PBKDF2-SHA256 ile özetlenir; düz şifre
-- veritabanına hiç gelmez. Oturum anahtarının yalnızca SHA-256 özeti saklanır.
--
-- Roller (kodda: fatura.auth.ROLES):
--   admin, yonetici, onaylayici, veri_girisi, goruntuleyici
-- İşlem kaydı yalnızca eklenir: backend rolüne UPDATE/DELETE verilmez.
--
-- İlk Admin: tablo boşsa uygulama açılışta FATURA_ADMIN_USER /
-- FATURA_ADMIN_PASSWORD ile oluşturur (veya: python -m fatura.web.users ekle).
--
-- Kodda: fatura.auth.PgAuthRepo
-- Geri alma: supabase/rollback/20261202090000_kullanicilar_down.sql
-- =====================================================================

begin;

create table fatura.kullanicilar (
  id            uuid primary key default gen_random_uuid(),
  kullanici_adi text not null,
  ad_soyad      text not null,
  sifre_ozeti   text not null,
  rol           text not null,
  aktif         boolean not null default true,
  hatali_deneme integer not null default 0,
  kilit_bitis   timestamptz,
  son_giris     timestamptz,
  created_at    timestamptz not null default now(),
  updated_at    timestamptz not null default now(),
  constraint kullanicilar_kullanici_adi_bicimi check (kullanici_adi ~ '^[a-z0-9._-]{3,40}$'),
  constraint kullanicilar_ad_soyad_uzunluk check (char_length(ad_soyad) between 2 and 120),
  constraint kullanicilar_rol check (rol in ('admin', 'yonetici', 'onaylayici', 'veri_girisi', 'goruntuleyici')),
  constraint kullanicilar_sifre_ozeti_bicimi check (sifre_ozeti like 'pbkdf2_sha256$%'),
  constraint kullanicilar_hatali_deneme check (hatali_deneme >= 0)
);

create unique index kullanicilar_kullanici_adi_uk on fatura.kullanicilar (kullanici_adi);

create trigger kullanicilar_updated_at before update on fatura.kullanicilar
  for each row execute function core.updated_at_ayarla();

comment on table fatura.kullanicilar is 'Fatura uygulaması kullanıcıları; rol yetkileri kodda (fatura.auth.ROLES).';
comment on column fatura.kullanicilar.sifre_ozeti is 'PBKDF2-SHA256 özeti (pbkdf2_sha256$tur$tuz$ozet); düz şifre saklanmaz.';


create table fatura.oturumlar (
  token_ozeti  text primary key,
  kullanici_id uuid not null references fatura.kullanicilar (id) on delete cascade,
  olusturma    timestamptz not null default now(),
  bitis        timestamptz not null,
  constraint oturumlar_token_ozeti_bicimi check (token_ozeti ~ '^[0-9a-f]{64}$'),
  constraint oturumlar_sure check (bitis > olusturma)
);

create index oturumlar_kullanici_idx on fatura.oturumlar (kullanici_id);
create index oturumlar_bitis_idx on fatura.oturumlar (bitis);

comment on table fatura.oturumlar is 'Açık oturumlar; oturum anahtarının SHA-256 özeti. Varsayılan süre 30 gün (FATURA_SESSION_DAYS).';


create table fatura.islem_kayitlari (
  id            bigint generated always as identity primary key,
  zaman         timestamptz not null default now(),
  kullanici_id  uuid references fatura.kullanicilar (id) on delete set null,
  kullanici_adi text,
  islem         text not null,
  hedef         text,
  ayrinti       jsonb
);

create index islem_kayitlari_zaman_idx on fatura.islem_kayitlari (zaman desc, id desc);
create index islem_kayitlari_kullanici_idx on fatura.islem_kayitlari (kullanici_adi, zaman desc);
create index islem_kayitlari_islem_idx on fatura.islem_kayitlari (islem, zaman desc);

comment on table fatura.islem_kayitlari is
  'Kim, ne zaman, ne yaptı. Yalnızca eklenir; şifre veya oturum anahtarı yazılmaz.';


-- Yetkiler: en az yetki. İşlem kaydı değiştirilemez/silinemez.
grant select, insert, update on fatura.kullanicilar to fatura_backend;
grant select, insert, delete on fatura.oturumlar to fatura_backend;
grant select, insert on fatura.islem_kayitlari to fatura_backend;
grant usage on all sequences in schema fatura to fatura_backend;

alter table fatura.kullanicilar    enable row level security;
alter table fatura.oturumlar       enable row level security;
alter table fatura.islem_kayitlari enable row level security;

create policy fatura_backend_tum on fatura.kullanicilar for all to fatura_backend using (true) with check (true);
create policy fatura_backend_tum on fatura.oturumlar    for all to fatura_backend using (true) with check (true);
create policy fatura_backend_okur on fatura.islem_kayitlari for select to fatura_backend using (true);
create policy fatura_backend_ekler on fatura.islem_kayitlari for insert to fatura_backend with check (true);

commit;
