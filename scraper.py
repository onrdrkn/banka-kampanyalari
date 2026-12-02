import json
from datetime import datetime
from playwright.sync_api import sync_playwright

BANKS = [
    {"name": "Garanti Bonus", "url": "https://www.bonus.com.tr/kampanyalar", "keyword": "/kampanyalar/"},
    {"name": "Axess", "url": "https://www.axess.com.tr/axess/kampanyalar", "keyword": "/kampanya/"},
    {"name": "VakıfKart", "url": "https://www.vakifkart.com.tr/kampanyalar", "keyword": "/kampanyalar/"},
    {"name": "TEB", "url": "https://www.teb.com.tr/sizin-icin/kredi/", "keyword": "/sizin-icin/"},
    {"name": "Halkbank Paraf", "url": "https://www.paraf.com.tr/tr/kampanyalar.html", "keyword": "/kampanyalar/"},
    {"name": "Enpara", "url": "https://www.enpara.com/kampanyalar", "keyword": "/kampanyalar/"},
    {"name": "GetirFinans", "url": "https://www.getirfinans.com/", "keyword": "kampanya"}
]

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
                page.wait_for_timeout(2000) # Dinamik içeriklerin yüklenmesi için bekleme

                links = page.query_selector_all("a")
                seen_urls = set()

                for link in links:
                    href = link.get_attribute("href")
                    title = link.inner_text().strip().replace("\n", " ")

                    if href and bank["keyword"] in href and len(title) > 15:
                        full_url = href if href.startswith("http") else f"{bank['url'].split('/kampanya')[0].rstrip('/')}/{href.lstrip('/')}"
                        
                        if full_url not in seen_urls:
                            seen_urls.add(full_url)
                            results["kampanyalar"].append({
                                "banka": bank["name"],
                                "baslik": title,
                                "link": full_url
                            })
            except Exception as e:
                print(f"{bank['name']} taranırken hata oluştu: {e}")

        browser.close()

    with open("kampanyalar.json", "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2)

if __name__ == "__main__":
    scrape_campaigns()
