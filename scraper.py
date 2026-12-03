import json
import re
from datetime import datetime, timezone, timedelta
from playwright.sync_api import sync_playwright

TR_TZ = timezone(timedelta(hours=3))

CATEGORIES = {
    "sarj": ["şarj", "sarj", "elektrikli araç", "elektrikli arac", "eşarj", "esarj", "zes", "trugo", "sharz", "voltrun", "beefull", "astor", "wat", "oncharge", "gio", "shell recharge", "ovolt", "mycharge"],
    "market": ["market", "gıda", "süpermarket", "migros", "carrefour", "şok", "a101", "bim", "getir", "iste gelsin", "macro", "file"],
    "akaryakit": ["akaryakıt", "benzin", "motorin", "opet", "shell", "petrol ofisi", "bp", "total", "aytemiz", "lukoil"],
    "fatura": ["fatura", "otomatik ödeme", "elektrik faturası", "su faturası", "doğalgaz", "internet faturası", "vergi", "mtv"],
    "dijital": ["netflix", "spotify", "youtube", "amazon prime", "exxen", "blutv", "gain", "disney", "dijital platform", "apple", "google play", "s sport"],
    "restoran": ["restoran", "kafe", "yemek", "kahve", "getiryemek", "yemeksepeti", "trendyol yemek", "starbucks"],
    "giyim": ["giyim", "ayakkabı", "tekstil", "moda", "lcw", "zara", "boyner", "avm", "koton", "mavi", "defacto"],
    "eticaret": ["e-ticaret", "internet alışveriş", "online alışveriş", "trendyol", "hepsiburada", "amazon", "n11", "çiçeksepeti", "pazarama", "yapı market", "mobilya", "beyaz eşya", "elektronik"]
}

CHARGING_BRANDS = ["Eşarj", "ZES", "Trugo", "Sharz", "Voltrun", "Beefull", "Astor", "WAT", "OnCharge", "Gio", "Shell Recharge", "Ovolt", "MyCharge"]

BAD_TITLES = [
    "biten kampanyalar", "tüm kampanyalar", "eğitim kampanyaları", "detaylı bilgi",
    "hemen başvur", "kampanya koşulları", "arşiv", "geçmiş kampanyalar", "incele",
    "devamını oku", "daha fazla", "katıl", "hemen katıl", "başvur"
]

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
    found = [brand for brand in CHARGING_BRANDS if brand.lower() in t]
    return sorted(list(set(found)))

def extract_financials(text):
    clean = text.replace(".", "")
    matches = re.findall(r'(\d+)\s*TL', clean, re.IGNORECASE)
    numbers = [int(n) for n in matches if 15 <= int(n) <= 100000]
    unique_nums = sorted(list(set(numbers)), reverse=True)

    min_spend = 0
    reward = 0
    if len(unique_nums) >= 2:
        min_spend = unique_nums[0]
        reward = unique_nums[1]
    elif len(unique_nums) == 1:
        reward = unique_nums[0]

    pct_match = re.search(r'%\s*(\d+)', text)
    pct = int(pct_match.group(1)) if pct_match else 0
    return min_spend, reward, pct

def extract_rules(body_text):
    lines = [line.strip() for line in body_text.split("\n") if len(line.strip()) > 25]
    rules = []
    rule_keywords = ["geçerlidir", "dahildir", "hariçtir", "tek seferde", "kazanılabilir", "en fazla", "katılım", "bonusflaş", "jüzdan", "cepteteb", "paraf mobil", "vakıfbank mobil", "tarihleri arasında", "her müşteri"]
    for line in lines:
        low = line.lower()
        if any(k in low for k in rule_keywords) and len(line) < 260:
            if line not in rules:
                rules.append(line)
        if len(rules) >= 6:
            break
    return rules

def normalize_url(base_url, href):
    if not href:
        return ""
    if href.startswith("http"):
        return href
    domain = "/".join(base_url.split("/")[:3])
    return f"{domain}/{href.lstrip('/')}"

