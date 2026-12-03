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
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

TR_TZ = timezone(timedelta(hours=3))
OUTPUT = os.environ.get("OUTPUT_JSON", "kampanyalar.json")
DEBUG_DIR = os.environ.get("DEBUG_DIR", "debug")
MAX_DETAIL_PER_BANK = int(os.environ.get("MAX_DETAIL_PER_BANK", "400"))
BLOCK_ASSETS = os.environ.get("BLOCK_ASSETS", "1") == "1"

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36")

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
    "sarj": (["sarj", "elektrikli arac", "esarj", "trugo", "sharz", "voltrun", "beefull",
              "oncharge", "shellrecharge", "ovolt", "mycharge"],
             ["zes", "wat", "gio", "astor", "aksa"]),
    "akaryakit": (["akaryakit", "benzin", "motorin", "opet", "petrol ofisi", "aytemiz",
                   "lukoil", "alpet", "kadoil", "totalenergies"],
                  ["shell", "bp", "total", "moil"]),
    "market": (["market", "supermarket", "gida", "migros", "carrefour", "macrocenter",
                "hakmar", "bizim toptan", "getir carsi"],
               ["sok", "a101", "bim", "getir", "file"]),
    "restoran": (["restoran", "restaurant", "kafe", "cafe", "yemek", "kahve", "getiryemek",
                  "yemeksepeti", "trendyolyemek", "starbucks", "domino", "burger", "kfc",
                  "mcdonald", "popeyes", "pizza", "coffy", "fast food", "lokanta",
                  "espressolab", "simit"], []),
    "giyim": (["giyim", "ayakkabi", "tekstil", "moda", "lcw", "zara", "boyner", "koton",
               "defacto", "aksesuar", "canta", "kozmetik", "gratis", "sephora"],
              ["avm", "mavi"]),
    "dijital": (["netflix", "spotify", "youtube", "amazonprime", "prime video", "exxen",
                 "blutv", "disney", "dijital platform", "dijital abonelik", "apple",
                 "google play", "s sport", "hbo", "tabii", "playstation", "xbox", "steam",
                 "abonelik"], ["gain", "tod"]),
    "fatura": (["fatura", "otomatik odeme", "dogalgaz", "vergi", "mtv", "sgk", "kamu",
                "aidat"], ["gib"]),
    "saglik": (["saglik", "hastane", "eczane", "doktor", "dis hekim", "optik",
                "tup bebek", "laboratuvar", "poliklinik"], []),
    "egitim": (["egitim", "okul", "kirtasiye", "kolej", "universite", "kres", "anaokul",
                "dil kursu", "kurs", "open english", "kitap", "ogrenci"], []),
    "seyahat": (["otel", "tatil", "ucak", "havayol", "turizm", "seyahat", "konaklama",
                 "ucus", "thy", "pegasus", "enuygun", "tatilsepeti", "etstur", "jolly",
                 "booking", "airbnb", "arac kirala", "rent a car", "bilet.com",
                 "otobus bileti"], []),
    "eglence": (["eglence", "sinema", "konser", "tiyatro", "etkinlik", "spor", "passolig",
                 "biletix", "parkorman", "muze", "tema park"], []),
    "eticaret": (["e-ticaret", "eticaret", "internet alisveris", "online alisveris",
                  "trendyol", "hepsiburada", "amazon", "n11", "ciceksepeti", "pazarama",
                  "pttavm", "idefix", "yapimarket", "mobilya", "beyaz esya", "elektronik",
                  "teknosa", "mediamarkt", "vatan bilgisayar", "bauhaus", "koctas", "ikea",
                  "dekorasyon", "isitma", "iklimlendirme", "sanal pos",
                  "internet uzerinden"], []),
}
# Eşitlikte kazanma sırası (daha spesifik olan önde)
CAT_PRIORITY = ["sarj", "akaryakit", "market", "restoran", "giyim", "dijital", "fatura",
                "saglik", "egitim", "seyahat", "eglence", "eticaret"]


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


