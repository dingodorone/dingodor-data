#!/usr/bin/env python3
"""Régénère les codes GeekBuying du widget "Codes promo" (promos.json) depuis le
tableur public des promos GeekBuying. Autonome : bibliothèque standard seule,
aucune clé d'API. À exécuter dans la racine du repo dingodor-data.

Règle : seules les offres dont la fin de promo (End time) est >= aujourd'hui
et qui portent un coupon sont conservées, dédoublonnées par code, top 30 par
expiration la plus proche. Idempotent : n'écrit rien si la liste ne change pas.

La carte "boutique" GeekBuying (type store) est préserve et garantie de pointer
vers la page /geekbuying-deals.html (lien permanent).
"""
import csv, io, re, json, os, urllib.request, datetime

SHEET = ('https://docs.google.com/spreadsheets/d/'
         '1z4Hnerq_YzUW-l7bpxXazfbtbx0jLCLgT92tECPeuDU/gviz/tq?tqx=out:csv')
IDEV = 'idev_id=1151'          # compte affilié de l'utilisateur
PROMOS = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'promos.json')
PAGE = 'https://dingodoronetech.eu.org/geekbuying-deals.html'
TOP_N = 30

def main():
    today = datetime.date.today()

    def afflink(u):
        return u.split('?')[0].strip() + '?' + IDEV

    # 1) tableur
    req = urllib.request.Request(SHEET, headers={'User-Agent': 'Mozilla/5.0'})
    txt = urllib.request.urlopen(req, timeout=90).read().decode('utf-8', 'replace')
    rows = list(csv.reader(io.StringIO(txt)))
    head = rows[0]
    ix = {}
    for i, h in enumerate(head):
        k = re.sub(r'[^A-Za-z]', '', h.lower())
        if 'productname' in k or (k.endswith('name') and 'product' in k.lower()):
            ix['name'] = i
        elif k.startswith('sku'):
            ix['sku'] = i
        elif 'searchurl' in k or k == 'url':
            ix['link'] = i
        elif k.startswith('pageprice'):
            ix['pe'] = i
        elif k.startswith('couponprice'):
            ix['cpe'] = i
        elif (k.startswith('coupon') and 'price' not in k):
            ix['code'] = i
        elif k.startswith('warehouse'):
            ix['wh'] = i
        elif k.startswith('endtime'):
            ix['end'] = i
    for need in ('name', 'sku', 'link', 'end'):
        if need not in ix:
            raise SystemExit('Colonne requise introuvable : ' + need + ' | ' + repr(head[:16]))

    def iso(v):
        m = re.match(r'^\s*(\d{4}-\d{1,2}-\d{1,2})', str(v or ''))
        return m.group(1) if m else None

    def price(v):
        s = str(v or '').replace('\u20ac', '').replace(' ', '').replace(',', '')
        try:
            f = float(s)
            return ('%.2f' % f) if f else ''
        except ValueError:
            return ''

    rows_active = []
    seen_sku = set()
    for r in rows[1:]:
        if len(r) <= max(ix.values()):
            continue
        def col(k):
            return r[ix[k]].strip() if ix.get(k) is not None and len(r) > ix[k] else ''
        url = col('link')
        if not re.match(r'^https?://(www\.)?(fr\.)?geekbuying\.com/', url):
            continue
        code = col('code')
        if not code or code == '/':
            continue
        e = iso(col('end'))
        if not e or e < today.isoformat():
            continue
        sku = col('sku')
        if sku in seen_sku:
            continue
        seen_sku.add(sku)
        rows_active.append({
            'code': code, 'wh': col('wh'), 'name': re.sub(r'\s+', ' ', col('name'))[:80],
            'cp': price(col('cpe')), 'pe': price(col('pe')), 'exp': e, 'url': afflink(url),
        })

    rows_active.sort(key=lambda x: x['exp'])
    seen_code, top = set(), []
    for x in rows_active:
        if x['code'] in seen_code:
            continue
        seen_code.add(x['code'])
        top.append(x)
        if len(top) == TOP_N:
            break

    new_entries = []
    for x in top:
        e = {'code': x['code'], 'shop': 'GeekBuying', 'brand': 'GeekBuying',
             'desc': x['name'] + (' \u2014 ' + x['cp'] + ' \u20ac avec le code' if x['cp'] else ' avec le code'),
             'countries': [], 'url': x['url'], 'expires': x['exp'],
             'note': 'Valable jusqu\u2019au ' + x['exp'] + (' (entrep\u00f4t ' + x['wh'] + ')' if x['wh'] else '')}
        new_entries.append(e)

    # 2) promos.json
    with open(PROMOS, encoding='utf-8') as f:
        promos = json.load(f)
    kept = []
    for p in promos:
        if p.get('shop') == 'GeekBuying' and p.get('code'):
            continue
        if p.get('shop') == 'GeekBuying':
            p['highlightTitle'] = 'Tous les bons plans GeekBuying'
            p['highlightNote'] = 'Photos, prix, codes coupon et entrepôts, mis à jour automatiquement.'
            p['highlightUrl'] = PAGE
        kept.append(p)
    if not any(p.get('shop') == 'GeekBuying' for p in kept):
        kept.append({'type': 'store', 'shop': 'GeekBuying', 'brand': 'GeekBuying',
                     'desc': 'Gadgets, audio, imprimantes 3D, outillage et maison connectée',
                     'countries': ['\U0001f1eb\U0001f1f7', '\U0001f1e7\U0001f1ea'],
                     'url': 'https://affiliate.geekbuying.com/gkbaffiliate.php?id=1151&url=home',
                     'highlightTitle': 'Tous les bons plans GeekBuying',
                     'highlightNote': 'Photos, prix, codes coupon et entrepôts, mis à jour automatiquement.',
                     'highlightUrl': PAGE})
    final = kept + new_entries

    old = open(PROMOS, encoding='utf-8').read()
    new = json.dumps(final, ensure_ascii=False, indent=2)
    if new != old:
        with open(PROMOS, 'w', encoding='utf-8') as f:
            f.write(new)
        print('promos.json mis à jour : %d codes GeekBuying actifs (prochaine expiration %s)' %
              (len(new_entries), top[0]['exp'] if top else 'n/a'))
    else:
        print('promos.json inchangé (pas de nouvelle vague GeekBuying)')

if __name__ == '__main__':
    main()
