import os, json, hashlib, time, re
from pathlib import Path
from datetime import date, datetime
from urllib.parse import urljoin, urlsplit, unquote
import requests
from bs4 import BeautifulSoup
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

ROOT = 'https://moz.gov.ua/uk/nakazi-moz'
OUT = Path('output')
session = requests.Session()
session.mount('https://', HTTPAdapter(max_retries=Retry(
    total=3, backoff_factor=1, status_forcelist=[429,500,502,503,504])))

def fetch(url):
    if urlsplit(url).netloc != 'moz.gov.ua' or not url.startswith('https://'):
        raise ValueError(f'Стороння адреса {url}')
    time.sleep(0.6)
    r = session.get(url, timeout=(15,75), allow_redirects=False)
    r.raise_for_status()
    if r.status_code != 200:
        raise ValueError(f'HTTP {r.status_code} {url}')
    return r.content

def html(url):
    return BeautifulSoup(fetch(url).decode('utf-8'), 'html.parser')

def catalog(start, end):
    if start > end:
        raise ValueError('Перевірте порядок дат')
    url, pages, result = ROOT, set(), {}
    for _ in range(150):
        doc = html(url)
        cards = doc.select('a[href*="/decrees/"]')
        signature = tuple(a['href'] for a in cards)
        if not cards or signature in pages:
            raise ValueError(f'Порожня або повторна сторінка {url}')
        pages.add(signature)
        dates = []
        for a in cards:
            title = a.get_text(' ', strip=True)
            m = re.search(r'від\s*(\d{1,2}\.\d{1,2}\.\d{4})', title, re.I)
            if not m:
                raise ValueError(f'Невідома дата {title}')
            day = datetime.strptime(m[1], '%d.%m.%Y').date()
            dates.append(day)
            if start <= day <= end:
                result[urljoin(url,a['href'].strip())] = title
        print(len(pages), min(dates), max(dates), len(result), flush=True)
        if max(dates) < start:
            return result
        nxt = next((a for a in doc.select('a[href]') if a.get_text(strip=True)=='Далі'),None)
        if not nxt:
            if len(cards) >= 10:
                raise ValueError('Немає посилання Далі. Перевірте повноту вибірки')
            return result
        url = urljoin(url,nxt['href'].strip())
    raise ValueError('Досягнуто межі 150 сторінок. Вибірка неповна')

def download(url, folder, item, i):
    name = re.sub(r'[^\w.()-]', '_', unquote(urlsplit(url).path.split('/')[-1]))
    if not name.lower().endswith('.pdf'):
        raise ValueError('Інший формат. Перевірте вручну')
    data = fetch(url)
    if b'%PDF-' not in data[:1024] or b'%%EOF' not in data[-4096:]:
        raise ValueError('Некоректний або неповний PDF')
    path = folder / f'{i:02d}_{name[:90-4]}.pdf' if len(name)>90 else folder / f'{i:02d}_{name}'
    path.write_bytes(data)
    item.update(file=str(path.relative_to(OUT)), bytes=len(data), sha256=hashlib.sha256(data).hexdigest())
    print(path,len(data),flush=True)

def process(url, record):
    folder = OUT / hashlib.sha256(url.encode()).hexdigest()[:14]
    folder.mkdir(exist_ok=True)
    if urlsplit(url).path.lower().endswith('.pdf'):
        files = {url: ''}
    else:
        doc = html(url)
        body = doc.select_one('.order-content')
        if body:
            (folder/'order.txt').write_text(body.get_text('\n',strip=True),encoding='utf-8')
            record['text'] = folder.name+'/order.txt'
        files = {urljoin(url,a['href'].strip()):a.get_text(strip=True)
                 for a in doc.select('.order-content a.document-links-block--item[href], .order-content a[href*="/storage/uploads/"], a.document-links-block--item[href]')}
        if not files:
            raise ValueError('Вкладень не знайдено. Перевірте картку')
    for i,(link,label) in enumerate(files.items(),1):
        item = dict(url=link,label=label)
        record['files'].append(item)
        try:
            download(link,folder,item,i)
        except Exception as exc:
            item['error'] = str(exc)
            print(link,exc,flush=True)

def main():
    OUT.mkdir(exist_ok=False)
    start,end = (os.getenv(k,'').strip() for k in ('DATE_FROM','DATE_TO'))
    report = dict(start=start,end=end,orders=[],complete=False)
    def save():
        (OUT/'manifest.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    save()
    try:
        if start or end:
            urls = catalog(date.fromisoformat(start),date.fromisoformat(end))
        else:
            urls = {s.strip():'' for s in Path('urls.txt').read_text(encoding='utf-8-sig').splitlines()
                    if s.strip() and not s.strip().startswith('#')}
            if not urls:
                raise ValueError('Порожній urls.txt')
        for url,title in urls.items():
            row = dict(url=url,title=title,files=[])
            report['orders'].append(row)
            try:
                process(url,row)
            except Exception as exc:
                row['error'] = str(exc)
                print(url,exc,flush=True)
            save()
        report['complete'] = not any('error' in r or any('error' in f for f in r['files']) for r in report['orders'])
        print('Карток або прямих URL',len(urls),'PDF',sum('file' in f for r in report['orders'] for f in r['files']))
    except Exception as exc:
        report['error'] = str(exc)
        raise
    finally:
        save()
    if not report['complete']:
        raise SystemExit('Є помилки. Див. manifest.json')

if __name__ == '__main__':
    main()
