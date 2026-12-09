#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Banka kampanyaları scraper (v2)

v1'e göre temel değişiklikler:
  * Sayfanın TAMAMI değil, yalnızca ana içerik okunur (menü/çerez/footer metni
    kategori ve tutar hesabına karışmaz).
  * Türkçe harfler ASCII'ye katlanarak eşleştirilir (İ/I/ı sorunu biter) ve
    kısa anahtar kelimeler ("wat", "gio", "file", "bim"...) artık kelime
    içinde yanlış eşleşmez.
  * Alt limit / ödül / üst limit; "ve üzeri", "her X TL'ye Y TL", "toplam",
    "en fazla", "X - Y TL arası" gibi kalıplara bakılarak bağlama göre okunur.
    ("en büyük sayı = alt limit" mantığı kaldırıldı.)
  * Garanti Bonus sayfalarındaki "Sektör: ..." bilgisi kategori için kullanılır.
  * Liste sayfaları kaydırılarak / "Daha Fazla" ile sonuna kadar yüklenir.
  * Bir banka 0 sonuç dönerse eski veri korunur ve debug/ klasörüne
    sayfanın HTML'i + ekran görüntüsü kaydedilir.
  * Sadece kampanya sayfaları alınır (TEB'deki "Vadesiz Hesaplar" gibi ürün
    sayfaları elenir).
"""
import json
import os
import posixpath
import re
import sys
import time
from collections import Counter
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qsl, urlencode, urljoin, urlparse, urlunparse

TR_TZ = timezone(timedelta(hours=3))
OUTPUT = os.environ.get("OUTPUT_JSON", "kampanyalar.json")
DEBUG_DIR = os.environ.get("DEBUG_DIR", "debug")
MAX_DETAIL_PER_BANK = int(os.environ.get("MAX_DETAIL_PER_BANK", "400"))
BLOCK_ASSETS = os.environ.get("BLOCK_ASSETS", "1") == "1"

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36 KampanyaPusulasi/1.0")

# --------------------------------------------------------------------------
# Metin yardımcıları
# --------------------------------------------------------------------------
_TR = str.maketrans({
    "ç": "c", "Ç": "c", "ğ": "g", "Ğ": "g", "ı": "i", "İ": "i", "I": "i",
    "ö": "o", "Ö": "o", "ş": "s", "Ş": "s", "ü": "u", "Ü": "u",
    "â": "a", "Â": "a", "î": "i", "û": "u",
})


def fold_raw(s):
    """Türkçe harfleri ASCII'ye çevirip küçültür (uzunluk korunur, satır sonları korunur)."""
    return (s or "").translate(_TR).lower()


def fold(s):
    return re.sub(r"\s+", " ", fold_raw(s)).strip()


def clean(s):
    return re.sub(r"\s+", " ", (s or "").replace("\xa0", " ")).strip()


_GLUE_TL = re.compile(r"([a-zçğıöşü'’])(\d[\d.]*\s*(?:TL|tl|₺))")
_GLUE_PCT = re.compile(r"([A-Za-zÇĞİÖŞÜçğıöşü'’])(%\s*\d)")


def fix_glued(s):
    """'ödemeye600 TL' -> 'ödemeye 600 TL', "Parkorman'da%10" -> "Parkorman'da %10"."""
    s = _GLUE_TL.sub(r"\1 \2", s)
    s = _GLUE_PCT.sub(r"\1 \2", s)
    return s


def canon_url(u):
    """Mutlak URL'yi sadeleştirir: '/../' temizlenir, #fragment ve utm_* atılır."""
    p = urlparse(u)
    path = posixpath.normpath(p.path) if p.path else "/"
    if not path.startswith("/"):
        path = "/" + path
    q = [(k, v) for k, v in parse_qsl(p.query)
         if not k.lower().startswith("utm_") and k.lower() not in ("fbclid", "gclid")]
    return urlunparse((p.scheme, p.netloc, path.rstrip("/") or "/", "", urlencode(q), ""))


# --------------------------------------------------------------------------
# Kategori
# --------------------------------------------------------------------------
# (önek-eşleşen kelimeler, tam-kelime eşleşen kelimeler) — hepsi ASCII/katlanmış
CAT_KEYWORDS = {
    "sarj": (["sarj", "e-sarj", "elektrikli arac", "elektrikli otomobil", "esarj", "trugo", "sharz",
              "voltrun", "beefull", "oncharge", "shellrecharge", "ovolt", "mycharge", "togg",
              "tesla", "enerjisa"],
             ["zes", "wat", "gio", "astor", "aksa"]),
    "akaryakit": (["akaryakit", "benzin", "motorin", "opet", "petrol ofisi", "aytemiz",
                   "lukoil", "alpet", "kadoil", "totalenergies"],
                  ["shell", "bp", "total", "moil"]),
    "market": (["market", "supermarket", "gida", "migros", "carrefour", "macrocenter",
                "hakmar", "bizim toptan", "getir carsi", "getirmarket", "getirbuyuk", "happy center",
                "kiler", "carrefoursa", "tarim kredi"],
               ["sok", "a101", "bim", "getir", "file", "metro"]),
    "restoran": (["restoran", "restaurant", "kafe", "cafe", "yemek", "kahve", "getiryemek",
                  "yemeksepeti", "trendyolyemek", "starbucks", "domino", "burger", "kfc",
                  "mcdonald", "popeyes", "pizza", "coffy", "fast food", "lokanta",
                  "espressolab", "simit", "burger king", "little caesars", "dunkin", "baydoner",
                  "komagene", "usta donerci", "kahve dunyasi", "tavuk dunyasi", "uber eats",
                  "kahve.com", "moliendo", "caffe nero", "gloria jeans", "cafe crown", "big chefs",
                  "nusret", "sbarro"], []),
    "giyim": (["giyim", "ayakkabi", "tekstil", "moda", "lcw", "lc waikiki", "zara", "boyner", "koton",
               "defacto", "aksesuar", "canta", "kozmetik", "gratis", "sephora", "beymen", "vakko",
               "damat", "tween", "ipekyol", "mudo", "colin", "us polo", "u s polo", "polo assn", "nautica",
               "lacoste", "intersport", "converse", "fashfed", "superstep", "house of superstep",
               "jumbo", "ramsey", "brooks brothers", "altinyildiz", "nike", "adidas", "puma", "skechers",
               "samsonite", "nine west", "lumberjack", "victoria", "atasun", "saat&saat", "saat saat",
               "so chic", "watsons", "rossmann", "yves rocher", "benetton", "pierre cardin",
               "cacharel", "sarar", "kigili", "decathlon", "optik"],
              ["avm", "mavi", "flo", "desa", "tumi", "gant", "kip"]),
    "dijital": (["netflix", "spotify", "youtube", "amazonprime", "prime video", "exxen",
                 "blutv", "disney", "dijital platform", "dijital abonelik", "apple",
                 "google play", "s sport", "hbo", "tabii", "playstation", "xbox", "steam",
                 "abonelik", "chatgpt", "gemini", "claude", "yapay zeka", "oyun platform",
                 "oyun keyf", "oyun kart", "d-smart", "dsmart", "mubi", "deezer", "fizy", "apple music",
                 "icloud", "microsoft", "adobe", "canva"], ["gain", "tod", "oyun", "oyunlar"]),
    "fatura": (["fatura", "otomatik odeme", "dogalgaz", "vergi", "mtv", "sgk", "kamu", "sigorta",
                "aidat"], ["gib"]),
    "saglik": (["saglik", "hastane", "eczane", "doktor", "dis hekim", "optik",
                "tup bebek", "laboratuvar", "poliklinik", "memorial", "acibadem", "medicana", "florence",
                "liv hospital", "tamamlayici saglik", "vitamin"], []),
    "egitim": (["egitim", "okul", "kirtasiye", "kolej", "universite", "kres", "anaokul",
                "dil kursu", "kurs", "open english", "kitap", "d&r", "idefix", "kitapyurdu", "tamadres",
                "gymboree", "okul oncesi", "ders"], []),
    "seyahat": (["otel", "tatil", "ucak", "havayol", "turizm", "seyahat", "konaklama",
                 "ucus", "thy", "pegasus", "enuygun", "tatilsepeti", "etstur", "jolly",
                 "booking", "airbnb", "arac kirala", "rent a car", "bilet.com",
                 "otobus bileti", "uber", "yolculuk", "ulasim", "bitaksi", "touristica", "tatilbudur",
                 "setur", "obilet", "anadolujet", "sunexpress", "turkish airlines", "avis", "hertz", "sixt",
                 "garenta", "trivago", "hotel", "kiralik arac", "dailydrive"], ["tui"]),
    # Harcama kampanyası olmayan bankacılık ürünleri (kredi, avans, mevduat, yatırım, maaş/emekli...)
    "bankacilik": (["nakit avans", "avans", "mevduat", "hisse", "borsa", "yatirim", "komisyon", "faizli",
                    "faizsiz nakit", "havale", "maas", "emekli", "promosyon", "kira paketi",
                    "bireysel emeklilik", "emeklilik", "altin hesab", "doviz", "ihtiyac kredi",
                    "konut kredi", "tasit kredi", "kredi basvuru", "kredili", "kredi kampanya",
                    "kredi paket", "hangikredi", "vadeli", "faiz oran", "ekstre", "taksitlendir"],
                   ["fon", "bes", "eft"]),
    "otomotiv": (["otomotiv", "oto servis", "otopark", "lastik", "arac bakim", "oto bakim", "oto yikama",
                  "servis merkez", "otomate", "auto king", "autoking", "ooautos", "oto kiralama",
                  "motosiklet", "lassa", "bridgestone", "petlas", "goodyear", "michelin", "pirelli",
                  "renault", "dacia", "otopratik", "oto pratik", "ispark", "liqui moly", "castrol",
                  "oto aksesuar", "arac aksesuar", "yedek parca"], ["oto"]),
    "eglence": (["eglence", "sinema", "konser", "tiyatro", "etkinlik", "spor", "passolig",
                 "biletix", "parkorman", "muze", "tema park", "cinemaximum", "cinemapink", "cineverse",
                 "zorlu psm", "luna park", "vialand", "isfanbul", "bowling", "festival", "fitness",
                 "muzekart"], []),
    "eticaret": (["e-ticaret", "eticaret", "internet alisveris", "online alisveris",
                  "trendyol", "hepsiburada", "amazon", "n11", "ciceksepeti", "pazarama",
                  "pttavm", "idefix", "yapimarket", "mobilya", "beyaz esya", "elektronik",
                  "teknosa", "mediamarkt", "vatan bilgisayar", "bauhaus", "koctas", "ikea",
                  "dekorasyon", "isitma", "iklimlendirme", "sanal pos",
                  "internet uzerinden", "madame coco", "yatas", "enza home", "english home", "korkmaz",
                  "tefal", "wmf", "karaca", "emsan", "fakir", "puffy", "bellona", "istikbal", "dogtas",
                  "tekzen", "monster", "incehesap", "itopya", "gittigidiyor", "arcelik", "vestel", "beko",
                  "bosch", "samsung", "dyson", "philips", "xiaomi", "lazzoni", "evidea", "vivense",
                  "pttavm", "hepsipay", "ev tekstil", "yatak", "koltuk"], []),
}
# Eşitlikte kazanma sırası (daha spesifik olan önde)
CAT_PRIORITY = ["sarj", "akaryakit", "bankacilik", "market", "restoran", "giyim", "dijital", "fatura",
                "saglik", "egitim", "otomotiv", "seyahat", "eglence", "eticaret"]

