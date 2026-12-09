#!/bin/bash
# STAB-1 — archive horaire des états MEO scellés (HH:07), ex-crontab. SANS sudo. Le collecteur est stdlib.
set -euo pipefail
exec /usr/bin/python3 /home/lecanada26/mdl/mdl_collect.py archive-states --dst /home/lecanada26/mdl/archive/meo-states
