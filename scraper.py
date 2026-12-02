import json
import re
import time
from datetime import datetime
from urllib.parse import urljoin
import requests
from bs4 import BeautifulSoup
from playwright.sync_api import sync_playwright

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Accept-Language": "tr-TR,tr;q=0.9,en-US;q=0.8,en;q=0.7"
}

CATEGORIES = {
    "sarj": ["şarj", "sarj", "elektrikli araç", "elektrikli arac", "eşarj", "esarj", "zes", "trugo", "sharz", "voltrun", "beefull", "astor", "wat", "oncharge", "gio", "shell recharge", "ovolt", "mycharge"],
    "dijital": ["amazon prime", "netflix", "spotify", "youtube", "disney", "exxen", "blutv", "gain", "tod", "dijital platform", "dijital üyelik", "apple", "google play", "steam", "playstation"],
    "market": ["market", "süpermarket", "gıda", "migros", "carrefour", "şok", "a101", "bim", "getir", "iste gelsin", "macro", "file", "tarım kredi"],
    "akaryakit": ["akaryakıt", "benzin", "motorin", "opet", "shell", "petrol ofisi", "bp", "total", "aytemiz", "lukoil", "otogaz", "lpg"],
    "fatura": ["fatura", "otomatik ödeme", "elektrik faturası", "su faturası", "doğalgaz", "internet faturası", "vergi", "mtv", "sgk"],
    "restoran": ["restoran", "kafe", "yemek", "kahve", "getiryemek", "yemeksepeti", "trendyol yemek", "starbucks", "pastane", "burger"],
    "giyim": ["giyim", "ayakkabı", "tekstil", "moda", "lcw", "zara", "boyner", "avm", "koton", "mavi", "defacto", "kozmetik"],
    "eticaret": ["e-ticaret", "internet alışveriş", "online alışveriş", "trendyol", "hepsiburada", "amazon", "n11", "çiçeksepeti", "pazarama", "yapı market", "mobilya", "elektronik", "beyaz eşya"]
}

CHARGING_BRANDS = ["Eşarj", "ZES", "Trugo", "Sharz", "Voltrun", "Beefull", "Astor", "WAT", "OnCharge", "Gio", "Shell Recharge", "Ovolt", "MyCharge"]

BAD_TITLES = [
    "biten kampanyalar", "tüm kampanyalar", "detaylı bilgi", "hemen başvur",
    "kampanya koşulları", "arşiv", "geçmiş kampanyalar", "ana sayfa", "anasayfa",
    "kredi kartları", "banka kartları", "başvuru", "bize ulaşın", "sıkça sorulan"
]

BAD_URL_PARTS = ["/sektor/", "/marka/", "/kategori/", "biten", "arsiv", "gecmis", "basvuru", "javascript:", "mailto:", "tel:"]

def tr_lower(text):
    return text.replace("İ", "i").replace("I", "ı").lower()

def detect_category(title, body=""):
    t = tr_lower(title)
    if "yapı market" in t or "mobilya" in t or "beyaz eşya" in t:
        return "eticaret"

    for cat, keywords in CATEGORIES.items():
        if any(k in t for k in keywords):
            return cat

    b = tr_lower(body[:600])
    if "yapı market" in b or "mobilya" in b:
        return "eticaret"
    for cat, keywords in CATEGORIES.items():
        if any(k in b for k in keywords):
            return cat

    return "genel"

def extract_charging_networks(text):
    t = tr_lower(text)
    found = [brand for brand in CHARGING_BRANDS if tr_lower(brand) in t]
    return sorted(list(set(found)))

def extract_financials(text):
    clean_text = text.replace(".", "")
    tl_matches = re.findall(r'(\d+)\s*TL', clean_text, re.IGNORECASE)
    numbers = [int(n) for n in tl_matches if 15 <= int(n) <= 100000]

    pct_matches = re.findall(r'%\s*(\d+)|(\d+)\s*%', clean_text)
    pcts = []
    for p1, p2 in pct_matches:
        val = int(p1 or p2)
        if 1 <= val <= 100:
            pcts.append(val)

    min_spend = 0
    reward = 0
    discount_pct = max(pcts) if pcts else 0

    unique_nums = sorted(list(set(numbers)), reverse=True)
    if len(unique_nums) >= 2:
        min_spend = unique_nums[0]
        reward = unique_nums[1]
    elif len(unique_nums) == 1:
        if "%" in clean_text and discount_pct > 0:
            min_spend = unique_nums[0]
        else:
            reward = unique_nums[0]

    return min_spend, reward, discount_pct

