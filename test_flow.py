#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Ağ/Playwright gerektirmeyen akış testleri:  python test_flow.py"""
import asyncio
import sys
import time
from datetime import date

import scraper as S

fails = 0


def check(name, cond, extra=""):
    global fails
    if cond:
        print("ok   ", name)
    else:
        fails += 1
        print("FAIL ", name, extra)


TODAY = date(2026, 12, 3)

# ---------------- bitiş tarihi ----------------
D = [
    ("1 - 31 Aralık 2026 tarihleri arasında geçerlidir.", "2026-12-31"),
    ("1 – 30 Kasım 2026 tarihleri arasında tek seferde 500 TL", "2026-11-30"),
    ("Kampanya Bitiş Tarihi: 31.10.2026", "2026-10-31"),
    ("12.11.2026 (Saat 00.01) – 17.01.2027 (Saat 23.59) kampanya tarihleri arasında", "2027-01-17"),
    ("1 - 31 Ocak tarihleri arasında", "2027-01-31"),          # yılsız, gelecek yıl
    ("1 Aralık 2026 tarihinden itibaren geçerlidir", ""),       # sadece başlangıç
    ("18-29 yaş arası gençlere özel", ""),
]
for text, exp in D:
    got = S.extract_end_date([text], TODAY)
    check(f"tarih: {text[:45]}", got == exp, f"gelen={got!r} beklenen={exp!r}")

old = S.analyze("Atasun'da 300 TL chip-para", "Atasun'da 300 TL chip-para\n1 – 30 Kasım 2026 tarihleri arasında tek seferde 6.000 TL ve üzeri ilk alışverişe 300 TL chip-para.", today=TODAY)
check("süresi dolmuş işaretlenir", old["suresi_dolmus"] is True)
new = S.analyze("Atasun'da 300 TL chip-para", "Atasun'da 300 TL chip-para\n1 – 31 Aralık 2026 tarihleri arasında tek seferde 6.000 TL ve üzeri ilk alışverişe 300 TL chip-para.", today=TODAY)
check("süresi dolmamış", new["suresi_dolmus"] is False and new["bitis"] == "2026-12-31")
check("Atasun alt/ödül/tek seferde", (new["alt_limit"], new["odul"], new["tek_seferde"]) == (6000, 300, True), str(new))
check("Atasun alt_belirsiz değil", new["alt_belirsiz"] is False)

# ---------------- Axess kalıpları ----------------
a1 = S.analyze("Axess’e şimdi başvuranlara 10.000 TL’ye varan chip-para",
               "Axess’e şimdi başvuranlara 10.000 TL’ye varan chip-para\nİlk kez Axess’e başvurarak; yapacağınız her 3.500 TL ve üzeri harcamaya 1.000 TL, toplam 10.000 TL’ye varan chip-para kazanabilirsin\nKampanyaya Juzdan’dan katılmak için Hemen Katıl butonuna tıklayın.", today=TODAY)
check("Axess başvuru: alt/adım/ödül", (a1["alt_limit"], a1["adim_odul"], a1["odul"]) == (3500, 1000, 10000), str(a1))
check("Axess Juzdan etiketi", "Juzdan" in a1["uygulama"])

a2 = S.analyze("Axess’e Özel incehesap.com’da Chip-Para Kazanma Fırsatı!",
               "Axess’e Özel incehesap.com’da Chip-Para Kazanma Fırsatı!\nKampanya kapsamında 1-31 Aralık 2026 tarihleri arasında www.incehesap.com’dan tek seferde yapılacak 30.000 TL ve üzeri ilk alışverişe 1.000 TL chip-para veya 40.000 TL ve üzeri ilk alışverişe 1.500 TL chip-para sunulmaktadır.", today=TODAY)
check("Axess kademeli: alt=30.000, ödül=1.500", (a2["alt_limit"], a2["odul"]) == (30000, 1500), str(a2))

a3 = S.analyze("Bir kampanya 500 TL bonus", "Bir kampanya 500 TL bonus\nBu kampanyada her müşteri bir kez yararlanabilir ve en fazla 500 TL bonus kazanabilir.", today=TODAY)
check("alt bulunamayan sabit ödül -> alt_belirsiz", a3["alt_belirsiz"] is True and a3["alt_limit"] == 0)

# ---------------- sahte sayfalarla akış ----------------
SITE = {}          # url -> detay verisi
LINKS = []         # liste sayfasındaki linkler
CALLS = {"detail": 0, "max_parallel": 0, "now": 0}
GOTOS = []                    # FakePage.goto ile açılan adresler
FAIL_GOTO = set()             # bu adresler açılamaz (hata)
PARTIAL_GOTO = set()          # bu adreslerde zaman aşımı olur ama sayfa kısmen yüklenmiştir
BODY = {"text": "gövde"}      # liste sayfasının metni ("N kampanya bulundu" testi için)
SITEMAPS = {}                  # url -> xml/robots metni; yoksa 404


class FakePage:
    def __init__(self):
        self.url = ""

    async def goto(self, url, **kw):
        GOTOS.append(url)
        self.url = url
        if url in FAIL_GOTO:
            raise RuntimeError("net::ERR_TEST_FAIL")
        if url in PARTIAL_GOTO:
            raise RuntimeError("Timeout 45000ms exceeded")
        if url in SITE and SITE[url] == "ERR":
            raise RuntimeError("timeout")
        if url in SITE and SITE[url] == "REDIRECT":
            self.url = "https://derleme-site.example.com/x"

    async def wait_for_timeout(self, ms):
        await asyncio.sleep(0)

    async def wait_for_load_state(self, *a, **k):
        return None

    async def query_selector(self, sel):
        return None

    async def title(self):
        return "Banka"

    async def inner_text(self, sel):
        return BODY["text"]

    async def content(self):
        return "<html></html>"

    async def screenshot(self, **k):
        return None

    def on(self, *a):
        pass

    def remove_listener(self, *a):
        pass

    async def close(self):
        pass

    async def evaluate(self, script):
        if script is S.LINKS_JS:
            return LINKS
        if script is S.DETAIL_JS:
            CALLS["detail"] += 1
            CALLS["now"] += 1
            CALLS["max_parallel"] = max(CALLS["max_parallel"], CALLS["now"])
            await asyncio.sleep(0.01)
            CALLS["now"] -= 1
            return SITE[self.url]
        if "querySelectorAll" in script:
            return len(LINKS)
        return None


