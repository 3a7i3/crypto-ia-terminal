import React, { useState } from "react";

/** Un fichier par contrat relu (voir assets/README.md). `no-inline` : chaque logo est chargé seul, à l'affichage de sa carte. */
const FILES = import.meta.glob<string>("./assets/logos/*.svg", { eager: true, query: "?url&no-inline", import: "default" });
export const LOGOS = new Map(Object.entries(FILES).map(([path, url]) => [path.slice(path.lastIndexOf("/") + 1, -4), url]));

/** Logo local, ou initiales sur disque neutre : jamais d'image tierce ni de logo approchant. */
export const AssetLogo: React.FC<{ base: string }> = ({ base }) => {
  const [failed, setFailed] = useState<string | null>(null);
  const url = LOGOS.get(base);
  return url && failed !== url
    ? <img className="mk-logo" src={url} alt="" width={33} height={33} loading="lazy" decoding="async" onError={() => setFailed(url)} />
    : <span className="mk-logo mk-logo-text" aria-hidden="true">{base.slice(0, 3)}</span>;
};
