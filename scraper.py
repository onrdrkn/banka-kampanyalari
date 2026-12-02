import json
import re
from datetime import datetime
from playwright.sync_api import sync_playwright

BANKS = [
    {"name": "Garanti Bonus", "url": "https://www.bonus.com.tr/kampanyalar", "include": "/kampanyalar/", "exclude": ["biten", "arsiv", "kategoriler", "tum-kampanyalar", "egitim-kampanyalari", "/sektor/"]},
    {"name": "Garanti Bonus", "url": "https://www.bonus.com.tr/kampanyalar/sektor/akaryakit", "include": "/kampanyalar/", "exclude": ["biten", "arsiv", "kategoriler", "tum-kampanyalar", "/sektor/"]},
    {"name": "Axess", "url": "https://www.axess.com.tr/axess/kampanyalar", "include": "/kampanya", "exclude": ["biten", "arsiv"]},
    {"name": "TEB", "url": "https://www.teb.com.tr/sizin-icin/kredi-karti-kampanyalari/", "include": "/sizin-icin/", "exclude": ["kredi-karti-kampanyalari", "basvuru"]},
    {"name": "Halkbank Paraf", "url": "https://www.paraf.com.tr/tr/kampanyalar.html", "include": "/kampanyalar/", "exclude": ["biten", "arsiv", "kampanyalar.html"]},
    {"name": "GetirFinans", "url": "https://www.getirfinans.com/kampanyalar", "include": "kampanya", "exclude": ["biten"]}
]

CATEGORIES = {
    "sarj": ["şarj", "sarj", "elektrikli araç", "elektrikli arac", "eşarj", "esarj", "zes", "trugo", "sharz", "voltrun", "beefull", "astor", "wat", "oncharge", "gio", "shell recharge", "ovolt", "mycharge"],
    "dijital": ["netflix", "spotify", "youtube", "exxen", "blutv", "disney", "amazon prime", "dijital platform", "üyelik", "s sport", "gain", "tod"],
    "market": ["market", "gıda", "süpermarket", "migros", "carrefour", "şok", "a101", "bim", "getir", "iste gelsin", "macro"],
    "akaryakit": ["akaryakıt", "benzin", "motorin", "opet", "shell", "petrol ofisi", "bp", "total", "aytemiz", "lukoil"],
    "fatura": ["fatura", "otomatik ödeme", "elektrik faturası", "su faturası", "doğalgaz", "internet faturası", "vergi", "mtv"],
    "restoran": ["restoran", "kafe", "yemek", "kahve", "getiryemek", "yemeksepeti", "trendyol yemek", "starbucks"],
    "giyim": ["giyim", "ayakkabı", "tekstil", "moda", "lcw", "zara", "boyner", "avm", "koton", "mavi", "defacto"],
    "eticaret": ["e-ticaret", "internet alışveriş", "online alışveriş", "trendyol", "hepsiburada", "amazon", "n11", "çiçeksepeti", "yapı market", "mobilya"]
}

CHARGING_BRANDS = ["Shell Recharge", "Ovolt", "MyCharge", "Eşarj", "ZES", "Trugo", "Sharz", "Voltrun", "Beefull", "Astor", "WAT", "OnCharge", "Gio"]

BAD_TITLES = ["biten kampanyalar", "tüm kampanyalar", "eğitim kampanyaları", "detaylı bilgi", "hemen başvur", "kampanya koşulları", "arşiv", "geçmiş kampanyalar", "bonus avantajları", "akaryakıt / otomotiv", "gıda / market"]

def detect_category(title, detail=""):
    t = title.lower()
    if "yapı market" in t or "mobilya" in t:
        return "eticaret"
    for cat, keywords in CATEGORIES.items():
        if any(k in t for k in keywords):
            return cat
    d = detail.lower()
    for cat, keywords in CATEGORIES.items():
        if any(k in d for k in keywords):
            return cat
    return "genel"

def extract_charging_networks(text):
    t = text.lower()
    return list(set([brand for brand in CHARGING_BRANDS if brand.lower() in t]))

def extract_financials(text):
    clean_text = text.replace(".", "")
    matches = re.findall(r'(\d+)\s*TL', clean_text, re.IGNORECASE)
    numbers = [int(n) for n in matches if 15 <= int(n) <= 75000]
    pct_matches = re.findall(r'%\s*(\d+)|(\d+)\s*%', clean_text)
    pct = 0
    for p1, p2 in pct_matches:
        val = int(p1 or p2)
        if 5 <= val <= 100:
            pct = max(pct, val)

    min_spend = 0
    reward = 0
    unique_nums = sorted(list(set(numbers)), reverse=True)

    if len(unique_nums) >= 2:
        min_spend = unique_nums[0]
        reward = unique_nums[1]
    elif len(unique_nums) == 1:
        if pct > 0:
            min_spend = unique_nums[0]
        else:
            reward = unique_nums[0]

    return min_spend, reward, pct

def extract_rules(body_text):
    lines = [line.strip() for line in body_text.split("\n") if len(line.strip()) > 25]
    rules = []
    rule_keywords = ["geçerlidir", "dahildir", "hariçtir", "kazanılabilir", "tek seferde", "kampanya", "tarih", "en fazla", "bonus", "puan", "indirim", "katılmak", "pos"]
    for line in lines:
        low = line.lower()
        if any(k in low for k in rule_keywords) and len(line) < 220:
            if line not in rules:
                rules.append(line)
        if len(rules) >= 5:
            break
    return rules