class FakeResp:
    def __init__(self, text):
        self.ok = text is not None
        self._t = text or ""

    async def text(self):
        return self._t


class FakeReq:
    async def get(self, url, **k):
        return FakeResp(SITEMAPS.get(url))


class FakeCtx:
    request = FakeReq()

    async def new_page(self):
        return FakePage()


def page_data(title, body):
    return {"heads": [title], "og": "", "doctitle": "", "img": "",
            "text": "\n".join([title, "Anasayfa", title, body, "x" * 120])}


def setup(n_ok=12, bad=()):
    SITE.clear()
    LINKS.clear()
    for i in range(n_ok):
        u = f"https://www.bonus.com.tr/kampanyalar/k-{i}"
        LINKS.append({"href": u, "text": f"Kampanya {i} 500 TL bonus!", "img": ""})
        SITE[u] = page_data(f"Market alışverişinize {500 + i} TL bonus kampanyası {i}!",
                            "1 - 31 Aralık 2026 tarihleri arasında tek seferde 2.000 TL ve üzeri alışverişe geçerlidir.")
    for u, v in bad:
        LINKS.append({"href": u, "text": "x", "img": ""})
        SITE[u] = v


CFG = S.BANKS[0]


async def run():
    # 1) ilk çalıştırma: hepsi çekilir, eşzamanlı çalışır
    setup(12, bad=[("https://www.bonus.com.tr/kampanyalar/eski-1",
                    page_data("Eski kampanya 400 TL bonus fırsatı", "1 - 30 Kasım 2026 tarihleri arasında geçerlidir."))])
    CALLS.update(detail=0, max_parallel=0, now=0)
    items, info = await S.scrape_bank(FakeCtx(), CFG, [], TODAY)
    check("12 geçerli kampanya, süresi dolan elendi", len(items) == 12 and info["elenen"].get("suresi_dolmus") == 1, str(info))
    check("eşzamanlı çekim (>1 paralel)", CALLS["max_parallel"] > 1, str(CALLS))
    check("bitis alanı yazıldı", all(i["bitis"] == "2026-12-31" for i in items))

    # 2) ikinci çalıştırma: önbellekten gelir (sadece 'sırası gelenler' yeniden çekilir)
    CALLS.update(detail=0, max_parallel=0, now=0)
    items2, info2 = await S.scrape_bank(FakeCtx(), CFG, items, TODAY)
    check("önbellek: çoğu çekilmedi", CALLS["detail"] < 12 and info2["onbellekten"] >= 1, f"{CALLS} {info2}")
    check("önbellekle de 12 kampanya", len(items2) == 12)

    # 3) FULL_REFRESH hepsini çeker
    S.FULL_REFRESH = True
    CALLS.update(detail=0)
    await S.scrape_bank(FakeCtx(), CFG, items, TODAY)
    S.FULL_REFRESH = False
    check("FULL_REFRESH: hepsi çekildi", CALLS["detail"] >= 12, str(CALLS))

    # 4) hata kesici: hiç başarı yokken pes eder (46 dk'lık takılmayı önler)
    setup(0)
    for i in range(30):
        u = f"https://www.bonus.com.tr/kampanyalar/h-{i}"
        LINKS.append({"href": u, "text": "x", "img": ""})
        SITE[u] = "ERR"
    CALLS.update(detail=0)
    items3, info3 = await S.scrape_bank(FakeCtx(), CFG, [], TODAY)
    check("hata kesici: 30 linkin hepsi denenmedi",
          info3["elenen"]["detay_acilamadi"] < 30 and info3["durum"] == "bos", str(info3))

    # 5) liste boşsa
    setup(0)
    items4, info4 = await S.scrape_bank(FakeCtx(), CFG, [], TODAY)
    check("liste boş -> liste_bos", info4["durum"] == "liste_bos")

    # 6) discover: link_re'ye uymayan ama kampanya gibi görünen kart
    setup(0)
    u = "https://www.axess.com.tr/axess/firsatlar/atasun-300-tl-chip-para"
    LINKS.append({"href": u, "text": "Axess’e Özel Atasun’da 300 TL Chip-Para", "img": ""})
    LINKS.append({"href": "https://www.axess.com.tr/axess/kartlar/axess-gold", "text": "Axess Gold kartı", "img": ""})
    SITE[u] = page_data("Axess’e Özel Atasun’da 300 TL Chip-Para", "1 - 31 Aralık 2026 tarihleri arasında tek seferde 6.000 TL ve üzeri ilk alışverişe 300 TL chip-para. Juzdan'dan katılın.")
    axess = next(c for c in S.BANKS if c["name"] == "Axess")
    items5, info5 = await S.scrape_bank(FakeCtx(), axess, [], TODAY)
    check("discover: kampanya kartı bulundu, kart ürünü alınmadı",
          info5["bulunan_link"] == 1 and len(items5) == 1 and items5[0]["uygulama"] == ["Juzdan"], str(info5))

    # 7) sitemap: listede olmayan kampanya linkleri de bulunur; eski lastmod ve hariç tutulanlar elenir
    setup(3)
    BODY["text"] = "gövde"
    for n in ("a", "b"):
        u = f"https://www.bonus.com.tr/kampanyalar/sm-{n}"
        SITE[u] = page_data(f"Sitemap kampanyası {n} 400 TL bonus fırsatı", "1 - 31 Aralık 2026 tarihleri arasında geçerlidir.")
    SITEMAPS["https://www.bonus.com.tr/robots.txt"] = "User-agent: *\nSitemap: https://www.bonus.com.tr/sitemap.xml\n"
    SITEMAPS["https://www.bonus.com.tr/sitemap.xml"] = (
        "<urlset>"
        "<url><loc>https://www.bonus.com.tr/kampanyalar/sm-a</loc><lastmod>2026-11-20</lastmod></url>"
        "<url><loc>https://www.bonus.com.tr/kampanyalar/sm-b</loc></url>"
        "<url><loc>https://www.bonus.com.tr/kampanyalar/cok-eski</loc><lastmod>2024-01-01</lastmod></url>"
        "<url><loc>https://www.bonus.com.tr/kampanyalar/sektor/market</loc></url>"
        "<url><loc>https://www.bonus.com.tr/kampanyalar/k-0</loc></url>"
        "<url><loc>https://baska-site.com/kampanyalar/x</loc></url>"
        "</urlset>")
    items7, info7 = await S.scrape_bank(FakeCtx(), CFG, [], TODAY)
    check("sitemap: 2 yeni link eklendi (eski/sektör/başka site/tekrar elendi)",
          info7["sadece_sitemap"] == 2 and info7["listeden"] == 3 and len(items7) == 5, str(info7))
    SITEMAPS.clear()

    # 8) sitenin "N kampanya bulundu" dediği sayı ile karşılaştırma
    setup(12)
    BODY["text"] = "Güncel kampanyalar\n195 kampanya bulundu.\nMarket"
    items8, info8 = await S.scrape_bank(FakeCtx(), CFG, [], TODAY)
    check("eksik olabilir: site 195 diyor, 12 bulundu", info8.get("sitenin_dedigi") == 195 and info8.get("eksik_olabilir") is True, str(info8))
    BODY["text"] = "12 kampanya bulundu"
    items8b, info8b = await S.scrape_bank(FakeCtx(), CFG, [], TODAY)
    check("tam: site 12 diyor, 12 bulundu -> uyarı yok", "eksik_olabilir" not in info8b, str(info8b))
    BODY["text"] = "gövde"
    check("alt_limit_okunamayan sayacı var", "alt_limit_okunamayan" in info8b)

    # 9) robots.txt: Disallow edilen adres hiç açılmaz
    S.ROBOTS_CACHE.clear()
    setup(3)
    ban = "https://www.bonus.com.tr/kampanyalar/yasak-kampanya"
    LINKS.append({"href": ban, "text": "x", "img": ""})
    SITE[ban] = page_data("Yasak kampanya 500 TL bonus fırsatı", "1 - 31 Aralık 2026 tarihleri arasında geçerlidir.")
    SITEMAPS["https://www.bonus.com.tr/robots.txt"] = "User-agent: *\nDisallow: /kampanyalar/yasak\n"
    CALLS.update(detail=0)
    items9, info9 = await S.scrape_bank(FakeCtx(), CFG, [], TODAY)
    check("robots.txt: yasaklı adres açılmadı, diğerleri alındı",
          info9["elenen"].get("robots_engelli") == 1 and len(items9) == 3 and CALLS["detail"] == 3, f"{info9} {CALLS}")
    SITEMAPS.clear()
    S.ROBOTS_CACHE.clear()

    # 10) resmî olmayan siteye yönlendiren sayfa alınmaz
    setup(2)
    red = "https://www.bonus.com.tr/kampanyalar/yonlendirme"
    LINKS.append({"href": red, "text": "x", "img": ""})
    SITE[red] = "REDIRECT"
    items10, info10 = await S.scrape_bank(FakeCtx(), CFG, [], TODAY)
    check("resmî olmayan siteye yönlenen sayfa elendi", len(items10) == 2 and info10["elenen"].get("detay_acilamadi") == 1, str(info10))

    # 11) yedek liste sayfaları: ana liste azsa gezilir, yeterliyse GEZİLMEZ (zaman tasarrufu)
    cfg_fb = dict(CFG, fallback_list_urls=["https://www.bonus.com.tr/kampanyalar/yedek-liste"])
    S.ROBOTS_CACHE.clear()
    setup(3)
    GOTOS.clear()
    await S.scrape_bank(FakeCtx(), cfg_fb, [], TODAY)
    check("ana liste az (3 < 10): yedek sayfa gezildi", "https://www.bonus.com.tr/kampanyalar/yedek-liste" in GOTOS, str(GOTOS[:4]))
    setup(12)
    GOTOS.clear()
    await S.scrape_bank(FakeCtx(), cfg_fb, [], TODAY)
    check("ana liste yeterli (12): yedek sayfa gezilmedi", "https://www.bonus.com.tr/kampanyalar/yedek-liste" not in GOTOS, str(GOTOS[:4]))

    # 12) liste tamamlandı ama DETAY aşamasında süre yetmedi: çekilemeyenler önceki taze kayıtla ('eski') korunur
    setup(6)
    first, _ = await S.scrape_bank(FakeCtx(), CFG, [], TODAY)
    real_fetch_many = S.fetch_many
    async def no_time(ctx, bank, todo, today, deadline):       # süre bitmiş gibi: hiçbir detay açılmaz
        return [], S.Counter(), set()
    S.fetch_many = no_time
    S.FULL_REFRESH = True
    items12, info12 = await S.scrape_bank(FakeCtx(), CFG, first, TODAY)
    S.FULL_REFRESH = False
    S.fetch_many = real_fetch_many
    check("süre yetmedi: kayıtlar 'eski' işaretiyle korundu, yarım kaldı bildirildi",
          len(items12) == 6 and all(i.get("eski") for i in items12) and info12.get("yarim_kaldi") == 6,
          str(info12))

    # 13) liste sayfası açılamazsa gerçek hata mesajı kaydedilir
    S.ROBOTS_CACHE.clear()
    setup(3)
    FAIL_GOTO.add("https://www.bonus.com.tr/kampanyalar")
    _i, info13 = await S.scrape_bank(FakeCtx(), CFG, [], TODAY)
    FAIL_GOTO.clear()
    check("liste açılamadı: neden ('acilamadi') ve teknik mesaj kaydedildi",
          info13["durum"] == "liste_bos" and "acilamadi" in info13["sorunlar"] and "ERR_TEST_FAIL" in info13.get("mesaj", ""), str(info13))

    # 14) zaman aşımı ama sayfa kısmen yüklendi (bağlantılar var): devam edilir
    setup(12)
    PARTIAL_GOTO.add("https://www.bonus.com.tr/kampanyalar")
    items14, info14 = await S.scrape_bank(FakeCtx(), CFG, [], TODAY)
    PARTIAL_GOTO.clear()
    check("yarım yüklenen liste: içerik varsa devam edildi (12 kampanya)", info14["durum"] == "ok" and len(items14) == 12, str(info14))

    # 15) "ilk görülme": yeni kampanya damga alır, bilinenlerde eski damga KORUNUR, damgasız (eskiden beri var) kalır
    S.ROBOTS_CACHE.clear()
    setup(4)
    S.RUN_TS = "2026-12-07T10:00:00+03:00"
    run1, _i1 = await S.scrape_bank(FakeCtx(), CFG, [], TODAY)
    check("ilk çalıştırma: hepsi aynı çalıştırma damgasını alır", len(run1) == 4 and all(i.get("ilk_gorulme") == "2026-12-07T10:00:00+03:00" for i in run1))
    # ikinci çalıştırma: 2 yeni adres geldi; hepsi yeniden çekilir (FULL_REFRESH)
    setup(6)
    S.RUN_TS = "2026-12-08T10:00:00+03:00"
    S.FULL_REFRESH = True
    run2, _i2 = await S.scrape_bank(FakeCtx(), CFG, run1, TODAY)
    S.FULL_REFRESH = False
    stamps = {i["link"]: i.get("ilk_gorulme") for i in run2}
    old_links = {i["link"] for i in run1}
    check("yeniden çekilen eski kampanyalarda ilk görülme KORUNDU",
          all(stamps[l] == "2026-12-07T10:00:00+03:00" for l in old_links if l in stamps) and len(old_links & set(stamps)) == 4, str(stamps))
    check("yeni gelen 2 kampanya yeni damga aldı",
          sum(1 for l, v in stamps.items() if v == "2026-12-08T10:00:00+03:00") == 2, str(stamps))
    # üçüncü: damgasız (eski sürümden gelen) kayıtlar yeniden çekilince 'yeni' SAYILMAZ
    legacy = [{k: v for k, v in i.items() if k != "ilk_gorulme"} for i in run2]
    S.RUN_TS = "2026-12-09T10:00:00+03:00"
    S.FULL_REFRESH = True
    run3, _i3 = await S.scrape_bank(FakeCtx(), CFG, legacy, TODAY)
    S.FULL_REFRESH = False
    check("damgasız eski kayıtlar yeniden çekilince 'yeni' sayılmaz (alan boş kalır)", len(run3) == 6 and not any(i.get("ilk_gorulme") for i in run3))
    S.RUN_TS = ""



