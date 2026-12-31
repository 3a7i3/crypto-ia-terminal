# RADAR-OPT-01 : contrat scientifique

Référence : R0 = 0e8a490a. Une version optimisée est acceptable seulement si, pour les mêmes réponses des exchanges, la même heure et le même état
de départ, elle est **indiscernable** de R0.

## 1. Ce qui ne change pas

Instruments, exchanges, périodes, bougies, valeurs, unités, arrondis, règle de clôture (fin de période plus 15 s), traitement des trous,
classement, refus, appels réseau, code de sortie, résumé affiché, et tous les fichiers publiés **octet pour octet**.
Les fichiers internes ajoutés (index) sont listés à part et ne sont lus par aucun autre service.

## 2. Dépendances à invalider

| Donnée changée | Sorties à refaire |
|---|---|
| Minute M | ligne M ; sa bougie de 5 min ; son quart d'heure ; l'heure de ce quart d'heure |
| Minute du même instant la veille, ou dernière minute | variation sur 24 h |
| Quart d'heure natif | sa ligne ; son heure ; contrôle contre les minutes |
| Trou apparu ou comblé | les mêmes sorties que la minute, qui disparaissent ou reviennent |
| Heure de lecture | état « close » ; première ligne gardée de chaque durée ; bord ancien de la couverture des minutes ; retrait de l'heure en cours si son quart d'heure en cours est troué |
| Exchange ou contrat de référence | tout |
| Heure qui recule, code des bougies ou format changé, empreinte fausse | tout |

## 3. Contrôles

Aucun contrôle n'est retiré. Un contrôle peut être **repris** d'une passe précédente à trois conditions réunies :

1. les octets contrôlés sont prouvés identiques (SHA-256 du fichier entier) ;
2. le résultat ne peut pas changer quand l'heure avance ;
3. l'heure de lecture n'a pas reculé.

| Contrôle de R0 | Reprise possible | Pourquoi |
|---|---|---|
| forme de la ligne, textes, plus haut et plus bas | oui, ligne inchangée | dépend de la ligne seule |
| ordre et alignement | oui entre deux lignes anciennes ; **refait** à la jonction | dépend de la ligne d'avant |
| heure de la ligne avant l'heure de lecture | oui, si l'heure n'a pas reculé | reste vrai |
| état « close » d'une ligne close | oui, si l'heure n'a pas reculé | reste vrai |
| état « close » d'une ligne ouverte | **non** | change avec l'heure |
| minutes contre quart d'heure | oui, si le quart d'heure et ses minutes sont inchangés | même calcul, mêmes entrées |
| nombre de lignes, dernière minute récente, taille, champs du document | **non** | dépendent du document entier ou de l'heure |

## 4. Essais obligatoires

Chaque essai compare à R0 : fichiers, résumé, erreurs, code de sortie, appels.

| Cas | Préparé dans le banc |
|---|---|
| Passes ordinaires et quart d'heure, 32 passes enchaînées | oui |
| Premier démarrage sans bougies | oui |
| Premier démarrage sans volumes | **non** : réponses jamais enregistrées |
| Reprise après 11 minutes ; reprise à travers un quart d'heure | oui |
| Passe tuée au milieu des écritures | oui |
| Correction récente, dans le recouvrement | oui |
| Ancienne minute altérée dans le fichier local | oui |
| Trous récents et anciens | oui |
| Fichiers coupés, vides, absents, d'un autre format | oui |
| Pannes d'exchange, 429, JSON illisible, réponse vide | oui (banc de RADAR-PROFILE-01) |
| Doublons et désordre dans les réponses | à écrire (L1) |
| Heure qui recule ou saute | à écrire (L1) |
| Changement d'exchange de référence, entrée et sortie du classement | à écrire (L1) |
| Index absent, coupé, périmé, d'une autre version ; fichier changé après l'index | à écrire (L1, L2) |
| Coupure entre l'écriture du fichier et celle de l'index | à écrire (L2) |
| Longue suite simulée de plusieurs heures, comparée minute par minute | à écrire (L2) |

## 5. Limite connue de la référence

R0 ne voit pas une correction faite par l'exchange au-delà des cinq dernières minutes connues, sauf s'il relit pour un trou. Ce contrat reproduit
cette limite ; il ne la corrige pas et ne la cache pas.

---

# Ajouts de la version 2 (contre-revue GPT du 31/12/2026)

Le texte ci-dessus est conservé en entier. Ce qui suit s'y ajoute.

## 6. Identités exigées

Fichiers octet pour octet ; décisions de publier et de refuser ; codes de sortie ; résumé et erreurs métier ; appels réseau (URL, paramètres, plages,
et ordre quand il est déterministe) ; règles temporelles ; classement. Aucun appel de plus pour un contrôle tournant ou un repli après acquisition :
ils réutilisent les réponses déjà reçues. Les diagnostics passent par un canal séparé, jamais par le résumé historique.

## 7. Index

Facultatif. Le fichier de bougies reste la seule source. L'index est refusé, et le calcul complet utilisé, si un seul de ces contrôles échoue :
version du format ; version des règles (empreinte du code concerné) ; exchange, contrat et instrument ; SHA-256 du fichier complet ; intégrité propre ;
taille maximale ; positions et bornes ; dates, trous et compteurs vérifiés **dans le fichier** ; heure qui n'a pas reculé.
Une erreur d'écriture de l'index n'annule jamais une publication valide. Les index orphelins sont nettoyés.

## 8. Contrôle tournant

Quatre instruments par passe, à tour de rôle, avec un curseur conservé : la suite est vérifiable. Une divergence fait abandonner le résultat
incrémental, publier le résultat complet, effacer l'index, garder les preuves et déclarer FAIL. Corrigée, elle reste une divergence.

## 9. Corrections historiques

Décision validée : recouvrement de cinq minutes inchangé. Une correction visible par R0 a exactement les mêmes conséquences. Une correction plus
ancienne, invisible pour R0, reste une limite. Étude ultérieure : fiche RADAR-HIST-01, non commencée.