def detect_category(title, lead="", sector=""):
    """Önce sitenin kendi sektörü, yoksa başlık (x3) + giriş metni (x1) puanlaması."""
    ft = fold(title)
    if BASVURU_RE.search(ft):
        return "basvuru"
    if sector:
        cat = map_sector(sector)
        if cat:
            return cat
    t = _prep_cat_text(ft)
    b = _prep_cat_text(fold(lead[:600]))
    scores = {}
    for cat, regs in CAT_REGEX.items():
        s = 0
        for r in regs:
            if r.search(t):
                s += 3
            elif r.search(b):
                s += 1
        scores[cat] = s
    best = max(scores.values())
    if best == 0:
        return "genel"
    for cat in CAT_PRIORITY:
        if scores[cat] == best:
            return cat
    return "genel"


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
RANGE_ARASI = re.compile(r"(?<![\d.,])" + NUM + r"\s*(?:tl|₺)\s*(?:ile|ve)\s*" + NUM
                         + r"\s*(?:tl|₺)\s*arasi")
PCT = re.compile(r"%\s*(\d{1,3})(?:,\d+)?|(?<![\d.,])(\d{1,3})(?:,\d+)?\s*%|yuzde\s*(\d{1,3})")

RW = (r"(?:bonus|puan|worldpuan|maxipuan|chip-?para|parafpara|nakit|indirim|iade|hediye|"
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
                ranges.append((lo, hi))
                occupied.append(m.span())
    tokens = []
    for m in MONEY.finditer(f):
        if any(a <= m.start() < b for a, b in occupied):
            continue
        kind = _classify(f, m)
        step = False
        if kind == "min":
            before = f[max(0, m.start() - 25):m.start()]
            after_raw = f[m.end():m.end() + 60]
            step = bool(
                re.search(r"\bher\s+(?:\w+\s+)?$", before)
                or re.match(r"\s*(?:['’][a-z]{1,4})?\s*(?:ve\s+(?:uzeri|ustu)\s+)?"
                            r"(?:\w+\s+){0,2}?her\b", after_raw))
        tokens.append({"value": _num(m.group(1)), "kind": kind, "step": step, "pos": m.start()})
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
    for p in allp:
        mins = [t for t in p["tokens"] if t["kind"] == "min"]
        lows = [lo for lo, _ in p["ranges"]]
        if not (mins or lows):
            continue
        alt = min([t["value"] for t in mins] + lows)
        highs = [hi for _, hi in p["ranges"]] + [t["value"] for t in p["tokens"] if t["kind"] == "ust"]
        if highs:
            ust = max(highs)
        chosen = next((t for t in mins if t["value"] == alt), None)
        if chosen and chosen["step"]:
            nxt = [t for t in p["tokens"]
                   if t["pos"] > chosen["pos"] and t["kind"] in ("other", "reward")
                   and 0 < t["value"] <= alt]
            if nxt:
                adim = min(nxt, key=lambda t: t["pos"])["value"]
        break
    if not ust:
        for p in allp:
            highs = [hi for _, hi in p["ranges"]] + [t["value"] for t in p["tokens"] if t["kind"] == "ust"]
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
                odul = rws[0]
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

    return {"alt_limit": alt, "ust_limit": ust, "odul": odul, "adim_odul": adim,
            "yuzde": yuzde, "tip": tip}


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
        if not (12 <= len(c) <= 220):
            continue
        if f in BAD_TITLES or f in BRAND_ONLY:
            continue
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


def analyze(title, text, sector=None):
    """Tek bir kampanya sayfasının başlık + ana içerik metninden tüm alanları üretir."""
    title = fix_glued(clean(title))
    if sector is None:
        sector = extract_sector(text)
    lines = prepare_lines(title, text)
    segments = split_segments(lines)
    lead = " ".join(lines)
    fin = extract_financials(title, segments)
    cat = detect_category(title, lead, sector)
    networks = extract_charging_networks(title + " " + lead[:600])
    if networks and cat == "genel":
        cat = "sarj"
    return {
        "baslik": title,
        "kategori": cat,
        "tip": fin["tip"],
        "sarj_aglar": networks,
        "alt_limit": fin["alt_limit"],
        "ust_limit": fin["ust_limit"],
        "odul": fin["odul"],
        "adim_odul": fin["adim_odul"],
        "yuzde": fin["yuzde"],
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

BANKS = [
    {
        "name": "Garanti Bonus",
        "list_urls": [
            "https://www.bonus.com.tr/kampanyalar",
            "https://www.bonus.com.tr/kampanyalar/sektor/akaryakit",
            "https://www.bonus.com.tr/kampanyalar/sektor/market-gida",
            "https://www.bonus.com.tr/kampanyalar/sektor/e-ticaret",
        ],
        "link_re": r"^https?://(?:www\.)?bonus\.com\.tr/kampanyalar/[^/?#]+$",
        "exclude_re": r"/sektor|biten|arsiv|gecmis",
    },
    {
        "name": "VakıfKart",
        "list_urls": ["https://www.vakifkart.com.tr/kampanyalar"],
        "page_pattern": "https://www.vakifkart.com.tr/kampanyalar/sayfa/{n}",
        "link_re": r"vakifkart\.com\.tr/kampanyalar/[^/?#]+",
        "exclude_re": r"/sayfa/|biten|arsiv",
    },
    {
        "name": "Axess",
        "list_urls": ["https://www.axess.com.tr/axess/kampanyalar"],
        "link_re": r"axess\.com\.tr/.*/kampanya",
        "exclude_re": r"/kampanyalar/?$|biten|arsiv|gecmis",
    },
    {
        "name": "Halkbank Paraf",
        "list_urls": ["https://www.paraf.com.tr/tr/kampanyalar.html"],
        "link_re": r"paraf\.com\.tr/.*/kampanyalar/.+",
        "exclude_re": r"kampanyalar\.html|biten|arsiv",
    },
    {
        "name": "TEB",
        "list_urls": ["https://www.teb.com.tr/sizin-icin/kredi-karti-kampanyalari/"],
        # Sadece URL'sinde 'kampanya' geçen sayfalar; hesap/kredi/sigorta sayfaları alınmaz.
        "link_re": r"teb\.com\.tr/.*kampanya",
        "exclude_re": r"kredi-karti-kampanyalari/?$|basvuru|biten|arsiv",
    },
    {
        "name": "Enpara",
        "list_urls": ["https://www.enpara.com/kampanyalar"],
        "link_re": r"enpara\.com/kampanyalar/.+",
        "exclude_re": r"biten|arsiv",
    },
    {
        "name": "GetirFinans",
        "list_urls": ["https://www.getirfinans.com/kampanyalar"],
        "link_re": r"getirfinans\.com/.*kampanya",
        "exclude_re": r"/kampanyalar/?$|biten|arsiv",
    },
]

# --------------------------------------------------------------------------
# Tarayıcı tarafı
# --------------------------------------------------------------------------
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


def head_of_title(t):
    """'Başlık | Kampanyalar | Banka' -> 'Başlık'"""
    return re.split(r"\s[|\u2013\u2014]\s|\s-\s", t or "")[0].strip()


def log(*a):
    print(*a, flush=True)


def save_debug(page, name, tag):
    try:
        os.makedirs(DEBUG_DIR, exist_ok=True)
        safe = re.sub(r"[^a-z0-9]+", "_", fold(name))
        with open(os.path.join(DEBUG_DIR, f"{safe}_{tag}.html"), "w", encoding="utf-8") as f:
            f.write(page.content()[:400000])
        page.screenshot(path=os.path.join(DEBUG_DIR, f"{safe}_{tag}.png"), full_page=False)
    except Exception as e:  # debug asla akışı bozmasın
        log("   (debug kaydedilemedi:", e, ")")


def looks_blocked(page):
    try:
        probe = fold((page.title() or "") + " " + page.inner_text("body")[:400])
        return any(h in probe for h in BLOCK_HINTS)
    except Exception:
        return False


def dismiss_cookies(page):
    for txt in ("Tümünü Kabul Et", "Hepsini Kabul Et", "Kabul Ediyorum", "Kabul Et", "Anladım"):
        try:
            b = page.query_selector(f"button:has-text('{txt}')")
            if b and b.is_visible():
                b.click(timeout=1500)
                page.wait_for_timeout(300)
                return
        except Exception:
            pass


def expand_all(page, max_rounds=40):
    """'Daha Fazla' butonlarına basar ve sayfayı sona kadar kaydırır (lazy-load için)."""
    last, stable = -1, 0
    for _ in range(max_rounds):
        clicked = False
        for sel in LOAD_MORE:
            try:
                btn = page.query_selector(sel)
                if btn and btn.is_visible():
                    btn.scroll_into_view_if_needed(timeout=2000)
                    btn.click(timeout=3000)
                    clicked = True
                    page.wait_for_timeout(900)
                    break
            except Exception:
                pass
        try:
            page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
        except Exception:
            pass
        page.wait_for_timeout(700)
        n = page.evaluate("document.querySelectorAll('a[href]').length")
        if not clicked and n == last:
            stable += 1
            if stable >= 2:
                break
        else:
            stable = 0
        last = n


def collect_links(page, url, cfg, cards, expand=True):
    import re as _re
    link_re = _re.compile(cfg["link_re"], _re.I)
    excl_re = _re.compile(cfg["exclude_re"], _re.I) if cfg.get("exclude_re") else None
    list_canon = {canon_url(u) for u in cfg["list_urls"]}
    try:
        page.goto(url, timeout=45000, wait_until="domcontentloaded")
    except Exception as e:
        log(f"   ! liste açılamadı {url}: {str(e)[:90]}")
        return
    try:
        page.wait_for_load_state("networkidle", timeout=8000)
    except Exception:
        pass
    if looks_blocked(page):
        log(f"   ! {url} bot koruması/erişim engeli gibi görünüyor")
    dismiss_cookies(page)
    if expand:
        expand_all(page)
    host = urlparse(url).netloc.replace("www.", "")
    for it in page.evaluate(LINKS_JS):
        href = it.get("href") or ""
        if not href.startswith("http"):
            continue
        cu = canon_url(href)
        if urlparse(cu).netloc.replace("www.", "") != host:
            continue
        if cu in list_canon or not link_re.search(cu) or (excl_re and excl_re.search(fold(cu))):
            continue
        card = cards.setdefault(cu, {"text": "", "img": ""})
        if len(it.get("text", "")) > len(card["text"]):
            card["text"] = it["text"]
        if it.get("img") and not card["img"]:
            card["img"] = it["img"]


def fetch_detail(page, url, retries=2):
    last = None
    for attempt in range(retries + 1):
        try:
            page.goto(url, timeout=30000, wait_until="domcontentloaded")
            page.wait_for_timeout(600)
            try:
                page.wait_for_load_state("networkidle", timeout=4000)
            except Exception:
                pass
            data = page.evaluate(DETAIL_JS)
            if data and len(data.get("text", "")) > 80:
                return data
        except Exception as e:
            last = e
        time.sleep(1.5 * (attempt + 1))
    log(f"   ! detay alınamadı {url}: {str(last)[:80] if last else 'boş içerik'}")
    return None


def abs_url(base, u):
    from urllib.parse import urljoin
    return urljoin(base, u) if u else ""


def build_campaign(bank, url, card, data):
    title = choose_title(list(data.get("heads", [])) + [head_of_title(data.get("og", "")),
                                                        head_of_title(data.get("doctitle", "")),
                                                        card.get("text", "")])
    if not title:
        return None, "baslik_yok"
    a = analyze(title, data.get("text", ""))
    if not is_campaign(a):
        return None, "kampanya_degil"
    a_out = {"banka": bank}
    a_out.update(a)
    a_out["gorsel"] = abs_url(url, card.get("img") or data.get("img") or "")
    a_out["link"] = url
    return a_out, None


def scrape_bank(list_page, detail_page, cfg):
    name = cfg["name"]
    cards = {}
    for lu in cfg["list_urls"]:
        collect_links(list_page, lu, cfg, cards)
    if cfg.get("page_pattern"):
        n = 2
        while n <= cfg.get("max_pages", 25):
            before = len(cards)
            collect_links(list_page, cfg["page_pattern"].format(n=n), cfg, cards, expand=False)
            if len(cards) == before:
                break
            n += 1
    if not cards:
        save_debug(list_page, name, "liste")
        return [], {"durum": "liste_bos", "adet": 0, "bulunan_link": 0}
    items, rejected = [], Counter()
    for url, card in list(cards.items())[:MAX_DETAIL_PER_BANK]:
        data = fetch_detail(detail_page, url)
        if not data:
            rejected["detay_acilamadi"] += 1
            continue
        item, reason = build_campaign(name, url, card, data)
        if item:
            items.append(item)
        else:
            rejected[reason] += 1
    info = {"durum": "ok" if items else "bos", "adet": len(items), "bulunan_link": len(cards)}
    if rejected:
        info["elenen"] = dict(rejected)
    if not items:
        save_debug(detail_page, name, "detay")
    return items, info


def load_previous():
    try:
        with open(OUTPUT, encoding="utf-8") as f:
            return json.load(f).get("kampanyalar", [])
    except Exception:
        return []


def main():
    from playwright.sync_api import sync_playwright

    prev = load_previous()
    prev_by_bank = {}
    for c in prev:
        prev_by_bank.setdefault(c.get("banka"), []).append(c)

    all_items, status = [], {}
    seen = set()
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, args=["--no-sandbox"])
        ctx = browser.new_context(
            user_agent=UA, locale="tr-TR", timezone_id="Europe/Istanbul",
            viewport={"width": 1366, "height": 900},
            extra_http_headers={"Accept-Language": "tr-TR,tr;q=0.9,en;q=0.5"},
        )
        if BLOCK_ASSETS:
            ctx.route("**/*", lambda r: r.abort()
                      if r.request.resource_type in ("image", "media", "font") else r.continue_())
        list_page, detail_page = ctx.new_page(), ctx.new_page()

        for cfg in BANKS:
            name = cfg["name"]
            t0 = time.time()
            log(f"\n== {name} ==")
            try:
                items, info = scrape_bank(list_page, detail_page, cfg)
            except Exception as e:
                items, info = [], {"durum": "hata", "adet": 0, "mesaj": str(e)[:200]}
                save_debug(list_page, name, "hata")
            fresh = []
            for it in items:
                if it["link"] not in seen:
                    seen.add(it["link"])
                    fresh.append(it)
            if not fresh and prev_by_bank.get(name):
                old = []
                for c in prev_by_bank[name]:
                    c = dict(c)
                    c["eski"] = True
                    old.append(c)
                fresh = old
                info["durum"] = (info.get("durum") or "bos") + "_eski_veri_korundu"
                info["korunan"] = len(old)
            all_items.extend(fresh)
            info["sure_sn"] = round(time.time() - t0, 1)
            status[name] = info
            log(f"   -> {info}")
        browser.close()

    total_fresh = sum(1 for c in all_items if not c.get("eski"))
    log(f"\nToplam: {len(all_items)} kampanya ({total_fresh} taze)")
    if total_fresh == 0:
        log("HİÇ taze veri gelmedi; mevcut JSON'a dokunulmadı.")
        sys.exit(1)

    out = {
        "son_guncelleme": datetime.now(TR_TZ).strftime("%Y-%m-%d %H:%M"),
        "banka_durumu": status,
        "kampanyalar": all_items,
    }
    with open(OUTPUT, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)


if __name__ == "__main__":
    main()