# ---------------- çoklu kategori (şarj) ----------------
def cats(title, body, sektor):
    t = "\n".join([title, "Anasayfa", title, f"Sektör: {sektor} / Marka: Bonus", body])
    a = S.analyze(title, t, today=TODAY)
    return a["kategori"], a["kategoriler"]

k, ks = cats("Trugo istasyonlarında 250 TL bonus!", "Trugo şarj istasyonlarında tek seferde 500 TL ve üzeri şarj işlemine 250 TL bonus.", "Akaryakıt")
check("sektör Akaryakıt olan Trugo -> akaryakıt + şarj", k == "akaryakit" and "sarj" in ks, f"{k} {ks}")

k, ks = cats("Shell Recharge ile 150 TL bonus", "Elektrikli araç sahipleri Shell Recharge istasyonlarında 150 TL bonus kazanır.", "Akaryakıt")
check("Shell Recharge -> şarj içeriyor", "sarj" in ks, f"{k} {ks}")

k, ks = cats("ZES ile şarj ederken 300 TL bonus", "ZES şarj noktalarında geçerlidir.", "Akaryakıt")
check("ZES -> şarj içeriyor", "sarj" in ks, f"{k} {ks}")

k, ks = cats("Elektronik alışverişinize 500 TL bonus", "Telefon şarj cihazı ve kulaklık gibi ürünlerde geçerlidir.", "Elektronik")
check("telefon şarj cihazı şarj sayılmaz", "sarj" not in ks, f"{k} {ks}")