# Paraf'ın kendi adres yapısı kategoriyi taşır: /tr/kampanyalar/<kategori>/<kampanya>.html
URL_CATEGORY = {
    "akaryakit": "akaryakit", "beyaz-esya-ve-elektronik": "eticaret", "e-ticaret": "eticaret",
    "egitim-kirtasiye": "egitim", "giyim-kozmetik-ve-aksesuar": "giyim", "kafe-ve-restoran": "restoran",
    "kuyum-ve-mucevherat": "giyim", "market": "market", "mobilya-ve-dekorasyon": "eticaret",
    "otomotiv": "otomotiv", "seyahat": "seyahat", "sigorta": "fatura",
}


def category_from_url(url):
    p = urlparse(url or "")
    parts = [x for x in p.path.lower().split("/") if x]
    if p.netloc.lower().endswith("paraf.com.tr") and len(parts) >= 4 and parts[1] == "kampanyalar":
        return URL_CATEGORY.get(parts[2])
    return None


def _compile_kw(prefix, exact):
    regs = []
    for k in prefix:
        regs.append(re.compile(r"(?<![a-z0-9])" + re.escape(fold(k))))
    for k in exact:
        regs.append(re.compile(r"(?<![a-z0-9])" + re.escape(fold(k)) + r"(?![a-z0-9])"))
    return regs


CAT_REGEX = {c: _compile_kw(*kw) for c, kw in CAT_KEYWORDS.items()}

# Sitenin kendi "Sektör:" bilgisi -> kategori (ilk eşleşen kazanır)
SECTOR_MAP = [
    ("elektrikli arac", "sarj"), ("sarj", "sarj"),
    ("akaryakit", "akaryakit"),
    ("market", "market"), ("gida", "market"),
    ("restaurant", "restoran"), ("restoran", "restoran"), ("yeme", "restoran"),
    ("kafe", "restoran"),
    ("giyim", "giyim"), ("tekstil", "giyim"), ("aksesuar", "giyim"),
    ("e-ticaret", "eticaret"), ("eticaret", "eticaret"), ("beyaz esya", "eticaret"),
    ("mobilya", "eticaret"), ("elektronik", "eticaret"), ("yapi", "eticaret"),
    ("dekorasyon", "eticaret"),
    ("kamu", "fatura"), ("vergi", "fatura"), ("fatura", "fatura"),
    ("dijital", "dijital"),
    ("egitim", "egitim"), ("kirtasiye", "egitim"), ("kitap", "egitim"),
    ("saglik", "saglik"),
    ("turizm", "seyahat"), ("seyahat", "seyahat"), ("otel", "seyahat"),
    ("ulasim", "seyahat"), ("havayolu", "seyahat"),
    ("eglence", "eglence"), ("spor", "eglence"), ("kultur", "eglence"),
    ("sinema", "eglence"),
]

BASVURU_RE = re.compile(r"\bilk\s+\w+\s+kartin|basvuru|yeni musteri|yeni kart|kart sahibi ol")


def _prep_cat_text(t):
    return (t.replace("shell recharge", "shellrecharge")
             .replace("trendyol yemek", "trendyolyemek")
             .replace("getir yemek", "getiryemek")
             .replace("amazon prime", "amazonprime")
             .replace("yapi market", "yapimarket"))


def map_sector(sector):
    s = fold(sector)
    if not s or "tum sektor" in s:
        return None
    for key, cat in SECTOR_MAP:
        if key in s:
            return cat
    return None


def _split_camel(text):
    """'ileTrendyol' -> 'ile Trendyol' (yalnızca kategori eşleştirmesi için)."""
    return re.sub(r"([a-zçğıöşü])([A-ZÇĞİÖŞÜ])", r"\1 \2", text or "")


def detect_category(title, lead="", sector="", url_hint=None):
    """Önce sitenin kendi sektörü, yoksa başlık (x3) + giriş metni (x1) puanlaması."""
    ft = fold(title)
    if BASVURU_RE.search(ft):
        return "basvuru"
    if sector:
        cat = map_sector(sector)
        if cat:
            return cat
    if url_hint:
        return url_hint
    t = _prep_cat_text(ft + " " + fold(_split_camel(title)))
    b = _prep_cat_text(fold(lead[:600]))
    scores = {}
    for cat, regs in CAT_REGEX.items():
        s = 0
        for r in regs:
            if r.search(t):
                s += 3
            elif r.search(b) and cat != "bankacilik":     # bankacılık: yalnızca BAŞLIKTAKİ kanıt sayılır
                s += 1
        scores[cat] = s
    best = max(scores.values())
    if best < 2:            # başlıkta kanıt yok, giriş metninde tek bir kelime: yanlış kategori riski -> genel
        return "genel"
    for cat in CAT_PRIORITY:
        if scores[cat] == best:
            return cat
    return "genel"


def detect_categories(primary, title, lead, networks):
    """Bir kampanya birden fazla kategoriye ait olabilir (ör. Garanti sektörü 'Akaryakıt' olan
    bir Trugo kampanyası hem akaryakıt hem şarj). Birincil kategori başta gelir."""
    cats = [primary]
    ft = _prep_cat_text(fold(title) + " " + fold(_split_camel(title)))
    fb = _prep_cat_text(fold(lead[:600]))
    # Şarj: başlıkta geçmesi ya da ağ adı yeterli; metinde ancak EV bağlamıyla birlikte sayılır
    sarj_title = any(r.search(ft) for r in CAT_REGEX["sarj"])
    sarj_lead = (any(r.search(fb) for r in CAT_REGEX["sarj"])
                 and bool(re.search(r"elektrikli|istasyon|kwh|soket", fb)))
    if (networks or sarj_title or sarj_lead) and "sarj" not in cats:
        cats.append("sarj")
    for cat, regs in CAT_REGEX.items():
        if cat in cats or cat == "sarj":
            continue
        if any(r.search(ft) for r in regs):      # diğerleri: sadece başlıkta geçiyorsa
            cats.append(cat)
    return cats


# --------------------------------------------------------------------------
# Şarj ağları
# --------------------------------------------------------------------------
CHARGING = [
    ("Eşarj", [], ["esarj"]), ("ZES", [], ["zes"]), ("Trugo", ["trugo"], []),
    ("Sharz", ["sharz"], []), ("Voltrun", ["voltrun"], []), ("Beefull", ["beefull"], []),
    ("Astor", [], ["astor"]), ("WAT", [], ["wat"]), ("OnCharge", ["oncharge"], []),
    ("Gio", [], ["gio"]), ("Shell Recharge", ["shell recharge", "shellrecharge"], []),
    ("Ovolt", ["ovolt"], []), ("MyCharge", ["mycharge"], []),
]
CHARGING_RE = [(n, _compile_kw(p, e)) for n, p, e in CHARGING]


def extract_charging_networks(text):
    f = fold(text)
    return sorted({n for n, regs in CHARGING_RE if any(r.search(f) for r in regs)})


# --------------------------------------------------------------------------
# Tutar / limit ayrıştırma
# --------------------------------------------------------------------------
NUM = r"(\d{1,3}(?:\.\d{3})+|\d+)"
MONEY = re.compile(r"(?<![\d.,])" + NUM + r"(?:,\d{1,2})?\s*(?:tl|₺)(?![a-z0-9])")
RANGE_DASH = re.compile(r"(?<![\d.,])" + NUM + r"\s*(?:tl|₺)?\s*[-–—]\s*" + NUM
                        + r"(?:,\d{1,2})?\s*(?:tl|₺)(?![a-z0-9])")
RANGE_ARASI = re.compile(r"(?<![\d.,])" + NUM + r"\s*(?:tl|₺)?\s*(?:ile|ve)\s*" + NUM
                         + r"\s*(?:tl|₺)\s*arasi")
PCT = re.compile(r"%\s*(\d{1,3})(?:,\d+)?|(?<![\d.,])(\d{1,3})(?:,\d+)?\s*%|yuzde\s*(\d{1,3})")

RW = (r"(?:bonus|puan|worldpuan|maxipuan|chip[- ]?para|parafpara|nakit|indirim|iade|hediye|"
      r"cashback|odul|kazanc|kazan|lira|para(?![a-z]))")
REWARD_ANY = re.compile(RW)
CAP_WORDS = r"(?:en fazla|en cok|maksimum|azami|toplam(?:da)?|kampanya boyunca|musteri basina)"
NOT_PCT_CTX = re.compile(r"faiz|komisyon|kdv|bsmv|oran")


def _num(s):
    return int(s.replace(".", ""))


def _classify(f, m):
    """Bir TL tutarının bağlamdaki rolü: min | ust | reward | cap | other"""
    before = f[max(0, m.start() - 45):m.start()]
    after_raw = f[m.end():m.end() + 60]
    ms = re.match(r"['’]([a-z]{1,4})", after_raw)
    suffix = ms.group(1) if ms else ""
    after = after_raw[ms.end():] if ms else after_raw
    a1 = after.lstrip()

    cap_before = re.search(CAP_WORDS + r"\s+(?:[a-z0-9]+\s+){0,2}$", before)
    varan = re.match(r"varan\b", a1)
    reward_after = re.match(
        r"[,;]?\s*(?:degerinde\s+|tutarinda\s+|tutarindaki\s+|olmak uzere\s+)?"
        r"(?:bankkart\s+|jest\s+|tk\s+|nakit\s+)?" + RW, a1)
    spend_after = (re.match(r"(?:ve\s+(?:uzeri|ustu|yukari|uzerinde|fazlasi)|uzeri|ustu)\b", a1)
                   or suffix in ("lik", "luk")
                   or re.match(r"(?:[a-z]+\s+){0,2}?(?:harcama|alisveris|islem|odeme|siparis|"
                               r"yukleme|yatirim|tutar)", a1))

    if varan:
        return "cap"
    if suffix in ("ye", "ya", "e", "a") and re.match(r"\d", a1):
        return "min"          # "2.500 TL'ye 500 TL bonus": ilk tutar harcama eşiği, ikincisi ödül
    if re.match(r"(?:ve\s+alti|kadar|altinda|alti\b)", a1):
        return "ust"          # "24.999 TL'ye kadar", "50.000 TL ve altı": kademe sınırı, alt limit değil
    if reward_after:
        return "cap" if cap_before else "reward"
    if spend_after:
        if cap_before and re.search(r"en fazla|en cok|maksimum|azami", cap_before.group(0)):
            return "ust"
        return "min"
    if cap_before:
        return "cap"
    return "other"


def parse_text(text):
    f = fold(fix_glued(text))
    ranges, occupied = [], []
    for rx in (RANGE_DASH, RANGE_ARASI):
        for m in rx.finditer(f):
            lo, hi = _num(m.group(1)), _num(m.group(2))
            if lo < hi:
                ranges.append((lo, hi, m.end()))
                occupied.append(m.span())
    tokens = []
    for m in MONEY.finditer(f):
        if any(a <= m.start() < b for a, b in occupied):
            continue
        kind = _classify(f, m)
        step = False
        tek = False
        if kind == "min":
            before45 = f[max(0, m.start() - 45):m.start()]
            tek = bool(re.search(r"tek seferde\s+(?:\w+\s+){0,3}$", before45))
            before = f[max(0, m.start() - 25):m.start()]
            after_raw = f[m.end():m.end() + 60]
            step = bool(
                re.search(r"\bher\s+(?:\w+\s+)?$", before)
                or re.match(r"\s*(?:['’][a-z]{1,4})?\s*(?:ve\s+(?:uzeri|ustu)\s+)?"
                            r"(?:\w+\s+){0,2}?her\b", after_raw))
        varan = bool(re.match(r"(?:['’][a-z]{1,4})?\s*varan\b", f[m.end():m.end() + 20]))
        tokens.append({"value": _num(m.group(1)), "kind": kind, "step": step, "tek": tek,
                       "varan": varan, "pos": m.start()})
    pcts = []
    for m in PCT.finditer(f):
        v = next((g for g in m.groups() if g), None)
        if v and 1 <= int(v) <= 100:
            pcts.append(int(v))
    return {"f": f, "ranges": ranges, "tokens": tokens, "pcts": pcts}


