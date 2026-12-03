#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Ağ gerektirmeyen testler:  python test_parsers.py
Örnekler, repodaki kampanyalar.json içindeki gerçek (ve eski scraper'ın yanlış
ayrıştırdığı) kayıtlardan alındı. "sektor" alanı, Garanti sayfalarındaki
"Sektör: ..." satırıdır.
"""
import sys
from scraper import analyze, detect_category, extract_charging_networks, fix_glued, canon_url

CASES = [
    # (ad, başlık, sektör, kurallar, beklenenler)
    ("otomatik fatura", "Otomatik fatura ödeme talimatınıza 800 TL'ye varan bonus!", "",
     ["Birden fazla karttan otomatik fatura talimatı verilmesi durumunda en çok kazanan karta ödül yüklemesi yapılacaktır."],
     dict(kategori="fatura", alt_limit=0, odul=800)),   # eski: alt=800, odul=400

    ("market 1.250/1.300", "Market alışverişinize 1.250 TL, BonusFlaş ile ödemeye 1.300 TL bonus!", "Market",
     ["Bonus üye işyeri marketlerden yapacağınız tek seferde 30.000 TL ve üzeri alışverişinize 1.250 TL bonus; BonusFlaş ile ekstra 50 TL, toplamda 1.300 TL bonus kazanabilirsiniz.",
      "Kampanya müşteri bazındadır, her müşteri en fazla 1 kez kampanyadan yararlanabilir ve bir müşteri en fazla 1.300 TL bonus kazanabilir."],
     dict(kategori="market", alt_limit=30000, odul=1300)),

    ("beyaz eşya", "Bonus'a özel beyaz eşya ve elektronik alışverişlerinize 1.750 TL bonus!", "Beyaz Eşya",
     ["Kampanya müşteri bazındadır, her müşteri en fazla 1 kez kampanyadan yararlanabilir ve bir müşteri en fazla 1.750 TL bonus kazanabilir."],
     dict(kategori="eticaret", alt_limit=0, odul=1750)),  # eski: genel, alt=50000, odul=49999

    ("okul taksit", "Seçili okullarda yapacağınız peşin okul ödemelerinize ücretsiz 3 taksit!", "Eğitim",
     ["1 - 31 Aralık 2026 tarihleri arasında 5.000 TL - 2.500.000 TL tutarları arasında seçili eğitim kurumlarından yapacağınız peşin okul ödemeleriniz ücretsiz 3 taksite bölünecektir."],
     dict(kategori="egitim", tip="taksit", alt_limit=5000, ust_limit=2500000, odul=0)),  # eski: odul=5000

    ("vergi taksit", "2.000 TL - 1.000.000 TL arası dijital.gib.gov.tr'den yapılan Gelir Vergisi ödemelerinize 3 taksit!",
     "Kamu ve Vergi Ödemeleri", [],
     dict(kategori="fatura", tip="taksit", alt_limit=2000, ust_limit=1000000, odul=0)),

    ("giyim adım", "Giyim, ayakkabı ve çanta alışverişlerinize toplam 1.500 TL bonus!", "Giyim",
     ["Bonus üye iş yerlerinden yapılacak giyim, aksesuar, kozmetik, ayakkabı ve çanta alışverişlerinizde tek seferde 3.000 TL ve üzeri her harcamaya 120 TL, GarantiPay ile ekstra 30 TL, toplam 1.500 TL bonus kazanılacaktır."],
     dict(kategori="giyim", alt_limit=3000, adim_odul=120, odul=1500)),

    ("starbucks", "Bonus'tan gençlere özel Starbucks'ta300 TL bonus!", "Restaurant",
     ["Bir müşteri sadece 1 kez yararlanabilir ve en fazla 300TL bonus kazanabilir."],
     dict(kategori="restoran", alt_limit=0, odul=300)),  # eski: alt=300, odul=50

    ("open english", "Bonus'tan gençlere özel Open English'te1.000 TL bonus!", "Eğitim",
     ["Kampanya müşteri bazında olup kampanya süresince bir müşteri en fazla bir kez yararlanarak en fazla 1.000 TL bonus kazanabilir."],
     dict(kategori="egitim", odul=1000)),

    ("migros hemen", "Bonus'tan gençlere özel Migros Hemen'de400 TL bonus!", "Market",
     ["1 - 31 Aralık tarihleri arasında, 18-29 yaş arası Bonus sahibi gençlere özel Migros Hemen'de her 1.000 TL ve üzeri alışverişe 100 TL, toplam 400 TL bonus verilecektir."],
     dict(kategori="market", alt_limit=1000, adim_odul=100, odul=400)),

    ("dominos", "Bonus'tan gençlere özel Domino's'ta400 TL bonus!", "Restaurant",
     ["12 - 29 yaş arası gençlere özel Bonus üye iş yerlerinden tek seferde her 1.000 TL ve üzeri Domino's harcamasına 100 TL, toplam 400 TL bonus verilecektir."],
     dict(kategori="restoran", alt_limit=1000, adim_odul=100, odul=400)),  # eski: genel

    ("parkorman", "Bonus Parkorman'da%10 bonus!", "Eğlence",
     ["Bonus Parkorman etkinlik bileti alımlarınızda ve Bonus Parkorman'da yapacağınız harcamalarınızda en fazla 500 TL olmak üzere %10 bonus kazanabilirsiniz."],
     dict(kategori="eglence", yuzde=10, odul=500, alt_limit=0)),

    ("yurt dışı otel", "Yurt dışındaki otellerde%5 nakit iade!", "Turizm",
     ["Sanal ve ek kartlar dahildir.", "Bir Visa kartı, kampanya döneminde birden fazla kez kampanyadan yararlanabilir."],
     dict(kategori="seyahat", yuzde=5, odul=0)),  # eski: odul=25000

    ("zorlu", "Bonus Genç'le, Zorlu PSM'nin düzenlediğietkinliklerde %50'ye varan indirim!", "Eğlence",
     [], dict(yuzde=50, tip="indirim", odul=0)),

    ("yapı market", "Yapı market ve ısıtma-soğutmada1.500 TL bonus!", "Yapı Sektörü",
     ["Kampanya müşteri bazındadır, her müşteri en fazla 1 kez kampanyadan yararlanabilir ve bir müşteri en fazla 1.500 TL bonus kazanabilir.",
      "Garanti BBVA POS sahipleri, kampanyadan 1 kez yararlanabilir ve en fazla 1.550 TL bonus kazanabilir."],
     dict(kategori="eticaret", odul=1500, alt_limit=0)),  # eski: alt=50000, odul=25000

    ("restoran qr", "Restoran harcamalarınıza 500 TL, Mobil Temassız veya QR ile ödemeye600 TL bonus!", "Restaurant",
     ["Bir müşteri sadece 1 kez yararlanabilir ve en fazla 500 TL bonus kazanabilir."],
     dict(kategori="restoran", odul=600, alt_limit=0)),

    ("genç market", "Bonus Genç'le market alışverişlerine 400 TL, Mobil Temassız veya QR ile ödemene550 TL bonus!", "Market",
     ["Kampanya müşteri bazındadır, bir müşteri en fazla 550 TL bonus kazanabilir."],
     dict(kategori="market", odul=550, alt_limit=0)),  # eski: alt=550, odul=500

    ("hastane", "Hastane ve eczane ödemelerinizeücretsiz taksit fırsatı!", "Sağlık",
     ["İlk harcamadan önce BonusFlaş'tan \"Hemen Katıl\" butonunu tıklayın."],
     dict(kategori="saglik", tip="taksit", odul=0)),  # eski: genel, odul=2000

    ("bjk", "İlk Bonus kartın BJK Bonus olsun1.000 TL bonus kazan!", "Spor",
     ["Kampanya müşteri bazında olup BJK Bonus başvuru kampanyası dahilinde müşteri bazında en fazla 1.000 TL bonus kazanılabilir."],
     dict(kategori="basvuru", odul=1000)),

    ("e-ticaret gp", "E-ticaret alışverişlerine 1.050 TL, GarantiPay ile1.200 TL bonus!", "E-Ticaret",
     ["Kampanya müşteri bazındadır ve bir müşteri en fazla 1.200 TL bonus kazanabilir."],
     dict(kategori="eticaret", odul=1200, alt_limit=0)),  # eski: alt=1200, odul=1050

    ("duty free", "Yurt içi ve yurt dışı Duty Free alışverişinize400 TL bonus!", "Tüm Sektörler",
     ["Yurt içi ve yurt dışı Duty Free alışverişinize tek seferde 2.500 TL ve üzeri her alışverişinize 200 TL bonus, toplam 400 TL bonus kazanabilirsiniz."],
     dict(kategori="genel", alt_limit=2500, adim_odul=200, odul=400)),

    ("kırtasiye", "Bonus Genç'le kırtasiye harcamalarınatoplam 500 TL bonus!", "Kırtasiye",
     ["Bonus üye iş yerlerinden kırtasiye ve ofis malzemeleri sektörlerinden tek seferde yapacağın 500 TL ve üzeri her harcamaya 100 TL, toplam 500 TL bonus verilecektir."],
     dict(kategori="egitim", alt_limit=500, adim_odul=100)),
]

fails = 0


def check(name, got, exp):
    global fails
    bad = {k: (got.get(k), v) for k, v in exp.items() if got.get(k) != v}
    if bad:
        fails += 1
        print(f"FAIL  {name}: " + ", ".join(f"{k}: gelen={g!r} beklenen={e!r}" for k, (g, e) in bad.items()))
    else:
        print(f"ok    {name}")


for name, title, sektor, rules, exp in CASES:
    text = "\n".join([title.upper(), "Anasayfa", "Kredi Kartı Kampanyaları", title,
                      f"Sektör: {sektor} / Marka: Bonus" if sektor else "",
                      "KATILMAK İÇİN", "İlk harcamadan önce BonusFlaş'tan Hemen Katıl butonuna tıklayınız.",
                      "NASIL KAZANIRIM?"] + rules + ["Benzer Kampanyalar", "Market 5.000 TL bonus"])
    got = analyze(title, text)
    check(name, got, exp)

# --- kategori tuzakları (eski kodda alt-dize eşleşmesi yüzünden yanlıştı) ---
CAT = [
    ("Water Park'ta %20 indirim", "genel"),            # 'wat' alt-dize
    ("Profile özel fırsat", "genel"),                    # 'file' alt-dize
    ("MİGROS'ta 500 TL bonus", "market"),                # büyük harf İ
    ("MIGROS'ta 500 TL bonus", "market"),
    ("Trugo ile şarj edin 300 TL bonus", "sarj"),
    ("ZES şarj istasyonlarında 200 TL indirim", "sarj"),
    ("Shell Recharge ile 150 TL bonus", "sarj"),
    ("Shell akaryakıt alımlarında %5 indirim", "akaryakit"),
    ("Netflix ve Spotify aboneliğinize bonus", "dijital"),
    ("Amazon Prime üyeliğinize 100 TL indirim", "dijital"),
    ("Trendyol Yemek siparişlerinize 100 TL", "restoran"),
    ("Trendyol alışverişlerinize 200 TL", "eticaret"),
    ("BİM'de 200 TL bonus", "market"),
    ("Bimbo ürünlerinde fırsat", "genel"),
    ("Yapı market alışverişinize bonus", "eticaret"),
    ("Doğalgaz faturası ödemelerine 3 taksit", "fatura"),
]
for title, exp in CAT:
    got = detect_category(title)
    if got != exp:
        fails += 1
        print(f"FAIL  kategori '{title}': gelen={got} beklenen={exp}")
    else:
        print(f"ok    kategori '{title}' -> {got}")

# --- diğer yardımcılar ---
assert fix_glued("ödemeye600 TL bonus") == "ödemeye 600 TL bonus"
assert fix_glued("Parkorman'da%10 bonus") == "Parkorman'da %10 bonus"
assert canon_url("https://www.bonus.com.tr/../kampanyalar/ofo-1126") == "https://www.bonus.com.tr/kampanyalar/ofo-1126"
assert canon_url("https://x.com/a/b/?utm_source=z#top") == "https://x.com/a/b"
assert extract_charging_networks("Water ve Gioia, WAT Mobilite ile ZES") == ["WAT", "ZES"]
print("ok    yardımcı fonksiyonlar")

print("\nTÜM TESTLER GEÇTİ" if not fails else f"\n{fails} test BAŞARISIZ")
sys.exit(1 if fails else 0)