k, ks = cats("Opet akaryakıt alımlarına %5 indirim", "Opet istasyonlarında geçerlidir.", "Akaryakıt")
check("saf akaryakıt şarj olmaz", ks == ["akaryakit"], f"{k} {ks}")

# ---------------- isteğe bağlı AI birleştirme ----------------
item = {"kategori": "genel", "kategoriler": ["genel"]}
out = S.merge_ai(dict(item), ["sarj", "akaryakit"])
check("AI: genel ise birincil olur, kategoriler birleşir", out["kategori"] == "sarj" and out["kategoriler"] == ["genel", "sarj", "akaryakit"] and out["ai"])
item2 = {"kategori": "akaryakit", "kategoriler": ["akaryakit"]}
out2 = S.merge_ai(dict(item2), ["sarj"])
check("AI: birincil değişmez, ek kategori eklenir", out2["kategori"] == "akaryakit" and out2["kategoriler"] == ["akaryakit", "sarj"])
check("AI: boş öneri -> değişmez", S.merge_ai(dict(item2), None) == item2)

S.AI_KEY = "test"
S._http_post_json = lambda url, h, p, timeout=20: {"content": [{"type": "text", "text": 'Tabii: {"kategoriler": ["sarj", "uydurma"]}'}]}
check("AI: yanıt ayrıştırılır, izinsiz kategori atılır", S.ai_categories("t", "s") == ["sarj"])
S._http_post_json = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("ağ yok"))
check("AI: hata -> None (akış bozulmaz)", S.ai_categories("t", "s") is None)
S.AI_KEY = ""
check("AI: anahtar yoksa çağrı yok", S.ai_categories("t", "s") is None)


check("parse_claimed_count", S.parse_claimed_count("195 kampanya bulundu.") == 195
      and S.parse_claimed_count("Toplam 48 kampanya") == 48 and S.parse_claimed_count("yok") == 0)
check("tip: sayısal ödülü olmayan 'Bonus'la' başlığı puan sayılmaz",
      S.analyze("Fenerbahçe Bonus'la maçlarda öncelikli bilet hakkı!", "Fenerbahçe Bonus'la maçlarda öncelikli bilet hakkı!\nKampanya Passolig üzerinden geçerlidir.", today=TODAY)["tip"] == "diger")

# ---------------- resmî kaynak kısıtı ----------------
check("is_official: 9 resmî site evet", all(S.is_official(u) for u in [
    "https://www.bonus.com.tr/kampanyalar", "https://www.vakifbank.com.tr/tr/kampanyalar",
    "https://www.akbank.com/kampanyalar", "https://www.axess.com.tr/axess/kampanyalar",
    "https://www.paraf.com.tr/tr/kampanyalar.html", "https://www.cepteteb.com.tr/kampanyalar",
    "https://www.enpara.com/kampanyalar", "https://www.qnb.com.tr/kampanyalar",
    "https://www.getirfinans.com/kampanyalar/"]))
check("is_official: derleme/karşılaştırma siteleri hayır", not any(S.is_official(u) for u in [
    "https://www.hesapkurdu.com/kredi-karti/kampanyalar/bonus", "https://teklifimgelsin.com/x",
    "https://evil-bonus.com.tr.example.com/x", "https://notbonus.com.tr/x", "https://www.vakifkart.com.tr.evil.com/kampanyalar"]))
