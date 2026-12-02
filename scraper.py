import json
import re
from datetime import datetime
from playwright.sync_api import sync_playwright

TARGETS = [
    {"name": "Garanti Bonus", "url": "https://www.bonus.com.tr/kampanyalar", "include": "/kampanyalar/", "exclude": ["biten", "arsiv", "kategoriler", "tum-kampanyalar", "egitim-kampanyalari", "/sektor/"]},
    {"name": "Garanti Bonus", "url": "https://www.bonus.com.tr/kampanyalar/sektor/akaryakit", "include": "/kampanyalar/", "exclude": ["biten", "arsiv", "/sektor/"]},
    {"name": "Axess", "url": "https://www.axess.com.tr/axess/kampanyalar", "include": "/axess/kampanyalar/", "exclude": ["biten", "arsiv", "kategori", "yurt-disi-kampanyalari"]},
    {"name": "VakıfKart", "url": "https://www.vakifkart.com.tr/kampanyalar", "include": "/kampanyalar/", "exclude": ["biten", "arsiv", "gecmis"]},
    {"name": "TEB", "url": "https://www.teb.com.tr/sizin-icin/kredi-karti-kampanyalari/", "include": "/sizin-icin/", "exclude": ["kredi-karti-kampanyalari", "basvuru"]},
    {"name": "Halkbank Paraf", "url": "https://www.paraf.com.tr/tr/kampanyalar.html", "include": "/kampanyalar/", "exclude": ["biten", "arsiv", "kampanyalar.html"]},
    {"name": "Enpara", "url": "https://www.enpara.com/kampanyalar", "include": "/kampanyalar/", "exclude": ["biten", "arsiv"]},
    {"name": "GetirFinans", "url": "https://www.getirfinans.com/kampanyalar", "include": "kampanya", "exclude": ["biten"]}
]

CATEGORIES = {
    "sarj": ["şarj", "sarj", "elektrikli araç", "elektrikli arac", "eşarj", "esarj", "zes", "trugo", "sharz", "voltrun", "beefull", "astor", "wat", "oncharge", "gio", "mycharge", "ovolt", "shell recharge", "recharge"],
    "market": ["market", "gıda", "süpermarket", "migros", "carrefour", "şok", "a101", "bim", "getir", "iste gelsin", "macro"],
    "akaryakit": ["akaryakıt", "benzin", "motorin", "opet", "shell", "petrol ofisi", "bp", "total", "aytemiz", "lukoil", "totalenergies"],
    "fatura": ["fatura", "otomatik ödeme", "elektrik faturası", "su faturası", "doğalgaz", "internet faturası", "vergi", "mtv"],
    "dijital": ["amazon prime", "netflix", "spotify", "youtube", "disney", "exxen", "blutv", "gain", "dijital", "üyelik"],
    "restoran": ["restoran", "kafe", "yemek", "kahve", "getiryemek", "yemeksepeti", "trendyol yemek", "starbucks"],
    "giyim": ["giyim", "ayakkabı", "tekstil", "moda", "lcw", "zara", "boyner", "avm", "koton", "mavi", "defacto"],
    "eticaret": ["e-ticaret", "internet alışveriş", "online alışveriş", "trendyol", "hepsiburada", "amazon", "n11", "çiçeksepeti"]
}

CHARGING_BRANDS = ["Eşarj", "ZES", "Trugo", "Sharz", "Voltrun", "Beefull", "Astor", "WAT", "OnCharge", "Gio", "MyCharge", "Ovolt", "Shell Recharge", "Togg", "Tesla"]

BAD_TITLE_PATTERNS = [
    "kampanyaları", "tüm kampanyalar", "biten kampanyalar", "detaylı bilgi",
    "hemen başvur", "kampanya koşulları", "arşiv", "geçmiş kampanyalar", "kategori"
]

def detect_category_from_title(title):
    t = title.lower()
    if any(k in t for k in CATEGORIES["sarj"]):
        return "sarj"
    for cat, keywords in CATEGORIES.items():
        if cat == "sarj":
            continue
        if any(k in t for k in keywords):
            return cat
    return "genel"

def extract_charging_networks(text):
    t = text.lower()
    found = [brand for brand in CHARGING_BRANDS if brand.lower() in t]
    return list(set(found))

def extract_financials(text):
    clean_text = text.replace(".", "")
    matches = re.findall(r'(\d+)\s*TL', clean_text, re.IGNORECASE)
    numbers = [int(n) for n in matches if 15 <= int(n) <= 50000]

    min_spend = 0
    reward = 0
    unique_nums = sorted(list(set(numbers)), reverse=True)

    if len(unique_nums) >= 2:
        min_spend = unique_nums[0]
        reward = unique_nums[1]
    elif len(unique_nums) == 1:
        reward = unique_nums[0]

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
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
        )
        page = context.new_page()

        for target in TARGETS:
            try:
                page.goto(target["url"], timeout=25000, wait_until="domcontentloaded")
                page.wait_for_timeout(1500)

                links = page.query_selector_all("a")
                candidate_urls = []

                for link in links:
                    href = link.get_attribute("href")
                    raw_title = link.inner_text().strip()
                    title = " ".join(raw_title.split())

                    if not href or len(title) < 18 or len(title) > 180:
                        continue
                    t_lower = title.lower()
                    if any(bad == t_lower or t_lower.endswith(bad) for bad in BAD_TITLE_PATTERNS):
                        continue
                    if target["include"] not in href:
                        continue
                    if any(ex in href.lower() for ex in target["exclude"]):
                        continue

                    base_domain = "/".join(target["url"].split("/")[:3])
                    full_url = href if href.startswith("http") else f"{base_domain}/{href.lstrip('/')}"

                    if full_url not in global_seen_urls and full_url != target["url"]:
                        global_seen_urls.add(full_url)
                        candidate_urls.append((title, full_url))

                for title, url in candidate_urls[:14]:
                    cat = detect_category_from_title(title)
                    networks = extract_charging_networks(title)
                    min_spend, reward = extract_financials(title)

                    try:
                        page.goto(url, timeout=10000, wait_until="domcontentloaded")
                        page.wait_for_timeout(600)
                        body_text = page.inner_text("body")[:2000]

                        if cat == "sarj":
                            networks = list(set(networks + extract_charging_networks(body_text)))

                        detail_min, detail_reward = extract_financials(body_text[:1000])
                        if detail_min > 0:
                            min_spend = detail_min
                        if detail_reward > 0:
                            reward = detail_reward
                    except Exception:
                        pass

                    results["kampanyalar"].append({
                        "banka": target["name"],
                        "baslik": title,
                        "kategori": cat,
                        "sarj_aglar": networks,
                        "alt_limit": min_spend,
                        "odul": reward,
                        "link": url
                    })

            except Exception as e:
                print(f"{target['name']} hata: {e}")

        browser.close()

    with open("kampanyalar.json", "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2)

if __name__ == "__main__":
    scrape_campaigns()
