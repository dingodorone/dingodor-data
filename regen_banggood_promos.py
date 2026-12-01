#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Régénère les codes Banggood du widget "Codes promo" (promos.json) depuis le
tableur public des affiliés Banggood. Autonome : uniquement la bibliothèque
standard, aucune clé d'API. À exécuter dans le repo dingodor-data (racine).

Logique : le tableur est organisé en VAGUES (colonne "Update" = début,
"Expiry Date" = fin). Seules les offres dont la vague couvre AUJOURD'HUI sont
conservées, ce qui fait tourner la liste toute seule à chaque vague.

Le script :
  1. Télécharge le CSV public du tableur.
  2. Calcule les offres actives (Update <= aujourd'hui <= Expiry), dédoublonne.
  3. Conserve les TOP 30 par date d'expiration la plus proche.
  4. Remplace dans promos.json les entrées "code" Banggood par ces 30 codes,
     préserve toutes les autres boutiques, et garantit que la carte "store"
     Banggood pointe vers la page /banggood-deals.html (lien permanent).
  5. N'écrit rien si rien n'a changé (idempotent, ne crée pas de commit vide).
"""
import csv, io, re, json, os, urllib.request, datetime

SHEET = ('https://docs.google.com/spreadsheets/d/'
         '1h3a8-ThxKbO5MNv2EqDbmVLaNGXpNil9iJ1pZiI1pfg/gviz/tq?tqx=out:csv&gid=825289016')
AFF = 'p=7L20141522745201504G'          # token stable du compte affilié de l'utilisateur
PROMOS = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'promos.json')
PAGE = 'https://dingodoronetech.eu.org/banggood-deals.html'
TOP_N = 30

WH_FLAG = {'CZ':'🇨🇿','CN':'🇨🇳','HK':'🇭🇰','FR':'🇫🇷','UK':'🇬🇧','GWTR':'🇬🇧','USA':'🇺🇸','US':'🇺🇸','AU':'🇦🇺','RU':'🇷🇺'}

def main():
    today = datetime.date.today()
    T = today.month * 31 + today.day      # base 1-based, identique au JS du site

    def mod373(x):
        return x % 373 if x >= 0 else ((x % 373) + 373)

    def dkey(v):
        m = re.match(r'^\s*(\d{1,2})[-/.](\d{1,2})\s*$', str(v or ''))
        return int(m.group(1)) * 31 + int(m.group(2)) if m else None

    def active(upd, exp):
        E, U = dkey(exp), dkey(upd)
        if E is None:
            return False
        if U is None:
            return mod373(E - T) <= 186
        D = mod373(E - U)
        if D == 0:
            return mod373(E - T) == 0
        return D <= 300 and mod373(T - U) <= D

    def md_year(v):
        m = re.match(r'^\s*(\d{1,2})[-/.](\d{1,2})\s*$', str(v or ''))
        if not m:
            return None
        mo, dd = int(m.group(1)), int(m.group(2))
        cand = datetime.date(today.year, mo, dd)
        if cand < today and (datetime.date(today.year + 1, mo, dd) - today).days <= 190:
            cand = datetime.date(today.year + 1, mo, dd)
        return cand

    def cleanprice(v):
        m = re.match(r'^\s*([\d.,]+)', str(v or ''))
        s = (m.group(1) if m else '').replace(',', '.')
        try:
            f = float(s)
            return ('%.2f' % f) if f else ''
        except ValueError:
            return ''

    def normalize(u):
        u = re.sub(r'\s', '', (u or '').strip())
        return u.replace('https://www.banggood.com/fr/', 'https://www.banggood.com/')

    def afflink(u):
        base = re.sub(r'[?&](sca_ref|p|last_spm|custlinkid)=[^&]*', '', u)
        base = re.sub(r'[?&]$', '', base)
        return base + ('&' if '?' in base else '?') + AFF

    # 1) télécharger le tableur
    req = urllib.request.Request(SHEET, headers={'User-Agent': 'Mozilla/5.0'})
    txt = urllib.request.urlopen(req, timeout=90).read().decode('utf-8', 'replace')
    rdr = list(csv.reader(io.StringIO(txt)))
    head = [re.sub(r'\s+', ' ', h.strip()) for h in rdr[0]]
    ix = {}
    for i, h in enumerate(head):
        key = re.sub(r'[^A-Za-z€]', '', h)
        if key == 'Update': ix['upd'] = i
        elif key == 'ExpiryDate': ix['exp'] = i
        elif key == 'Category': ix['cat'] = i
        elif key == 'Brand': ix['brand'] = i
        elif key == 'Warehouse': ix['wh'] = i
        elif key == 'ProductID': ix['pid'] = i
        elif key.startswith('ProductName'): ix['name'] = i
        elif key == 'Link': ix['link'] = i
        elif key.startswith('CouponCode'): ix['code'] = i
        elif key == 'CouponPrice€': ix['pe'] = i

    for need in ('exp', 'name', 'link', 'pe'):
        if need not in ix:
            raise SystemExit('Colonne requise introuvable : ' + need)

    rows = []
    for r in rdr[1:]:
        if len(r) <= max(ix.values()) or not (r[ix['link']] or '').strip():
            continue
        link = normalize(r[ix['link']])
        if not re.match(r'^https://(www\.)?banggood\.com/', link):
            continue
        exp = (r[ix['exp']].strip() if ix.get('exp') is not None else '')
        upd = (r[ix['upd']].strip() if ix.get('upd') is not None else '')
        if not active(upd, exp):
            continue
        code = (r[ix['code']].strip() if ix.get('code') is not None else '')
        if code in ('', '/'):
            continue
        price = cleanprice(r[ix['pe']])
        rows.append({
            'code': code, 'wh': (r[ix['wh']].strip() if ix.get('wh') is not None else ''),
            'brand': (r[ix['brand']].strip() if ix.get('brand') is not None else ''),
            'name': re.sub(r'\s+', ' ', r[ix['name']].strip())[:80],
            'price': price, 'exp': exp, 'upd': upd, 'url': afflink(link),
        })

    # 2) dédoublonner par (code + prix + entrepôt), puis TOP_N par expiration proche
    seen, uniq = set(), []
    for x in rows:
        k = '|'.join([x['code'], x['price'], x['wh']])
        if k in seen:
            continue
        seen.add(k)
        uniq.append(x)
    uniq.sort(key=lambda x: (md_year(x['exp']) or datetime.date(2099, 1, 1)))
    top = uniq[:TOP_N]

    def build_entry(x):
        exp_date = md_year(x['exp'])
        desc = x['name'] + (' — ' + x['price'] + ' € avec le code' if x['price'] else ' avec le code')
        e = {'code': x['code'], 'shop': 'Banggood', 'brand': 'Banggood', 'desc': desc,
             'countries': ([WH_FLAG[x['wh']]] if x['wh'] in WH_FLAG else []), 'url': x['url']}
        if exp_date:
            e['expires'] = exp_date.isoformat()
            m = re.match(r'^\s*(\d{1,2})[-/.](\d{1,2})\s*$', str(x['upd'] or ''))
            if m:
                try:
                    s = datetime.date(exp_date.year, int(m.group(1)), int(m.group(2)))
                    if s > exp_date:
                        s = datetime.date(exp_date.year - 1, int(m.group(1)), int(m.group(2)))
                    e['starts'] = s.isoformat()
                except ValueError:
                    pass
            e['note'] = 'Expire le %s (entrepôt %s)' % (exp_date.strftime('%d/%m/%Y'), x['wh'] or '-')
        return e

    new_bg_codes = [build_entry(x) for x in top]

    # 3) lire promos.json
    with open(PROMOS, encoding='utf-8') as f:
        promos = json.load(f)

    kept = []
    for p in promos:
        if p.get('shop') == 'Banggood' and p.get('code'):
            continue                      # vieux code Banggood : remplacé ci-dessous
        if p.get('shop') == 'Banggood' and (p.get('type') == 'store' or not p.get('code')):
            p['highlightTitle'] = 'Tous les bons plans Banggood'
            p['highlightNote'] = 'Photos, prix, codes et entrepôts, mis à jour automatiquement.'
            p['highlightUrl'] = PAGE
        kept.append(p)
    final = kept + new_bg_codes

    # 4) écrire seulement si changement (idempotent)
    old = open(PROMOS, encoding='utf-8').read()
    new = json.dumps(final, ensure_ascii=False, indent=2)
    if new != old:
        with open(PROMOS, 'w', encoding='utf-8') as f:
            f.write(new)
        print('promos.json mis à jour : %d codes Banggood actifs (vague au %s)' %
              (len(new_bg_codes), top[0]['exp'] if top else 'n/a'))
    else:
        print('promos.json inchangé (pas de nouvelle vague Banggood)')

if __name__ == '__main__':
    main()