check("vakifkart.com.tr (VakıfBank'ın kendi sitesi) resmî; VakıfBank'a bağlı",
      S.is_official("https://www.vakifkart.com.tr/kampanyalar")
      and S.belongs(next(c for c in S.BANKS if c["name"] == "VakıfBank"), "https://www.vakifkart.com.tr/kampanyalar/market-kampanyasi")
      and not S.belongs(next(c for c in S.BANKS if c["name"] == "VakıfBank"), "https://www.vakifkart.com.tr/kampanyalar/sayfa/2"))
check("BANKS: her list_url resmî", all(S.is_official(u) for c in S.BANKS for u in c["list_urls"]))
check("BANKS: tam 9 banka, Juzdan ayrı kaynak değil", [c["name"] for c in S.BANKS] ==
      ["Garanti Bonus", "VakıfBank", "Akbank", "Axess", "Halkbank Paraf", "TEB", "Enpara", "QNB", "GetirFinans"])
teb = next(c for c in S.BANKS if c["name"] == "TEB")
check("eski TEB çöp kayıtları elenir (teb.com.tr/sizin-icin/...)",
      not S.belongs(teb, "https://www.teb.com.tr/sizin-icin/vadesiz-hesaplar/")
      and S.belongs(teb, "https://www.cepteteb.com.tr/kampanyalar/market-kampanyasi"))
ak = next(c for c in S.BANKS if c["name"] == "Akbank")
check("Akbank adres kalıpları (doğrulanan iki biçim)",
      S.belongs(ak, "https://www.akbank.com/kampanyalar/axess-chip-para-kampanyasi")
      and S.belongs(ak, "https://www.akbank.com/tr-tr/kampanyalar/Sayfalar/axess-ogrenci-karti-kampanyasi.aspx")
      and not S.belongs(ak, "https://www.akbank.com/tr-tr/kampanyalar/sayfalar/default.aspx")
      and not S.belongs(ak, "https://www.akbank.com/kampanyalar"))

# ---------------- kademeler / SMS ----------------
k = S.analyze("Bonus'a özel beyaz eşya ve elektronik alışverişlerinize 1.750 TL bonus!",
              "\n".join(["Bonus'a özel beyaz eşya ve elektronik alışverişlerinize 1.750 TL bonus!", "Anasayfa", "Bonus'a özel beyaz eşya ve elektronik alışverişlerinize 1.750 TL bonus!", "Sektör: Beyaz Eşya / Marka: Bonus",
                          "Tek seferde 15.000 TL - 49.999 TL arası alışverişlerinize 1.250 TL, 50.000 TL - 99.999 TL arası alışverişlerinize 1.500 TL, 100.000 TL ve üzeri alışverişlerinize 1.750 TL bonus kazanabilirsiniz."]), today=TODAY)
check("kademeli: alt=15.000, üst limit YOK, ödül=1.750, 3 kademe",
      (k["alt_limit"], k["ust_limit"], k["odul"], k["kademeler"]) == (15000, 0, 1750, [[15000, 1250], [50000, 1500], [100000, 1750]]), str(k))
t = S.analyze("Giyim alışverişine 500 TL bonus!", "\n".join(["Giyim alışverişine 500 TL bonus!", "Anasayfa", "Giyim alışverişine 500 TL bonus!", "Sektör: Giyim / Marka: Bonus Genç",
              "İlk harcamadan önce BonusFlaş'tan \"Hemen Katıl\" tıklanmalı ya da \"GIYIMGENC\" yazıp 3340'a SMS gönderilmesi gereklidir."]), today=TODAY)
check("SMS katılım kodu çıkarıldı", (t["sms_kod"], t["sms_no"], t["katilim"]) == ("GIYIMGENC", "3340", "gerekli"), str(t))
check("okul taksit: gerçek aralık üst limit olarak KALIR",
      S.analyze("Okul ödemelerinize ücretsiz 3 taksit!", "Okul ödemelerinize ücretsiz 3 taksit!\nAnasayfa\nOkul ödemelerinize ücretsiz 3 taksit!\n5.000 TL - 2.500.000 TL tutarları arasında 3 taksite bölünecektir.", today=TODAY)["ust_limit"] == 2500000)

# ---------------- ekran görüntüsünden çıkan hatalar ----------------
def fin(title, rules=(), sek=""):
    txt = "\n".join([title, "Anasayfa", title, f"Sektör: {sek} / Marka: Bonus" if sek else "", "NASIL KAZANIRIM?"] + list(rules))
    return S.analyze(title, txt, today=TODAY)

d = fin("Bonus Çarşı DeFacto'da 2.500 TL'ye 500 TL bonus!", [], "Giyim")
check("\"X TL'ye Y TL bonus\": alt=2.500, ödül=500 (2.500 değil)", (d["alt_limit"], d["odul"]) == (2500, 500), str(d))
d = fin("Her 1.000 TL'ye 100 TL bonus!", ["Toplam 400 TL bonus kazanılabilir."])
check("adım kampanyası: başlıkta tavan yoksa kural metninden alınır", (d["alt_limit"], d["adim_odul"], d["odul"]) == (1000, 100, 400), str(d))
d = fin("Yapı market ve ısıtma-soğutmada 1.500 TL bonus!", ["Tek seferde 24.999 TL üzeri alışverişlerinize 400 TL, 49.999 TL üzeri alışverişlerinize 600 TL, 74.999 TL üzeri 1.000 TL bonus kazanabilirsiniz."], "Yapı Sektörü")
check("kademe eşikleri 24.999 -> 25.000 olur", [k[0] for k in d["kademeler"]] == [25000, 50000, 75000] and d["alt_limit"] == 25000, str(d))

# eski veri taşıma kuralı
check("taşıma: Gemini dönemi kayıt (surum yok) taşınmaz", not S._carry_ok({"link": "x"}, TODAY))
check("taşıma: güncel ve taze kayıt taşınır", S._carry_ok({"surum": 3, "son_kontrol": "2026-12-01"}, TODAY))
check("taşıma: 7 günden eski kayıt taşınmaz", not S._carry_ok({"surum": 4, "son_kontrol": "2026-11-20"}, TODAY))

paraf = next(c for c in S.BANKS if c["name"] == "Halkbank Paraf")
check("Paraf: 1 ana liste + 14 yedek kategori sayfası, hepsi resmî",
      len(paraf["list_urls"]) == 1 and len(paraf["fallback_list_urls"]) == 14
      and all(S.is_official(u) for u in paraf["list_urls"] + paraf["fallback_list_urls"]))
