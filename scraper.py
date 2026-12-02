import json
import re
from datetime import datetime
from playwright.sync_api import sync_playwright

BANKS = [
    {
        "name": "Garanti Bonus",
        "urls": [
            "https://www.bonus.com.tr/kampanyalar",
            "https://www.bonus.com.tr/kampanyalar/sektor/akaryakit"
        ],
        "include": "/kampanyalar/",
        "exclude": ["biten", "arsiv", "kategoriler", "tum-kampanyalar", "egitim-kampanyalari", "/sektor/"]
    },
    {
        "name": "Axess",
        "urls": ["https://www.axess.com.tr/axess/kampanyalar"],
        "include": "/kampanyalar/",
        "exclude": ["biten", "arsiv", "tum-kampanyalar"]
    },
    {
        "name": "TEB",
        "urls": ["https://www.teb.com.tr/sizin-icin/kredi-karti-kampanyalari/"],
        "include": "/sizin-icin/",
        "exclude": ["kredi-karti-kampanyalari", "basvuru", "biten"]
    },
    {
        "name": "Halkbank Paraf",
        "urls": ["https://www.paraf.com.tr/tr/kampanyalar.html"],
        "include": "/kampanyalar/",
        "exclude": ["biten", "arsiv", "kampanyalar.html"]
    },
    {
        "name": "Enpara",
        "urls": ["https://www.enpara.com/kampanyalar"],
        "include": "/kampanyalar/",
        "exclude": ["biten", "arsiv"]
    },
    {
        "name": "GetirFinans",
        "urls": ["https://www.getirfinans.com/kampanyalar"],
        "include": "kampanya",
        "exclude": ["biten", "arsiv"]
    }
]

CATEGORIES = {
    "sarj": ["şarj", "sarj", "elektrikli araç", "elektrikli arac", "eşarj", "esarj", "zes", "trugo", "sharz", "voltrun", "beefull", "astor", "wat", "oncharge", "gio", "shell recharge", "ovolt", "mycharge"],
    "dijital": ["netflix", "spotify", "youtube", "amazon prime", "exxen", "blutv", "disney", "gain", "tod", "dijital platform", "üyelik"],
    "market": ["market", "gıda", "süpermarket", "migros", "carrefour", "şok", "a101", "bim", "getir", "iste gelsin", "macro"],
    "akaryakit": ["akaryakıt", "benzin", "motorin", "opet", "shell", "petrol ofisi", "bp", "total", "aytemiz", "lukoil"],
    "fatura": ["fatura", "otomatik ödeme", "elektrik faturası", "su faturası", "doğalgaz", "internet faturası", "vergi", "mtv"],
    "restoran": ["restoran", "kafe", "yemek", "kahve", "getiryemek", "yemeksepeti", "trendyol yemek", "starbucks"],
    "giyim": ["giyim", "ayakkabı", "tekstil", "moda", "lcw", "zara", "boyner", "avm", "koton", "mavi", "defacto"],
    "eticaret": ["e-ticaret", "internet alışveriş", "online alışveriş", "trendyol", "hepsiburada", "amazon", "n11", "çiçeksepeti", "yapı market", "mobilya", "elektronik"]
}

CHARGING_BRANDS = ["Shell Recharge", "Ovolt", "MyCharge", "Eşarj", "ZES", "Trugo", "Sharz", "Voltrun", "Beefull", "Astor", "WAT", "OnCharge", "Gio"]

BAD_TITLES = [
    "biten kampanyalar", "tüm kampanyalar", "eğitim kampanyaları", "detaylı bilgi",
    "hemen başvur", "kampanya koşulları", "arşiv", "geçmiş kampanyalar",
    "bonus avantajları", "akaryakıt / otomotiv", "gıda / market", "yurt dışı kampanyaları"
]

def normalize_tr(text):
    return text.replace("İ", "i").replace("I", "ı").lower()

def detect_category(title, body=""):
    t = normalize_tr(title)
    b = normalize_tr(body[:500])

    if any(k in t or k in b for k in CATEGORIES["sarj"]):
        return "sarj"
    if any(k in t for k in CATEGORIES["dijital"]):
        return "dijital"
    if "yapı market" in t or "mobilya" in t or "elektronik" in t:
        return "eticaret"

    for cat, keywords in CATEGORIES.items():
        if cat in ["sarj", "dijital"]:
            continue
        if any(k in t for k in keywords):
            return cat

    for cat, keywords in CATEGORIES.items():
        if any(k in b for k in keywords):
            return cat

    return "genel"

def extract_charging_networks(text):
    t = normalize_tr(text)
    found = [brand for brand in CHARGING_BRANDS if normalize_tr(brand) in t]
    return list(set(found))

def extract_financials(text):
    clean_text = text.replace(".", "")
    matches = re.findall(r'(\d+)\s*TL', clean_text, re.IGNORECASE)
    numbers = [int(n) for n in matches if 15 <= int(n) <= 75000]

    pct_matches = re.findall(r'%\s*(\d+)|(\d+)\s*%', clean_text)
    pct_nums = []
    for p1, p2 in pct_matches:
        val = int(p1 or p2)
        if 5 <= val <= 90:
            pct_nums.append(val)

    min_spend = 0
    reward = 0
    discount_pct = max(pct_nums) if pct_nums else 0
    unique_nums = sorted(list(set(numbers)), reverse=True)

    if len(unique_nums) >= 2:
        min_spend = unique_nums[0]
        reward = unique_nums[1]
    elif len(unique_nums) == 1:
        if discount_pct > 0:
            min_spend = unique_nums[0]
        else:
            reward = unique_nums[0]

    return min_spend, reward, discount_pct

