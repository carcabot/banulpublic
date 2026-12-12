"""Semnale din achizițiile directe (tabelul `da`, încărcat de ingest/directe.py). Chemate din detect/semnale.py.
Codurile din paranteze sunt cele din ghidul Corpului de Control al Prim-Ministrului (2021), ca în skill-ul anticoruptie-uat."""
import json, re

DIN = "2023-01-01"
# Pragurile achiziției directe, fără TVA (Legea 98/2016 art. 7 alin. 5), valabile 2023–2026. Se verifică anual pe anap.gov.ro.
PRAG_PS, PRAG_L = 270120, 900400
# Lucrările se recunosc și după codul CPV (diviziunea 45), fiindcă unele fișiere nu au tipul contractului.
PRAG = f"CASE WHEN tip_contract LIKE 'Lucr%' OR cpv LIKE '45%' THEN {PRAG_L} ELSE {PRAG_PS} END"
# Scoase din calcul: utilități, carburanți, poștă și telecom (furnizor impus sau preț reglementat) și serviciile din anexa 2
# a legii (sociale, sănătate, învățământ, hoteluri și restaurante, juridice, pază, evenimente, culturale), care au alt regim și alt prag.
FARA = " AND ".join(f"cpv NOT LIKE '{p}%'" for p in ("09", "65", "64", "55", "85", "80", "75", "92", "98", "791", "797", "7995", "66"))
BAZA = f"publicat>='{DIN}' AND valoare BETWEEN 1 AND 5e6 AND cui_furnizor IS NOT NULL AND {FARA}"  # peste 5 mil. lei sunt erori de introducere

# În SEAP cumpără și entități care nu sunt autorități contractante în sensul Legii 98/2016: firme private, asociații, fundații
# (de regulă pe bani europeni) și societăți de utilități, care urmează Legea 99/2016 cu alte praguri. Pragurile de aici nu li se aplică.
ALT_REGIM = re.compile(r"(?i)(^|[\s.,(\-])(s\.?\s?r\.?\s?l|s\.?\s?a|s\.?c\.?s|p\.?f\.?a|i\.?i|asocia[tț]i[ae]|funda[tț]i[ae]|cooperativ[aă]?|parohi[ae]|hospital|cabinet)\.?($|[\s.,)\-])")
def alt_regim(nume): return bool(ALT_REGIM.search(nume or ""))

TIPURI_DA = {
 "S14": ("Achiziții directe repetate care depășesc împreună pragul legal", "Posibilă fragmentare a achiziției pentru a evita procedura (A2)"),
 "S15": ("Achiziții directe peste pragul legal", "Valoarea cerea o procedură, nu cumpărare directă (A3)"),
 "S16": ("Un furnizor domină achizițiile directe ale autorității", "Câștigare repetată fără concurență (E14)"),
 "S17": ("Proiectant prin achiziție directă, apoi câștigător al lucrării", "Firma care a pregătit documentația câștigă și execuția (A8)"),
 "S18": ("Aceeași sumă plătită direct, lună de lună, aceluiași furnizor", "Posibil contract continuu împărțit în achiziții sub prag (A2)"),
 "S19": ("Achiziții directe de la o firmă inactivă fiscal sau radiată", "Stare fiscală incompatibilă la data achiziției"),
 "S20": ("Firmă nou-înființată care vinde direct sume mari", "Fără istoric; posibil vehicul (P1.8)"),
}

def add(c, tip, scor, entitate, cui, titlu, valoare, det):
    c.execute("INSERT INTO semnale(tip,scor,entitate,cui,titlu,valoare,detalii) VALUES(?,?,?,?,?,?,?)", (tip, scor, entitate, cui, titlu, valoare, json.dumps(det, ensure_ascii=False)))

def pl(n, unu, multe):
    """Număr cu substantiv acordat: 1 achiziție, 5 achiziții, 24 de achiziții."""
    return f"{n} {unu}" if n == 1 else f"{n} {'de ' if n % 100 >= 20 or n % 100 == 0 else ''}{multe}"

def exemple(c, where, par, n=6):
    return [dict(cod=r["cod"], data=r["publicat"][:10], valoare=r["valoare"], obiect=(r["obiect"] or "")[:140])
            for r in c.execute(f"SELECT cod, publicat, valoare, obiect FROM da WHERE {where} ORDER BY valoare DESC LIMIT {n}", par)]

