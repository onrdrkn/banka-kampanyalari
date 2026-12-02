import json
import re
from datetime import datetime
from playwright.sync_api import sync_playwright

BANKS = [
    {"name": "Garanti Bonus", "url": "https://www.bonus.com.tr/kampanyalar", "include": "/kampanyalar/", "exclude": ["biten", "arsiv", "kategoriler", "tum-kampanyalar", "egitim-kampanyalari"]},
    {"name": "Axess", "url": "https://www.axess.com.tr/axess/kampanyalar", "include": "/kampanyalar/", "exclude": ["biten", "arsiv", "ticarikartlar"]},
    {"name": "VakıfKart", "url": "https://www.vakifkart.com.tr/kampanyalar", "include": "/kampanyalar/", "exclude": ["biten", "arsiv", "gecmis"]},
    {"name": "TEB", "url": "https://www.teb.com.tr/sizin-icin/kredi-karti-kampanyalari/", "include": "/sizin-icin/", "exclude": ["kredi-karti-kampanyalari", "basvuru"]},
    {"name": "Halkbank Paraf", "url": "https://www.paraf.com.tr/tr/kampanyalar.html", "include": "/kampanyalar/", "exclude": ["biten", "arsiv", "kampanyalar.html"]},
    {"name": "Enpara", "url": "https://www.enpara.com/kampanyalar", "include": "/kampanyalar/", "exclude": ["biten", "arsiv"]},
    {"name": "GetirFinans", "url": "https://www.getirfinans.com/kampanyalar", "include": "kampanya", "exclude": ["biten"]}
]

# Bilinen özel/popüler niş kampanya adresleri (Ana sayfada gömülü kalanları yakalamak için)
EXTRA_URLS = [
    {"name": "VakıfKart", "url": "https://www.vakifkart.com.tr/kampanyalar/elektrikli-sarj-istasyonlarindan-harcamalariniza-20-indirim-41122"},
    {"name": "Halkbank Paraf", "url": "https://www.paraf.com.tr/tr/Paraf-Premiumu-Kesfedin/paraf-premiumdan-amazon-prime-uyeligi-hediye.html"},
    {"name": "Halkbank Paraf", "url": "https://www.parafgenc.com.tr/tr/parafgencizi-taniyin/dijital-platformlarda-indirim.html"}
]

CATEGORIES = {
    "sarj": ["şarj", "sarj", "elektrikli araç", "elektrikli arac", "eşarj", "esarj", "zes", "trugo", "sharz", "voltrun", "beefull", "astor", "wat", "oncharge", "enyakıt", "en yakıt"],
    "dijital": ["amazon prime", "netflix", "spotify", "youtube", "disney", "dijital platform", "üyelik", "exxen", "gain", "chatgpt"],
    "market": ["market", "gıda", "süpermarket", "migros", "carrefour", "şok", "a101", "bim", "getir", "macro"],
    "akaryakit": ["akaryakıt", "benzin", "motorin", "opet", "shell", "petrol ofisi", "bp", "total", "aytemiz"],
    "fatura": ["fatura", "otomatik ödeme", "elektrik faturası", "su faturası", "doğalgaz", "vergi", "mtv"],
    "restoran": ["restoran", "kafe", "yemek", "kahve", "getiryemek", "yemeksepeti", "starbucks"],
    "giyim": ["giyim", "ayakkabı", "tekstil", "moda", "lcw", "zara", "boyner", "avm", "koton", "mavi"],
    "eticaret": ["e-ticaret", "internet alışveriş", "online alışveriş", "trendyol", "hepsiburada", "amazon", "n11"]
}

CHARGING_BRANDS = ["Eşarj", "ZES", "Trugo", "Sharz", "Voltrun", "Beefull", "Astor", "WAT", "OnCharge", "Enyakıt", "MyCharge", "Tesla"]
BAD_TITLES = ["biten kampanyalar", "tüm kampanyalar", "detaylı bilgi", "hemen başvur", "kampanya koşulları", "arşiv", "geçmiş kampanyalar", "daha fazlasını göster"]

