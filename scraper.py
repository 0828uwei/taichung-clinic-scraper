import time
import re
import pandas as pd
from urllib.parse import quote
from bs4 import BeautifulSoup
from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.common.by import By
from webdriver_manager.chrome import ChromeDriverManager
from datetime import datetime


def normalize_category(raw_cat: str) -> str:
    """將醫美相關類別統一歸納為「醫美診所」，其餘維持指定類別"""
    cat = (raw_cat or '').strip()
    aesthetic_categories = {'醫美', '美學', '肌膚管理', '美容', '醫美診所'}
    if cat in aesthetic_categories:
        return '醫美診所'
    return cat


def extract_district(text: str, target_districts: list[str]) -> str:
    """從地址或文字中比對目標行政區，回傳完整縣市+行政區（如 '台中市西區'）"""
    if not text:
        return ''

    # 先檢查是否明確包含「台中市XX區」或「彰化縣XX鎮/鄉」
    full_match = re.search(r'(台中市\S{1,3}區|彰化縣\S{1,3}[鎮鄉])', text)
    if full_match:
        candidate = full_match.group(1)
        for td in target_districts:
            expected = f"台中市{td}" if '區' in td else f"彰化縣{td}"
            if candidate == expected:
                return expected

    # 若未寫出完整前綴，依序比對目標行政區名稱（避免「西區」匹配到「西屯區」）
    for td in target_districts:
        pattern = rf'(?<![\u4e00-\u9fff]){re.escape(td)}(?![\u4e00-\u9fff])'
        if re.search(pattern, text):
            prefix = '彰化縣' if ('鎮' in td or '鄉' in td) else '台中市'
            return f"{prefix}{td}"

    return ''


def is_other_district_address(address: str, expected_full_dist: str, target_districts: list[str]) -> bool:
    """判斷地址是否明確屬於其他行政區（例如選西區但地址寫西屯區）"""
    if not address:
        return False

    district_matches = re.findall(r'([\u4e00-\u9fff]{1,3}[區鎮鄉])', address)
    for found in district_matches:
        if found in target_districts:
            expected_short = expected_full_dist.replace('台中市', '').replace('彰化縣', '')
            if found != expected_short:
                return True
    return False