check("Paraf: kampanya detay adresi kabul edilir", S.belongs(paraf, "https://www.paraf.com.tr/tr/kampanyalar/market/migros-kampanyasi.html"))

# ---------------- ekran görüntülerinden çıkan hatalar (Akbank / TEB / Paraf / Enpara) ----------------
check("başlık: 'Kampanya Detayları:' (iki nokta üstüste) genel başlık sayılır",
      S.choose_title(["Kampanya Detayları:", "Akbank Kart ile Market Harcamalarınıza 500 TL Chip-para!"]) == "Akbank Kart ile Market Harcamalarınıza 500 TL Chip-para!")
check("başlık: 'CEPTETEB KAMPANYALARI' liste başlığı elenir",
      S.choose_title(["CEPTETEB KAMPANYALARI", "Kiralarsın'da %10 İndirim Ayrıcalığı"]) == "Kiralarsın'da %10 İndirim Ayrıcalığı")

def cat(title, lead="", url=""):
    txt = "\n".join([title, "Anasayfa", title, lead])
    a = S.analyze(title, txt, today=TODAY, url=url)
    return a

a = cat("%0 Faizli Taksitli Avans Kampanyası", "200 TL ile 25.000 TL arası nakit avans çekebilirsiniz. 25.000 TL'ye kadar faizsiz.")
check("kredi/avans: bankacılık, ödül YOK (25.000 TL kredi limiti 'kazanç' sayılmaz)", a["kategori"] == "bankacilik" and a["odul"] == 0 and a["tip"] == "kredi", str(a))
a = cat("SGK Emeklilerine Özel Taksit ve %30 İndirim Kampanyası")
check("bankacılık: indirim kelimesi varsa ödül/yüzde korunur", a["kategori"] == "bankacilik" and a["yuzde"] == 30, str(a))
a = cat("Oyun Platformları Kampanyası", "Axess Öğrenci kartı sahipleri için. Öğrenci indirimi.")
check("'Oyun Platformları' + giriş metninde 'öğrenci' -> dijital (eğitim DEĞİL)", a["kategori"] == "dijital", str(a))
a = cat("Kampanya", "Bu kampanyada öğrenci kartınızla yapacağınız harcamalarda geçerlidir.")
check("sadece giriş metninde tek zayıf eşleşme -> genel (yanlış kategori riski)", a["kategori"] == "genel", str(a))
check("ChatGPT ve Gemini üyelik -> dijital", cat("ChatGPT ve Gemini üyelik ücretlerinizin 250 TL'si bizden!")["kategori"] == "dijital")
check("Uber yolculuk -> seyahat", cat("Uber yolculuklarınızın 200 TL'si bizden!")["kategori"] == "seyahat")
check("'taksit' kelimesi taksi sanılmaz", cat("Mavi'de peşin fiyatına 6 taksit")["kategori"] != "seyahat")
check("oyuncak 'oyun' sanılmaz (dijital değil)", cat("Kitap, kırtasiye ve oyuncak alışverişlerinize 1.000 TL")["kategori"] != "dijital")
check("Otomate -> otomotiv", cat("Otomate'de 1.000 TL İndirim!")["kategori"] == "otomotiv")
check("sigorta taksit -> fatura & vergi", cat("Sigorta Taksit Kampanyası")["kategori"] == "fatura")
a = cat("Tek seferde yapılacak 2.500 TL ve üzeri harcamanıza 150 TL ParafPara", "restoran kafe yemek", url="https://www.paraf.com.tr/tr/kampanyalar/market/migros-kampanyasi.html")
check("Paraf: kategori sitenin kendi adresinden (market), metindeki 'restoran' değil", a["kategori"] == "market", str(a))
check("category_from_url: yalnızca Paraf ve doğru yapı",
      S.category_from_url("https://www.paraf.com.tr/tr/kampanyalar/kafe-ve-restoran/x.html") == "restoran"
      and S.category_from_url("https://www.bonus.com.tr/kampanyalar/x") is None
      and S.category_from_url("https://www.paraf.com.tr/tr/kampanyalar/akaryakit.html") is None)

# kademeler
a = cat("Beyaz eşya, elektronik ve bilgisayarda tek seferde 15.000 TL ve üzeri harcamaya 5.000 TL'ye varan ParafPara",
        "15.000 TL - 39.999 TL arası harcamaya 1.000 TL, 40.000 TL - 99.999 TL arası harcamaya 2.500 TL, 100.000 TL ve üzeri harcamaya 5.000 TL ParafPara kazanılır.")
check("kademe: 'X TL'ye varan' kademe ödülü sayılmaz; ödül eşikle artar",
      a["kademeler"] == [[15000, 1000], [40000, 2500], [100000, 5000]], str(a["kademeler"]))
a = cat("Tek seferde yapılacak 15.000 TL ile 29.999 TL arasındaki ilk harcamaya 1.000 TL, 30.000 ile 74.999 TL arasındaki ilk harcamaya 1.500 TL ParafPara")
check("kademe: '30.000 ile 74.999 TL arasındaki' (ilk sayıda TL yok) doğru okunur",
      [k[0] for k in a["kademeler"]] == [15000, 30000], str(a["kademeler"]))

# bütçe formülü
check("bank_share: ilk banka tam pay alır (600 sn)", S.bank_share(1140, 9) == 600)
check("bank_share: dördüncü banka eski formüldeki ~190 sn yerine ~370 sn", S.bank_share(670, 6) == 370, str(S.bank_share(670, 6)))
check("bank_share: süre azsa en az 120 sn", S.bank_share(200, 5) == 120)
check("bank_share: son banka kalan sürenin tamamını (en çok 600) alır", S.bank_share(500, 1) == 500)

# ---------------- ikinci şans / birleştirme / tekrar temizliği ----------------
check("needs_retry: boş/hatalı evet, başarılı hayır",
      S.needs_retry({"durum": "liste_bos"}) and S.needs_retry({"durum": "bos"}) and S.needs_retry({"durum": "hata"})
      and not S.needs_retry({"durum": "ok"}) and not S.needs_retry({"durum": "sure_doldu"}))
