#!/usr/bin/env python3
"""Aleșii locali din 9 iunie 2024: primari, consilieri locali, președinți de consiliu județean și consilieri județeni → tabelul `alesi`.
   alesi.py [--fara-descarcare]

Nu există o listă oficială cu persoanele alese. Lista se reconstituie din două surse publice:
  1. candidaturile, de la Biroul Electoral Central (un fișier XLSX cu nume, partid, funcție, poziție pe listă);
  2. rezultatele, de la Autoritatea Electorală Permanentă: voturile pentru primar și mandatele pe partid. Adresa oficială
     (prezenta.roaep.ro/locale09062024) nu mai răspunde, așa că se folosește copia publică făcută de Code for Romania.
Consilierii unui partid sunt primii N de pe lista lui, unde N este numărul de mandate câștigate. Primarul ales este scos din
lista de consilieri a partidului său. Lista arată deci cine avea dreptul la mandat în ziua numărătorii: nu cuprinde demisii,
validări în instanță, supleanți, schimbări de partid, alegerile repetate sau viceprimarii (pe care îi alege consiliul).
Fișierele stau în data/alesi/. Tabelul `alesi_autoritati` leagă fiecare localitate de CUI-ul autorității ei contractante."""
import argparse, json, os, re, sys, time, unicodedata, urllib.request
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from common import db, log, ROOT

DIR = os.path.join(ROOT, "data", "alesi")
BEC = "https://locale2024.bec.ro/wp-content/uploads/2024/06/Candidaturi_locale_2024.xlsx"
AEP = "https://raw.githubusercontent.com/code4romania/romanian-elections-data/main/json/locale09062024/sicpv/pv/pv_{cod}_final.json"
JUDETE = "ab ar ag bc bh bn bt bv br bz cs cl cj ct cv db dj gl gr gj hr hd il is if mm mh ms nt ot ph sm sj sb sv tr tm tl vs vl vn b".split()
SURSA = "candidaturi BEC și rezultate AEP, alegerile locale din 9 iunie 2024"

def fold(s): return re.sub(r"[^a-z0-9]+", " ", unicodedata.normalize("NFKD", str(s or "").lower()).encode("ascii", "ignore").decode()).strip()
PREFIX = re.compile(r"^(?:(?:unitatea administrativ teritoriala|uat|u a t|primaria|consiliul local(?: al)?|municipiul|municipiului|mun|orasul|orasului|oras|ors|comuna|comunei|com|judetul|judetului|consiliul judetean|sectorul|sector)\s+)+")
def cheie_uat(nume):
    """Numele unei localități fără felul ei și fără diacritice: „ORAŞ BUMBEŞTI-JIU” și „Orasul Bumbesti-Jiu (Primaria ...)” dau aceeași cheie."""
    n = fold(re.sub(r"\(.*?\)", " ", str(nume or "")))
    n = re.sub(r"\s+(?:judetul|jud)\s+\w+(?:\s\w+)?$", "", n)
    return PREFIX.sub("", n).strip()

ORGANIZATIE = re.compile(r"\b(partid\w*|alianta|uniunea|forumul|asociatia|federatia|blocul|miscarea|liga|comunitatea|organizatia|romania|romanilor|democrat\w*|liberal\w*)\b")

def ia(url, dest):
    if os.path.exists(dest) and os.path.getsize(dest) > 1000: return True
    try:
        urllib.request.urlretrieve(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}).full_url, dest + ".part"); os.replace(dest + ".part", dest); return True
    except Exception as e:
        log("  EROARE la descărcare", os.path.basename(dest), repr(e)[:140]); return False

def candidaturi(path):
    """{(județ, localitate, partid sau nume independent, funcție): [nume complet în ordinea listei]}"""
    import openpyxl
    wb = openpyxl.load_workbook(path, read_only=True); out = {}; n = 0
    for ws in wb.worksheets:
        for r in ws.iter_rows(values_only=True):
            if not r or len(r) < 11 or not str(r[0] or "").strip().isdigit(): continue
            jud, uat, partid, nume, prenume, functie, poz = r[1], r[3], r[4], r[7], r[8], str(r[9] or "").upper(), r[10]
            f = "P" if functie.startswith("PRIMAR") else "CL" if functie.startswith("CONSILIERI LOCALI") or functie.startswith("CONSILIU GENERAL") else "PCJ" if functie.startswith("PRESEDINTE") or functie.startswith("PREŞEDINTE") else "CJ" if functie.startswith("CONSILIU JUD") else None
            if not f: continue
            try: p = int(poz)
            except (TypeError, ValueError): p = 999
            out.setdefault((fold(jud), cheie_uat(uat) if f in ("P", "CL") else "", fold(partid), f), []).append((p, f"{str(nume or '').strip()} {str(prenume or '').strip()}".strip())); n += 1
    wb.close()
    return {k: [x for _, x in sorted(v)] for k, v in out.items()}, n

