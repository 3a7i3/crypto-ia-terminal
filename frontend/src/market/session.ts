/** Mémoire de l'onglet : sans stockage disponible, l'écran garde ses valeurs par défaut. */
export const session = {
  get(key: string) { try { return sessionStorage.getItem(key); } catch { return null; } },
  set(key: string, value: string) { try { sessionStorage.setItem(key, value); } catch { /* stockage indisponible */ } },
};