prev = [{"link": "https://www.axess.com.tr/kampanya/a", "baslik": "A", "bitis": "2027-01-01", "surum": 6, "son_kontrol": "2026-12-05"}]
fr, inf = S.finalize_bank([], {"durum": "liste_bos"}, prev, set(), TODAY)
check("finalize: taze yoksa önceki kayıt 'eski' korunur", len(fr) == 1 and fr[0]["eski"] and inf["durum"].endswith("_eski_veri_korundu") and inf["korunan"] == 1, str(inf))
fr, inf = S.finalize_bank([{"link": "x", "baslik": "B"}], {"durum": "ok"}, prev, set(), TODAY)
check("finalize: taze varsa eski eklenmez", len(fr) == 1 and "eski" not in fr[0] and inf["durum"] == "ok")
d = S.dedupe_items([
    {"banka": "TEB", "baslik": "Auto King'de %20 indirim!", "yuzde": 20, "bitis": "2026-12-31", "link": "a", "eski": True},
    {"banka": "TEB", "baslik": "AUTO KING'DE %20 İNDİRİM!", "yuzde": 20, "bitis": "2026-12-31", "link": "b"},
    {"banka": "TEB", "baslik": "Auto King'de %20 indirim!", "yuzde": 25, "bitis": "2026-12-31", "link": "c"},
    {"banka": "Enpara", "baslik": "Auto King'de %20 indirim!", "yuzde": 20, "bitis": "2026-12-31", "link": "d"}])
check("dedupe: aynı banka+başlık+sayılar teke iner (taze olan kalır); farklı sayı/banka korunur",
      [x["link"] for x in d] == ["b", "c", "d"], str([x["link"] for x in d]))

# ---------------- başlıklar ----------------
check("başlık: gizli (sıfır genişlikli) karakterli 'Kampanya Detayları' elenir",
      S.choose_title(["Kampanya\u200b Detayları", "Ücretsiz Havale Avantajı"]) == "Ücretsiz Havale Avantajı")
check("başlık: 'Kampanya Detay Bilgileri' elenir", S.choose_title(["Kampanya Detay Bilgileri", "Hepsipay İhtiyaç Kredisi Kampanyası"]) == "Hepsipay İhtiyaç Kredisi Kampanyası")
check("title_from_url: adres adından başlık", S.title_from_url("https://www.akbank.com/kampanyalar/ucretsiz-havale-avantaji") == "Ucretsiz havale avantaji")
it, why = S.build_campaign("Halkbank Paraf", "https://www.paraf.com.tr/tr/kampanyalar/market/x.html",
        {"text": "Yeni Yıla Özel Market Alışverişlerinize Toplam 2.000 TL'ye varan ParafPara", "img": ""},
        {"heads": ["Tek seferde yapılacak 2.500 TL ve üzeri harcamanıza 150 TL, toplam 1.500 TL ParafPara"], "og": "", "doctitle": "",
         "img": "", "text": "x\nTek seferde yapılacak 2.500 TL ve üzeri harcamanıza 150 TL, toplam 1.500 TL ParafPara\n1 - 31 Aralık 2026 tarihleri arasında geçerlidir." + " yeterince uzun metin" * 10}, TODAY)
check("Paraf: başlık bankanın kendi kart başlığı (kısa), kural cümlesi değil",
      it is not None and it["baslik"].startswith("Yeni Yıla Özel Market"), str(it and it["baslik"]))
it, why = S.build_campaign("Akbank", "https://www.akbank.com/kampanyalar/ucretsiz-havale-avantaji",
        {"text": "Kampanya Detayları", "img": ""},
        {"heads": ["Kampanya Detayları"], "og": "", "doctitle": "Kampanya Detayları", "img": "",
         "text": "Kampanya Detayları\nHavale işlemlerinde ücret alınmaz. 1 - 31 Aralık 2026 tarihleri arasında geçerlidir." + " metin" * 30}, TODAY)
check("genel başlıkların hepsi elenirse adres adı kullanılır (kampanya kaybolmaz)", it is not None and it["baslik"].lower().startswith("ucretsiz havale"), str(it and it["baslik"]))

# ---------------- kategori düzeltmeleri (ekran görüntülerinden) ----------------
def c2(title, lead=""):
    return S.analyze(title, "\n".join([title, "Anasayfa", title, lead]), today=TODAY)
check("'Mastercard ileTrendyol'da' bitişik yazım -> e-ticaret", c2("Mastercard ileTrendyol'da 3.000 TL'ye varan indirim!")["kategori"] == "eticaret")
a = c2("Decathlon'da 6 taksit", "Kampanya kapsamında faiz ve komisyon uygulanmaz. Vadeli işlemler hariçtir. Kredi kartı ile peşin fiyatına 6 taksit.")
check("'Decathlon 6 taksit': giriş metnindeki 'komisyon/vadeli/kredi' bankacılık yapmaz, 'Kredi/Faiz' etiketi YOK",
      a["kategori"] != "bankacilik" and a["tip"] != "kredi", str(a["kategori"]) + " " + a["tip"])
a = c2("Kazanan Akbanklı", "Maaşını Akbank'a taşıyanlara 1.000 TL ve üzeri her işleme, toplam 15.000 TL ödül. Emekli promosyonu dahildir.")
check("'Kazanan Akbanklı': başlıkta kanıt yok -> bankacılık/kredi DEĞİL, ödül korunur", a["kategori"] != "bankacilik" and a["tip"] != "kredi", str(a))
a = c2("Aylık %2,99 faiz oranı ile Nakit Avans fırsatı!", "500 TL ile 25.000 TL arası nakit avans.")
check("nakit avans: kredi, yüzde (faiz oranı) kazanç sayılmaz", a["kategori"] == "bankacilik" and a["yuzde"] == 0 and a["odul"] == 0 and a["tip"] == "kredi", str(a))
check("'faiz oranıyla ... taksitlendirebilirsiniz' -> bankacılık", c2("Ekstrelerinizi aylık %3,25 faiz oranıyla 2-4 ay arası erteleyebilir veya 2-12 ay arasında taksitlendirebilirsiniz!")["kategori"] == "bankacilik")
check("getirmarket -> market", c2("getirmarket'te ₺750 indirim kazan!")["kategori"] == "market")
a = c2("Vadeli Mevduat Tanışma Kampanyası")
check("mevduat: kredi tipi, ödül yok", a["kategori"] == "bankacilik" and a["odul"] == 0)

# ---------------- hedef kitle (genç / öğrenci / emekli / ticari ...) ----------------
def aud(title, *lines):
    txt = "\n".join([title, "Anasayfa", title] + list(lines))
    return S.analyze(title, txt, today=TODAY)["hedef"]

