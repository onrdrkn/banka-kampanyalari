import json
import re
from datetime import datetime
from playwright.sync_api import sync_playwright

BANKS = [
    {"name": "Garanti Bonus", "url": "https://bonus.com.tr", "keyword": "/kampanyalar/"},
    {"name": "Axess", "url": "https://axess.com.tr", "keyword": "/kampanya/"},
    {"name": "VakıfKart", "url": "https://vakifkart.com.tr", "keyword": "/kampanyalar/"},
    {"name": "TEB", "url": "https://teb.com.tr", "keyword": "/sizin-icin/"},
    {"name": "Halkbank Paraf", "url": "https://paraf.com.tr", "keyword": "/kampanyalar/"},
    {"name": "Enpara", "url": "https://enpara.com", "keyword": "/kampanyalar/"},
    {"name": "GetirFinans", "url": "https://getirfinans.com", "keyword": "kampanya"}
]

CATEGORIES = {
    "market": ["market", "gıda", "süpermarket", "migros", "carrefour", "şok", "a101", "bim", "getir"],
    "akaryakit": ["akaryakıt", "benzin", "motorin", "opet", "shell", "petrol ofisi", "bp", "total"],
    "fatura": ["fatura", "otomatik ödeme", "elektrik", "su", "doğalgaz", "internet", "telefon"],
    "restoran": ["restoran", "kafe", "yemek", "kahve", "getiryemek", "yemeksepeti"],
    "giyim": ["giyim", "ayakkabı", "tekstil", "moda", "lcw", "zara", "boyner", "avm"],
    "eticaret": ["e-ticaret", "internet alışveriş", "online", "trendyol", "hepsiburada", "amazon", "n11"]
}

def detect_category(text):
    text_lower = text.lower()
    for cat, keywords in CATEGORIES.items():
        if any(k in text_lower for k in keywords):
            return cat
    return "genel"

def extract_financials(text):
    # Örn: "1.500 TL ve üzeri harcamaya 150 TL puan" veya "1000 TL'ye 100 TL"
    clean_text = text.replace(".", "")
    numbers = [int(n) for n in re.findall(r'(\d+)\s*TL', clean_text, re.IGNORECASE)]
    numbers = [n for n in numbers if 10 <= n <= 100000] # Mantıklı TL aralıkları

    min_spend = 0
    reward = 0

    if len(numbers) >= 2:
        # Genellikle büyük rakam harcama şartı, küçük rakam kazanılan ödüldür
        sorted_nums = sorted(list(set(numbers)), reverse=True)
        if len(sorted_nums) >= 2:
            min_spend = sorted_nums[0]
            reward = sorted_nums[1]
    elif len(numbers) == 1:
        reward = numbers[0]

    return min_spend, reward

def scrape_campaigns():
    results = {
        "son_guncelleme": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "kampanyalar": []
    }

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
        )
        page = context.new_page()

        for bank in BANKS:
            try:
                page.goto(bank["url"], timeout=30000, wait_until="networkidle")
                page.wait_for_timeout(1500)

                links = page.query_selector_all("a")
                candidate_urls = []
                seen = set()

                for link in links:
                    href = link.get_attribute("href")
                    title = link.inner_text().strip().replace("\n", " ")
                    if href and bank["keyword"] in href and len(title) > 15:
                        full_url = href if href.startswith("http") else f"{bank['url'].split('/kampanya')[0].rstrip('/')}/{href.lstrip('/')}"
                        if full_url not in seen:
                            seen.add(full_url)
                            candidate_urls.append((title, full_url))

                # GitHub Actions süresini aşmamak için banka başına en güncel 12 kampanyanın detayına gir
                for title, url in candidate_urls[:12]:
                    try:
                        page.goto(url, timeout=20000, wait_until="domcontentloaded")
                        page.wait_for_timeout(1000)
                        body_text = page.inner_text("body")
                        
                        # Başlık + ilk 1500 karakter detay metnini analiz et
                        combined_text = f"{title} {body_text[:1500]}"
                        cat = detect_category(combined_text)
                        min_spend, reward = extract_financials(combined_text)

                        results["kampanyalar"].append({
                            "banka": bank["name"],
                            "baslik": title,
                            "kategori": cat,
                            "alt_limit": min_spend,
                            "odul": reward,
                            "link": url
                        })
                    except Exception:
                        # Detay sayfası açılmazsa sadece başlıktan çıkarım yap
                        cat = detect_category(title)
                        min_spend, reward = extract_financials(title)
                        results["kampanyalar"].append({
                            "banka": bank["name"],
                            "baslik": title,
                            "kategori": cat,
                            "alt_limit": min_spend,
                            "odul": reward,
                            "link": url
                        })

            except Exception as e:
                print(f"{bank['name']} taranırken hata: {e}")

        browser.close()

    with open("kampanyalar.json", "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2)

if __name__ == "__main__":
    scrape_campaigns()