def extract_financials(title, segments):
    """
    alt_limit : en az harcama (tek seferde / adım başına)
    ust_limit : harcama tavanı ("X - Y TL arası" ise Y; "en fazla Y TL harcama")
    odul      : kampanyadan kazanılabilecek en yüksek tutar (TL)
    adim_odul : "her X TL'ye Y TL" tipinde Y
    yuzde     : % indirim / bonus / iade
    """
    pt = parse_text(title)
    ps = [parse_text(s) for s in segments[:20]]
    allp = [pt] + ps

    alt = ust = adim = 0
    tek_seferde = False
    for p in allp:
        mins = [t for t in p["tokens"] if t["kind"] == "min"]
        lows = [r[0] for r in p["ranges"]]
        if not (mins or lows):
            continue
        alt = min([t["value"] for t in mins] + lows)
        highs = [r[1] for r in p["ranges"]] + [t["value"] for t in p["tokens"] if t["kind"] == "ust"]
        if highs:
            ust = max(highs)
        chosen = next((t for t in mins if t["value"] == alt), None)
        if chosen and chosen["tek"]:
            tek_seferde = True
        if chosen and chosen["step"]:
            nxt = [t for t in p["tokens"]
                   if t["pos"] > chosen["pos"] and t["kind"] in ("other", "reward")
                   and 0 < t["value"] <= alt]
            if nxt:
                adim = min(nxt, key=lambda t: t["pos"])["value"]
        break
    if not ust:
        for p in allp:
            highs = [r[1] for r in p["ranges"]] + [t["value"] for t in p["tokens"] if t["kind"] == "ust"]
            if highs:
                ust = max(highs)
                break

    # --- ödül (en yüksek kazanç) ---
    odul = 0
    tcands = [t["value"] for t in pt["tokens"] if t["kind"] in ("reward", "cap", "other")]
    if tcands:
        odul = max(tcands)
    if not odul:
        for p in ps:
            caps = [t["value"] for t in p["tokens"] if t["kind"] == "cap"]
            if caps:
                odul = max(caps)
                break
    if not odul:
        for p in ps:
            rws = [t["value"] for t in p["tokens"] if t["kind"] == "reward"]
            if rws:
                odul = max(rws)   # kademeli ödüllerde (30.000 TL'ye 1.000, 40.000 TL'ye 1.500) en yükseği
                break

    # --- yüzde ---
    yuzde = 0
    tp = pt["pcts"]
    if tp and not NOT_PCT_CTX.search(pt["f"]):
        yuzde = max(tp)
    else:
        for p in ps[:12]:
            if p["pcts"] and REWARD_ANY.search(p["f"]) and not NOT_PCT_CTX.search(p["f"]):
                yuzde = p["pcts"][0]
                break


    # --- kademeli kampanyalar: "15.000-49.999 TL arası 1.250 TL, 50.000-99.999 TL arası 1.500 TL,
    #     100.000 TL ve üzeri 1.750 TL". Her eşiğin ardından gelen ilk tutar o kademenin ödülüdür.
    tiers = {}
    for p in allp:
        anchors = [(r[0], r[2]) for r in p["ranges"]]
        anchors += [(t["value"], t["pos"]) for t in p["tokens"] if t["kind"] == "min" and not t["step"]]
        for lo, pos in anchors:
            nxt = [t for t in p["tokens"]
                   if t["pos"] > pos and t["kind"] in ("reward", "cap", "other") and 0 < t["value"] < lo
                   and not t.get("varan")]      # "5.000 TL'ye varan" bir kademe ödülü değil, üst sınırdır
            if nxt:
                val = min(nxt, key=lambda t: t["pos"])["value"]
                tiers[lo] = max(tiers.get(lo, 0), val)
    # başlık sadece adım ödülünü söylüyorsa ("Her 1.000 TL'ye 100 TL"), toplam tavanı kural metninden al
    if adim and odul <= adim:
        caps = [t["value"] for p in ps for t in p["tokens"] if t["kind"] == "cap" and t["value"] > adim]
        if caps:
            odul = max(caps)
    norm = {}
    for lo, val in tiers.items():
        nlo = lo + 1 if lo % 1000 == 999 else lo        # 24.999 TL üzeri -> 25.000 TL ve üzeri
        norm[nlo] = min(norm[nlo], val) if nlo in norm else val   # çakışırsa ödülü olduğundan yüksek gösterme
    # Ödül eşikle birlikte azalmaz: tersi bir çift yanlış eşleşmedir, eler (yüksek eşikten aşağı doğru).
    mono, cur = {}, None
    for lo, val in sorted(norm.items(), reverse=True):
        if cur is None or val <= cur:
            mono[lo] = val
            cur = val
    norm = mono
    kademeler = sorted(norm.items()) if len(norm) >= 2 and len({v for v in norm.values()}) >= 2 else []
    n_ranges = len({(r[0], r[1]) for p in allp for r in p["ranges"]})
    if kademeler:
        alt = kademeler[0][0]
        odul = max(odul, max(v for _, v in kademeler))
        ust = 0                     # en üst kademe açık uçlu ("ve üzeri"); aralık sınırı üst limit değildir
        adim = 0
    elif n_ranges >= 2:
        ust = 0                     # birden çok aralık = kademe sınırları; güvenilir bir üst limit yok

    if alt and alt % 1000 == 999:
        alt += 1

    # --- tutarlılık kontrolleri ---
    if not (10 <= odul <= 250000):
        odul = 0
    if alt and alt < 10:
        alt = 0
    if ust and ust <= alt:
        ust = 0
    if adim and odul and adim > odul:
        adim = 0
    if adim and not odul:
        odul = adim

    ft = pt["f"]
    reward_in_title = bool(REWARD_ANY.search(ft)) or odul > 0 or yuzde > 0
    if "taksit" in ft and not reward_in_title:
        tip = "taksit"
    elif "indirim" in ft:
        tip = "indirim"
    elif re.search(r"nakit iade|\biade\b", ft):
        tip = "iade"
    elif re.search(r"bonus|puan|lira|\bpara\b", ft):
        tip = "puan"
    elif "hediye" in ft:
        tip = "hediye"
    elif "taksit" in ft:
        tip = "taksit"
    else:
        tip = "diger"
    if tip == "taksit" and not yuzde:
        odul = odul if reward_in_title else 0
    if tip == "puan" and not (odul or yuzde or adim):
        tip = "diger"          # ör. "Fenerbahçe Bonus'la öncelikli bilet hakkı": sayısal ödül yok

    # Alt limit hiç bulunamadı ama sabit bir ödül var: "şart yok" demek değil, "okuyamadım" demek.
    if tip != "taksit" and ust and ust % 1000 == 999:
        ust = 0                     # 49.999 / 99.999 gibi değerler "bir sonraki kademe - 1"dir
    alt_belirsiz = bool(alt == 0 and odul > 0 and yuzde == 0 and adim == 0 and tip != "taksit")
    return {"alt_limit": alt, "ust_limit": ust, "odul": odul, "adim_odul": adim,
            "yuzde": yuzde, "tip": tip, "tek_seferde": tek_seferde, "alt_belirsiz": alt_belirsiz,
            "kademeler": [list(k) for k in kademeler]}


# --------------------------------------------------------------------------
# Detay sayfası metninden alanlar
# --------------------------------------------------------------------------
END_MARKERS = ("benzer kampanya", "diger kampanya", "ilginizi cekebilir", "tum kampanyalar",
               "bunlar da ilginizi", "cerez politika", "tum haklari saklidir", "sizin icin onerdik")
NOISE_LINES = ("anasayfa", "kredi karti kampanyalari", "katilmak icin", "nasil kazanirim",
               "kampanya kosullari", "kampanya detaylari", "detayli bilgi", "hemen basvur",
               "hemen katil", "incele", "devamini oku", "arsiv", "kampanyalar")
RULE_KW = ("dahildir", "haric", "gecerlidir", "tek seferde", "kazanilabilir", "kazanilacak",
           "en fazla", "katilim", "musteri bazinda", "her musteri", "tarihleri arasinda",
           "kampanya suresince", "yararlanabilir", "sadece yurt", "ek kart", "sanal kart",
           "bonusflas", "juzdan", "cepteteb", "paraf mobil", "worldpuan", "maximum mobil")

BAD_TITLES = {
    "biten kampanyalar", "tum kampanyalar", "egitim kampanyalari", "detayli bilgi",
    "hemen basvur", "kampanya kosullari", "kampanya detaylari", "kampanya detayi",
    "kampanya bilgileri", "arsiv", "gecmis kampanyalar", "incele", "devamini oku",
    "daha fazla", "katil", "hemen katil", "basvur", "nasil kazanirim", "katilmak icin",
    "kampanyalar", "diger kampanyalar", "benzer kampanyalar",
}
BRAND_ONLY = {"garanti bbva bonus", "bonus", "axess", "paraf", "teb", "enpara", "getirfinans",
              "vakifkart", "halkbank paraf", "garanti bonus"}
TITLE_SIGNAL = re.compile(r"\d|%|bonus|indirim|taksit|puan|iade|hediye|kampanya|firsat|avantaj|"
                          r"nakit|kazan|ucretsiz|sarj|cekilis|ayricalik|ozel")
CAMPAIGN_WORDS = ("kampanya", "bonus", "puan", "indirim", "taksit", "iade", "hediye", "kazan",
                  "firsat", "avantaj", "cashback", "lira", "odul")


def choose_title(cands):
    ok = []
    for c in cands:
        c = fix_glued(clean(c))
        f = fold(c)
        f = re.sub(r"[^a-z0-9 ]+", " ", f)               # noktalama, gizli/sıfır genişlikli karakterler
        f = re.sub(r"\s+", " ", f).strip()
        if not (12 <= len(c) <= 220):
            continue
        if f in BAD_TITLES or f in BRAND_ONLY or re.fullmatch(r"(?:[a-z0-9]+ ){0,2}kampanyalari", f):
            continue                                  # "cepteteb kampanyalari" gibi liste/menü başlıkları
        if "detay" in f and "kampanya" in f and len(f.split()) <= 3:
            continue                                  # "Kampanya Detayları", "Kampanya Detay Bilgileri" ...
        if any(f.startswith(b + " ") for b in BAD_TITLES):
            continue
        ok.append(c)
    for c in ok:
        if TITLE_SIGNAL.search(fold(c)):
            return c
    return ok[0] if ok else ""


def extract_sector(text):
    m = re.search(r"sektor\s*:\s*(.+?)\s*(?:/\s*marka|\bmarka\s*:|\n|katilmak)", fold_raw(text))
    return m.group(1).strip() if m else ""


def prepare_lines(title, text):
    """Ana içerik satırları: başlığa kadar olan üst kısım ve 'benzer kampanyalar' sonrası atılır."""
    lines = [clean(fix_glued(l)) for l in (text or "").replace("\xa0", " ").split("\n")]
    lines = [l for l in lines if len(l) >= 3]
    ftitle = fold(title)
    if ftitle:
        last = -1
        for i, l in enumerate(lines[:60]):
            fl = fold(l)
            # Satır başlığın kendisi (ya da başlığın bölünmüş bir parçası) olmalı;
            # başlıkla aynı kelimelerle başlayan uzun bir kural cümlesi sayılmaz.
            is_title = (fl == ftitle
                        or (len(fl) > 15 and ftitle.startswith(fl))
                        or (fl.startswith(ftitle) and len(fl) - len(ftitle) < 12))
            if is_title:
                last = i
        if last >= 0:
            lines = lines[last + 1:]
    out = []
    for i, l in enumerate(lines):
        fl = fold(l)
        if i > 3 and any(fl.startswith(mk) for mk in END_MARKERS):
            break
        if "cerez" in fl and len(l) > 60:
            continue
        out.append(l)
    return out