def S14(c):
    """Aceeași autoritate, același furnizor, același cod CPV, în același an: cel puțin 3 achiziții directe, fiecare sub prag, care împreună trec de prag.
    Legea cere ca valoarea să se estimeze cumulat pe produse sau servicii similare (art. 11), deci împărțirea în bucăți sub prag ocolește procedura."""
    q = f"""SELECT cui_autoritate a, max(autoritate) an, cui_furnizor w, max(furnizor) wn, substr(publicat,1,4) y, cpv, max(cpv_nume) cn, max({PRAG}) prag,
                   count(*) n, sum(valoare) v, max(valoare) vmax, min(publicat) d1, max(publicat) d2
            FROM da WHERE {BAZA} GROUP BY 1,3,5,6 HAVING n>=3 AND vmax<prag AND v>=1.5*prag ORDER BY v/prag DESC LIMIT 3000"""
    for r in c.execute(q).fetchall():
        if alt_regim(r["an"]): continue
        add(c, "S14", 2 + int(r["v"] >= 3 * r["prag"]), r["an"], r["a"],
            f"{pl(r['n'], 'achiziție directă', 'achiziții directe')} în {r['y']} de la {r['wn']}, {r['v']:,.0f} lei în total, de {r['v']/r['prag']:.1f} ori pragul de {r['prag']:,} lei", r["v"],
            dict(furnizor=r["wn"], cui_furnizor=r["w"], an=int(r["y"]), obiect=(r["cn"] or "").replace(" (Rev.2)", ""), cpv=r["cpv"], achizitii=r["n"], prag=r["prag"], perioada=[r["d1"][:10], r["d2"][:10]],
                 cele_mai_mari=exemple(c, "cui_autoritate=? AND cui_furnizor=? AND cpv=? AND substr(publicat,1,4)=?", (r["a"], r["w"], r["cpv"], r["y"]), 5)))

def S15(c):
    """Achiziții directe a căror valoare trece singură de pragul legal. Marja de 10% lasă deoparte diferențele de rotunjire și de curs."""
    q = f"""SELECT cui_autoritate a, max(autoritate) an, count(*) n, sum(valoare) v, count(DISTINCT cui_furnizor) nf, min(publicat) d1, max(publicat) d2
            FROM da WHERE {BAZA} AND valoare>=1.1*{PRAG} GROUP BY 1 HAVING n>=2 ORDER BY v DESC LIMIT 1500"""
    for r in c.execute(q).fetchall():
        if alt_regim(r["an"]): continue
        add(c, "S15", 2 + int(r["n"] >= 5), r["an"], r["a"], f"{pl(r['n'], 'achiziție directă', 'achiziții directe')} peste prag, {r['v']:,.0f} lei în total, la {pl(r['nf'], 'furnizor', 'furnizori')}", r["v"],
            dict(achizitii=r["n"], furnizori=r["nf"], praguri=dict(produse_servicii=PRAG_PS, lucrari=PRAG_L), perioada=[r["d1"][:10], r["d2"][:10]],
                 cele_mai_mari=exemple(c, f"cui_autoritate=? AND {BAZA} AND valoare>=1.1*{PRAG}", (r["a"],), 6)))

def S16(c):
    """Un singur furnizor ia cel puțin 40% din valoarea achizițiilor directe ale unei autorități care cumpără direct mult și des."""
    q = f"""WITH p AS (SELECT cui_autoritate a, max(autoritate) an, cui_furnizor w, max(furnizor) wn, count(*) n, sum(valoare) v, min(publicat) d1, max(publicat) d2, count(DISTINCT substr(publicat,1,4)) ani
                       FROM da WHERE {BAZA} GROUP BY 1,3),
                 t AS (SELECT a, sum(v) tv, sum(n) tn, count(*) nf FROM p GROUP BY 1)
            SELECT p.*, t.tv, t.tn, t.nf FROM p JOIN t USING(a) WHERE t.tn>=40 AND t.tv>=1e6 AND p.n>=10 AND p.ani>=2 AND p.v>=0.4*t.tv ORDER BY p.v DESC LIMIT 1500"""
    for r in c.execute(q).fetchall():
        if alt_regim(r["an"]): continue
        add(c, "S16", 2 + int(r["v"] >= 0.6 * r["tv"]), r["an"], r["a"], f"{r['wn']}: {100*r['v']/r['tv']:.0f}% din achizițiile directe ale autorității ({r['n']} din {r['tn']}, {r['v']:,.0f} lei)", r["v"],
            dict(furnizor=r["wn"], cui_furnizor=r["w"], achizitii=r["n"], total_achizitii_directe=r["tn"], total_valoare=r["tv"], furnizori_in_total=r["nf"], perioada=[r["d1"][:10], r["d2"][:10]],
                 cele_mai_mari=exemple(c, "cui_autoritate=? AND cui_furnizor=?", (r["a"], r["w"]), 5)))

