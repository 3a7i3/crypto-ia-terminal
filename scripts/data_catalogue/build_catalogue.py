"""DATA-03: build docs/catalogue/CAT_DATA_CATALOGUE.json from the reviewed R2 catalogue CSV.

Usage: python3 -I build_catalogue.py <CAT_DATA_01_CATALOGUE_R2.csv> <out.json>

The CSV stays outside the repository (it holds VPS paths, owners and rights).
Only the columns needed by the Stockage view are kept. The status details,
the off-VPS copy column and the profile P column are reviewed values written
here, not inferred. Reads the CSV, writes one file, touches nothing else.
"""
import csv
import hashlib
import json
import re
import sys

src, out = sys.argv[1], sys.argv[2]
with open(src, 'rb') as handle:
    raw = handle.read()
with open(src, encoding='utf-8', newline='') as handle:
    rows = list(csv.DictReader(handle))
NONE_OBS = {"D01","D02","D03","D05","D10","D13","D21"}
OUTSIDE = {"D25": "OUTSIDE_VPS"}
P = {"D01":("INCLUDED","Reconstitué depuis l’archive reçue D03 si son manifeste correspond ; sinon exporté tel quel."),
     "D02":("INCLUDED","Même règle que D01."),
     "D03":("INCLUDED","Les deux compléments .gpg sont copiés tels quels ; leur clé reste à retrouver."),
     "D04":("INCLUDED","Avec son empreinte sha256."),
     "D05":("INCLUDED",None),
     "D10":("PENDING_DECISION","Lecture limitée à décider, ou exclusion de ce premier export."),
     "D13":("PENDING_DECISION","Copie inerte seulement, jamais rechargée comme état actif."),
     "D21":("INCLUDED","Partie locale, sans fichiers d’environnement."),
     "D25":("NOT_IN_P","Déjà présent hors du VPS ; ne bloque pas P.")}
DETAIL = {"D02":"Taille mesurée le 3 déc. (12,7 Go) ; contenu non classé.",
          "D06":"Contenu illisible pour le compte d’audit ; tailles connues par D08.",
          "D10":"Fichiers bruts illisibles pour le compte d’audit ; résumés lisibles par l’API d’historique des invocations.",
          "D13":"Contenu illisible pour le compte d’audit.",
          "D17":"Contenu non lu.",
          "D18":"Taille mesurée le 3 déc. ; correspondance avec main non établie.",
          "D22":"Contenu volontairement non lu.",
          "D23":"Métadonnées seulement.",
          "D24":"Hors périmètre."}
def temporal(v):
    if v.startswith("HISTORICAL"):
        return "HISTORICAL"
    if v.startswith("LIVE (métadonnées) sur"):
        return "MIXED"
    if v.startswith("LIVE"):
        return "LIVE"
    if v.startswith("SYNTHETIC"):
        return "MIXED"
    if v == "n/a":
        return "NOT_APPLICABLE"
    return "UNKNOWN"
def evidence(v):
    head = v.split()[0]
    return head if head in "VRHU" and len(head) == 1 else "U"
def clean(v):
    v = v.strip()
    return v if v and v not in ("n/a",) else None
def stamp(v):
    m = re.match(r"^(\d{4}-\d{2}-\d{2})(?:T(\d{2}:\d{2})(?::(\d{2}))?Z)?$", v)
    if not m:
        return None
    return f"{m[1]}T{m[2] or '00:00'}:{m[3] or '00'}Z"
entries = []
for r in rows:
    i = r["id"]
    detail = DETAIL.get(i) or clean(r["statut_detail"])
    pp = P.get(i, ("EXCLUDED", None))
    entries.append({
        "id": i, "label": r["description"].strip(),
        "temporal_nature": temporal(r["nature_temporelle"]),
        "catalogue_status": r["statut_catalogue"], "status_detail": detail,
        "last_production": clean(r["derniere_production_utc"]) if r["derniere_production_utc"] != "U" else None,
        "observed_at": r["releve_utc"],
        "quality": {"controls": clean(r["controles_qualite"]) if r["controles_qualite"] != "U" else None,
                    "result": clean(r["resultat_qualite"]) if r["resultat_qualite"] != "U" else None},
        "retention": {"category": r["categorie_conservation_s4"], "approved": None},
        "recovery": {"criticality": r["reprise"], "restore_level": r["niveau_restauration_s5"],
                     "export_required": r["export_requis"], "method": clean(r["methode_restauration"])},
        "off_vps_copy": "NONE_OBSERVED" if i in NONE_OBS else OUTSIDE.get(i, "UNKNOWN"),
        "profile_p": {"status": pp[0], "note": pp[1]},
        "evidence": evidence(r["nature_preuve"]), "evidence_detail": r["nature_preuve"],
    })
doc = {"schema_version": "1.0.0", "product": "DataCatalogue", "authority": "DATA_GOVERNANCE_REVIEW",
       "mode": "READ_ONLY", "revision": "R2",
       "source": {"name": "CAT_DATA_01_CATALOGUE_R2.csv", "sha256": hashlib.sha256(raw).hexdigest()},
       "catalogue_observed_at_utc": stamp(max(r["releve_utc"] for r in rows)),
       "decision_status": "PENDING_OPERATOR_ARBITRATION",
       "entries": entries}
with open(out, "w", encoding="utf-8") as handle:
    json.dump(doc, handle, ensure_ascii=False, indent=1)
    handle.write("\n")