def extract_rules(body_text):
    lines = [line.strip() for line in body_text.split("\n") if len(line.strip()) > 25]
    rules = []
    rule_keywords = ["geçerlidir", "dahildir", "hariçtir", "tek seferde", "kazanılabilir", "katılmak için", "sms", "uygulamasından", "tarihleri arasında", "en fazla"]
    for line in lines:
        low = normalize_tr(line)
        if any(rk in low for rk in rule_keywords) and len(line) < 260:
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

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
        )
        page = context.new_page()

        all_candidates = []
        seen_urls = set()

        # 1. VakıfKart: Tüm sayfaları sınırsız tara (boş sayfaya kadar)
        page_num = 1
        while page_num <= 25:
            vakif_url = "https://www.vakifkart.com.tr/kampanyalar" if page_num == 1 else f"https://www.vakifkart.com.tr/kampanyalar/sayfa/{page_num}"
            try:
                page.goto(vakif_url, timeout=25000, wait_until="domcontentloaded")
                page.wait_for_timeout(1200)
                links = page.query_selector_all("a")
                new_in_page = 0

                for link in links:
                    href = link.get_attribute("href") or ""
                    title = " ".join(link.inner_text().split())
                    if "/kampanyalar/" in href and "/sayfa/" not in href and len(title) > 15:
                        if any(bad in normalize_tr(title) for bad in BAD_TITLES):
                            continue
                        full_url = href if href.startswith("http") else f"https://www.vakifkart.com.tr/{href.lstrip('/')}"
                        if full_url not in seen_urls and full_url != "https://www.vakifkart.com.tr/kampanyalar":
                            seen_urls.add(full_url)
                            img_el = link.query_selector("img")
                            img_src = img_el.get_attribute("src") if img_el else ""
                            if img_src and not img_src.startswith("http"):
                                img_src = f"https://www.vakifkart.com.tr/{img_src.lstrip('/')}"
                            all_candidates.append(("VakıfKart", title, full_url, img_src))
                            new_in_page += 1

                if new_in_page == 0:
                    break
                page_num += 1
            except Exception:
                break

        # 2. Diğer tüm bankalar
        for bank in BANKS:
            for start_url in bank["urls"]:
                try:
                    page.goto(start_url, timeout=30000, wait_until="domcontentloaded")
                    page.wait_for_timeout(1500)

                    for _ in range(3):
                        page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
                        page.wait_for_timeout(700)

                    links = page.query_selector_all("a")
                    base_domain = "/".join(start_url.split("/")[:3])

                    for link in links:
                        href = link.get_attribute("href") or ""
                        title = " ".join(link.inner_text().split())

                        if not href or len(title) < 16 or len(title) > 180:
                            continue
                        if any(bad in normalize_tr(title) for bad in BAD_TITLES):
                            continue
                        if bank["include"] not in href:
                            continue
                        if any(ex in href.lower() for ex in bank["exclude"]):
                            continue

                        full_url = href if href.startswith("http") else f"{base_domain}/{href.lstrip('/')}"
                        if full_url not in seen_urls and full_url != start_url:
                            seen_urls.add(full_url)
                            img_el = link.query_selector("img")
                            img_src = img_el.get_attribute("src") if img_el else ""
                            if img_src and not img_src.startswith("http"):
                                img_src = f"{base_domain}/{img_src.lstrip('/')}"
                            all_candidates.append((bank["name"], title, full_url, img_src))
                except Exception as e:
                    print(f"{bank['name']} liste hata: {e}")

        # 3. Detay sayfalarından görsel, koşul ve finansal verileri çek
        for bank_name, title, url, list_img in all_candidates:
            cat = detect_category(title)
            networks = extract_charging_networks(title)
            min_spend, reward, pct = extract_financials(title)
            summary = ""
            rules = []
            final_img = list_img

            try:
                resp = page.goto(url, timeout=12000, wait_until="domcontentloaded")
                if resp and resp.ok:
                    page.wait_for_timeout(500)
                    body_text = page.inner_text("body")[:3500]
                    summary = " ".join(body_text[:400].split())

                    cat = detect_category(title, body_text)
                    networks = list(set(networks + extract_charging_networks(body_text)))
                    d_min, d_rew, d_pct = extract_financials(body_text[:1500])
                    if d_min > 0:
                        min_spend = d_min
                    if d_rew > 0:
                        reward = d_rew
                    if d_pct > 0:
                        pct = d_pct
                    rules = extract_rules(body_text)

                    if not final_img:
                        og_img = page.query_selector('meta[property="og:image"]')
                        if og_img:
                            final_img = og_img.get_attribute("content") or ""
            except Exception:
                pass

            results["kampanyalar"].append({
                "banka": bank_name,
                "baslik": title,
                "kategori": cat,
                "sarj_aglar": networks,
                "alt_limit": min_spend,
                "odul": reward,
                "yuzde": pct,
                "gorsel": final_img,
                "kosullar": rules,
                "ozet": summary,
                "link": url
            })

        browser.close()

    with open("kampanyalar.json", "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2)

if __name__ == "__main__":
    scrape_campaigns()
