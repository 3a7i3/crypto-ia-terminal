import { afterEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import { HostCapacityCard, HostCapacityView } from "../views/HostCapacityCard";
import { validateHostCapacities, type HostCapacities } from "../lib/hostCapacity";

const response = (body: unknown, ok = true) => ({ ok, json: async () => body }) as Response;
afterEach(() => { vi.unstubAllGlobals(); });

const fixture = (): HostCapacities => ({
  schema: "cat.operator.host-capacities/1", stale_after_s: 900, disk_alert_ratio: 0.8,
  hosts: [
    { host: "cat-operators", status: "FRESH", age_s: 40, snapshot: {
      schema: "cat.host-capacity/1", host: "cat-operators", role: "operator", observed_at: "2026-12-08T14:00:00Z", cpu_count: 2,
      memory: { total_bytes: 16_767_832_064, available_bytes: 15_418_392_576 },
      disks: [{ name: "sda", size_bytes: 107_374_182_400, mounted: true }],
      filesystems: [{ mount: "/", fstype: "ext4", total_bytes: 103_865_303_040, used_bytes: 42_823_626_752, available_bytes: 61_024_899_072, usage_alert: false }] } },
    { host: "agents", status: "STALE", age_s: 1200, snapshot: {
      schema: "cat.host-capacity/1", host: "agents", role: "agents", observed_at: "2026-12-08T13:40:00Z", cpu_count: 4,
      memory: { total_bytes: 8_336_400_384, available_bytes: 6_455_693_312 },
      disks: [{ name: "sda", size_bytes: 42_949_672_960, mounted: true }, { name: "sdb", size_bytes: 10_737_418_240, mounted: false }],
      filesystems: [{ mount: "/", fstype: "ext4", total_bytes: 42_025_213_952, used_bytes: 35_000_000_000, available_bytes: 5_000_000_000, usage_alert: true }] } },
    { host: "laboratoir", status: "MISSING", age_s: null, snapshot: null },
  ],
});

describe("DATA-04 capacités par VM", () => {
  it("shows each VM, its role, memory, disk gauge and unmounted disks", async () => {
    const body = fixture();
    expect(validateHostCapacities(body)).toBe(true);
    const fetchMock = vi.fn().mockResolvedValue(response(body));
    vi.stubGlobal("fetch", fetchMock);
    render(<HostCapacityView />);
    const ops = await screen.findByTestId("host-cat-operators");
    expect(ops).toHaveTextContent("Opérateur · collecteurs, marché, PAPER");
    expect(ops).toHaveTextContent("2 vCPU");
    expect(ops).toHaveTextContent("61 Go libres sur 103,9 Go");
    expect(screen.getByTestId("host-agents")).toHaveTextContent("sdb · 10,7 Go · attaché, non monté");
    expect(fetchMock).toHaveBeenCalledWith("/api/operator/v1/hosts", { method: "GET", signal: expect.any(AbortSignal) });
  });

  it("keeps stale, alert and missing VMs visible instead of hiding them", () => {
    render(<HostCapacityCard state={{ status: "success", snapshot: fixture() }} />);
    const agents = screen.getByTestId("host-agents");
    expect(agents).toHaveTextContent("Mesure périmée");
    expect(agents).toHaveTextContent("l’état actuel de cette VM est inconnu");
    expect(agents).toHaveTextContent("Occupé à 83 % (seuil 80 %)");
    const lab = screen.getByTestId("host-laboratoir");
    expect(lab).toHaveTextContent("Aucune mesure reçue");
    expect(lab).toHaveTextContent("inconnus");
  });

  it("removes every value when the source fails", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(response({ error_code: "HOST_CAPACITY_NOT_CONFIGURED" }, false)));
    render(<HostCapacityView />);
    const card = await screen.findByTestId("host-capacity");
    await waitFor(() => expect(card).toHaveTextContent("Capacités indisponibles"));
    expect(card).toHaveTextContent("HOST_CAPACITY_NOT_CONFIGURED");
    expect(card).not.toHaveTextContent("vCPU");
  });

  it.each([
    (x: any) => { x.extra = 1; },
    (x: any) => { x.hosts = []; },
    (x: any) => { x.hosts.push({ ...x.hosts[2] }); },
    (x: any) => { x.hosts[2].snapshot = x.hosts[0].snapshot; },
    (x: any) => { x.hosts[0].snapshot.host = "agents"; },
    (x: any) => { x.hosts[0].snapshot.memory.available_bytes = 10 ** 12; },
    (x: any) => { x.hosts[0].snapshot.filesystems[0].used_bytes = 10 ** 12; },
    (x: any) => { x.hosts[1].age_s = null; },
    (x: any) => { x.disk_alert_ratio = 1.5; },
  ])("refuses an invalid document (%#)", mutate => {
    const body: any = fixture();
    mutate(body);
    expect(validateHostCapacities(body)).toBe(false);
  });
});