def split_segments(lines):
    segs = []
    for ln in lines:
        for part in re.split(r"(?<=[a-zçğıöşü\)\"”])\.\s+(?=[A-ZÇĞİÖŞÜ0-9\"“])|\s[•·]\s", ln):
            part = part.strip(" •-–\t")
            if len(part) >= 10:
                segs.append(part)
    return segs


def make_summary(title, lines, limit=320):
    ft = fold(title)
    out, total = [], 0
    for l in lines:
        fl = fold(l)
        if len(l) < 20 or fl == ft or fl.startswith("sektor:"):
            continue
        if any(fl == n or fl.startswith(n + " ") and len(fl) < 40 for n in NOISE_LINES):
            continue
        out.append(l)
        total += len(l) + 1
        if total >= limit:
            break
    s = " ".join(out)
    return s[:limit].rsplit(" ", 1)[0] + "…" if len(s) > limit else s


def extract_rules(lines, title="", maxn=8):
    ft = fold(title)
    rules = []
    for l in lines:
        fl = fold(l)
        if fl == ft or not (25 <= len(l) <= 320):
            continue
        if any(k in fl for k in RULE_KW) and l not in rules:
            rules.append(l)
            if len(rules) >= maxn:
                break
    return rules



# --------------------------------------------------------------------------
# Bitiş tarihi (süresi dolan kampanyaları elemek için)
# --------------------------------------------------------------------------
from datetime import date

MONTHS = {"ocak": 1, "subat": 2, "mart": 3, "nisan": 4, "mayis": 5, "haziran": 6,
          "temmuz": 7, "agustos": 8, "eylul": 9, "ekim": 10, "kasim": 11, "aralik": 12}
_MON = "|".join(MONTHS)
DATE_TXT = re.compile(r"(?<![\d.,])(\d{1,2})\s+(" + _MON + r")(?:\s+(\d{4}))?(?![a-z0-9])")
DATE_NUM = re.compile(r"(?<![\d.])(\d{1,2})\.(\d{1,2})\.(\d{4})(?!\d)")
# Bu kalıplardan biri yoksa cümle bir "geçerlilik dönemi" cümlesi sayılmaz
PERIOD_HINT = re.compile(r"arasinda|kadar|bitis|sona er|son gun|gecerli|\d\s*[-–—]\s*\d|"
                         r"[-–—]\s*\d{1,2}\s+(?:" + _MON + r")")
EXPIRED_RE = re.compile(r"kampanya(?: suresi)? (?:sona erdi|sona ermistir|bitmistir)|"
                        r"campaign period has expired|suresi dolmustur|kampanya sona erdi")


def extract_end_date(segments, today):
    """Kampanya bitiş tarihini (YYYY-MM-DD) bulur; bulamazsa ''.
    Birden çok tarih varsa EN GEÇ olanı alır (yanlışlıkla erken kapatmamak için)."""
    found = []
    for seg in segments[:25]:
        f = fold(fix_glued(seg))
        if not PERIOD_HINT.search(f):
            continue
        if "itibaren" in f and not re.search(r"kadar|arasinda|bitis", f):
            continue                      # sadece başlangıç tarihi
        for m in DATE_TXT.finditer(f):
            d, mon, yr = int(m.group(1)), MONTHS[m.group(2)], m.group(3)
            try:
                dt = date(int(yr), mon, d) if yr else date(today.year, mon, d)
            except ValueError:
                continue
            if not yr and (today - dt).days > 200:   # yılsız tarih: gelecek yıl say
                dt = date(today.year + 1, mon, d) if mon != 2 or d != 29 else dt
            found.append(dt)
        for m in DATE_NUM.finditer(f):
            try:
                found.append(date(int(m.group(3)), int(m.group(2)), int(m.group(1))))
            except ValueError:
                pass
    return max(found).isoformat() if found else ""


# Kampanya DÖNEMİNİN başlangıcı ("1 - 31 Aralık 2026", "12.11.2026 - 17.01.2027", "1 Aralık'tan itibaren")
_R_D_D_M = re.compile(r"(?<![\d.,])(\d{1,2})\s*[-–—]\s*(\d{1,2})\s+(" + _MON + r")(?:\s+(\d{4}))?(?![a-z0-9])")
_R_DM_DM = re.compile(r"(?<![\d.,])(\d{1,2})\s+(" + _MON + r")(?:\s+(\d{4}))?\s*[-–—]\s*(\d{1,2})\s+(" + _MON + r")(?:\s+(\d{4}))?(?![a-z0-9])")
_R_NUM = re.compile(r"(?<![\d.])(\d{1,2})\.(\d{1,2})\.(\d{4}).{0,40}?[-–—].{0,40}?(?<![\d.])(\d{1,2})\.(\d{1,2})\.(\d{4})")
_R_ITIBAREN = re.compile(r"(?<![\d.,])(\d{1,2})\s+(" + _MON + r")(?:\s+(\d{4}))?\s*(?:'?(?:den|dan|ten|tan))?\s*(?:tarihinden\s+)?itibaren")


def _mk_date(day, mon, year, today):
    """Yılı yoksa bu yıl; çok geride kalıyorsa (200+ gün) gelecek yıl varsay."""
    try:
        if year:
            return date(int(year), mon, int(day))
        dt = date(today.year, mon, int(day))
        if (today - dt).days > 200:
            dt = date(today.year + 1, mon, int(day))
        return dt
    except ValueError:
        return None


def extract_start_date(segments, today):
    """Kampanya döneminin başlangıç tarihi (YYYY-MM-DD) ya da ''. Birden çok dönem varsa en erken olanı alır."""
    found = []
    for seg in segments[:25]:
        f = fold(fix_glued(seg))
        if not PERIOD_HINT.search(f) and "itibaren" not in f:
            continue
        for m in _R_D_D_M.finditer(f):
            d = _mk_date(m.group(1), MONTHS[m.group(3)], m.group(4), today)
            if d and int(m.group(1)) <= int(m.group(2)):
                found.append(d)
        for m in _R_DM_DM.finditer(f):
            y1 = m.group(3) or m.group(6)
            d = _mk_date(m.group(1), MONTHS[m.group(2)], y1, today)
            if d and not m.group(3) and m.group(6) and MONTHS[m.group(2)] > MONTHS[m.group(5)]:
                d = _mk_date(m.group(1), MONTHS[m.group(2)], int(m.group(6)) - 1, today)
            if d:
                found.append(d)
        for m in _R_NUM.finditer(f):
            try:
                found.append(date(int(m.group(3)), int(m.group(2)), int(m.group(1))))
            except ValueError:
                pass
        for m in _R_ITIBAREN.finditer(f):
            d = _mk_date(m.group(1), MONTHS[m.group(2)], m.group(3), today)
            if d:
                found.append(d)
    return min(found).isoformat() if found else ""


# Kampanyaya hangi uygulamadan katılınıyor (Juzdan, BonusFlaş ...)
APPS = [("Juzdan", r"juzdan"), ("BonusFlaş", r"bonusflas"), ("CEPTETEB", r"cepteteb"),
        ("Paraf Mobil", r"paraf mobil"), ("Akbank Mobil", r"akbank mobil"),
        ("Maximum Mobil", r"maximum mobil")]


def detect_apps(text):
    f = fold(text)
    return [n for n, rx in APPS if re.search(rx, f)]



# --------------------------------------------------------------------------
# Katılım: "KOD" yazıp 3340'a SMS / "Hemen Katıl" / katılım gerekmez
# --------------------------------------------------------------------------
SMS_QUOTED = re.compile(r"[\"“”„']\s*([A-Za-z0-9ÇĞİÖŞÜçğıöşü]{3,24})\s*[\"“”„']\s*yaz[ıi]p\s+(\d{3,5})")
SMS_PLAIN = re.compile(r"\b([A-ZÇĞİÖŞÜ0-9]{4,24})\s+yaz[ıi]p\s+(\d{4,5})")


def extract_sms(text):
    """('GIYIMGENC', '3340') ya da ('', '')."""
    for rx in (SMS_QUOTED, SMS_PLAIN):
        m = rx.search(text or "")
        if m:
            return m.group(1).upper().translate(str.maketrans("ÇĞİÖŞÜ", "CGIOSU")), m.group(2)
    return "", ""


def detect_participation(text):
    """'yok' (katılım gerekmez), 'gerekli' ya da '' (bilinmiyor)."""
    f = fold(text)
    if re.search(r"katilimli degildir|katilim sarti bulunmamaktadir|katilim gerekmemektedir|"
                 r"katilim gerekmez|hemen faydalanabilirsiniz", f):
        return "yok"
    if re.search(r"hemen katil|katilmak icin|katilim gerekmektedir|tiklanmasi gerekmektedir|"
                 r"sms gonder|katilim zorunlu", f):
        return "gerekli"
    return ""



# --------------------------------------------------------------------------
# Hedef kitle: kampanya herkese mi, yoksa belirli bir gruba mı özel? (genç, öğrenci, emekli, ticari ...)
# Arayüzdeki "Profilim" ayarı bu alana göre, uygun olmayan kampanyaları gizler.
# --------------------------------------------------------------------------
AUDIENCE_TITLE = {
    "genc": r"(?<![a-z0-9])genc(?:lere|ler|lik)?(?![a-z0-9])|encard genc|(?<!\d)\d{1,2}\s*-\s*\d{1,2}\s*yas",
    "ogrenci": r"(?<![a-z0-9])ogrenci",
    "emekli": r"(?<![a-z0-9])emekli",
    "ticari": r"(?<![a-z0-9])(?:ticari|kobi|esnaf|sirket|business|kurumsal|isletme)",
    "cocuk": r"cocugunuz|(?<![a-z0-9])veli(?:ler|lere)?(?![a-z0-9])|harclik",
    "yeni": r"basvuran|basvuru|yeni musteri|musteri ol(?![a-z])|hos ?geldin|ilk (?:kredi )?kartin|ilk kez .*(?:kart|musteri)",
    "banka_karti": r"bankomat|banka karti|hesap kart|debit|encard",
}
# Kampanya metninin ilk satırlarında (kart listesi satırları hariç) açıkça yazan koşullar
AUDIENCE_LEAD = {
    "genc": r"(?<!\d)\d{1,2}\s*[-–]\s*\d{1,2}\s*yas\b|(?<!\d)\d{1,2}\s*yas\s*(?:ve\s*)?(?:alti|altindaki)|genclere ozel|genc musteri",
    "ogrenci": r"ogrenci\w*\s+(?:kart|paket|hesab)\w*|ogrencilere ozel|ogrenci olan",
    "emekli": r"emekli\w*\s+ozel|emekli musteri",
    "ticari": r"sadece ticari|ticari\s+(?:kredi\s+)?kart\w*\s+(?:sahip|ile)|kobi musteri",
}
AUDIENCE_ORDER = ["genc", "ogrenci", "emekli", "ticari", "cocuk", "yeni", "banka_karti"]
_AUD_TITLE_RE = {k: re.compile(v) for k, v in AUDIENCE_TITLE.items()}
_AUD_LEAD_RE = {k: re.compile(v) for k, v in AUDIENCE_LEAD.items()}


def detect_audiences(title, lines, category=""):
    """Kampanyanın özel olduğu kitleler. Başlık güçlü kanıttır; metinde sadece açık koşul cümleleri sayılır
    ('Kampanyaya Bonus Genç dahildir' gibi kart listesi satırları sayılmaz)."""
    ft = fold(title)
    found = {k for k, rx in _AUD_TITLE_RE.items() if rx.search(ft)}
    for ln in lines[:14]:
        fl = fold(ln)
        if re.search(r"dahil|haric", fl):
            continue
        for k, rx in _AUD_LEAD_RE.items():
            if rx.search(fl):
                found.add(k)
    if category == "basvuru":
        found.add("yeni")
    return [k for k in AUDIENCE_ORDER if k in found]


