import json
import re
from datetime import datetime
from playwright.sync_api import sync_playwright

BANKS = [
    {"name": "Garanti Bonus", "urls": ["https://www.bonus.com.tr/kampanyalar", "https://www.bonus.com.tr/kampanyalar/sektor/akaryakit"], "include": "/kampanyalar/", "exclude": ["biten", "arsiv", "kategoriler", "tum-kampanyalar", "egitim-kampanyalari", "/sektor/"]},
    {"name": "Axess", "urls": ["https://www.axess.com.tr/axess/kampanyalar"], "include": "/kampanya", "exclude": ["biten", "arsiv", "kampanyalar"]},
    {"name": "TEB", "urls": ["https://www.teb.com.tr/sizin-icin/kredi-karti-kampanyalari/"], "include": "/sizin-icin/", "exclude": ["kredi-karti-kampanyalari", "basvuru"]},
    {"name": "Halkbank Paraf", "urls": ["https://www.paraf.com.tr/tr/kampanyalar.html"], "include": "/kampanyalar/", "exclude": ["biten", "arsiv", "kampanyalar.html"]},
    {"name": "Enpara", "urls": ["https://www.enpara.com/kampanyalar"], "include": "/kampanyalar/", "exclude": ["biten", "arsiv"]},
    {"name": "GetirFinans", "urls": ["https://www.getirfinans.com/kampanyalar"], "include": "kampanya", "exclude": ["biten"]}
]

CATEGORIES = {
    "sarj": ["şarj", "sarj", "elektrikli araç", "elektrikli arac", "eşarj", "esarj", "zes", "trugo", "sharz", "voltrun", "beefull", "astor", "wat", "oncharge", "gio", "ovolt", "shell recharge"],
    "dijital": ["netflix", "spotify", "amazon prime", "youtube", "disney", "exxen", "blutv", "gain", "tod", "dijital platform", "üyelik"],
    "market": ["market", "gıda", "süpermarket", "migros", "carrefour", "şok", "a101", "bim", "getir", "iste gelsin", "macro"],
    "akaryakit": ["akaryakıt", "benzin", "motorin", "opet", "shell", "petrol ofisi", "bp", "total", "aytemiz", "lukoil"],
    "fatura": ["fatura", "otomatik ödeme", "elektrik faturası", "su faturası", "doğalgaz", "internet faturası", "vergi", "mtv"],
    "restoran": ["restoran", "kafe", "yemek", "kahve", "getiryemek", "yemeksepeti", "trendyol yemek", "starbucks"],
    "giyim": ["giyim", "ayakkabı", "tekstil", "moda", "lcw", "zara", "boyner", "avm", "koton", "mavi", "defacto"],
    "eticaret": ["e-ticaret", "internet alışveriş", "online alışveriş", "trendyol", "hepsiburada", "amazon", "n11", "çiçeksepeti", "yapı market", "mobilya"]
}

CHARGING_BRANDS = ["Eşarj", "ZES", "Trugo", "Sharz", "Voltrun", "Beefull", "Astor", "WAT", "OnCharge", "Gio", "Ovolt", "Shell Recharge"]
BAD_TITLES = ["biten kampanyalar", "tüm kampanyalar", "eğitim kampanyaları", "detaylı bilgi", "hemen başvur", "kampanya koşulları", "arşiv", "geçmiş kampanyalar", "bonus avantajları", "akaryakıt / otomotiv", "gıda / market"]

def detect_category(text):
    t = text.lower()
    if "yapı market" in t:
        return "eticaret"
    for cat, keywords in CATEGORIES.items():
        if any(k in t for k in keywords):
            return cat
    return "genel"

def extract_charging_networks(text):
    t = text.lower()
    return list(set([brand for brand in CHARGING_BRANDS if brand.lower() in t]))

def extract_financials(text):
    clean_text = text.replace(".", "")
    matches = re.findall(r"(\d+)\s*TL", clean_text, re.IGNORECASE)
    numbers = [int(n) for n in matches if 15 <= int(n) <= 75000]
    unique_nums = sorted(list(set(numbers)), reverse=True)

    min_spend = 0
    reward = 0
    if len(unique_nums) >= 2:
        min_spend = unique_nums[0]
        reward = unique_nums[1]
    elif len(unique_nums) == 1:
        reward = unique_nums[0]

    pct_match = re.search(r"%\s*(\d+)", clean_text)
    pct = int(pct_match.group(1)) if pct_match else 0

    return min_spend, reward, pct

def extract_rules(page):
    rules = []
    try:
        items = page.query_selector_all("li, p")
        for el in items:
            txt = " ".join(el.inner_text().split())
            if 25 <= len(txt) <= 220:
                low = txt.lower()
                if any(k in low for k in ["geçerlidir", "dahildir", "hariçtir", "kazanılabilir", "tek seferde", "tarihleri arasında", "sms", "uygulama", "en fazla", "alt limit"]):
                    if txt not in rules:
                        rules.append(txt)
            if len(rules) >= 6:
                break
    except Exception:
        pass
    return rules