def extract_rules_and_image(soup, page_url):
    # Görsel yakalama (og:image veya içerik ana görseli)
    img_url = ""
    og_img = soup.find("meta", property="og:image")
    if og_img and og_img.get("content"):
        img_url = urljoin(page_url, og_img["content"].strip())
    
    if not img_url or "logo" in img_url.lower() or "default" in img_url.lower():
        for img in soup.find_all("img", src=True):
            src = img["src"].strip()
            if not src or src.startswith("data:"):
                continue
            low = src.lower()
            if any(x in low for x in ["logo", "icon", "svg", "spinner", "pixel", "avatar", "flag", "banner-icon"]):
                continue
            if any(x in low for x in ["kampanya", "campaign", "upload", "media", "files", "images", "banner", "detay", "content"]):
                img_url = urljoin(page_url, src)
                break

    # Kurallar ve koşullar
    rules = []
    for li in soup.find_all("li"):
        txt = " ".join(li.get_text(" ", strip=True).split())
        if 25 <= len(txt) <= 320:
            low = tr_lower(txt)
            if not any(menu in low for menu in ["ana sayfa", "kredi kartları", "bize ulaşın", "gizlilik", "çerez", "kullanım koşulları", "kvkk", "sosyal medya"]):
                if txt not in rules:
                    rules.append(txt)

    if len(rules) < 2:
        for p in soup.find_all(["p", "div"]):
            txt = " ".join(p.get_text(" ", strip=True).split())
            if 35 <= len(txt) <= 320:
                low = tr_lower(txt)
                if any(k in low for k in ["tek seferde", "kampanyaya katılmak", "geçerlidir", "dahil değildir", "kazanılan", "bonus", "worldpuan", "chip-para", "parafpara", "harcamanıza", "tarihleri arasında", "sms", "uygulamasından"]):
                    if txt not in rules:
                        rules.append(txt)

    return rules[:8], img_url

def fetch_detail_fast(url, fallback_img=""):
    try:
        resp = requests.get(url, headers=HEADERS, timeout=12)
        if resp.status_code == 200:
            soup = BeautifulSoup(resp.text, "html.parser")
            rules, img_url = extract_rules_and_image(soup, url)
            for tag in soup(["script", "style", "nav", "header", "footer"]):
                tag.decompose()
            text = " ".join(soup.get_text(separator=" ").split())
            return text[:3000], rules, (img_url or fallback_img)
    except Exception:
        pass
    return "", [], fallback_img

def collect_links_with_scroll(page, url, include_pat, max_clicks=12):
    found = []
    seen = set()
    try:
        page.goto(url, timeout=35000, wait_until="domcontentloaded")
        page.wait_for_timeout(2000)

        for _ in range(max_clicks):
            page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
            page.wait_for_timeout(800)
            btn = page.query_selector("button:has-text('Daha Fazla'), a:has-text('Daha Fazla'), button:has-text('Tümünü Gör'), .load-more, #loadMore")
            if btn and btn.is_visible():
                try:
                    btn.click(timeout=2000)
                    page.wait_for_timeout(1200)
                except Exception:
                    break
            else:
                break

        items = page.evaluate("""() => {
            return Array.from(document.querySelectorAll('a')).map(a => {
                const img = a.querySelector('img') || (a.parentElement ? a.parentElement.querySelector('img') : null);
                return {
                    href: a.getAttribute('href') || '',
                    text: (a.innerText || '').trim(),
                    img: img ? (img.getAttribute('src') || img.getAttribute('data-src') || '') : ''
                };
            });
        }""")

        for item in items:
            href = item["href"]
            title = " ".join(item["text"].split())
            raw_img = item["img"]

            if not href or len(title) < 16 or len(title) > 200:
                continue
            low_title = tr_lower(title)
            if any(bad in low_title for bad in BAD_TITLES):
                continue
            if re.match(r'^\d+\s+(bonus|kampanya|fırsat)', low_title):
                continue

            full_url = urljoin(url, href)
            low_url = full_url.lower()
            if include_pat not in low_url:
                continue
            if any(b in low_url for b in BAD_URL_PARTS):
                continue
            if full_url.rstrip("/") == url.rstrip("/"):
                continue

            img_url = urljoin(url, raw_img) if raw_img and not raw_img.startswith("data:") else ""

            if full_url not in seen:
                seen.add(full_url)
                found.append((title, full_url, img_url))
    except Exception as e:
        print(f"Hata ({url}): {e}")
    return found

def scrape_vakifkart_all_pages(page):
    found = []
    seen = set()
    page_num = 1
    while True:
        target_url = "https://www.vakifkart.com.tr/kampanyalar" if page_num == 1 else f"https://www.vakifkart.com.tr/kampanyalar/sayfa/{page_num}"
        page_items = collect_links_with_scroll(page, target_url, "/kampanyalar/", max_clicks=1)
        new_count = 0
        for title, u, img in page_items:
            if "/sayfa/" in u:
                continue
            if u not in seen:
                seen.add(u)
                found.append((title, u, img))
                new_count += 1
        if new_count == 0 or page_num > 30:
            break
        page_num += 1
    return found