def analyze(title, text, sector=None, today=None, url=""):
    """Tek bir kampanya sayfasının başlık + ana içerik metninden tüm alanları üretir."""
    today = today or datetime.now(TR_TZ).date()
    title = fix_glued(clean(title))
    if sector is None:
        sector = extract_sector(text)
    lines = prepare_lines(title, text)
    segments = split_segments(lines)
    lead = " ".join(lines)
    fin = extract_financials(title, segments)
    cat = detect_category(title, lead, sector, category_from_url(url))
    networks = extract_charging_networks(title + " " + lead[:600])
    if networks and cat == "genel":
        cat = "sarj"
    ftl = fold(title)
    if (cat == "bankacilik" and re.search(r"faiz|avans|kredi|komisyon|limit|mevduat|ekstre", ftl)
            and not re.search(r"bonus|puan|chip|indirim|iade|hediye|odul|cashback", ftl)):
        # tutarlar kredi limiti, yüzdeler faiz oranıdır: kazanç sayılmaz
        fin.update(odul=0, adim_odul=0, yuzde=0, kademeler=[], alt_belirsiz=False, tip="kredi")
    kategoriler = detect_categories(cat, title, lead, networks)
    bitis = extract_end_date(segments, today)
    baslangic = extract_start_date(segments, today)
    if baslangic and bitis and baslangic > bitis:
        baslangic = ""                       # tutarsız okuma: kullanma
    sms_kod, sms_no = extract_sms(text)
    expired_flag = bool(EXPIRED_RE.search(fold(" ".join(lines[:15]))))
    return {
        "baslik": title,
        "kategori": cat,
        "kategoriler": kategoriler,
        "tip": fin["tip"],
        "sarj_aglar": networks,
        "alt_limit": fin["alt_limit"],
        "ust_limit": fin["ust_limit"],
        "odul": fin["odul"],
        "adim_odul": fin["adim_odul"],
        "yuzde": fin["yuzde"],
        "tek_seferde": fin["tek_seferde"],
        "alt_belirsiz": fin["alt_belirsiz"],
        "kademeler": fin["kademeler"],
        "hedef": detect_audiences(title, lines, cat),
        "uygulama": detect_apps(title + " " + lead),
        "sms_kod": sms_kod,
        "sms_no": sms_no,
        "katilim": detect_participation(" ".join(lines[:12])),
        "bitis": bitis,
        "baslangic": baslangic,
        "suresi_dolmus": expired_flag or (bool(bitis) and bitis < today.isoformat()),
        "ozet": make_summary(title, lines),
        "kosullar": extract_rules(lines, title),
    }


def is_campaign(a):
    """Ürün/hesap sayfalarını ele: başlıkta kampanya sinyali ya da sayısal avantaj olmalı."""
    f = fold(a["baslik"])
    if any(w in f for w in CAMPAIGN_WORDS):
        return True
    return bool(a["odul"] or a["yuzde"] or a["adim_odul"])


# --------------------------------------------------------------------------
# Banka tanımları
# --------------------------------------------------------------------------
LOAD_MORE = [
    "button:has-text('Daha Fazla')", "a:has-text('Daha Fazla')",
    "button:has-text('Tümünü Göster')", "a:has-text('Tümünü Göster')",
    "button:has-text('Load more')",
]

# Kartın kampanya olduğunu gösteren işaretler ("discover" modunda link seçmek için)
CARD_SIGNAL = re.compile(r"\d\s*tl|%\s*\d|\d\s*%|taksit|chip[- ]?para|indirim|bonus|puan|iade|"
                         r"hediye|worldpuan|maxipuan|nakit|firsat")

# SADECE bu 9 resmî banka sitesi taranır. Başka hiçbir alan adından (derleme/karşılaştırma siteleri
# dahil) veri alınmaz; link, sitemap, JSON ve yönlendirme dahil her adım bu listeye karşı denetlenir.
OFFICIAL_HOSTS = ("bonus.com.tr", "vakifbank.com.tr", "vakifkart.com.tr", "akbank.com", "axess.com.tr", "paraf.com.tr",
                  "cepteteb.com.tr", "enpara.com", "qnb.com.tr", "getirfinans.com")


def is_official(url):
    host = urlparse(url).netloc.lower().split(":")[0]
    return any(host == h or host.endswith("." + h) for h in OFFICIAL_HOSTS)


def belongs(cfg, link):
    """Bu link, bu bankanın resmî kampanya adres kalıbına uyuyor mu? (eski/çöp kayıtları elemek için)"""
    if not link:
        return False
    cu = canon_url(link)
    if not is_official(cu) or not re.search(cfg["link_re"], cu, re.I):
        return False
    return not (cfg.get("exclude_re") and re.search(cfg["exclude_re"], fold(cu), re.I))


BANKS = [
    {
        "name": "Garanti Bonus",
        "list_urls": ["https://www.bonus.com.tr/kampanyalar"],
        "link_re": r"^https?://(?:www\.)?bonus\.com\.tr/kampanyalar/[^/?#]+$",
        "exclude_re": r"/sektor|biten|arsiv|gecmis",
    },
    {
        "name": "VakıfBank",
        "eski_adlar": ["VakıfKart"],
        # vakifkart.com.tr, VakıfBank'ın kendi sayfasında (alt bilgi bağlantısı) listelenen resmî VakıfKart sitesidir.
        "list_urls": ["https://www.vakifbank.com.tr/tr/kampanyalar", "https://www.vakifkart.com.tr/kampanyalar"],
        "page_pattern": "https://www.vakifkart.com.tr/kampanyalar/sayfa/{n}",
        "link_re": r"(?:vakifbank\.com\.tr/.*kampanya|vakifkart\.com\.tr/kampanyalar/[^/?#]+)",
        "exclude_re": r"/kampanyalar/?$|/sayfa/|biten|arsiv|gecmis",
        "discover": True,
    },
    {
        "name": "Akbank",
        "list_urls": ["https://www.akbank.com/kampanyalar"],
        # doğrulanan adres kalıpları: /kampanyalar/<slug>  ve  /tr-tr/kampanyalar/Sayfalar/<slug>.aspx
        "link_re": r"akbank\.com/(?:tr-tr/kampanyalar/sayfalar/[^/?#]+\.aspx|kampanyalar/[^/?#]+)$",
        "exclude_re": r"/kampanyalar/?$|default\.aspx|biten|arsiv|gecmis",
        "discover": True,
    },
    {
        # Chip-para kampanyalarının çoğu Juzdan'dan katılımlıdır; "uygulama" alanında etiketlenir.
        "name": "Axess",
        "list_urls": ["https://www.axess.com.tr/axess/kampanyalar"],
        "link_re": r"axess\.com\.tr/.*kampanya",
        "exclude_re": r"/kampanyalar/?$|biten|arsiv|gecmis|/hakkinda|/iletisim",
        "discover": True,
    },
    {
        "name": "Halkbank Paraf",
        # Ana sayfa + sitenin kendi 14 kategori sayfası (hepsi paraf.com.tr). Kategori sayfaları liste
        # adresi olduğu için kampanya sanılmaz; her biri o kategorinin kampanya linklerini verir.
        "list_urls": ["https://www.paraf.com.tr/tr/kampanyalar.html"],
        "fallback_list_urls": [
            f"https://www.paraf.com.tr/tr/kampanyalar/{k}.html" for k in (
                "akaryakit", "beyaz-esya-ve-elektronik", "diger-firsatlar", "e-ticaret",
                "egitim-kirtasiye", "giyim-kozmetik-ve-aksesuar", "kafe-ve-restoran",
                "kuyum-ve-mucevherat", "market", "mobilya-ve-dekorasyon", "otomotiv",
                "seyahat", "sigorta", "yurt-disi")],
        "link_re": r"paraf\.com\.tr/tr/kampanyalar/.+\.html$",
        "exclude_re": r"kampanyalar\.html|biten|arsiv|gecmis",
        "discover": True,
    },
    {
        "name": "TEB",
        "list_urls": ["https://www.cepteteb.com.tr/kampanyalar"],
        "link_re": r"cepteteb\.com\.tr/.*kampanya",
        "exclude_re": r"/kampanyalar/?$|biten|arsiv|gecmis",
        "discover": True,
    },
    {
        "name": "Enpara",
        "list_urls": ["https://www.enpara.com/kampanyalar"],
        "link_re": r"enpara\.com/kampanyalar/.+",
        "exclude_re": r"biten|arsiv",
    },
    {
        "name": "QNB",
        "list_urls": ["https://www.qnb.com.tr/kampanyalar"],
        "link_re": r"qnb\.com\.tr/.*kampanya",
        "exclude_re": r"/kampanyalar/?$|biten|arsiv|gecmis",
        "discover": True,
    },
    {
        "name": "GetirFinans",
        "list_urls": ["https://www.getirfinans.com/kampanyalar/"],
        "link_re": r"getirfinans\.com/.*kampanya",
        "exclude_re": r"/kampanyalar/?$|biten|arsiv",
    },
]

# --------------------------------------------------------------------------
# İsteğe bağlı: Claude ile kategori sınıflandırması
#   ANTHROPIC_API_KEY tanımlıysa, kuralların kaçırdığı ek kategorileri (ör. şarj) bulur.
#   Anahtar yoksa ya da çağrı hata verirse sessizce atlanır; kural tabanlı sonuç bozulmaz.
# --------------------------------------------------------------------------
import urllib.request

AI_KEY = os.environ.get("ANTHROPIC_API_KEY", "")
AI_MODEL = os.environ.get("CLAUDE_MODEL", "claude-haiku-5-5")
AI_CATEGORIES = ["sarj", "akaryakit", "market", "restoran", "giyim", "dijital", "fatura",
                 "saglik", "egitim", "seyahat", "eglence", "eticaret", "basvuru"]
AI_SYSTEM = (
    "Türkiye'deki banka kredi kartı kampanyalarını kategorilere ayırıyorsun. "
    "Bir kampanya birden fazla kategoriye ait olabilir. Özellikle: elektrikli araç şarjı "
    "(şarj istasyonu ağları: Trugo, ZES, Eşarj, Sharz, Voltrun, Beefull, Astor, WAT, "
    "Shell Recharge, Ovolt, Gio vb.) 'sarj' kategorisidir, kampanya akaryakıt sektöründe "
    "yayınlanmış olsa bile. SADECE şu JSON'u döndür: {\"kategoriler\": [..]}. "
    "İzin verilen değerler: " + ", ".join(AI_CATEGORIES) + ". Emin değilsen ekleme."
)


def _http_post_json(url, headers, payload, timeout=20):
    req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"),
                                 headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def ai_categories(title, summary):
    """Claude'un önerdiği kategori listesi; anahtar yoksa/hata olursa None."""
    if not AI_KEY:
        return None
    try:
        resp = _http_post_json(
            "https://api.anthropic.com/v1/messages",
            {"x-api-key": AI_KEY, "anthropic-version": "2023-06-01", "content-type": "application/json"},
            {"model": AI_MODEL, "max_tokens": 120, "system": AI_SYSTEM,
             "messages": [{"role": "user", "content": f"Başlık: {title}\nÖzet: {summary[:500]}"}]},
        )
        text = "".join(b.get("text", "") for b in resp.get("content", []) if b.get("type") == "text")
        m = re.search(r"\{.*\}", text, re.S)
        cats = json.loads(m.group(0)).get("kategoriler", []) if m else []
        return [c for c in cats if c in AI_CATEGORIES]
    except Exception as e:
        log("   (AI sınıflandırma atlandı:", str(e)[:80], ")")
        return None


