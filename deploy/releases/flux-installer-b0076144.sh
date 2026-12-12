#!/bin/bash
# FLUX F1+F2 (#680) + #681 + #682 — main b0076144b5f41705defd001d595c70c17552ea26 (depuis CAT-MAIN 445c80705aeb ou e9f125889db8 servi).
#   sudo bash ~/flux-installer.sh
# 1) kit  2) préparation (lecanada26)  3) web + API (retour arrière auto si échec)
# 4) collecte MEO BTC sur le nouveau code (A07) : /opt/cat-meo/current + redémarrage cat-meo-btc et cat-meo-live
# 5) aperçu Kraken×MEXC sur le nouveau code (F2) : /opt/cat-meo-overview/current + un relevé
# Tick MDL (~/mdl/tick.env) : inchangé. Retour arrière : imprimé à la fin.
set -euo pipefail
SHA=b0076144b5f41705defd001d595c70c17552ea26; S12=${SHA:0:12}; U=lecanada26; H=/home/$U; KIT=$H/cat-main-kit-b0076144
API_DIR=$H/crypto-install/releases/CAT-MAIN-$S12-api
[[ $EUID == 0 ]] || { echo "Lancer avec sudo."; exit 1; }
echo "== 1/5 kit =="
rm -rf "$KIT"; if [[ ! -d $KIT ]]; then T=$(mktemp -d); echo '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' | base64 -d | tar -xz -C "$T"; mv "$T/kit-b0076144" "$KIT"; rmdir "$T"; chown -R $U:$U "$KIT"; fi
( cd "$KIT" && sha256sum --quiet -c SHA256SUMS ) || { echo "ARRÊT : kit modifié"; exit 1; }
WD=$(systemctl show crypto-operator-api.service -p WorkingDirectory --value)
P12=$(sed -n 's|.*/CAT-MAIN-\([0-9a-f]\{12\}\)-api$|\1|p' <<<"$WD")
# Version servie acceptée : 445c80705aeb (dernier kit) ou e9f125889db8 (#681, installée à part). Rien d'autre.
if [[ $P12 == "$S12" ]]; then echo "web + API déjà en $S12"; ALREADY=1
elif [[ $P12 == 445c80705aeb ]]; then echo "servie : $P12"; ALREADY=0
elif [[ $P12 == e9f125889db8 ]]; then ALREADY=0
  WEBD=/etc/systemd/system/crypto-operator-web.service.d; APID=/etc/systemd/system/crypto-operator-api.service.d
  Z=zzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzz-main.conf
  [[ -f $WEBD/$Z && -f $APID/$Z ]] || { echo "ARRÊT : drop-ins -main.conf absents"; exit 1; }
  # L'installation de #681 a posé des drop-ins « …-depth.conf » qui passent APRÈS -main.conf et portent la vraie
  # version servie (e9f125889db8). On reporte leur contenu dans -main.conf (même effet), puis on les sort du
  # dossier (copies dans /root) : ainsi la bascule et son retour arrière ne gèrent qu'un seul fichier.
  for D in "$APID" "$WEBD"; do
    for f in "$D"/*-depth.conf; do
      [[ -f $f ]] || continue
      grep -q "CAT-MAIN-e9f125889db8" "$f" || { echo "ARRÊT : $f ne désigne pas e9f125889db8"; exit 1; }
      B=/root/$(basename "$D")-$(basename "$f").avant-flux
      cp -a "$f" "$B"; cp -a "$D/$Z" "/root/$(basename "$D")-main.conf.avant-flux-depth"
      { echo "# CAT MAIN e9f125889db8"; grep -v '^# CAT MAIN ' "$f"; } > "$D/$Z.tmp"; chmod 0644 "$D/$Z.tmp"; mv -f "$D/$Z.tmp" "$D/$Z"
      rm -f -- "$f"
      echo "reporté dans -main.conf puis retiré : $f (copie $B)"
    done
  done
  systemctl daemon-reload
  [[ $(systemctl show crypto-operator-api.service -p WorkingDirectory --value) == "$WD" ]] || { echo "ARRÊT : report des drop-ins incohérent"; exit 1; }
  PW=$(sed -n 's|^BindReadOnlyPaths=\(/opt/cat-app/releases/[^:]*/dist\):.*|\1|p' "$WEBD/$Z" | head -1)
  [[ -n $PW && -d $PW ]] || { echo "ARRÊT : dist servi introuvable ($PW)"; exit 1; }
  PI=$(curl -s --unix-socket /run/cat-operator-web.sock http://localhost/paper-live/market/radar | sha256sum | cut -d' ' -f1)
  # Build recetté de e9f125889db8 (identique côté web à b0076144) : index bd28b155…
  [[ $PI == bd28b155f759645ecd01cc0993458bcb4a7de241a0be7697f0a2624e6e3907d3 ]] || { echo "ARRÊT : index servi inattendu ($PI)"; exit 1; }
  sed -i -e "s|^PREV_SHA12=.*|PREV_SHA12=$P12|" -e "s|^PREV_API_DIR=.*|PREV_API_DIR=$WD|" -e "s|^PREV_WEB_DIST=.*|PREV_WEB_DIST=$PW|" -e "s|^PREV_INDEX_SHA256=.*|PREV_INDEX_SHA256=$PI|" "$KIT/release.env"
  for f in "$APID/$Z" "$WEBD/$Z"; do
    if ! grep -q "CAT MAIN $P12" "$f"; then
      head -1 "$f" | grep -Eq '^# CAT MAIN [0-9a-f]{12}$' || { echo "ARRÊT : $f sans étiquette CAT MAIN"; exit 1; }
      cp -a "$f" "/root/$(basename "$(dirname "$f")")-main.conf.avant-flux"; sed -i "1s|^# CAT MAIN [0-9a-f]\{12\}$|# CAT MAIN $P12|" "$f"
    fi
  done
  echo "servie : $P12 (dist $PW ; référence de retour arrière adaptée)"
else echo "ARRÊT : version servie inattendue ($WD). Rien n'a changé."; exit 1; fi
# Restes d'un essai précédent arrêté puis remis en arrière (version servie vérifiée ci-dessus) : mis de côté, pas effacés.
if [[ $ALREADY == 0 ]]; then
  for d in /opt/cat-app/releases/CAT-MAIN-$S12 /var/backups/cat-main-$P12-avant-$S12; do
    if [[ -e $d ]]; then mv "$d" "$d.echec-$(date -u +%H%M%S)"; echo "mis de côté : $d"; fi
  done
fi
echo "== 2/5 préparation (lecanada26) =="
if [[ -f $H/cat-release/$S12/SHA ]]; then echo "déjà préparé"; else sudo -u $U -H bash "$KIT/01-stage.sh" "$SHA"; fi
echo "== 3/5 web + API =="
[[ $ALREADY == 1 ]] || bash "$KIT/02b-upgrade.sh" "$SHA"
echo "== 4/5 collecte MEO BTC (A07) =="
PREV_MEO=$(readlink -f /opt/cat-meo/current)
bash "$API_DIR/deploy/operator_meo/install.sh" "$SHA"
systemctl restart cat-meo-btc.service cat-meo-live.service; sleep 5
systemctl is-active --quiet cat-meo-btc.service && systemctl is-active --quiet cat-meo-live.service   || { journalctl -u cat-meo-btc -n 30 --no-pager; echo "ARRÊT : collecte non active"; exit 1; }
echo "collecte : $(readlink -f /opt/cat-meo/current) (avant : $PREV_MEO)"
echo "== 5/5 aperçu Kraken×MEXC (F2) =="
PREV_OV=$(readlink -f /opt/cat-meo-overview/current)
REL=/opt/cat-meo-overview/releases/$S12
if [[ ! -d $REL ]]; then
  install -d -m 0755 "$REL.tmp"; cp -a "$API_DIR/observability" "$API_DIR/agent_bench" "$REL.tmp/"
  chown -R root:root "$REL.tmp"; find "$REL.tmp" -type d -exec chmod 0755 {} +; find "$REL.tmp" -type f -exec chmod 0644 {} +
  mv "$REL.tmp" "$REL"
fi
grep -q "def flow_context" "$REL/observability/meo_spot_overview.py" || { echo "ARRÊT : code F2 absent"; exit 1; }
ln -sfn "$REL" /opt/cat-meo-overview/current
systemctl start cat-meo-overview.service || { journalctl -u cat-meo-overview -n 30 --no-pager; ln -sfn "$PREV_OV" /opt/cat-meo-overview/current; echo "ARRÊT : relevé en échec, aperçu remis sur $PREV_OV"; exit 1; }
echo "aperçu : $(readlink -f /opt/cat-meo-overview/current) (avant : $PREV_OV)"
for r in overview market pilote portfolio wallet system; do printf '%s ' "$r:$(curl -s -o /dev/null -w '%{http_code}' --unix-socket /run/cat-operator-web.sock http://localhost/paper-live/$r)"; done; echo
curl -s http://127.0.0.1:8090/api/operator/v1/meo/perp-depth -o /dev/null -w 'perp-depth %{http_code} (503 = pas de collecteur #681)\n'
curl -s http://127.0.0.1:8090/api/operator/v1/chain-health | python3 -c 'import json,sys; d=json.load(sys.stdin); print("chaîne :", " ".join(l["key"]+"="+l["status"] for l in d["links"]))'
{ grep -h '^TICK_' $H/mdl/tick.env || true; } | sed 's/^/tick (inchangé) : /'
echo "Premier état scellé avec flux : dans 5 min au plus. Premiers rangs : ~3 h (F2), ~4 h 30 (A07)."
echo "Retour arrière : sudo bash $KIT/02b-upgrade.sh --rollback $SHA ; sudo ln -sfn $PREV_MEO /opt/cat-meo/current ; sudo systemctl restart cat-meo-btc cat-meo-live ; sudo ln -sfn $PREV_OV /opt/cat-meo-overview/current"
echo FLUX-OK
