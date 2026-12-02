import json
import re
from datetime import datetime
from playwright.sync_api import sync_playwright

# Bankaların sayfalama (pagination) ve alt kategori URL'leri dahil genişletilmiş hedefler
TARGETS = [
    # VakıfKart (1, 2, 3, 4. sayfalar - Şarj kampanyaları 3. sayfada!)
    {"name": "VakıfKart", "urls": [
        "https://www.vakifkart.com.tr/kampanyalar",
        "https://www.vakifkart.com.tr/kampanyalar/sayfa/2",
        "https://www.vakifkart.com.tr/kampanyalar/sayfa/3",
        "https://www.vakifkart.com.tr/kampanyalar/sayfa/4"
    ], "include": "/kampanyalar/", "exclude": ["biten", "arsiv", "gecmis", "/sayfa/"]},

    # Garanti Bonus (Ana sayfa + Akaryakıt/Şarj + E-ticaret + Market)
    {"name": "Garanti Bonus", "urls": [
        "https://www.bonus.com.tr/kampanyalar",
        "https://www.bonus.com.tr/kampanyalar/sektor/akaryakit",
        "https://www.bonus.com.tr/kampanyalar/sektor/market",
        "https://www.bonus.com.tr/kampanyalar/sektor/e-ticaret"
    ], "include": "/kampanyalar/", "exclude": ["biten", "arsiv", "kategoriler", "tum-kampanyalar", "/sektor/"]},

    # Axess (Ana kampanyalar + Akaryakıt + Market)
    {"name": "Axess", "urls": [
        "https://www.axess.com.tr/axess/kampanyalar",
        "https://www.axess.com.tr/axess/kampanyalar/akaryakit-otomotiv",
        "https://www.axess.com.tr/axess/kampanyalar/gida-market-restoran"
    ], "include": "/kampanya", "exclude": ["biten", "arsiv", "/kampanyalar/akaryakit", "/kampanyalar/gida"]},

    # Halkbank Paraf
    {"name": "Halkbank Paraf", "urls": [
        "https://www.paraf.com.tr/tr/kampanyalar.html",
        "https://www.paraf.com.tr/tr/kampanyalar/akaryakit-ve-otomotiv.html",
        "https://www.paraf.com.tr/tr/kampanyalar/e-ticaret-ve-dijital.html"
    ], "include": "/kampanyalar/", "exclude": ["biten", "arsiv", "kampanyalar.html", "akaryakit-ve-otomotiv.html", "e-ticaret-ve-dijital.html"]},

    # TEB
    {"name": "TEB", "urls": [
        "https://www.teb.com.tr/sizin-icin/kredi-karti-kampanyalari/"
    ], "include": "/sizin-icin/", "exclude": ["kredi-karti-kampanyalari", "basvuru"]},

    # Enpara (Sayfa yapısı farklı olduğu için özel seçici kullanılacak)
    {"name": "Enpara", "urls": [
        "https://www.enpara.com/kampanyalar"
    ], "include": "/kampanyalar/", "exclude": ["biten", "arsiv"]},

    # GetirFinans
    {"name": "GetirFinans", "urls": [
        "https://www.getirfinans.com/kampanyalar",
        "https://www.getirfinans.com/"
    ], "include": "kampanya", "exclude": ["biten"]}
]

CHARGING_BRANDS = ["Eşarj", "ZES", "Trugo", "Sharz", "Voltrun", "Beefull", "Astor", "WAT", "OnCharge", "Gio", "Shell Recharge", "Ovolt", "MyCharge", "Togg", "Tesla"]

BAD_TITLES = [
    "biten kampanyalar", "tüm kampanyalar", "eğitim kampanyaları", "detaylı bilgi",
    "hemen başvur", "kampanya koşulları", "arşiv", "geçmiş kampanyalar",
    "bonus avantajları", "akaryakıt / otomotiv", "gıda / market", "dijital platformlar"
]

def tr_lower(text):
    return text.replace("İ", "i").replace("I", "ı").lower()

def classify_campaign(title, detail_text):
    t = tr_lower(title)
    full = tr_lower(title + " " + detail_text)

    # 1. Önce Elektrikli Araç Şarj (En yüksek öncelik)
    if any(k in full for k in ["şarj", "sarj", "elektrikli araç", "elektrikli arac", "trugo", "eşarj", "esarj", "zes", "ovolt", "shell recharge", "voltrun", "sharz", "beefull", "astor", "wat"]):
        return "sarj"

    # 2. Yapı market / Mobilya ayrımı (Market ile karışmasın)
    if any(k in t for k in ["yapı market", "mobilya", "dekorasyon", "beyaz eşya"]):
        return "eticaret"

    # 3. Dijital Platformlar & Üyelikler
    if any(k in full for k in ["netflix", "spotify", "youtube", "amazon prime", "exxen", "blutv", "gain", "disney", "s sport", "tod", "dijital platform", "üyelik"]):
        return "dijital"

    # 4. Market & Gıda (Başlıkta geçiyorsa)
    if any(k in t for k in ["market", "süpermarket", "gıda", "migros", "carrefour", "şok", "a101", "bim", "getir", "iste gelsin", "macro"]):
        return "market"

    # 5. Akaryakıt
    if any(k in t for k in ["akaryakıt", "benzin", "motorin", "opet", "shell", "petrol ofisi", "bp", "total", "aytemiz", "otogaz"]):
        return "akaryakit"

    # 6. Fatura
    if any(k in t for k in ["fatura", "otomatik ödeme", "elektrik", "su", "doğalgaz", "internet", "mtv", "vergi"]):
        return "fatura"

    # 7. Restoran & Kafe
    if any(k in t for k in ["restoran", "kafe", "yemek", "kahve", "getiryemek", "yemeksepeti", "trendyol yemek", "starbucks"]):
        return "restoran"

    # 8. Giyim & AVM
    if any(k in t for k in ["giyim", "ayakkabı", "tekstil", "moda", "lcw", "zara", "boyner", "avm", "koton", "mavi"]):
        return "giyim"

    # 9. E-Ticaret
    if any(k in t for k in ["e-ticaret", "internet alışveriş", "online alışveriş", "trendyol", "hepsiburada", "amazon", "n11", "pazarama"]):
        return "eticaret"

    return "genel"