def merge_ai(item, ai_cats):
    """AI'ın önerdiklerini kural sonucuna EKLER (çıkarmaz). Kural 'genel' dediyse birincil olur."""
    if not ai_cats:
        return item
    cats = list(item.get("kategoriler") or [item["kategori"]])
    for c in ai_cats:
        if c not in cats:
            cats.append(c)
    if item["kategori"] == "genel":
        item["kategori"] = ai_cats[0]
    item["kategoriler"] = cats
    item["ai"] = True
    return item

# --------------------------------------------------------------------------
# Tarayıcı tarafı (asyncio) — hız için: eşzamanlı sayfalar + önbellek + hızlı hata kesici
# --------------------------------------------------------------------------
import asyncio
import zlib

RUN_TS = ""                      # bu çalıştırmanın zaman damgası (ISO, Türkiye saati)


def _now_iso():
    return RUN_TS or datetime.now(TR_TZ).isoformat(timespec="seconds")


SURUM = 8                                            # ayrıştırma değişince artır -> hepsi yeniden çekilir
CONCURRENCY = int(os.environ.get("CONCURRENCY", "4"))
REFRESH_DAYS = int(os.environ.get("REFRESH_DAYS", "7"))
FULL_REFRESH = os.environ.get("FULL_REFRESH", "0") == "1"
BANK_BUDGET_SEC = int(os.environ.get("BANK_BUDGET_SEC", "600"))   # bir bankaya en fazla
LIST_BUDGET_SEC = int(os.environ.get("LIST_BUDGET_SEC", "240"))   # bir bankanın LİSTE aşamasına en fazla
# Tüm çalıştırma için toplam bütçe. Workflow'un zaman aşımından (varsayılan 25 dk) önce bitmeli ki
# iş kesilmesin ve o ana kadar toplanan veri kaydedilsin; kalanlar bir sonraki çalıştırmada tamamlanır.
RUN_BUDGET_SEC = int(os.environ.get("RUN_BUDGET_SEC", "1140"))
FALLBACK_MIN = 10          # ana liste bundan az kampanya verirse "yedek" liste sayfalarına bakılır
FAIL_LIMIT = 6                                       # hiç başarı yokken bu kadar hata -> bankayı bırak

LINKS_JS = r"""
() => {
  const tw = (el) => {
    const out = [];
    const walk = (n) => {
      if (n.nodeType === 3) { out.push(n.nodeValue); }
      else if (n.nodeType === 1) {
        const tag = n.tagName.toUpperCase();
        if (['SCRIPT','STYLE','NOSCRIPT','SVG'].includes(tag)) return;
        out.push(' '); n.childNodes.forEach(walk); out.push(' ');
      }
    };
    walk(el);
    return out.join('').replace(/\s+/g, ' ').trim();
  };
  return Array.from(document.querySelectorAll('a[href]')).map(a => {
    const card = a.closest('article, li, [class*="card" i], [class*="campaign" i], [class*="kampanya" i]') || a.parentElement;
    const img = a.querySelector('img') || (card && card.querySelector('img'));
    return {
      href: a.href,
      text: tw(a),
      img: img ? (img.currentSrc || img.src || img.getAttribute('data-src') || img.getAttribute('data-lazy-src') || '') : ''
    };
  });
}
"""

DETAIL_JS = r"""
() => {
  const tw = (el) => {
    const out = [];
    const walk = (n) => {
      if (n.nodeType === 3) { out.push(n.nodeValue); }
      else if (n.nodeType === 1) {
        const tag = n.tagName.toUpperCase();
        if (['SCRIPT','STYLE','NOSCRIPT','SVG'].includes(tag)) return;
        out.push(' '); n.childNodes.forEach(walk); out.push(' ');
      }
    };
    walk(el);
    return out.join('').replace(/\s+/g, ' ').trim();
  };
  const meta = (p) => { const e = document.querySelector('meta[property="' + p + '"], meta[name="' + p + '"]'); return e ? (e.content || '') : ''; };
  const heads = Array.from(document.querySelectorAll('h1, h2')).slice(0, 8).map(tw);
  const og = meta('og:title');
  const img = meta('og:image');
  const junk = 'nav, header, footer, script, style, noscript, [role="navigation"], [role="banner"], [role="contentinfo"], [id*="cookie" i], [class*="cookie" i], [class*="consent" i], [class*="breadcrumb" i], [id*="onetrust" i]';
  let root = document.querySelector('main, article, [role="main"]');
  if (!root) {
    const h1 = document.querySelector('h1');
    root = h1 ? h1.parentElement : null;
    while (root && root !== document.body && (root.innerText || '').length < 400) root = root.parentElement;
  }
  if (!root) root = document.body;
  root.querySelectorAll(junk).forEach(e => e.remove());
  return { heads: heads, og: og, doctitle: document.title || '', img: img, text: (root.innerText || '').slice(0, 14000) };
}
"""

BLOCK_HINTS = ("access denied", "just a moment", "attention required", "captcha",
               "robot", "erisim engellendi", "forbidden", "request blocked")

TITLE_KEYS = ("title", "baslik", "name", "adi", "header", "heading", "campaignname", "kampanyaadi")
URL_KEYS = ("url", "link", "seourl", "slug", "path", "href", "detailurl", "pageurl")


def head_of_title(t):
    """'Başlık | Kampanyalar | Banka' -> 'Başlık'"""
    return re.split(r"\s[|\u2013\u2014]\s|\s-\s", t or "")[0].strip()


def log(*a):
    print(*a, flush=True)


def abs_url(base, u):
    return urljoin(base, u) if u else ""


def harvest_json(obj, origin, out, depth=0):
    """SPA sitelerinin kampanya listesini JSON API'den çekmesi durumunda (başlık + url içeren nesneler)."""
    if depth > 8:
        return
    if isinstance(obj, dict):
        low = {str(k).lower(): v for k, v in obj.items()}
        t = next((low[k] for k in TITLE_KEYS if isinstance(low.get(k), str) and len(low[k]) >= 12), None)
        u = next((low[k] for k in URL_KEYS if isinstance(low.get(k), str) and low[k].strip()), None)
        if t and u and not u.strip().lower().startswith(("javascript", "#", "mailto")):
            out.append((urljoin(origin, u.strip()), clean(t)))
        for v in obj.values():
            harvest_json(v, origin, out, depth + 1)
    elif isinstance(obj, list):
        for v in obj:
            harvest_json(v, origin, out, depth + 1)


async def save_debug(page, name, tag):
    try:
        os.makedirs(DEBUG_DIR, exist_ok=True)
        safe = re.sub(r"[^a-z0-9]+", "_", fold(name))
        with open(os.path.join(DEBUG_DIR, f"{safe}_{tag}.html"), "w", encoding="utf-8") as f:
            f.write((await page.content())[:400000])
        await page.screenshot(path=os.path.join(DEBUG_DIR, f"{safe}_{tag}.png"))
    except Exception as e:  # debug asla akışı bozmasın
        log("   (debug kaydedilemedi:", str(e)[:80], ")")


async def looks_blocked(page):
    try:
        body = await page.inner_text("body")
        probe = fold(((await page.title()) or "") + " " + body[:400])
        return any(h in probe for h in BLOCK_HINTS)
    except Exception:
        return False


async def dismiss_cookies(page):
    for txt in ("Tümünü Kabul Et", "Hepsini Kabul Et", "Kabul Ediyorum", "Kabul Et", "Anladım"):
        try:
            b = await page.query_selector(f"button:has-text('{txt}')")
            if b and await b.is_visible():
                await b.click(timeout=1500)
                await page.wait_for_timeout(300)
                return
        except Exception:
            pass


async def expand_all(page, max_rounds=40, deadline=None):
    """'Daha Fazla' butonlarına basar ve sayfayı sona kadar kaydırır (lazy-load için)."""
    last, stable = -1, 0
    for _ in range(max_rounds):
        if deadline and time.time() > deadline:
            log("   ! liste genişletme süre sınırına ulaştı, eldekiyle devam ediliyor")
            break
        clicked = False
        for sel in LOAD_MORE:
            try:
                btn = await page.query_selector(sel)
                if btn and await btn.is_visible():
                    await btn.scroll_into_view_if_needed(timeout=2000)
                    await btn.click(timeout=3000)
                    clicked = True
                    await page.wait_for_timeout(800)
                    break
            except Exception:
                pass
        try:
            await page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
        except Exception:
            pass
        await page.wait_for_timeout(600)
        n = await page.evaluate("document.querySelectorAll('a[href]').length")
        if not clicked and n == last:
            stable += 1
            if stable >= 2:
                break
        else:
            stable = 0
        last = n


async def goto_robust(page, url, timeout=45000):
    """Sayfayı açar. Zaman aşımı olsa bile sayfada yeterli bağlantı yüklenmişse (yavaş üçüncü taraf
    betikleri 'domcontentloaded'ı geciktirebilir) devam eder. Açılamazsa hata mesajını döndürür."""
    last = None
    for wait_until in ("domcontentloaded", "commit"):
        try:
            await page.goto(url, timeout=timeout, wait_until=wait_until)
            if wait_until == "commit":
                await page.wait_for_timeout(3000)
            return None
        except Exception as e:
            last = e
            try:
                n = await page.evaluate("document.querySelectorAll('a[href]').length")
                if n and n > 10:
                    log(f"   (sayfa tam yüklenmedi ama {n} bağlantı var, devam ediliyor)")
                    return None
            except Exception:
                pass
            await asyncio.sleep(2)
    return str(last)[:140]


async def collect_links(page, url, cfg, cards, expand=True, deadline=None):
    link_re = re.compile(cfg["link_re"], re.I)
    excl_re = re.compile(cfg["exclude_re"], re.I) if cfg.get("exclude_re") else None
    list_canon = {canon_url(u) for u in cfg["list_urls"] + cfg.get("fallback_list_urls", [])}
    host = urlparse(url).netloc.replace("www.", "")
    discover = bool(cfg.get("discover"))
    json_hits, tasks = [], []
    if not await robots_allowed(url):
        log(f"   ! {url} robots.txt tarafından taramaya kapatılmış, atlandı")
        ISSUES.add("robots")
        return 0

    async def on_resp(resp):
        try:
            if "json" in (resp.headers.get("content-type", "")) and resp.status == 200:
                harvest_json(await resp.json(), url, json_hits)
        except Exception:
            pass

    handler = None
    if discover:
        handler = lambda r: tasks.append(asyncio.ensure_future(on_resp(r)))
        page.on("response", handler)
    try:
        err = await goto_robust(page, url, 45000)
        if err:
            log(f"   ! liste açılamadı {url}: {err}")
            ISSUES.add("acilamadi")
            ISSUE_MSGS.append(err)
            return 0
        try:
            await page.wait_for_load_state("networkidle", timeout=6000)
        except Exception:
            pass
        if await looks_blocked(page):
            log(f"   ! {url} bot koruması/erişim engeli gibi görünüyor")
            ISSUES.add("engel")
        await dismiss_cookies(page)
        if expand:
            await expand_all(page, deadline=deadline)
        links = await page.evaluate(LINKS_JS)
        try:
            claimed = parse_claimed_count(await page.inner_text("body"))
        except Exception:
            claimed = 0
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
    finally:
        if handler:
            try:
                page.remove_listener("response", handler)
            except Exception:
                pass

    def accept(href, text, img):
        if not href.startswith("http"):
            return
        cu = canon_url(href)
        if urlparse(cu).netloc.replace("www.", "") != host or cu in list_canon or not is_official(cu):
            return
        if excl_re and excl_re.search(fold(cu)):
            return
        ok = bool(link_re.search(cu))
        if not ok and discover:
            # Sayfa yapısı bilinmiyorsa: kartın metni kampanya gibi görünen, yeterince derin linkler
            ft = fold(text)
            ok = 15 <= len(ft) <= 220 and bool(CARD_SIGNAL.search(ft)) and urlparse(cu).path.count("/") >= 2
        if not ok:
            return
        card = cards.setdefault(cu, {"text": "", "img": ""})
        if len(text) > len(card["text"]):
            card["text"] = text
        if img and not card["img"]:
            card["img"] = img

    for it in links:
        accept(it.get("href") or "", it.get("text", ""), it.get("img", ""))
    for href, title in json_hits:
        accept(href, title, "")
    return claimed



