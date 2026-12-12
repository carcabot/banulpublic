"""Semnal din lista aleșilor locali (tabelele `alesi` și `alesi_autoritati`, din ingest/alesi.py). Chemat din detect/semnale.py.

S22 caută furnizori ai unei primării sau ai unui consiliu județean care poartă numele complet al unui ales al aceleiași
autorități. Un nume identic nu dovedește că este aceeași persoană și nu spune nimic despre rudenie. Semnalul arată doar unde
merită verificată declarația de interese a alesului (Legea 161/2003, art. 90) și, dacă e cazul, registrul comerțului."""
import json, re, unicodedata

DIN = "2023-01-01"
TIPURI_ALESI = {"S22": ("Furnizor cu același nume ca un ales local al autorității", "Nume identic, de verificat în declarația de interese (E2)")}
# Furnizorul este o persoană (PFA, întreprindere individuală, cabinet) sau un nume fără formă de societate. Se caută pe numele fără diacritice.
SOCIETATE = re.compile(r"\b(srl|s r l|sa|s a|snc|scs|sca|srl d|cooperativ\w*|asociatia|fundatia)\b")
def persoana(nume): return not SOCIETATE.search(fold(nume))
# cuvinte care apar în numele firmelor și nu sunt nume de persoană
ZGOMOT = {"srl", "sa", "sc", "pfa", "ii", "si", "de", "cabinet", "individual", "intreprindere", "individuala", "persoana", "fizica", "autorizata", "com", "impex", "prod", "serv", "construct", "trans", "birou", "expert", "medical"}

def fold(s): return re.sub(r"[^a-z0-9]+", " ", unicodedata.normalize("NFKD", str(s or "").lower()).encode("ascii", "ignore").decode()).strip()

def add(c, tip, scor, entitate, cui, titlu, valoare, det):
    c.execute("INSERT INTO semnale(tip,scor,entitate,cui,titlu,valoare,detalii) VALUES(?,?,?,?,?,?,?)", (tip, scor, entitate, cui, titlu, valoare, json.dumps(det, ensure_ascii=False)))

def S22(c):
    if not c.execute("SELECT 1 FROM sqlite_master WHERE name='alesi_autoritati'").fetchone(): return
    alesi = {}
    for r in c.execute("SELECT a.cui, l.functie, l.nume, l.partid FROM alesi_autoritati a JOIN alesi l ON l.judet_k=a.judet_k AND l.uat_k=a.uat_k"):
        cuv = [x for x in fold(r["nume"]).split() if len(x) >= 3]
        if len(cuv) >= 2: alesi.setdefault(r["cui"], []).append((frozenset(cuv), r["functie"], r["nume"], r["partid"]))
    surse = [("da", "cui_furnizor", "furnizor", "valoare", "publicat", "valoare BETWEEN 1 AND 5e6", "achiziție directă", "achiziții directe")]
    if c.execute("SELECT 1 FROM sqlite_master WHERE name='contracte'").fetchone():
        surse.append(("contracte", "cui_castigator", "castigator", "valoare_parte", "data_contract", "valoare_parte BETWEEN 1 AND 5e8", "contract", "contracte"))
    gasit = {}
    for t, ccui, cnume, cval, cdata, filtru, unu, multe in surse:
        q = f"SELECT cui_autoritate a, max(autoritate) an, {ccui} w, max({cnume}) wn, count(*) n, sum({cval}) v, min(substr({cdata},1,10)) d1, max(substr({cdata},1,10)) d2 FROM {t} WHERE {cdata}>='{DIN}' AND {filtru} AND {ccui} IS NOT NULL GROUP BY 1,3"
        for r in c.execute(q):
            if r["a"] not in alesi: continue
            cuv = set(fold(r["wn"]).split()) - ZGOMOT
            for nume_set, functie, nume, partid in alesi[r["a"]]:
                if nume_set <= cuv:
                    g = gasit.setdefault((r["a"], r["w"], nume), dict(an=r["an"], wn=r["wn"], functie=functie, partid=partid, v=0, parti=[], pers=persoana(r["wn"]), d1=r["d1"], d2=r["d2"]))
                    g["v"] += r["v"] or 0; g["parti"].append((r["n"], unu, multe, r["v"] or 0)); g["d1"] = min(g["d1"], r["d1"]); g["d2"] = max(g["d2"], r["d2"])
    for (a, w, nume), g in sorted(gasit.items(), key=lambda kv: -kv[1]["v"]):
        if g["v"] < 5000: continue
        ce = " și ".join(f"{n} {unu if n == 1 else multe}" for n, unu, multe, _ in g["parti"])
        add(c, "S22", 2 if g["pers"] and g["v"] >= 20000 else 1, g["an"], a, f"Furnizorul {g['wn']} poartă numele unui {g['functie']} ales în 2024, {nume.title()}; {ce}, {g['v']:,.0f} lei", g["v"],
            dict(furnizor=g["wn"], cui_furnizor=w, ales=nume.title(), functie=g["functie"], partid=g["partid"], perioada=[g["d1"], g["d2"]], furnizor_persoana=g["pers"],
                 de_verificat="Numele identic nu dovedește că este aceeași persoană. Se verifică în declarația de interese a alesului și la registrul comerțului.",
                 sursa_alesi="candidaturi BEC și rezultate AEP, alegerile locale din 9 iunie 2024"))

FNS_ALESI = [("S22", S22)]