def scrape_campaigns():
    results = {
        "son_guncelleme": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "kampanyalar": []
    }
    seen_urls = set()
    candidates = []

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
        )
        page = context.new_page()

        # 1. VakıfKart tüm sayfaları tara (sayfa kalmayana kadar)
        page_num = 1
        while True:
            v_url = "https://www.vakifkart.com.tr/kampanyalar" if page_num == 1 else f"https://www.vakifkart.com.tr/kampanyalar/sayfa/{page_num}"
            try:
                page.goto(v_url, timeout=20000, wait_until="domcontentloaded")
                page.wait_for_timeout(1200)
                links = page.query_selector_all("a[href*='/kampanyalar/']")
                added_on_page = 0
                for link in links:
                    href = link.get_attribute("href")
                    title = " ".join(link.inner_text().strip().split())
                    if not href or "/sayfa/" in href or len(title) < 15 or len(title) > 180:
                        continue
                    if any(b in title.lower() for b in BAD_TITLES):
                        continue
                    full_url = href if href.startswith("http") else f"https://www.vakifkart.com.tr/{href.lstrip('/')}"
                    img_el = link.query_selector("img")
                    img_src = img_el.get_attribute("src") if img_el else ""
                    if img_src and not img_src.startswith("http"):
                        img_src = f"https://www.vakifkart.com.tr/{img_src.lstrip('/')}"
                    if full_url not in seen_urls and full_url != "https://www.vakifkart.com.tr/kampanyalar":
                        seen_urls.add(full_url)
                        candidates.append(("VakıfKart", title, full_url, img_src))
                        added_on_page += 1
                if added_on_page == 0 or page_num >= 20:
                    break
                page_num += 1
            except Exception:
                break

        # 2. Diğer bankalar
        for bank in BANKS:
            try:
                page.goto(bank["url"], timeout=25000, wait_until="domcontentloaded")
                page.wait_for_timeout(1500)
                for _ in range(3):
                    page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
                    page.wait_for_timeout(600)

                links = page.query_selector_all("a")
                base_domain = "/".join(bank["url"].split("/")[:3])
                for link in links:
                    href = link.get_attribute("href")
                    title = " ".join(link.inner_text().strip().split())
                    if not href or len(title) < 16 or len(title) > 180:
                        continue
                    if any(b in title.lower() for b in BAD_TITLES):
                        continue
                    if bank["include"] not in href:
                        continue
                    if any(ex in href.lower() for ex in bank["exclude"]):
                        continue
                    full_url = href if href.startswith("http") else f"{base_domain}/{href.lstrip('/')}"
                    img_el = link.query_selector("img")
                    img_src = img_el.get_attribute("src") if img_el else ""
                    if img_src and not img_src.startswith("http"):
                        img_src = f"{base_domain}/{img_src.lstrip('/')}"
                    if full_url not in seen_urls and full_url != bank["url"]:
                        seen_urls.add(full_url)
                        candidates.append((bank["name"], title, full_url, img_src))
            except Exception as e:
                print(f"{bank['name']} liste hatasi: {e}")

        # 3. Enpara özel tarama
        try:
            page.goto("https://www.enpara.com/kampanyalar", timeout=25000, wait_until="domcontentloaded")
            page.wait_for_timeout(1500)
            cards = page.query_selector_all("a[href*='kampanyalar/']")
            for c in cards:
                href = c.get_attribute("href")
                title = " ".join(c.inner_text().strip().split())
                if href and len(title) > 15:
                    full_url = href if href.startswith("http") else f"https://www.enpara.com/{href.lstrip('/')}"
                    if full_url not in seen_urls and full_url != "https://www.enpara.com/kampanyalar":
                        seen_urls.add(full_url)
                        candidates.append(("Enpara", title, full_url, ""))
        except Exception as e:
            print(f"Enpara hatasi: {e}")

        # 4. Detay sayfalarını hızlıca oku
        for bank_name, title, url, img_src in candidates[:120]:
            detail_text = ""
            rules = []
            try:
                resp = context.request.get(url, timeout=8000)
                if resp.ok:
                    html = resp.text()
                    if not img_src:
                        og_match = re.search(r'<meta[^>]+property=["']og:image["'][^>]+content=["']([^"']+)["']', html, re.IGNORECASE)
                        if og_match:
                            img_src = og_match.group(1)
                    clean_body = re.sub(r'<[^>]+>', '\n', html)
                    clean_body = re.sub(r'\n+', '\n', clean_body)
                    detail_text = clean_body[:3000]
                    rules = extract_rules(clean_body[:4000])
            except Exception:
                pass

            cat = detect_category(title, detail_text[:800])
            networks = extract_charging_networks(f"{title} {detail_text[:1500]}")
            if networks:
                cat = "sarj"
            min_spend, reward, pct = extract_financials(f"{title} {detail_text[:1500]}")

            results["kampanyalar"].append({
                "banka": bank_name,
                "baslik": title,
                "kategori": cat,
                "sarj_aglar": networks,
                "alt_limit": min_spend,
                "odul": reward,
                "yuzde": pct,
                "gorsel": img_src,
                "kosullar": rules,
                "ozet": " ".join(detail_text.split())[:350],
                "link": url
            })

        browser.close()

    with open("kampanyalar.json", "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2)

if __name__ == "__main__":
    scrape_campaigns()