# --------------------------------------------------------------------------
# Kapsam: sitemap ile liste dışı kampanya linkleri + "N kampanya bulundu" karşılaştırması
# --------------------------------------------------------------------------
SITEMAP_MAX_AGE_DAYS = int(os.environ.get("SITEMAP_MAX_AGE_DAYS", "240"))
CLAIM_RE = re.compile(r"(\d{2,4})\s+(?:kampanya|sonuc)\s+(?:bulundu|listeleniyor)|"
                      r"toplam\s+(\d{2,4})\s+kampanya")


def parse_claimed_count(page_text):
    """Liste sayfası 'N kampanya bulundu' gibi bir sayı yazıyorsa onu döndürür (yoksa 0)."""
    m = CLAIM_RE.search(fold(page_text or "")[:20000])
    return int(next(g for g in m.groups() if g)) if m else 0


async def _get_text(ctx, url, timeout=20000):
    try:
        r = await ctx.request.get(url, timeout=timeout)
        if r.ok:
            return await r.text()
    except Exception:
        pass
    return ""


def _sitemap_entries(xml):
    out = []
    for blk in re.findall(r"<url>(.*?)</url>", xml, re.S | re.I):
        loc = re.search(r"<loc>\s*([^<\s]+)\s*</loc>", blk, re.I)
        mod = re.search(r"<lastmod>\s*([^<\s]+)\s*</lastmod>", blk, re.I)
        if loc:
            out.append((loc.group(1), mod.group(1)[:10] if mod else ""))
    return out


async def sitemap_links(ctx, cfg, today):
    """robots.txt / sitemap.xml içindeki kampanya adreslerini bulur. Hata verirse sessizce boş döner."""
    link_re = re.compile(cfg["link_re"], re.I)
    excl_re = re.compile(cfg["exclude_re"], re.I) if cfg.get("exclude_re") else None
    list_canon = {canon_url(u) for u in cfg["list_urls"] + cfg.get("fallback_list_urls", [])}
    found = {}
    origins = {f"{urlparse(u).scheme}://{urlparse(u).netloc}" for u in cfg["list_urls"]}
    for origin in origins:
        host = urlparse(origin).netloc.replace("www.", "")
        robots = await _get_text(ctx, origin + "/robots.txt")
        sitemaps = re.findall(r"(?im)^\s*sitemap:\s*(\S+)", robots) or [origin + "/sitemap.xml"]
        queue, seen = list(sitemaps)[:8], set()
        while queue and len(seen) < 14:
            sm = queue.pop(0)
            if sm in seen:
                continue
            seen.add(sm)
            xml = await _get_text(ctx, sm)
            if not xml:
                continue
            if re.search(r"<sitemapindex", xml, re.I):
                kids = re.findall(r"<loc>\s*([^<\s]+)\s*</loc>", xml, re.I)
                rel = [k for k in kids if "kampanya" in k.lower()] or kids[:6]
                queue.extend(rel[:8])
                continue
            for loc, mod in _sitemap_entries(xml):
                cu = canon_url(loc)
                if urlparse(cu).netloc.replace("www.", "") != host or cu in list_canon or not is_official(cu):
                    continue
                if not link_re.search(cu) or (excl_re and excl_re.search(fold(cu))):
                    continue
                if mod:
                    try:
                        if (today - date.fromisoformat(mod)).days > SITEMAP_MAX_AGE_DAYS:
                            continue
                    except ValueError:
                        pass
                found[cu] = {"text": "", "img": ""}
    return found


# --------------------------------------------------------------------------
# robots.txt'e uyum: sitenin taramaya kapattığı adresler hiç açılmaz
# --------------------------------------------------------------------------
from urllib.robotparser import RobotFileParser

ROBOTS_CACHE = {}
ROBOTS_CTX = None
ISSUES = set()          # bu banka için görülen sorunlar (arayüzde gösterilir): robots, engel, acilamadi, ...
ISSUE_MSGS = []         # sorunların teknik mesajı (ör. "Timeout 45000ms exceeded", "net::ERR_...")


async def robots_allowed(url):
    p = urlparse(url)
    origin = f"{p.scheme}://{p.netloc}"
    if origin not in ROBOTS_CACHE:
        txt = await _get_text(ROBOTS_CTX, origin + "/robots.txt") if ROBOTS_CTX is not None else ""
        rp = None
        if txt and "<html" not in txt[:300].lower():
            rp = RobotFileParser()
            rp.parse(txt.splitlines())
        ROBOTS_CACHE[origin] = rp
    rp = ROBOTS_CACHE[origin]
    return True if rp is None else rp.can_fetch("*", url)


async def fetch_detail(page, url, retries=1):
    last = None
    for attempt in range(retries + 1):
        try:
            await page.goto(url, timeout=25000, wait_until="domcontentloaded")
            if not is_official(page.url):
                log(f"   ! {url} resmî olmayan bir adrese yönlendi ({urlparse(page.url).netloc}), atlandı")
                ISSUES.add("yonlendirme")
                return None
            await page.wait_for_timeout(350)
            data = await page.evaluate(DETAIL_JS)
            if not data or len(data.get("text", "")) < 200:      # SPA: içerik geç gelebilir
                await page.wait_for_timeout(1500)
                data = await page.evaluate(DETAIL_JS)
            if data and len(data.get("text", "")) > 80:
                return data
        except Exception as e:
            last = e
        await asyncio.sleep(1.0 * (attempt + 1))
    log(f"   ! detay alınamadı {url}: {str(last)[:80] if last else 'boş içerik'}")
    return None


# Bu bankalarda liste sayfasındaki kart başlığı, bankanın kendi kısa kampanya adıdır (detay sayfasındaki
# ilk başlık ise kural cümlesi olabiliyor): önce o denenir.
TITLE_FROM_CARD_BANKS = {"Halkbank Paraf"}


def title_from_url(url):
    slug = urlparse(url).path.rstrip("/").split("/")[-1]
    slug = re.sub(r"\.(?:html|aspx)$", "", slug, flags=re.I)
    t = slug.replace("-", " ").replace("_", " ").strip()
    return t[:1].upper() + t[1:] if len(t) >= 12 else ""


def build_campaign(bank, url, card, data, today=None):
    today = today or datetime.now(TR_TZ).date()
    cands = list(data.get("heads", [])) + [head_of_title(data.get("og", "")),
                                           head_of_title(data.get("doctitle", "")),
                                           card.get("text", "")]
    if bank in TITLE_FROM_CARD_BANKS and card.get("text"):
        cands = [card["text"]] + cands
    title = choose_title(cands)
    if not title:
        title = title_from_url(url)       # hiçbir başlık kullanılamadıysa adres adından üret (kampanya kaybolmasın)
    if not title:
        return None, "baslik_yok"
    a = analyze(title, data.get("text", ""), today=today, url=url)
    if a.pop("suresi_dolmus"):
        return None, "suresi_dolmus"
    if not is_campaign(a):
        return None, "kampanya_degil"
    out = {"banka": bank}
    out.update(a)
    out["gorsel"] = abs_url(url, card.get("img") or data.get("img") or "")
    out["link"] = url
    out["son_kontrol"] = today.isoformat()
    out["surum"] = SURUM
    return out, None


def _due(old, url, today):
    """Önbellekteki kayıt yeniden çekilmeli mi? Her kayıt haftada bir, kendi günü gelince tazelenir."""
    sk = old.get("son_kontrol")
    if not sk:
        return True
    try:
        age = (today - date.fromisoformat(sk)).days
    except ValueError:
        return True
    return age >= REFRESH_DAYS or zlib.crc32(url.encode()) % REFRESH_DAYS == today.toordinal() % REFRESH_DAYS


CARRY_MAX_DAYS = 7


def bank_share(left, banks_left):
    """Bir bankaya verilecek süre (sn): kalan süre eksi, sonraki her banka için ayrılan asgari 60 sn.
    (Eski formül erken bankalara çok az süre veriyordu; Axess liste aşamasında tüm payını harcayıp
    detaylara hiç süre bırakmıyordu.)"""
    return max(120, min(BANK_BUDGET_SEC, left - 60 * (banks_left - 1)))


def _carry_ok(item, today):
    """Banka bu sefer veri vermezse hangi eski kayıt gösterilebilir? Yalnızca güncel ayrıştırıcıyla
    (surum >= 3) üretilmiş ve en fazla 7 gün önce doğrulanmış kayıtlar; eski/şüpheli veri gösterilmez."""
    if int(item.get("surum", 0) or 0) < 3:
        return False
    try:
        return (today - date.fromisoformat(item.get("son_kontrol", ""))).days <= CARRY_MAX_DAYS
    except ValueError:
        return False


def _alive(item, today):
    b = item.get("bitis")
    return not (b and b < today.isoformat())


async def fetch_many(ctx, bank, todo, today, deadline):
    """todo: [(url, card)] -> (items, rejected Counter, fetched_urls set)"""
    q = asyncio.Queue()
    for t in todo:
        q.put_nowait(t)
    items, rejected, done = [], Counter(), set()
    st = {"ok": 0, "fail": 0, "abort": False}

    async def worker():
        page = await ctx.new_page()
        try:
            while not st["abort"] and time.time() < deadline:
                try:
                    url, card = q.get_nowait()
                except asyncio.QueueEmpty:
                    break
                if not await robots_allowed(url):
                    done.add(url)
                    rejected["robots_engelli"] += 1
                    continue
                data = await fetch_detail(page, url)
                await asyncio.sleep(0.15)       # sunucuyu yormamak için kısa nezaket beklemesi
                done.add(url)
                if not data:
                    rejected["detay_acilamadi"] += 1
                    st["fail"] += 1
                    if st["ok"] == 0 and st["fail"] >= FAIL_LIMIT:
                        st["abort"] = True
                        ISSUES.add("detay_hata_cok")
                        log(f"   ! {bank}: art arda hata, banka bırakıldı (engel/yanlış adres olabilir)")
                    continue
                st["ok"] += 1
                item, reason = build_campaign(bank, url, card, data, today)
                if item:
                    if AI_KEY:
                        item = merge_ai(item, await asyncio.to_thread(ai_categories, item["baslik"], item["ozet"]))
                    items.append(item)
                else:
                    rejected[reason] += 1
        finally:
            await page.close()

    n = max(1, min(CONCURRENCY, len(todo)))
    await asyncio.gather(*[worker() for _ in range(n)])
    return items, rejected, done