def S17(c):
    """Firma a făcut proiectarea sau studiul de fezabilitate prin achiziție directă și a câștigat apoi, la aceeași autoritate, un contract
    de lucrări de cel puțin un milion de lei. Cine scrie documentația cunoaște proiectul înaintea celorlalți ofertanți."""
    q = f"""WITH p AS (SELECT cui_autoritate a, max(autoritate) an, cui_furnizor w, max(furnizor) wn, count(*) nd, sum(valoare) vd, min(substr(publicat,1,10)) d1
                       FROM da WHERE {BAZA} AND cpv NOT LIKE '45%' AND (cpv_nume LIKE '%proiectare%' OR cpv_nume LIKE '%fezabilitate%') GROUP BY 1,3)
            SELECT p.*, count(*) nk, sum(k.valoare_parte) vk, min(k.data_contract) k1, max(k.data_contract) k2, sum(k.n_asociati=1) singur
            FROM p JOIN contracte k ON k.cui_autoritate=p.a AND k.cui_castigator=p.w
            WHERE k.cpv LIKE '45%' AND k.data_contract>p.d1 AND k.valoare_parte BETWEEN 1e6 AND 5e8 GROUP BY p.a, p.w ORDER BY vk DESC LIMIT 1500"""
    for r in c.execute(q).fetchall():
        if alt_regim(r["an"]): continue
        ks = [dict(data=k["data_contract"], valoare=k["valoare_parte"], obiect=(k["cpv_nume"] or "").replace(" (Rev.2)", ""), anunt=k["anunt_atribuire"], link=(f"https://e-licitatie.ro/pub/notices/ca-notices/view/{k['nid']}" if k["nid"] else None))
              for k in c.execute("""SELECT k.data_contract, k.valoare_parte, k.cpv_nume, k.anunt_atribuire, (SELECT max(ca_notice_id) FROM anunturi a WHERE a.notice_no=k.anunt_atribuire) nid
                                    FROM contracte k WHERE k.cui_autoritate=? AND k.cui_castigator=? AND k.cpv LIKE '45%' AND k.data_contract>? AND k.valoare_parte BETWEEN 1e6 AND 5e8 ORDER BY k.valoare_parte DESC LIMIT 4""", (r["a"], r["w"], r["d1"]))]
        # În asociere, proiectantul e de regulă membrul care face proiectarea într-un contract de proiectare și execuție: nivel 1.
        add(c, "S17", 1 if not r["singur"] else 2 + int(r["vk"] >= 1e7), r["an"], r["a"],
            f"{r['wn']}: {pl(r['nd'], 'achiziție directă', 'achiziții directe')} de proiectare ({r['vd']:,.0f} lei), apoi {pl(r['nk'], 'contract', 'contracte')} de lucrări{'' if r['singur'] else ' în asociere'}, partea firmei {r['vk']:,.0f} lei", r["vk"],
            dict(furnizor=r["wn"], cui_furnizor=r["w"], in_asociere=not r["singur"], proiectare=dict(achizitii=r["nd"], valoare=r["vd"], prima=r["d1"]), lucrari=dict(contracte=r["nk"], valoare=r["vk"], perioada=[r["k1"], r["k2"]]), contracte=ks,
                 achizitii_de_proiectare=exemple(c, "cui_autoritate=? AND cui_furnizor=? AND cpv NOT LIKE '45%' AND (cpv_nume LIKE '%proiectare%' OR cpv_nume LIKE '%fezabilitate%')", (r["a"], r["w"]), 4)))

def S18(c):
    """Aceeași autoritate plătește direct aceluiași furnizor exact aceeași sumă în cel puțin șase luni dintr-un an, iar totalul trece de prag.
    Arată a contract cu durată, care trebuia estimat pe tot anul și atribuit prin procedură."""
    q = f"""SELECT cui_autoritate a, max(autoritate) an, cui_furnizor w, max(furnizor) wn, substr(publicat,1,4) y, round(valoare) vl, max(cpv_nume) cn, max({PRAG}) prag,
                   count(*) n, count(DISTINCT substr(publicat,1,7)) luni, sum(valoare) v
            FROM da WHERE {BAZA} AND valoare>=5000 GROUP BY 1,3,5,6 HAVING luni>=6 AND v>=prag ORDER BY v DESC LIMIT 800"""
    for r in c.execute(q).fetchall():
        if alt_regim(r["an"]): continue
        add(c, "S18", 2 + int(r["luni"] >= 10), r["an"], r["a"], f"{r['vl']:,.0f} lei plătiți direct către {r['wn']} în {r['luni']} luni din {r['y']} ({r['v']:,.0f} lei în total)", r["v"],
            dict(furnizor=r["wn"], cui_furnizor=r["w"], an=int(r["y"]), suma=r["vl"], luni=r["luni"], achizitii=r["n"], prag=r["prag"], obiect=(r["cn"] or "").replace(" (Rev.2)", ""),
                 exemple=exemple(c, "cui_autoritate=? AND cui_furnizor=? AND round(valoare)=? AND substr(publicat,1,4)=?", (r["a"], r["w"], r["vl"], r["y"]), 3)))