def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0]); ap.add_argument("--fara-descarcare", action="store_true"); a = ap.parse_args()
    os.makedirs(DIR, exist_ok=True); c = db()
    xlsx = os.path.join(DIR, "Candidaturi_locale_2024.xlsx")
    if not a.fara_descarcare:
        log(f"aleși locali: descarc candidaturile BEC și rezultatele AEP pentru {len(JUDETE)} circumscripții (fișierele existente sunt sărite)")
        ia(BEC, xlsx)
        for i, cod in enumerate(JUDETE, 1):
            ia(AEP.format(cod=cod), os.path.join(DIR, f"pv_{cod}_final.json"))
            if i % 10 == 0: log(f"  rezultate: {i}/{len(JUDETE)}")
    if not os.path.exists(xlsx): log("lipsește fișierul de candidaturi; nu am ce încărca"); sys.exit(2)
    cand, nc = candidaturi(xlsx); log(f"candidaturi citite: {nc:,} în {len(cand):,} liste")
    c.executescript("""DROP TABLE IF EXISTS alesi;
        CREATE TABLE alesi(judet_k TEXT, uat_k TEXT, judet TEXT, uat TEXT, siruta TEXT, functie TEXT, nume TEXT, partid TEXT, ord INTEGER, sursa TEXT);""")
    st = dict(primari=0, consilieri=0, pcj=0, cj=0, liste_negasite=0, mandate_fara_nume=0)
    def pune(jk, uk, jud, uat, sir, functie, nume, partid, o): c.execute("INSERT INTO alesi VALUES(?,?,?,?,?,?,?,?,?,?)", (jk, uk, jud, uat, sir, functie, nume, partid, o, SURSA))
    def mandate(v): return sum(int(v.get(k) or 0) for k in ("mandates1", "mandates2"))
    for cod in JUDETE:
        p = os.path.join(DIR, f"pv_{cod}_final.json")
        if not os.path.exists(p): continue
        try: sc = json.load(open(p, encoding="utf-8"))["stages"]["FINAL"]["scopes"]
        except Exception as e: log("EROARE", os.path.basename(p), repr(e)[:160]); continue
        uat_c = sc.get("UAT", {}).get("categories", {}); cnty_c = sc.get("CNTY", {}).get("categories", {})
        primar = {}
        for r in (uat_c.get("P", {}).get("table") or {}).values():
            vs = [v for v in r.get("votes") or [] if v.get("candidate")]
            if not vs: continue
            w = max(vs, key=lambda v: int(v.get("votes") or 0)); jud = (r.get("county_name") or "").strip(); jk, uk = fold(jud), cheie_uat(r.get("uat_name"))
            primar[uk] = fold(w["candidate"]); pune(jk, uk, jud, r.get("uat_name"), r.get("uat_siruta"), "primar", w["candidate"].strip(), (w.get("party") or "independent").strip(), 0); st["primari"] += 1
        for r in (uat_c.get("CL", {}).get("table") or {}).values():
            jud = (r.get("county_name") or "").strip(); jk, uk = fold(jud), cheie_uat(r.get("uat_name")); o = 0
            for v in r.get("votes") or []:
                n = mandate(v)
                if not n: continue
                partid = (v.get("candidate") or "").strip(); lista = cand.get((jk, uk, fold(partid), "CL"))
                if lista is None and n == 1 and not ORGANIZATIE.search(fold(partid)):  # candidat independent: în rezultate apare cu numele lui
                    o += 1; pune(jk, uk, jud, r.get("uat_name"), r.get("uat_siruta"), "consilier local", partid, "independent", o); st["consilieri"] += 1; continue
                if lista is None: st["liste_negasite"] += 1; st["mandate_fara_nume"] += n; continue
                lista = [x for x in lista if fold(x) != primar.get(uk)][:n]  # primarul ales nu ocupă și un loc de consilier
                st["mandate_fara_nume"] += n - len(lista)
                for nume in lista: o += 1; pune(jk, uk, jud, r.get("uat_name"), r.get("uat_siruta"), "consilier local", nume, partid, o); st["consilieri"] += 1
        pres = None
        for r in (cnty_c.get("PCJ", {}).get("table") or {}).values():
            vs = [v for v in r.get("votes") or [] if v.get("candidate")]
            if not vs: continue
            w = max(vs, key=lambda v: int(v.get("votes") or 0)); jud = (r.get("county_name") or "").strip(); pres = fold(w["candidate"])
            pune(fold(jud), "", jud, None, None, "președinte al consiliului județean", w["candidate"].strip(), (w.get("party") or "independent").strip(), 0); st["pcj"] += 1
        for r in (cnty_c.get("CJ", {}).get("table") or {}).values():
            jud = (r.get("county_name") or "").strip(); jk = fold(jud); o = 0
            for v in r.get("votes") or []:
                n = mandate(v)
                if not n: continue
                partid = (v.get("candidate") or "").strip(); lista = cand.get((jk, "", fold(partid), "CJ"))
                if lista is None: st["liste_negasite"] += 1; st["mandate_fara_nume"] += n; continue
                lista = [x for x in lista if fold(x) != pres][:n]
                st["mandate_fara_nume"] += n - len(lista)
                for nume in lista: o += 1; pune(jk, "", jud, None, None, "consilier județean", nume, partid, o); st["cj"] += 1
    c.execute("CREATE INDEX IF NOT EXISTS ix_al ON alesi(judet_k, uat_k)"); c.commit()
    log("aleși:", st)

    # Legătura localitate → autoritatea ei contractantă (primăria, respectiv consiliul județean), după județul din ANAF și numele fără prefix.
    c.executescript("DROP TABLE IF EXISTS alesi_autoritati; CREATE TABLE alesi_autoritati(cui TEXT, judet_k TEXT, uat_k TEXT);")
    aut = {}
    for t, col in (("contracte", "data_contract"), ("da", "publicat")):
        if not c.execute("SELECT 1 FROM sqlite_master WHERE name=?", (t,)).fetchone(): continue
        for r in c.execute(f"SELECT cui_autoritate, max(autoritate) FROM {t} WHERE {col}>='2023-01-01' GROUP BY 1"): aut.setdefault(r[0], r[1])
    jud_anaf = {r[0]: r[1] for r in c.execute("SELECT cui, judet FROM firme WHERE judet IS NOT NULL")}
    uats = {(r[0], r[1]) for r in c.execute("SELECT DISTINCT judet_k, uat_k FROM alesi")}
    LOCAL = re.compile(r"^(?:uat |u a t |unitatea administrativ teritoriala |primaria |consiliul local )?(?:al )?(?:municipiul|municipiului|mun|orasul|orasului|oras|comuna|comunei|com|sectorul|sector)\b")
    n = 0
    for cui_a, nume in aut.items():
        jk = fold(re.sub(r"(?i)^municipiul\s+", "", jud_anaf.get(cui_a) or "")); f = fold(re.sub(r"\(.*?\)", " ", nume or ""))
        if not jk: continue
        if re.search(r"^(?:judetul|consiliul judetean|uat judetul|unitatea administrativ teritoriala judetul)\b", f) and (jk, "") in uats:
            c.execute("INSERT INTO alesi_autoritati VALUES(?,?,?)", (cui_a, jk, "")); n += 1
        elif LOCAL.search(f) and (jk, cheie_uat(nume)) in uats and cheie_uat(nume):
            c.execute("INSERT INTO alesi_autoritati VALUES(?,?,?)", (cui_a, jk, cheie_uat(nume))); n += 1
    c.execute("CREATE INDEX IF NOT EXISTS ix_aa ON alesi_autoritati(cui)"); c.commit()
    loc = c.execute("SELECT count(DISTINCT judet_k || '|' || uat_k) FROM alesi WHERE uat_k!=''").fetchone()[0]
    leg = c.execute("SELECT count(DISTINCT judet_k || '|' || uat_k) FROM alesi_autoritati WHERE uat_k!=''").fetchone()[0]
    log(f"autorități legate de o localitate sau de un județ: {n:,}; localități cu aleși: {loc:,}, dintre care legate de o autoritate: {leg:,}")

if __name__ == "__main__":
    main()