async def scrape_bank(ctx, cfg, prev_items, today, budget_sec=None, run_deadline=None):
    global ROBOTS_CTX
    ROBOTS_CTX = ctx
    name = cfg["name"]
    ISSUES.clear()
    ISSUE_MSGS.clear()
    t0 = time.time()
    deadline = t0 + (budget_sec or BANK_BUDGET_SEC)          # bu bankanın tamamı için son an
    list_deadline = t0 + LIST_BUDGET_SEC                      # liste aşaması için son an
    if run_deadline:
        deadline = min(deadline, run_deadline)
        list_deadline = min(list_deadline, run_deadline)
    list_deadline = min(list_deadline, t0 + (deadline - t0) * 0.5)   # liste, bu bankanın payının en fazla yarısı
    page = await ctx.new_page()
    cards = {}
    try:
        claimed = 0
        for lu in cfg["list_urls"]:
            if time.time() > list_deadline:
                log("   ! liste süre sınırı doldu, kalan liste sayfaları atlandı")
                break
            claimed = max(claimed, await collect_links(page, lu, cfg, cards, deadline=list_deadline))
        # Ana liste az kampanya verdiyse (JS yüklenmemiş olabilir) sitenin kategori sayfalarına bak.
        # Ana liste çalışıyorsa bu sayfalar gezilmez: zaman kazanılır.
        if len(cards) < FALLBACK_MIN and cfg.get("fallback_list_urls"):
            log(f"   ana listeden {len(cards)} kampanya geldi, yedek liste sayfalarına bakılıyor")
            for lu in cfg["fallback_list_urls"]:
                if time.time() > list_deadline:
                    log("   ! liste süre sınırı doldu, kalan yedek sayfalar atlandı")
                    break
                claimed = max(claimed, await collect_links(page, lu, cfg, cards, deadline=list_deadline))
        if cfg.get("page_pattern"):
            n = 2
            while n <= cfg.get("max_pages", 25):
                before = len(cards)
                await collect_links(page, cfg["page_pattern"].format(n=n), cfg, cards, expand=False)
                if len(cards) == before:
                    break
                n += 1
        from_list = len(cards)
        sm_extra = 0
        try:
            for u, c in (await sitemap_links(ctx, cfg, today)).items():
                if u not in cards:
                    cards[u] = c
                    sm_extra += 1
        except Exception as e:
            log(f"   (sitemap atlandı: {str(e)[:80]})")
        if 0 < len(cards) < 10:
            await save_debug(page, name, "az_sonuc")      # çok az bulundu: neden görülebilsin
        if not cards:
            await save_debug(page, name, "liste")
            inf = {"durum": "liste_bos", "adet": 0, "bulunan_link": 0, "sorunlar": sorted(ISSUES)}
            if ISSUE_MSGS:
                inf["mesaj"] = ISSUE_MSGS[0]
            return [], inf
    finally:
        await page.close()

    prev_map = {c.get("link"): c for c in prev_items}
    reused, todo = [], []
    for url, card in cards.items():
        old = prev_map.get(url)
        if (old and not FULL_REFRESH and old.get("surum") == SURUM and _alive(old, today)
                and not _due(old, url, today)):
            item = {k: v for k, v in old.items() if k != "eski"}
            if card.get("img") and not item.get("gorsel"):
                item["gorsel"] = abs_url(url, card["img"])
            reused.append(item)
        else:
            todo.append((url, card))
    todo = todo[:MAX_DETAIL_PER_BANK]

    fetched, rejected, done = await fetch_many(ctx, name, todo, today, deadline)
    yarim = sum(1 for u, _ in todo if u not in done)
    # "İlk görülme": daha önce bilinen kampanyada eski damga korunur (yoksa boş kalır = "eskiden beri var");
    # hiç görülmemiş yeni bir adresse şimdiki zaman yazılır. Arayüz yeniden eskiye sıralamayı buna göre yapar.
    for it in fetched:
        old = prev_map.get(it["link"])
        if old is None:
            it["ilk_gorulme"] = _now_iso()
        elif old.get("ilk_gorulme"):
            it["ilk_gorulme"] = old["ilk_gorulme"]

    # Süre/engel yüzünden çekilemeyenler: eski kayıt varsa (süresi dolmamışsa) 'eski' işaretiyle koru
    stale = []
    for url, _ in todo:
        if url not in done and url in prev_map and _alive(prev_map[url], today):
            c = dict(prev_map[url])
            c["eski"] = True
            stale.append(c)

    items = reused + fetched + stale
    info = {"durum": "ok" if (reused or fetched) else "bos", "adet": len(items),
            "bulunan_link": len(cards), "listeden": from_list, "sadece_sitemap": sm_extra,
            "onbellekten": len(reused), "yeni_cekilen": len(fetched),
            "alt_limit_okunamayan": sum(1 for i in items if i.get("alt_belirsiz"))}
    if claimed:
        info["sitenin_dedigi"] = claimed
        if len(cards) < 0.85 * claimed:
            info["eksik_olabilir"] = True
    if ISSUES:
        info["sorunlar"] = sorted(ISSUES)
    if ISSUE_MSGS:
        info["mesaj"] = ISSUE_MSGS[0]
    if yarim:
        info["yarim_kaldi"] = yarim      # süre yetmedi; bunlar bir sonraki çalıştırmada tamamlanır
    if stale:
        info["sureden_eski_kalan"] = len(stale)
    if rejected:
        info["elenen"] = dict(rejected)
    if not (reused or fetched):
        dbg = await ctx.new_page()
        try:
            first = next(iter(cards))
            await dbg.goto(first, timeout=25000, wait_until="domcontentloaded")
            await save_debug(dbg, name, "detay")
        except Exception:
            pass
        finally:
            await dbg.close()
    return items, info


def load_previous():
    try:
        with open(OUTPUT, encoding="utf-8") as f:
            return json.load(f).get("kampanyalar", [])
    except Exception:
        return []


def needs_retry(info):
    """Banka hiç taze veri vermedi mi? (geçici bir erişim sorunu olabilir; sonda bir kez daha denenir)"""
    d = str(info.get("durum") or "")
    return d.startswith(("liste_bos", "bos", "hata"))


def finalize_bank(items, info, prev_items, seen, today):
    """Banka sonucunu kesinleştirir: başka bankada görülen linkleri atar; hiç taze veri yoksa
    önceki (güncel ayrıştırıcıyla üretilmiş, en fazla 7 günlük) kayıtları 'eski' işaretiyle korur."""
    fresh = []
    for it in items:
        if it["link"] not in seen:
            seen.add(it["link"])
            fresh.append(it)
    if not [c for c in fresh if not c.get("eski")] and prev_items:
        keep = []
        for c in prev_items:
            if c.get("link") in seen or not _alive(c, today):
                continue
            c = dict(c)
            c["eski"] = True
            seen.add(c["link"])
            keep.append(c)
        fresh = fresh + keep
        info["durum"] = (info.get("durum") or "bos") + "_eski_veri_korundu"
        info["korunan"] = len(keep)
    return fresh, info


def dedupe_items(items):
    """Aynı bankanın aynı başlık + aynı sayılarla tekrarlanan kayıtlarını (farklı adresli kopyalar) teke indirir."""
    seen, out = {}, []
    for c in items:
        key = (c.get("banka"), fold(c.get("baslik", "")), c.get("alt_limit"), c.get("ust_limit"),
               c.get("odul"), c.get("yuzde"), c.get("adim_odul"), c.get("bitis"))
        if key in seen:
            if seen[key].get("eski") and not c.get("eski"):      # taze olan eskinin yerine geçsin
                out[out.index(seen[key])] = c
                seen[key] = c
            continue
        seen[key] = c
        out.append(c)
    return out


async def amain():
    from playwright.async_api import async_playwright

    global RUN_TS
    RUN_TS = datetime.now(TR_TZ).isoformat(timespec="seconds")
    today = datetime.now(TR_TZ).date()
    prev = load_previous()
    prev_by_bank = {}
    for cfg0 in BANKS:
        names = {cfg0["name"], *cfg0.get("eski_adlar", [])}
        # Önceki çalıştırmadan SADECE bu bankanın resmî kampanya adres kalıbına uyanlar kalır
        # (eski scraper'ın TEB'den topladığı "Vadesiz Hesaplar" gibi çöp kayıtlar burada elenir).
        keep = [c for c in prev if c.get("banka") in names and belongs(cfg0, c.get("link"))
                and _carry_ok(c, today)]
        for c in keep:
            c["banka"] = cfg0["name"]
        prev_by_bank[cfg0["name"]] = keep

    results = {}                       # banka adı -> (kayıtlar, bilgi)
    run_deadline = time.time() + RUN_BUDGET_SEC
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True, args=["--no-sandbox"])
        ctx = await browser.new_context(
            user_agent=UA, locale="tr-TR", timezone_id="Europe/Istanbul",
            viewport={"width": 1366, "height": 900},
            extra_http_headers={"Accept-Language": "tr-TR,tr;q=0.9,en;q=0.5"},
        )
        if BLOCK_ASSETS:
            async def _route(route):
                if route.request.resource_type in ("image", "media", "font"):
                    await route.abort()
                else:
                    await route.continue_()
            await ctx.route("**/*", _route)

        # --- 1. tur ---
        for i, cfg in enumerate(BANKS):
            name = cfg["name"]
            t0 = time.time()
            log(f"\n== {name} ==")
            left = run_deadline - time.time()
            if left < 45:
                items, info = [], {"durum": "sure_doldu", "adet": 0}
                log("   ! toplam süre bütçesi doldu; bu banka bir sonraki çalıştırmaya bırakıldı")
            else:
                share = bank_share(left, len(BANKS) - i)
                try:
                    items, info = await scrape_bank(ctx, cfg, prev_by_bank[name], today,
                                                    budget_sec=share, run_deadline=run_deadline)
                except Exception as e:
                    items, info = [], {"durum": "hata", "adet": 0, "mesaj": str(e)[:200]}
            info["sure_sn"] = round(time.time() - t0, 1)
            results[name] = (items, info)
            log(f"   -> {info}")

        # --- 2. tur: hiç taze veri vermeyen bankaya (geçici erişim sorunu olabilir) bir şans daha ---
        for cfg in BANKS:
            name = cfg["name"]
            items, info = results[name]
            left = run_deadline - time.time()
            if needs_retry(info) and left > 150:
                log(f"\n== {name} (2. deneme) ==")
                await asyncio.sleep(15)
                try:
                    items2, info2 = await scrape_bank(ctx, cfg, prev_by_bank[name], today,
                                                      budget_sec=min(300, left - 30), run_deadline=run_deadline)
                except Exception as e:
                    items2, info2 = [], {"durum": "hata", "mesaj": str(e)[:200]}
                log(f"   -> {info2}")
                if str(info2.get("durum")) == "ok":
                    info2["ikinci_denemede_basarili"] = True
                    info2["sure_sn"] = info.get("sure_sn")
                    results[name] = (items2, info2)
                else:
                    info["ikinci_deneme_basarisiz"] = True
        await browser.close()

    # --- birleştir ---
    all_items, status, seen = [], {}, set()
    for cfg in BANKS:
        name = cfg["name"]
        items, info = results[name]
        fresh, info = finalize_bank(items, info, prev_by_bank[name], seen, today)
        all_items.extend(fresh)
        status[name] = info

    all_items = [c for c in all_items if is_official(c.get("link", ""))]   # son güvenlik süzgeci
    before = len(all_items)
    all_items = dedupe_items(all_items)
    if before != len(all_items):
        log(f"\nAynı kampanyanın tekrarlanan {before - len(all_items)} kopyası temizlendi")
    total_fresh = sum(1 for c in all_items if not c.get("eski"))
    log(f"\nToplam: {len(all_items)} kampanya ({total_fresh} taze)")
    if total_fresh == 0:
        log("HİÇ taze veri gelmedi; mevcut JSON'a dokunulmadı.")
        sys.exit(1)

    # Bu çalıştırmada İLK KEZ görülen kampanya sayısı (önceki veri hiç yoksa, yani ilk kurulumda, sayılmaz)
    yeni = sum(1 for c in all_items if c.get("ilk_gorulme") == RUN_TS) if prev else 0
    if yeni:
        log(f"Bu çalıştırmada {yeni} YENİ kampanya bulundu")
    out = {
        "son_guncelleme": datetime.now(TR_TZ).strftime("%Y-%m-%d %H:%M"),
        "yeni_sayisi": yeni,
        "banka_durumu": status,
        "kampanyalar": all_items,
    }
    with open(OUTPUT, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)


def main():
    asyncio.run(amain())


if __name__ == "__main__":
    main()