def S19(c):
    """Achiziții directe făcute după data la care ANAF a declarat firma inactivă sau după radierea ei."""
    q = f"""SELECT d.cui_autoritate a, max(d.autoritate) an, d.cui_furnizor w, max(coalesce(f.denumire, d.furnizor)) wn, count(*) n, sum(d.valoare) v, min(substr(d.publicat,1,10)) d1, max(substr(d.publicat,1,10)) d2,
                   max(f.data_inactivare) di, max(f.radiat) dr
            FROM da d JOIN firme f ON f.cui=d.cui_furnizor
            WHERE d.publicat>='{DIN}' AND d.valoare BETWEEN 1 AND 5e6
              AND ((f.inactiv=1 AND f.data_inactivare IS NOT NULL AND f.data_inactivare!='' AND substr(d.publicat,1,10)>f.data_inactivare) OR (f.radiat IS NOT NULL AND f.radiat!='' AND substr(d.publicat,1,10)>f.radiat))
            GROUP BY 1,3 HAVING v>=20000 ORDER BY v DESC LIMIT 500"""
    for r in c.execute(q).fetchall():
        de_la = r["dr"] or r["di"]
        add(c, "S19", 2 + int(r["v"] >= 200000), r["an"], r["a"], f"{pl(r['n'], 'achiziție directă', 'achiziții directe')} ({r['v']:,.0f} lei) de la {r['wn']}, {'radiată' if r['dr'] else 'inactivă fiscal'} din {de_la}", r["v"],
            dict(furnizor=r["wn"], cui_furnizor=r["w"], achizitii=r["n"], stare="radiată" if r["dr"] else "inactivă fiscal", de_la=de_la, perioada=[r["d1"], r["d2"]],
                 cele_mai_mari=exemple(c, "cui_autoritate=? AND cui_furnizor=? AND substr(publicat,1,10)>?", (r["a"], r["w"], de_la), 4)))

def S20(c):
    """Firmă înființată cu cel mult șase luni înainte de prima ei achiziție directă, care adună cel puțin un milion de lei în primul an,
    de la cel mult trei autorități. Multe autorități ar însemna un comerciant obișnuit, nu o firmă făcută pentru un client."""
    q = f"""WITH p AS (SELECT d.cui_furnizor w, min(substr(d.publicat,1,10)) p1 FROM da d WHERE {BAZA.replace('publicat', 'd.publicat').replace('valoare', 'd.valoare').replace('cui_furnizor', 'd.cui_furnizor').replace('cpv', 'd.cpv')} GROUP BY 1)
            SELECT p.w, max(coalesce(f.denumire, d.furnizor)) wn, f.data_inregistrare di, p.p1, count(*) n, sum(d.valoare) v, count(DISTINCT d.cui_autoritate) na, max(d.autoritate) an, max(d.cui_autoritate) a, f.judet
            FROM p JOIN firme f ON f.cui=p.w JOIN da d ON d.cui_furnizor=p.w
            WHERE f.data_inregistrare>='2022-07-01' AND julianday(p.p1)-julianday(f.data_inregistrare) BETWEEN 0 AND 183
              AND d.valoare BETWEEN 1 AND 5e6 AND substr(d.publicat,1,10)<=date(p.p1, '+365 days')
            GROUP BY p.w HAVING v>=1e6 AND na<=3 ORDER BY v DESC LIMIT 400"""
    for r in c.execute(q).fetchall():
        luni = round((__import__("datetime").date.fromisoformat(r["p1"]) - __import__("datetime").date.fromisoformat(r["di"])).days / 30.4)
        add(c, "S20", 2 + int(r["na"] == 1), r["wn"], r["w"], f"Înființată în {r['di']}, prima achiziție directă {'în aceeași lună' if luni == 0 else 'după o lună' if luni == 1 else f'după {luni} luni'}; {r['v']:,.0f} lei în primul an de la {r['na']} {'autoritate' if r['na'] == 1 else 'autorități'}", r["v"],
            dict(infiintata=r["di"], prima_achizitie=r["p1"], achizitii=r["n"], autoritati=r["na"], judet=r["judet"], autoritate_principala=r["an"], cui_autoritate=r["a"],
                 cele_mai_mari=exemple(c, "cui_furnizor=? AND substr(publicat,1,10)<=date(?, '+365 days')", (r["w"], r["p1"]), 4)))

FNS_DA = [("S14", S14), ("S15", S15), ("S16", S16), ("S17", S17), ("S18", S18), ("S19", S19), ("S20", S20)]
