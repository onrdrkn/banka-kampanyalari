import json
import re
from datetime import datetime
from playwright.sync_api import sync_playwright

TARGETS = [
    # Garanti Bonus - Genel ve Sektörel
    {"name": "Garanti Bonus", "url": "https://www.bonus.com.tr/kampanyalar", "include": "/kampanyalar/"},
    {"name": "Garanti Bonus", "url": "https://www.bonus.com.tr/kampanyalar/sektor/akaryakit", "include": "/kampanyalar/"},
    {"name": "Garanti Bonus", "url": "https://www.bonus.com.tr/kampanyalar/sektor/market", "include": "/kampanyalar/"},
    {"name": "Garanti Bonus", "url": "https://www.bonus.com.tr/kampanyalar/sektor/e-ticaret", "include": "/kampanyalar/"},
    # Axess
    {"name": "Axess", "url": "https://www.axess.com.tr/axess/kampanyalar", "include": "/kampanya"},
    # VakıfKart - Genel ve Sektörel
    {"name": "VakıfKart", "url": "https://www.vakifkart.com.tr/kampanyalar", "include": "/kampanyalar/"},
    {"name": "VakıfKart", "url": "https://www.vakifkart.com.tr/kampanyalar/akaryakit-ve-otomotiv", "include": "/kampanyalar/"},
    {"name": "VakıfKart", "url": "https://www.vakifkart.com.tr/kampanyalar/market-ve-gida", "include": "/kampanyalar/"},
    # TEB
    {"name": "TEB", "url": "https://www.teb.com.tr/sizin-icin/kredi-karti-kampanyalari/", "include": "/sizin-icin/"},
    # Halkbank Paraf
    {"name": "Halkbank Paraf", "url": "https://www.paraf.com.tr/tr/kampanyalar.html", "include": "/kampanyalar/"},
    # Enpara
    {"name": "Enpara", "url": "https://www.enpara.com/kampanyalar", "include": "/kampanyalar/"},
    # GetirFinans
    {"name": "GetirFinans", "url": "https://www.getirfinans.com/kampanyalar", "include": "kampanya"}
]

JUNK_EXACT = {
    "akaryakıt / otomotiv", "gıda / market / restoran", "giyim / aksesuar / kozmetik",
    "seyahat / konaklama", "eğitim / kırtasiye", "elektronik / beyaz eşya",
    "mobilya / dekorasyon", "sağlık / sigorta", "e-ticaret / internet",
    "diğer kampanyalar", "tüm kampanyalar", "biten kampanyalar", "arşiv",
    "yurt dışı kampanyaları", "eğitim kampanyaları", "48 bonus avantajları",
    "kampanya koşulları", "hemen başvur", "detaylı bilgi"
}

JUNK_URL_PARTS = [
    "/sektor/", "biten", "arsiv", "gecmis", "kategoriler", "tum-kampanyalar",
    "akaryakit-ve-otomotiv", "market-ve-gida", "giyim-ve-aksesuar", "seyahat-ve-turizm",
    "egitim-ve-kirtasiye", "elektronik", "mobilya", "saglik", "diger"
]

CATEGORIES = {
    "sarj": ["şarj", "sarj", "elektrikli araç", "elektrikli arac", "eşarj", "esarj", "zes", "trugo", "sharz", "voltrun", "beefull", "astor", "wat", "oncharge", "gio", "shell recharge", "ovolt", "mycharge"],
    "dijital": ["netflix", "spotify", "youtube", "exxen", "blutv", "gain", "amazon prime", "prime video", "disney", "s sport", "tod", "bein", "dijital platform", "üyelik", "abonelik"],
    "market": ["süpermarket", "market alışveriş", "migros", "carrefour", "şok market", "a101", "bim", "getir", "macrocenter", "gıda alışveriş"],
    "akaryakit": ["akaryakıt", "benzin", "motorin", "opet", "shell", "petrol ofisi", "bp", "totalenergies", "aytemiz", "lukoil"],
    "fatura": ["fatura", "otomatik ödeme", "elektrik faturası", "su faturası", "doğalgaz", "internet faturası", "vergi", "mtv"],
    "restoran": ["restoran", "kafe", "yemek", "kahve", "getiryemek", "yemeksepeti", "trendyol yemek", "starbucks"],
    "giyim": ["giyim", "ayakkabı", "tekstil", "moda", "lcw", "zara", "boyner", "koton", "mavi", "defacto"],
    "eticaret": ["e-ticaret", "internet alışveriş", "online alışveriş", "trendyol", "hepsiburada", "amazon.com.tr", "n11", "çiçeksepeti"]
}

CHARGING_BRANDS = ["Eşarj", "ZES", "Trugo", "Sharz", "Voltrun", "Beefull", "Astor", "WAT", "OnCharge", "Gio", "Shell Recharge", "Ovolt", "MyCharge"]