def detect_category(text):
    t = text.lower()
    for cat, keywords in CATEGORIES.items():
        if any(k in t for k in keywords):
            return cat
    return "genel"

def extract_charging_networks(text):
    t = text.lower()
    return list(set([brand for brand in CHARGING_BRANDS if brand.lower() in t]))

def extract_financials(text):
    clean_text = text.replace(".", "")
    matches = re.findall(r'(\d+)\s*TL', clean_text, re.IGNORECASE)
    numbers = [int(n) for n in matches if 15 <= int(n) <= 50000]
    min_spend, reward = 0, 0
    unique_nums = sorted(list(set(numbers)), reverse=True)
    if len(unique_nums) >= 2:
        min_spend, reward = unique_nums[0], unique_nums[1]
    elif len(unique_nums) == 1:
        reward = unique_nums[0]
    return min_spend, reward

def process_campaign_page(page, bank_name, url, fallback_title=""):
    try:
        page.goto(url, timeout=25000, wait_until="domcontentloaded")
        page.wait_for_timeout(1500)
        h1 = page.query_selector("h1")
        page_title = h1.inner_text().strip() if h1 else fallback_title
        title = " ".join(page_title.split()) if page_title else fallback_title
        if not title or len(title) < 10:
            return None

        body_text = page.inner_text("body")[:3000]
        combined = f"{title} {body_text[:1500]}"
        cat = detect_category(title)
        if cat == "genel":
            cat = detect_category(body_text[:800])

        networks = extract_charging_networks(combined) if cat == "sarj" else []
        min_spend, reward = extract_financials(combined)

        return {
            "banka": bank_name,
            "baslik": title,
            "kategori": cat,
            "sarj_aglar": networks,
            "alt_limit": min_spend,
            "odul": reward,
            "link": url
        }
    except Exception:
        return None

def scrape_campaigns():
    results = {
        "son_guncelleme": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "kampanyalar": []
    }
    visited_urls = set()

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/123.0.0.0 Safari/537.36"
        )
        page = context.new_page()

        # 1. Özel tanımlı kampanyaları (Şarj, Amazon Prime vb.) kesin olarak çek
        for item in EXTRA_URLS:
            if item["url"] not in visited_urls:
                visited_urls.add(item["url"])
                data = process_campaign_page(page, item["name"], item["url"])
                if data:
                    results["kampanyalar"].append(data)

        # 2. Tüm bankaların ana kampanya sayfalarını tara
        for bank in BANKS:
            try:
                page.goto(bank["url"], timeout=35000, wait_until="networkidle")
                page.wait_for_timeout(2500)

                # "Daha Fazla Göster" butonları varsa tıkla (Özellikle Axess ve Paraf için)
                for _ in range(2):
                    more_btn = page.query_selector("text=/Daha Fazla/i")
                    if more_btn:
                        try:
                            more_btn.click()
                            page.wait_for_timeout(1500)
                        except Exception:
                            break

                links = page.query_selector_all("a")
                candidates = []
                base_domain = "/".join(bank["url"].split("/")[:3])

                for link in links:
                    href = link.get_attribute("href")
                    raw_title = link.inner_text().strip()
                    title = " ".join(raw_title.split())

                    if not href:
                        continue
                    full_url = href if href.startswith("http") else f"{base_domain}/{href.lstrip('/')}"

                    if full_url in visited_urls or full_url == bank["url"]:
                        continue
                    if bank["include"] not in full_url:
                        continue
                    if any(ex in full_url.lower() for ex in bank["exclude"]):
                        continue
                    if any(bad in title.lower() for bad in BAD_TITLES):
                        continue

                    visited_urls.add(full_url)
                    candidates.append((title if len(title) > 12 else "", full_url))

                # Her bankadan en güncel 25 kampanyayı derinlemesine tara
                for title, url in candidates[:25]:
                    data = process_campaign_page(page, bank["name"], url, title)
                    if data:
                        results["kampanyalar"].append(data)

            except Exception as e:
                print(f"{bank['name']} tarama hatası: {e}")

        browser.close()

    with open("kampanyalar.json", "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2)

if __name__ == "__main__":
    scrape_campaigns()