check("hedef: 'Bonus Genç'le ...' -> genç", aud("Bonus Genç'le market alışverişlerine 400 TL, QR ile 550 TL bonus!") == ["genc"])
check("hedef: 'gençlere özel' -> genç", aud("Bonus'tan gençlere özel Starbucks'ta300 TL bonus!") == ["genc"])
check("hedef: başlıkta yok ama metinde '12 - 29 yaş arası gençlere özel' -> genç",
      aud("Bonus'tan Domino's'ta 400 TL bonus!", "12 - 29 yaş arası gençlere özel Bonus üye iş yerlerinden her 1.000 TL ve üzeri harcamaya 100 TL.") == ["genc"])
check("hedef: 'Bonus Genç dahildir' (kart listesi satırı) genel kampanyayı genç YAPMAZ",
      aud("Market alışverişinize 1.250 TL bonus!", "Kampanyaya Bonus, Bonus Gold, Bonus Platinum ve Bonus Genç kartlar dahildir.") == [])
check("hedef: öğrenci + yeni müşteri", aud("Axess Öğrenci kartına şimdi başvuran Akbanklılar, 1.200 TL'ye varan chip-para kazanıyor!") == ["ogrenci", "yeni"])
check("hedef: emekli", aud("SGK Emeklilerine Özel Taksit ve İndirim Kampanyası") == ["emekli"])
check("hedef: ticari (VakıfBank + Paraf Esnaf + Axess Business)",
      aud("Ticari kredi kartı ile alışverişlerinize PeşineTaksit Fırsatları!") == ["ticari"]
      and aud("Paraf Esnaf ile Market ve Gıda Harcamalarınıza 700 TL ParafPara") == ["ticari"]
      and aud("Axess Business Kredi Kartı Kampanyası") == ["ticari"])
check("hedef: veli + genç + banka kartı (Encard Genç harçlık kartı)",
      aud("Tanıdığınız diğer velilere de Encard Genç harçlık kartını tavsiye edin, 50.000 TL'ye varan ödül kazanın!") == ["genc", "cocuk", "banka_karti"])
check("hedef: banka kartı (Bankomat)", aud("TROY Bankomat Kart ile akaryakıt alışverişlerinize 400 TL Bankomat Para!") == ["banka_karti"])
check("hedef: yeni müşteri / ilk kredi kartı başvurusu", aud("Bankamızdan ilk kredi kartını Parafly olarak alacak müşterilerimize özel 5.000 ParafPara hediye, Hemen Başvurun!") == ["yeni"])
check("hedef: herkese açık kampanya boş liste (market, 'ilk internet alışverişi', üniversite kantini)",
      aud("Market alışverişinize 1.250 TL, BonusFlaş ile ödemeye 1.300 TL bonus!") == []
      and aud("Bonus Platinum'la ilk internet alışverişinize 150 TL bonus!") == []
      and aud("Beykent Üniversitesi kantininde %20 indirim!") == [])
check("hedef: kart başvuru kategorisi -> yeni", "yeni" in aud("İlk Bonus kartın BJK Bonus olsun1.000 TL bonus kazan!"))

# ---------------- marka sözlüğü: 'Genel'e düşen markalı kampanyalar ----------------
BR = [("Madame Coco'da 400 TL chip-para!", "eticaret"), ("Axess'e özel Damat Tween'de 2.000 TL Chip-Para!", "giyim"),
      ("Lassa'da 7 aya varan taksit fırsatı!", "otomotiv"), ("Korkmaz'da 750 TL chip-para!", "eticaret"),
      ("Tefal ve WMF'de 1.000 TL chip-para, üstelik 6 taksit fırsatı!", "eticaret"),
      ("Samsonite'ta peşin fiyatına 6 taksit", "giyim"), ("Touristica.com.tr'de 8.500 TL'ye varan ParafPara", "seyahat"),
      ("FLO'da 300 TL Chip-Para!", "giyim"), ("Desa'da 1.500 TL Chip-Para!", "giyim"), ("Tumi'de 6 aya varan taksit fırsatı!", "giyim"),
      ("Dailydrive'da %30 indirim!", "seyahat"), ("Yataş Bedding'de peşin fiyatına 7 taksit", "eticaret"),
      ("Bridgestone'da 7 aya varan taksit fırsatı!", "otomotiv"), ("Burger King'de 150 TL indirim!", "restoran")]
for ttl, exp in BR:
    got = S.analyze(ttl, ttl + "\nAnasayfa\n" + ttl, today=TODAY)["kategori"]
    check(f"marka: {ttl[:42]} -> {exp}", got == exp, f"gelen={got}")
check("marka sözlüğü yanlış pozitif yapmaz: 'Bimbo', 'kipsiz', 'floresan'",
      all(S.analyze(x, x + "\nAnasayfa\n" + x, today=TODAY)["kategori"] == "genel" for x in ["Bimbo ürünlerinde fırsat!", "Kipsiz fırsatlar burada!", "Floresan lamba kampanyası burada"]))

# ---------------- başlangıç tarihi ----------------
SD = [("1 - 31 Aralık 2026 tarihleri arasında geçerlidir.", "2026-12-01"),
      ("01 Temmuz 2026 - 31 Temmuz 2026 tarihleri arasında", "2026-07-01"),
      ("12.11.2026 (Saat 00.01) – 17.01.2027 (Saat 23.59) kampanya tarihleri arasında", "2026-11-12"),
      ("1 - 31 Ocak tarihleri arasında", "2027-01-01"),
      ("15 Aralık 2026 tarihinden itibaren geçerlidir", "2026-12-15"),
      ("1 Aralık 2026 - 31 Ocak 2027 tarihleri arasında", "2026-12-01"),
      ("18-29 yaş arası gençlere özel", ""), ("2 - 8 taksit", "")]
for text, exp in SD:
    got = S.extract_start_date([text], TODAY)
    check(f"başlangıç: {text[:46]}", got == exp, f"gelen={got!r} beklenen={exp!r}")
a = S.analyze("Market 500 TL bonus!", "Market 500 TL bonus!\nAnasayfa\nMarket 500 TL bonus!\n1 - 31 Aralık 2026 tarihleri arasında geçerlidir.", today=TODAY)
check("analyze: baslangic + bitis birlikte", (a["baslangic"], a["bitis"]) == ("2026-12-01", "2026-12-31"), str((a["baslangic"], a["bitis"])))

asyncio.run(run())
print("\nTÜM AKIŞ TESTLERİ GEÇTİ" if not fails else f"\n{fails} test BAŞARISIZ")
sys.exit(1 if fails else 0)