def scrape_enpara(page):
    found = []
    seen = set()
    url = "https://www.enpara.com/kampanyalar"
    try:
        page.goto(url, timeout=30000, wait_until="domcontentloaded")
        page.wait_for_timeout(2500)
        page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
        page.wait_for_timeout(1500)

        cards = page.evaluate("""() => {
            const results = [];
            document.querySelectorAll('a, div[class*="campaign"], div[class*="card"]').forEach(el => {
                const text = (el.innerText || '').trim();
                const link = el.tagName === 'A' ? el.getAttribute('href') : (el.querySelector('a') ? el.querySelector('a').getAttribute('href') : '');
                const img = el.querySelector('img');
                const imgSrc = img ? (img.getAttribute('src') || img.getAttribute('data-src') || '') : '';
                if (text.length > 20 && text.length < 220) {
                    results.push({ text, link: link || '', img: imgSrc });
                }
            });
            return results;
        }""")

        for c in cards:
            title = " ".join(c["text"].split())
            low = tr_lower(title)
            if any(b in low for b in BAD_TITLES):
                continue
            full_url = urljoin(url, c["link"]) if c["link"] else url
            img_url = urljoin(url, c["img"]) if c["img"] and not c["img"].startswith("data:") else ""
            key = f"{title[:40]}"
            if key not in seen:
                seen.add(key)
                found.append((title, full_url, img_url))
    except Exception as e:
        print(f"Enpara hata: {e}")
    return found

def scrape_campaigns():
    results = {
        "son_guncelleme": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "kampanyalar": []
    }
    global_seen_urls = set()

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(user_agent=HEADERS["User-Agent"])
        page = context.new_page()

        bank_tasks = [
            ("Garanti Bonus", [
                ("https://www.bonus.com.tr/kampanyalar", "/kampanyalar/", 10),
                ("https://www.bonus.com.tr/kampanyalar/sektor/akaryakit", "/kampanyalar/", 3)
            ]),
            ("Axess", [
                ("https://www.axess.com.tr/axess/kampanyalar", "/axess/kampanyalar/", 10)
            ]),
            ("TEB", [
                ("https://www.teb.com.tr/sizin-icin/kredi-karti-kampanyalari/", "/sizin-icin/", 6),
                ("https://www.teb.com.tr/sizin-icin/kampanyalar/", "/sizin-icin/", 6)
            ]),
            ("Halkbank Paraf", [
                ("https://www.paraf.com.tr/tr/kampanyalar.html", "/kampanyalar/", 10),
                ("https://www.paraf.com.tr/tr/paraf-premium/kampanyalar.html", "/kampanyalar/", 3)
            ]),
            ("GetirFinans", [
                ("https://www.getirfinans.com/kampanyalar", "kampanya", 4),
                ("https://www.getirfinans.com/", "kampanya", 2)
            ])
        ]

        all_raw_items = []

        for item in scrape_vakifkart_all_pages(page):
            all_raw_items.append(("VakıfKart", item[0], item[1], item[2]))

        for item in scrape_enpara(page):
            all_raw_items.append(("Enpara", item[0], item[1], item[2]))

        for bank_name, urls in bank_tasks:
            for u, inc, clicks in urls:
                for title, link, img in collect_links_with_scroll(page, u, inc, clicks):
                    all_raw_items.append((bank_name, title, link, img))

        browser.close()

    for bank_name, title, link, card_img in all_raw_items:
        dedup_key = f"{bank_name}_{link}_{title[:30]}"
        if dedup_key in global_seen_urls:
            continue
        global_seen_urls.add(dedup_key)

        detail_text, rules, final_img = ("", [], card_img)
        if link.startswith("http") and not link.endswith("/kampanyalar"):
            detail_text, rules, final_img = fetch_detail_fast(link, card_img)

        combined = f"{title} {detail_text}"
        cat = detect_category(title, detail_text)
        networks = extract_charging_networks(combined)
        if networks and cat in ["genel", "akaryakit"]:
            cat = "sarj"

        min_spend, reward, discount_pct = extract_financials(f"{title} {detail_text[:1000]}")

        results["kampanyalar"].append({
            "banka": bank_name,
            "baslik": title,
            "ozet": detail_text[:450],
            "kosullar": rules,
            "gorsel": final_img,
            "kategori": cat,
            "sarj_aglar": networks,
            "alt_limit": min_spend,
            "odul": reward,
            "indirim_yuzde": discount_pct,
            "link": link
        })

    with open("kampanyalar.json", "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2)

if __name__ == "__main__":
    scrape_campaigns()