# VM `agents` — unités des agents d'observation

Décisions opérateur 2026-12-04 (AGENTS-MOVE-01) : les agents tournent sur la VM `agents`
(10.128.0.3) ; la VM opérateur (10.128.0.2) garde collecteurs, API, web et stockage marché.
La VM agents n'écrit jamais sur l'opérateur : l'opérateur rapatrie les rapports en GET
(`cat-agents-report-export`, port 18950, réservé à 10.128.0.2).

| Agent | Déclenchement | Lit |
|---|---|---|
| Market Observer | toutes les 10 min (`*:3/10`) | API opérateur et scanner via relais GET-only (`127.0.0.1:8090/18906` → `10.128.0.2:18090/28906`) |
| DPA | à chaque nouveau commit sur main (vérifié toutes les 2 min) + 03:30 UTC | copie de main (`/srv/cat-agents/upstream`) |
| Repository Cartographer | à chaque nouveau commit sur main + 03:00 UTC | copie de main |
| Expert Agent (MOC-EXPERT-01) | toutes les 2 min (`*:0/2:30`) : un avis par **nouveau cycle** des trois agents | leurs enveloppes scellées, en lecture seule, **sans réseau** |

Les `runner-id` restent `obs-*-ro-01` : l'API de l'opérateur les vérifie.
Installation / mise à jour : `sudo bash deploy/agents_vm/install.sh <SHA de main>`.
Retour arrière : relancer avec l'ancien SHA (les checkouts précédents sont conservés).

Expert Agent : règles déterministes E1–E6 (profil `.github/agents/expert-agent.agent.md`), avis
`RAS / À surveiller / Anomalie / Indéterminé`, un dossier d'avis par agent revu, rétention 20.
Côté opérateur, `operator/install-expert-operateur.sh` ajoute `expert-agent` au rapatriement
(`cat-agents-pull`) ; l'API lit `GET /api/operator/v1/agent-invocations/<agent>/expert-reviews`.
Un avis n'active rien.