def scrape_campaigns():
    results = {
        "son_guncelleme": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "kampanyalar": []
    }

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
            viewport={"width": 1366, "height": 900}
        )
        page = context.new_page()

        # 1. VAKIFKART ÖZEL TARAMA (Tüm sayfaları gez)
        vk_items = {}
        page_num = 1
        while page_num <= 15:
            vk_url = "https://www.vakifkart.com.tr/kampanyalar" if page_num == 1 else f"https://www.vakifkart.com.tr/kampanyalar/sayfa/{page_num}"
            try:
                page.goto(vk_url, timeout=30000, wait_until="domcontentloaded")
                page.wait_for_timeout(2000)
                links = page.query_selector_all("a[href*='/kampanyalar/']")
                found_new = 0
                for a in links:
                    href = a.get_attribute("href") or ""
                    if "/sayfa/" in href or href.rstrip("/").endswith("/kampanyalar"):
                        continue
                    full_url = href if href.startswith("http") else f"https://www.vakifkart.com.tr/{href.lstrip('/')}"
                    title = " ".join(a.inner_text().split())
                    if len(title) < 12:
                        img_el = a.query_selector("img")
                        if img_el:
                            title = (img_el.get_attribute("alt") or img_el.get_attribute("title") or "").strip()
                    if len(title) < 12:
                        parent_txt = a.evaluate("el => el.parentElement ? el.parentElement.innerText : ''")
                        title = " ".join(parent_txt.split())[:140]
                    if len(title) >= 12 and full_url not in vk_items:
                        img_url = ""
                        img_el = a.query_selector("img") or a.evaluate_handle("el => el.parentElement ? el.parentElement.querySelector('img') : null").as_element()
                        if img_el:
                            src = img_el.get_attribute("src") or img_el.get_attribute("data-src") or ""
                            if src:
                                img_url = src if src.startswith("http") else f"https://www.vakifkart.com.tr/{src.lstrip('/')}"
                        vk_items[full_url] = {"title": title, "img": img_url}
                        found_new += 1
                if found_new == 0:
                    break
                page_num += 1
            except Exception:
                break

        for url, info in list(vk_items.items())[:60]:
            title = info["title"]
            img_url = info["img"]
            cat = detect_category(title)
            networks = extract_charging_networks(title)
            min_spend, reward, pct = extract_financials(title)
            rules = []
            ozet = title
            try:
                page.goto(url, timeout=15000, wait_until="domcontentloaded")
                page.wait_for_timeout(800)
                body_text = page.inner_text("body")[:2500]
                ozet = " ".join(body_text.split())[:450]
                if cat == "genel":
                    cat = detect_category(body_text[:700])
                if cat == "sarj":
                    networks = list(set(networks + extract_charging_networks(body_text)))
                d_min, d_rew, d_pct = extract_financials(body_text[:1200])
                if d_min > 0: min_spend = d_min
                if d_rew > 0: reward = d_rew
                if d_pct > 0 and pct == 0: pct = d_pct
                rules = extract_rules(page)
            except Exception:
                pass
            results["kampanyalar"].append({
                "banka": "VakıfKart",
                "baslik": title,
                "kategori": cat,
                "sarj_aglar": networks,
                "alt_limit": min_spend,
                "odul": reward,
                "yuzde": pct,
                "gorsel": img_url,
                "kosullar": rules,
                "ozet": ozet,
                "link": url
            })

        # 2. DİĞER BANKALAR
        for bank in BANKS:
            candidate_items = {}
            for start_url in bank["urls"]:
                try:
                    page.goto(start_url, timeout=30000, wait_until="domcontentloaded")
                    page.wait_for_timeout(2000)
                    links = page.query_selector_all("a")
                    for link in links:
                        href = link.get_attribute("href") or ""
                        title = " ".join(link.inner_text().split())
                        if len(title) < 15:
                            img_el = link.query_selector("img")
                            if img_el:
                                title = (img_el.get_attribute("alt") or "").strip()
                        if not href or len(title) < 15 or len(title) > 180:
                            continue
                        if any(bad in title.lower() for bad in BAD_TITLES):
                            continue
                        if bank["include"] not in href:
                            continue
                        if any(ex in href.lower() for ex in bank["exclude"]):
                            continue

                        base_domain = "/".join(start_url.split("/")[:3])
                        full_url = href if href.startswith("http") else f"{base_domain}/{href.lstrip('/')}"
                        if full_url not in candidate_items and full_url != start_url:
                            img_url = ""
                            img_el = link.query_selector("img")
                            if img_el:
                                src = img_el.get_attribute("src") or img_el.get_attribute("data-src") or ""
                                if src:
                                    img_url = src if src.startswith("http") else f"{base_domain}/{src.lstrip('/')}"
                            candidate_items[full_url] = {"title": title, "img": img_url}
                except Exception:
                    continue

            for url, info in list(candidate_items.items())[:40]:
                title = info["title"]
                img_url = info["img"]
                cat = detect_category(title)
                networks = extract_charging_networks(title)
                min_spend, reward, pct = extract_financials(title)
                rules = []
                ozet = title

                try:
                    page.goto(url, timeout=15000, wait_until="domcontentloaded")
                    page.wait_for_timeout(700)
                    body_text = page.inner_text("body")[:2500]
                    ozet = " ".join(body_text.split())[:450]
                    if cat == "genel":
                        cat = detect_category(body_text[:700])
                    if cat == "sarj":
                        networks = list(set(networks + extract_charging_networks(body_text)))
                    d_min, d_rew, d_pct = extract_financials(body_text[:1200])
                    if d_min > 0: min_spend = d_min
                    if d_rew > 0: reward = d_rew
                    if d_pct > 0 and pct == 0: pct = d_pct
                    rules = extract_rules(page)
                except Exception:
                    pass

                results["kampanyalar"].append({
                    "banka": bank["name"],
                    "baslik": title,
                    "kategori": cat,
                    "sarj_aglar": networks,
                    "alt_limit": min_spend,
                    "odul": reward,
                    "yuzde": pct,
                    "gorsel": img_url,
                    "kosullar": rules,
                    "ozet": ozet,
                    "link": url
                })

        browser.close()

    with open("kampanyalar.json", "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2)

if __name__ == "__main__":
    scrape_campaigns()