def detect_category(title, detail=""):
    t = title.lower()
    # Yapı market / mobilya kelimesi varsa "market" ile karıştırma
    if "yapı market" in t or "mobilya" in t or "dekorasyon" in t:
        return "genel"
    for cat, words in CATEGORIES.items():
        if any(w in t for w in words):
            return cat
    # Başlıkta yoksa detay metninin ilk 600 karakterinde sadece şarj ve dijital platform ara
    d = detail[:600].lower()
    for cat in ["sarj", "dijital"]:
        if any(w in d for w in CATEGORIES[cat]):
            return cat
    return "genel"

def extract_charging_networks(text):
    t = text.lower()
    return list(set([b for b in CHARGING_BRANDS if b.lower() in t]))

def extract_financials(text):
    clean = text.replace(".", "")
    min_spend = 0
    reward = 0

    # Kalıp 1: "1.500 TL ve üzeri ... 150 TL"
    m1 = re.search(r'(\d+)\s*TL\s*(?:ve\s*üzeri|üzeri|harcamaya|harcamanıza|alışverişe|alışverişinize).*?(\d+)\s*TL', clean, re.IGNORECASE)
    if m1:
        v1, v2 = int(m1.group(1)), int(m1.group(2))
        if v1 > v2 and v2 <= 10000:
            return v1, v2

    # Kalıp 2: "toplam 500 TL bonus/puan/indirim"
    m2 = re.search(r'(?:toplam|varan)\s*(\d+)\s*TL\s*(?:bonus|puan|parafpara|chip-para|worldpuan|indirim|iade|nakit)', clean, re.IGNORECASE)
    if m2:
        val = int(m2.group(1))
        if val <= 15000:
            reward = val

    # Kalıp 3: "en az 1000 TL"
    m3 = re.search(r'(?:en\s*az|minimum|tek\s*seferde)\s*(\d+)\s*TL', clean, re.IGNORECASE)
    if m3:
        val = int(m3.group(1))
        if val <= 50000:
            min_spend = val

    return min_spend, reward

def scrape_campaigns():
    results = {
        "son_guncelleme": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "kampanyalar": []
    }
    global_seen_urls = set()

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/123.0.0.0 Safari/537.36"
        )
        page = context.new_page()

        for target in TARGETS:
            try:
                page.goto(target["url"], timeout=25000, wait_until="domcontentloaded")
                page.wait_for_timeout(2000)

                links = page.query_selector_all("a")
                candidates = []

                for link in links:
                    href = link.get_attribute("href")
                    raw_title = link.inner_text().strip()
                    title = " ".join(raw_title.split())
                    t_low = title.lower()

                    if not href or len(title) < 16 or len(title) > 180:
                        continue
                    if t_low in JUNK_EXACT or any(j in t_low for j in ["biten kampanya", "tüm kampanyalar", "kampanya koşulları"]):
                        continue
                    if target["include"] not in href:
                        continue
                    if any(u in href.lower() for u in JUNK_URL_PARTS):
                        continue

                    base = "/".join(target["url"].split("/")[:3])
                    full_url = href if href.startswith("http") else f"{base}/{href.lstrip('/')}"

                    if full_url not in global_seen_urls and full_url != target["url"]:
                        global_seen_urls.add(full_url)
                        candidates.append((title, full_url))

                for title, url in candidates[:12]:
                    detail_snippet = ""
                    try:
                        page.goto(url, timeout=12000, wait_until="domcontentloaded")
                        page.wait_for_timeout(800)
                        # Sadece ana içerik alanını al (menü ve footer gürültüsünü önle)
                        main_el = page.query_selector("main, article, .campaign-detail, .kampanya-detay, #content")
                        body_text = main_el.inner_text() if main_el else page.inner_text("body")
                        detail_snippet = " ".join(body_text.split())[:1500]
                    except Exception:
                        pass

                    cat = detect_category(title, detail_snippet)
                    networks = extract_charging_networks(f"{title} {detail_snippet}")
                    if networks and cat == "genel":
                        cat = "sarj"

                    min_spend, reward = extract_financials(f"{title} {detail_snippet[:800]}")

                    results["kampanyalar"].append({
                        "banka": target["name"],
                        "baslik": title,
                        "detay": detail_snippet[:350],
                        "kategori": cat,
                        "sarj_aglar": networks,
                        "alt_limit": min_spend,
                        "odul": reward,
                        "link": url
                    })

            except Exception as e:
                print(f"{target['name']} ({target['url']}) hata: {e}")

        browser.close()

    with open("kampanyalar.json", "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2)

if __name__ == "__main__":
    scrape_campaigns()
