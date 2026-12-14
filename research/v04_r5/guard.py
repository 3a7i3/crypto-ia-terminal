"""Arrêt de protection attribué (#690 §3 : « budgets explicites et arrêt de protection conservé,
aucun redémarrage automatique de l'essai »).

La règle R5 observée (#690) arrêtait l'essai après huit contrôles successifs de loadavg > 3,0. Cette règle
protège l'hôte, mais son motif ne dit pas QUI consommait : l'arrêt du 14/12 reste « origine non attribuée ».
Ce module garde l'arrêt et ajoute la cause de chaque contrôle :

- PRODUCTION_DEGRADED     un lien de production n'est pas OK            → arrêt immédiat
- CANDIDATE_UNMEASURED    la consommation du candidat est inconnue       → compte comme dépassement
- CANDIDATE_OVER_BUDGET   le candidat dépasse son budget de cœurs        → compte comme dépassement
- HOST_PRESSURE           l'hôte dépasse son budget, candidat dans le sien → compte comme dépassement,
                          avec le plus gros consommateur mesuré nommé
- HOST_UNKNOWN            nombre de cœurs ou charge illisible            → compte comme dépassement
- OK

Après `consecutive` dépassements successifs : STOP_CANDIDATE. Il n'existe pas d'action RESTART.
Les seuils sont des paramètres de l'essai, à figer AVANT l'essai ; aucune valeur ici n'est calibrée.
"""
from __future__ import annotations

from dataclasses import dataclass

REASONS = ("OK", "PRODUCTION_DEGRADED", "CANDIDATE_UNMEASURED", "CANDIDATE_OVER_BUDGET",
           "HOST_PRESSURE", "HOST_UNKNOWN")


@dataclass(frozen=True)
class Budget:
    candidate_label: str
    candidate_max_cores: float
    host_max_load_per_core: float
    consecutive: int = 8

    def __post_init__(self):
        if not (self.candidate_max_cores > 0 and self.host_max_load_per_core > 0 and self.consecutive >= 1):
            raise ValueError("budget must be positive")


def classify(row: dict, budget: Budget) -> dict:
    if row.get("production_ok") is False:
        return {"reason": "PRODUCTION_DEGRADED", "top_consumer": None}
    cores = row.get("cpu_count") or 0
    load = row.get("load1")
    labels = dict(row.get("labels_cores") or {})
    consumers = {k: v for k, v in labels.items() if v is not None}
    if row.get("other_cores") is not None:
        consumers["other"] = row["other_cores"]
    top = max(consumers, key=consumers.get) if consumers else None
    candidate = labels.get(budget.candidate_label)
    if candidate is None:
        return {"reason": "CANDIDATE_UNMEASURED", "top_consumer": top}
    if candidate > budget.candidate_max_cores:
        return {"reason": "CANDIDATE_OVER_BUDGET", "top_consumer": top}
    if cores <= 0 or load is None:
        return {"reason": "HOST_UNKNOWN", "top_consumer": top}
    if load / cores > budget.host_max_load_per_core:
        return {"reason": "HOST_PRESSURE", "top_consumer": top}
    return {"reason": "OK", "top_consumer": top}


def evaluate(rows: list[dict], budget: Budget) -> dict:
    """Rejoue les contrôles dans l'ordre ; renvoie chaque verdict et le premier arrêt éventuel."""
    checks, streak = [], 0
    for index, row in enumerate(rows):
        verdict = classify(row, budget)
        immediate = verdict["reason"] == "PRODUCTION_DEGRADED"
        streak = 0 if verdict["reason"] == "OK" else streak + 1
        checks.append({"index": index, "observed_ms": row.get("observed_ms"), **verdict, "streak": streak})
        if immediate or streak >= budget.consecutive:
            window = checks[-(1 if immediate else budget.consecutive):]
            reasons = sorted({c["reason"] for c in window})
            tops = sorted({c["top_consumer"] for c in window if c["top_consumer"]})
            return {"action": "STOP_CANDIDATE", "stopped_at_index": index, "checks": checks,
                    "stop_reasons": reasons, "stop_top_consumers": tops,
                    # attribué = chaque contrôle de la fenêtre a une cause mesurée et un consommateur nommé
                    "attributed": immediate or all(
                        c["top_consumer"] is not None and c["reason"] not in ("CANDIDATE_UNMEASURED", "HOST_UNKNOWN")
                        for c in window)}
    return {"action": "CONTINUE", "stopped_at_index": None, "checks": checks,
            "stop_reasons": [], "stop_top_consumers": [], "attributed": None}


def legacy_r5_rule(rows: list[dict], threshold: float = 3.0, consecutive: int = 8) -> int | None:
    """Règle R5 telle que décrite dans #690 : loadavg brut > seuil sur `consecutive` contrôles successifs.
    Renvoie l'indice d'arrêt ou None. Ne nomme aucune cause."""
    streak = 0
    for index, row in enumerate(rows):
        streak = streak + 1 if (row.get("load1") or 0) > threshold else 0
        if streak >= consecutive:
            return index
    return None