def scrape_all():
    results = {
        "son_guncelleme": datetime.now(TR_TZ).strftime("%Y-%m-%d %H:%M"),
        "kampanyalar": []
    }
    seen_global_urls = set()

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
            viewport={"width": 1366, "height": 900}
        )
        page = context.new_page()

        def add_campaign(bank_name, title, url, img="", detail_text=""):
            if not url or url in seen_global_urls:
                return
            clean_title = " ".join(title.split()).strip()
            if len(clean_title) < 12 or len(clean_title) > 200:
                return
            if any(b == clean_title.lower() or clean_title.lower().startswith(b + " ") for b in BAD_TITLES):
                return

            seen_global_urls.add(url)
            full_text = f"{clean_title} {detail_text}"
            cat = detect_category(clean_title)
            if cat == "genel" and detail_text:
                cat = detect_category(detail_text[:600])

            networks = extract_charging_networks(full_text)
            if networks and cat == "genel":
                cat = "sarj"

            min_spend, reward, pct = extract_financials(full_text[:1500])
            rules = extract_rules(detail_text)

            results["kampanyalar"].append({
                "banka": bank_name,
                "baslik": clean_title,
                "kategori": cat,
                "sarj_aglar": networks,
                "alt_limit": min_spend,
                "odul": reward,
                "yuzde": pct,
                "gorsel": img,
                "ozet": " ".join(detail_text[:350].split()),
                "kosullar": rules,
                "link": url
            })

        def fetch_detail_via_page(url):
            try:
                page.goto(url, timeout=18000, wait_until="domcontentloaded")
                page.wait_for_timeout(700)
                body = page.inner_text("body")[:3500]
                og_img = page.evaluate('''() => {
                    const og = document.querySelector('meta[property="og:image"]');
                    return og ? og.content : '';
                }''')
                return body, og_img
            except Exception:
                return "", ""

        # 1. GARANTI BONUS
        try:
            bonus_urls = [
                "https://www.bonus.com.tr/kampanyalar",
                "https://www.bonus.com.tr/kampanyalar/sektor/akaryakit",
                "https://www.bonus.com.tr/kampanyalar/sektor/market-gida",
                "https://www.bonus.com.tr/kampanyalar/sektor/e-ticaret"
            ]
            bonus_items = []
            for b_url in bonus_urls:
                page.goto(b_url, timeout=30000, wait_until="domcontentloaded")
                page.wait_for_timeout(1500)
                for _ in range(5):
                    btn = page.query_selector("button:has-text('Daha Fazla'), a:has-text('Daha Fazla')")
                    if btn and btn.is_visible():
                        btn.click()
                        page.wait_for_timeout(800)
                    else:
                        break
                items = page.evaluate('''() => {
                    return Array.from(document.querySelectorAll('a[href*="/kampanyalar/"]')).map(a => {
                        const img = a.querySelector('img') || a.parentElement?.querySelector('img');
                        return {
                            href: a.href,
                            title: a.innerText || (img ? img.alt : ''),
                            img: img ? (img.src || img.getAttribute('data-src') || '') : ''
                        };
                    });
                }''')
                bonus_items.extend(items)

            for it in bonus_items:
                u = it["href"]
                if "/sektor/" in u or u.endswith("/kampanyalar") or "biten" in u:
                    continue
                if u not in seen_global_urls and len(bonus_items) > 0:
                    detail, og_img = fetch_detail_via_page(u)
                    add_campaign("Garanti Bonus", it["title"], u, it["img"] or og_img, detail)
        except Exception as e:
            print("Bonus hata:", e)

        # 2. VAKIFKART (Tum sayfalar)
        try:
            page_num = 1
            while True:
                v_url = "https://www.vakifkart.com.tr/kampanyalar" if page_num == 1 else f"https://www.vakifkart.com.tr/kampanyalar/sayfa/{page_num}"
                page.goto(v_url, timeout=25000, wait_until="domcontentloaded")
                page.wait_for_timeout(1200)
                items = page.evaluate('''() => {
                    return Array.from(document.querySelectorAll('a[href*="/kampanyalar/"]')).map(a => {
                        const card = a.closest('div, li, article') || a.parentElement;
                        const img = a.querySelector('img') || card?.querySelector('img');
                        const text = a.innerText.trim() || (card ? card.innerText.trim() : '') || (img ? img.alt : '');
                        return {
                            href: a.href,
                            title: text,
                            img: img ? (img.src || img.getAttribute('data-src') || '') : ''
                        };
                    });
                }''')
                valid_links = [i for i in items if "/sayfa/" not in i["href"] and not i["href"].endswith("/kampanyalar") and "biten" not in i["href"]]
                if not valid_links:
                    break
                new_count = 0
                for it in valid_links:
                    u = it["href"]
                    if u not in seen_global_urls:
                        new_count += 1
                        detail, og_img = fetch_detail_via_page(u)
                        add_campaign("VakıfKart", it["title"], u, it["img"] or og_img, detail)
                if new_count == 0 or page_num > 20:
                    break
                page_num += 1
        except Exception as e:
            print("VakıfKart hata:", e)

        # 3. AXESS
        try:
            page.goto("https://www.axess.com.tr/axess/kampanyalar", timeout=30000, wait_until="domcontentloaded")
            page.wait_for_timeout(1500)
            for _ in range(5):
                btn = page.query_selector("a:has-text('Daha Fazla'), button:has-text('Daha Fazla')")
                if btn and btn.is_visible():
                    btn.click()
                    page.wait_for_timeout(800)
                else:
                    break
            items = page.evaluate('''() => {
                return Array.from(document.querySelectorAll('a[href*="/kampanya"]')).map(a => {
                    const card = a.closest('div, li') || a.parentElement;
                    const img = a.querySelector('img') || card?.querySelector('img');
                    return {
                        href: a.href,
                        title: a.innerText.trim() || (img ? img.alt : ''),
                        img: img ? (img.src || img.getAttribute('data-src') || '') : ''
                    };
                });
            }''')
            for it in items:
                u = it["href"]
                if u.endswith("/kampanyalar") or "biten" in u:
                    continue
                if u not in seen_global_urls:
                    detail, og_img = fetch_detail_via_page(u)
                    add_campaign("Axess", it["title"], u, it["img"] or og_img, detail)
        except Exception as e:
            print("Axess hata:", e)

        # 4. HALKBANK PARAF
        try:
            page.goto("https://www.paraf.com.tr/tr/kampanyalar.html", timeout=30000, wait_until="domcontentloaded")
            page.wait_for_timeout(1500)
            for _ in range(5):
                btn = page.query_selector("button:has-text('Daha Fazla'), a:has-text('Daha Fazla')")
                if btn and btn.is_visible():
                    btn.click()
                    page.wait_for_timeout(800)
                else:
                    break
            items = page.evaluate('''() => {
                return Array.from(document.querySelectorAll('a[href*="/kampanyalar/"]')).map(a => {
                    const card = a.closest('div, li') || a.parentElement;
                    const img = a.querySelector('img') || card?.querySelector('img');
                    return {
                        href: a.href,
                        title: a.innerText.trim() || (img ? img.alt : ''),
                        img: img ? (img.src || img.getAttribute('data-src') || '') : ''
                    };
                });
            }''')
            for it in items:
                u = it["href"]
                if "kampanyalar.html" in u or "biten" in u:
                    continue
                if u not in seen_global_urls:
                    detail, og_img = fetch_detail_via_page(u)
                    add_campaign("Halkbank Paraf", it["title"], u, it["img"] or og_img, detail)
        except Exception as e:
            print("Paraf hata:", e)

        # 5. TEB
        try:
            page.goto("https://www.teb.com.tr/sizin-icin/kredi-karti-kampanyalari/", timeout=30000, wait_until="domcontentloaded")
            page.wait_for_timeout(1500)
            items = page.evaluate('''() => {
                return Array.from(document.querySelectorAll('a[href*="/sizin-icin/"]')).map(a => {
                    const card = a.closest('div, li') || a.parentElement;
                    const img = a.querySelector('img') || card?.querySelector('img');
                    return {
                        href: a.href,
                        title: a.innerText.trim() || (img ? img.alt : ''),
                        img: img ? (img.src || img.getAttribute('data-src') || '') : ''
                    };
                });
            }''')
            for it in items:
                u = it["href"]
                if u.endswith("kredi-karti-kampanyalari/") or "basvuru" in u:
                    continue
                if u not in seen_global_urls:
                    detail, og_img = fetch_detail_via_page(u)
                    add_campaign("TEB", it["title"], u, it["img"] or og_img, detail)
        except Exception as e:
            print("TEB hata:", e)

        # 6. ENPARA
        try:
            page.goto("https://www.enpara.com/kampanyalar", timeout=30000, wait_until="domcontentloaded")
            page.wait_for_timeout(1500)
            items = page.evaluate('''() => {
                return Array.from(document.querySelectorAll('a[href*="/kampanyalar/"]')).map(a => {
                    const card = a.closest('div, li') || a.parentElement;
                    const img = a.querySelector('img') || card?.querySelector('img');
                    return {
                        href: a.href,
                        title: a.innerText.trim() || (card ? card.innerText.trim() : ''),
                        img: img ? (img.src || img.getAttribute('data-src') || '') : ''
                    };
                });
            }''')
            for it in items:
                u = it["href"]
                if u.endswith("/kampanyalar"):
                    continue
                if u not in seen_global_urls:
                    detail, og_img = fetch_detail_via_page(u)
                    add_campaign("Enpara", it["title"], u, it["img"] or og_img, detail)
        except Exception as e:
            print("Enpara hata:", e)

        # 7. GETIRFINANS
        try:
            page.goto("https://www.getirfinans.com/kampanyalar", timeout=30000, wait_until="domcontentloaded")
            page.wait_for_timeout(1500)
            items = page.evaluate('''() => {
                return Array.from(document.querySelectorAll('a[href*="kampanya"]')).map(a => {
                    const card = a.closest('div, li') || a.parentElement;
                    const img = a.querySelector('img') || card?.querySelector('img');
                    return {
                        href: a.href,
                        title: a.innerText.trim() || (card ? card.innerText.trim() : ''),
                        img: img ? (img.src || img.getAttribute('data-src') || '') : ''
                    };
                });
            }''')
            for it in items:
                u = it["href"]
                if u.endswith("/kampanyalar"):
                    continue
                if u not in seen_global_urls:
                    detail, og_img = fetch_detail_via_page(u)
                    add_campaign("GetirFinans", it["title"], u, it["img"] or og_img, detail)
        except Exception as e:
            print("GetirFinans hata:", e)

        browser.close()

    with open("kampanyalar.json", "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2)

if __name__ == "__main__":
    scrape_all()
