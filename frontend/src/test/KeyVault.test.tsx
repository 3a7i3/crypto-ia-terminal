import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import { KeyVaultCard } from "../views/KeyVaultCard";
import { validateKeyVault, type KeyVault, type VaultKey } from "../lib/keyVault";

const NOW = Date.UTC(2026, 11, 27, 20, 0, 0);
const vault = (key: Partial<VaultKey> = {}, top: Partial<KeyVault> = {}): KeyVault => ({
  schema: "cat.operator.key-vault/1", status: "FRESH", age_s: 20,
  keys: [{ id: "coinalyze", label: "Coinalyze", purpose: "Positions de Binance et Bybit", environment: "data", rights: "public_data",
    service: "cat-market-tape", state: "PRESENT", added_s: NOW / 1000 - 3600, read_ms: NOW - 5 * 60_000, error_ms: null, ...key }], ...top });
const show = (snapshot: KeyVault) => render(<KeyVaultCard now={NOW} state={{ status: "success", snapshot }}/>);

describe("carte Clés", () => {
  it("dit quand la clé a servi, et n'offre aucun champ de saisie", () => {
    expect(validateKeyVault(vault())).toBe(true);
    const { container } = show(vault());
    expect(screen.getByTestId("key-coinalyze")).toHaveTextContent("Lue il y a 5 min");
    expect(screen.getByTestId("key-coinalyze")).toHaveAttribute("data-status", "OK");
    expect(container.querySelector("input, textarea, form, button")).toBeNull();
    expect(screen.getByText("sudo cat-cles retirer coinalyze")).toBeInTheDocument();
  });

  it("donne la commande quand la clé manque", () => {
    show(vault({ state: "ABSENT", added_s: null, read_ms: null }));
    expect(screen.getByTestId("key-coinalyze")).toHaveTextContent("Aucune clé");
    expect(screen.getByText("sudo cat-cles ajouter coinalyze")).toBeInTheDocument();
  });

  it.each([
    [{ state: "UNSAFE" as const }, "Mal protégée", "DOWN"],
    [{ read_ms: null }, "pas encore utilisée", "LATE"],
    [{ read_ms: null, error_ms: NOW }, "la lecture échoue", "LATE"],
    [{ read_ms: NOW - 45 * 60_000 }, "Lue il y a 45 min", "LATE"],
  ])("ne montre jamais un vert à tort %#", (key, label, status) => {
    show(vault(key));
    expect(screen.getByTestId("key-coinalyze")).toHaveTextContent(label);
    expect(screen.getByTestId("key-coinalyze")).toHaveAttribute("data-status", status);
  });

  it("distingue coffre absent, panne et état ancien d'un coffre vide", () => {
    const { rerender } = render(<KeyVaultCard state={{ status: "error", code: "KEY_VAULT_NOT_INSTALLED" }}/>);
    expect(screen.getByRole("status")).toHaveTextContent("pas encore installé");
    rerender(<KeyVaultCard state={{ status: "error", code: "KEY_VAULT_TRANSPORT_ERROR" }}/>);
    expect(screen.getByRole("status")).toHaveTextContent("on ne sait pas quelles clés sont rangées");
    rerender(<KeyVaultCard now={NOW} state={{ status: "success", snapshot: vault({}, { status: "STALE", age_s: 7200 }) }}/>);
    expect(screen.getByRole("status")).toHaveTextContent("il y a 2 h");
  });

  it("refuse un document qui porterait un champ de plus", () => {
    const doc = vault();
    expect(validateKeyVault({ ...doc, keys: [{ ...doc.keys[0], file: "/etc/x" }] })).toBe(false);
    expect(validateKeyVault(vault({ added_s: null }))).toBe(false);
  });
});