def extract_charging_networks(text):
    t = tr_lower(text)
    found = [brand for brand in CHARGING_BRANDS if tr_lower(brand) in t]
    return list(set(found))

def extract_financials(title, detail_text):
    # Önce başlıktan ödülü bulmaya çalış (daha temizdir)
    clean_title = title.replace(".", "")
    title_nums = [int(n) for n in re.findall(r'(\d+)\s*TL', clean_title, re.IGNORECASE) if 15 <= int(n) <= 50000]

    clean_detail = detail_text.replace(".", "")
    detail_nums = [int(n) for n in re.findall(r'(\d+)\s*TL', clean_detail, re.IGNORECASE) if 15 <= int(n) <= 50000]

    min_spend = 0
    reward = 0

    all_nums = sorted(list(set(title_nums + detail_nums)), reverse=True)
    if len(all_nums) >= 2:
        min_spend = all_nums[0]
        reward = title_nums[0] if title_nums else all_nums[1]
        if reward > min_spend:
            min_spend, reward = reward, min_spend
    elif len(all_nums) == 1:
        reward = all_nums[0]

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

        for bank in TARGETS:
            candidate_urls = []
            seen = set()

            for list_url in bank["urls"]:
                try:
                    page.goto(list_url, timeout=25000, wait_until="domcontentloaded")
                    page.wait_for_timeout(2000)

                    # Enpara özel yapısı: kart başlıklarını doğrudan oku
                    if bank["name"] == "Enpara":
                        cards = page.query_selector_all("div, section, article")
                        for c in cards:
                            txt = " ".join(c.inner_text().split())
                            if 30 < len(txt) < 220 and any(k in tr_lower(txt) for k in ["iade", "indirim", "ücretsiz", "netflix", "spotify", "youtube", "market", "fatura", "şarj"]):
                                if txt not in seen:
                                    seen.add(txt)
                                    cat = classify_campaign(txt, txt)
                                    min_s, rew = extract_financials(txt, txt)
                                    results["kampanyalar"].append({
                                        "banka": "Enpara",
                                        "baslik": txt[:140],
                                        "ozet": txt,
                                        "kategori": cat,
                                        "sarj_aglar": extract_charging_networks(txt),
                                        "alt_limit": min_s,
                                        "odul": rew,
                                        "link": list_url
                                    })
                        continue

                    links = page.query_selector_all("a")
                    for link in links:
                        href = link.get_attribute("href")
                        raw_title = link.inner_text().strip()
                        title = " ".join(raw_title.split())

                        if not href or len(title) < 16 or len(title) > 190:
                            continue
                        if any(bad in tr_lower(title) for bad in BAD_TITLES):
                            continue
                        if bank["include"] not in href:
                            continue
                        if any(ex in href.lower() for ex in bank["exclude"]):
                            continue

                        base_domain = "/".join(list_url.split("/")[:3])
                        full_url = href if href.startswith("http") else f"{base_domain}/{href.lstrip('/')}"

                        if full_url not in seen and full_url not in bank["urls"]:
                            seen.add(full_url)
                            candidate_urls.append((title, full_url))

                except Exception as e:
                    print(f"{bank['name']} liste hatası ({list_url}): {e}")

            # Banka başına en fazla 22 kampanya detayına gir (hızlı ve kapsamlı)
            for title, url in candidate_urls[:22]:
                detail_text = ""
                try:
                    page.goto(url, timeout=12000, wait_until="domcontentloaded")
                    page.wait_for_timeout(800)
                    detail_text = " ".join(page.inner_text("body").split())[:2000]
                except Exception:
                    pass

                cat = classify_campaign(title, detail_text)
                networks = extract_charging_networks(title + " " + detail_text)
                min_spend, reward = extract_financials(title, detail_text[:1000])

                results["kampanyalar"].append({
                    "banka": bank["name"],
                    "baslik": title,
                    "ozet": detail_text[:500],
                    "kategori": cat,
                    "sarj_aglar": networks,
                    "alt_limit": min_spend,
                    "odul": reward,
                    "link": url
                })

        browser.close()

    with open("kampanyalar.json", "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2)

if __name__ == "__main__":
    scrape_campaigns()