def run_scraper():
    chrome_options = Options()
    chrome_options.add_argument('--headless')
    chrome_options.add_argument('--no-sandbox')
    chrome_options.add_argument('--disable-dev-shm-usage')
    chrome_options.add_argument('--disable-gpu')
    chrome_options.add_argument('--lang=zh-TW')
    chrome_options.add_experimental_option('prefs', {'intl.accept_languages': 'zh-TW,zh'})
    chrome_options.add_argument(
        'user-agent=Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) '
        'AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36'
    )

    service = Service(ChromeDriverManager().install())
    driver = webdriver.Chrome(service=service, options=chrome_options)

    target_districts = [
        '北區', '西區', '東區', '中區', '北屯區',
        '烏日區', '大肚區', '清水區', '大甲區',
        '神岡區', '后里區', '東勢區',
        '鹿港鎮', '和美鎮', '溪湖鎮', '二林鎮',
        '田中鎮', '北斗鎮', '花壇鄉', '秀水鄉', '永靖鄉'
    ]

    districts_full = {d: f"台中市{d}" if '區' in d else f"彰化縣{d}" for d in target_districts}

    # 搜尋關鍵字包含醫美、美學、肌膚管理、美容，後續統一歸類為「醫美診所」
    search_categories = [
        '醫美', '美學', '肌膚管理', '美容',
        '皮膚科', '整形外科', '診所', '泌尿科', '骨科', '婦產科'
    ]

    all_clinics = []
    seen_names = set()

    print("🚀 開始執行診所自動抓取作業...\n", flush=True)

    for _, full_dist in districts_full.items():
        for raw_cat in search_categories:
            keyword = f"{full_dist} {raw_cat}"
            normalized_cat = normalize_category(raw_cat)
            print(f"🔍 搜尋中：{keyword}（歸類：{normalized_cat}）", flush=True)

            url = f"https://www.google.com/maps/search/{quote(keyword)}?hl=zh-TW&gl=TW"
            driver.get(url)
            time.sleep(3)

            try:
                scrollable_div = driver.find_element(By.XPATH, '//div[@role="feed"]')
                for _ in range(5):
                    driver.execute_script('arguments[0].scrollTop = arguments[0].scrollHeight', scrollable_div)
                    time.sleep(1)
            except Exception:
                pass

            soup = BeautifulSoup(driver.page_source, 'html.parser')
            results = soup.find_all('div', class_='Nv2PK')

            count = 0
            for item in results:
                try:
                    title_tag = item.find('div', class_='qBF1Pd')
                    name = title_tag.text.strip() if title_tag else ''

                    clean_name = re.sub(r'\s+', '', name)
                    if not clean_name or clean_name in seen_names:
                        continue

                    card_text = item.text

                    # 提取地址與電話
                    info_tags = item.find_all('div', class_='W4Efsd')
                    address, phone = '', ''
                    if len(info_tags) > 1:
                        info_text = info_tags[1].text
                        parts = info_text.split('·')
                        for p in parts:
                            p = p.strip()
                            if any(k in p for k in ['台中市', '彰化縣', '路', '街', '段', '號']):
                                address = p
                            elif re.fullmatch(r'[\d\s\-()+]+', p) and len(re.sub(r'\D', '', p)) >= 7:
                                phone = p

                    # 優先從地址判定行政區，其次才看卡片文字
                    detected_from_addr = extract_district(address, target_districts)
                    detected_from_card = extract_district(card_text, target_districts)
                    detected_district = detected_from_addr or detected_from_card

                    if is_other_district_address(address, full_dist, target_districts):
                        continue

                    final_district = detected_district if detected_district else full_dist

                    # 提取經緯度座標
                    lat, lng = '', ''
                    link_tag = item.find('a', class_='hfpxzc') or item.find('a', href=True)
                    if link_tag and link_tag.get('href'):
                        href = link_tag['href']
                        coord_match = re.search(r'!3d(-?\d+\.\d+)!4d(-?\d+\.\d+)', href)
                        if not coord_match:
                            coord_match = re.search(r'/@(-?\d+\.\d+),(-?\d+\.\d+),', href)
                        if coord_match:
                            lat, lng = coord_match.group(1), coord_match.group(2)

                    seen_names.add(clean_name)
                    all_clinics.append({
                        '診所名稱': name,
                        '搜尋行政區': final_district,
                        '診所類別': normalized_cat,
                        '地址': address if address else final_district,
                        '電話': phone,
                        '緯度': lat,
                        '經度': lng
                    })
                    count += 1
                except Exception:
                    continue
            print(f"    └─ 抓取到 {count} 筆新資料", flush=True)

    driver.quit()

    # 必抓保底清單
    must_have_clinics = [
        {'診所名稱': '沐泳吉玥診所', '搜尋行政區': '台中市北屯區', '診所類別': '醫美診所', '地址': '台中市北屯區', '電話': '', '緯度': '', '經度': ''},
        {'診所名稱': '日安青禾皮膚科診所', '搜尋行政區': '台中市東區', '診所類別': '皮膚科', '地址': '台中市東區', '電話': '', '緯度': '', '經度': ''},
        {'診所名稱': '漢蒂妮風尚診所', '搜尋行政區': '台中市西區', '診所類別': '醫美診所', '地址': '台中市西區', '電話': '', '緯度': '', '經度': ''}
    ]

    for item in must_have_clinics:
        item['診所類別'] = normalize_category(item['診所類別'])
        clean_name = re.sub(r'\s+', '', item['診所名稱'])
        if clean_name not in seen_names:
            seen_names.add(clean_name)
            all_clinics.append(item)

    # 過濾牙醫與中醫
    dental_keywords = ['牙', '齒', '矯正', '植牙']
    filtered_clinics = []
    for clinic in all_clinics:
        name = clinic['診所名稱']
        cat = clinic['診所類別']
        if any(kw in name for kw in dental_keywords) or any(kw in cat for kw in dental_keywords):
            continue
        if ('中醫' in name and '台中醫' not in name) or ('中醫' in cat and '台中醫' not in cat):
            continue
        filtered_clinics.append(clinic)

    df = pd.DataFrame(filtered_clinics)
    df['資料更新時間'] = datetime.now().strftime('%Y-%m-%d %H:%M')

    output_filename = 'taichung_clinics.csv'
    df.to_csv(output_filename, index=False, encoding='utf-8-sig')
    print(f"✅ 抓取與淨化完成！共收集 {len(df)} 筆目標診所，已更新至 {output_filename}", flush=True)


if __name__ == '__main__':
    run_scraper()
