-- Geri alma: 20261202090000_kullanicilar.sql
-- DİKKAT: kullanıcılar, açık oturumlar ve tüm işlem kayıtları silinir.
-- İşlem kaydı gerekiyorsa önce dışa aktarın:
--   \copy (select * from fatura.islem_kayitlari order by id) to 'islem_kayitlari.csv' csv header
-- Uygulama bu tablolar olmadan girişe izin vermez; önceki sürüme (Basic auth) dönülmelidir.

begin;

drop table if exists fatura.islem_kayitlari;
drop table if exists fatura.oturumlar;
drop table if exists fatura.kullanicilar;

commit;
