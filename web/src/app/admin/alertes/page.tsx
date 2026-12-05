import { AlertsManager } from "@/components/admin/AlertsManager";
import type { AdminAlert } from "@/lib/admin";
import { type Jurisdiction, api } from "@/lib/api";

export default async function AdminAlerts() {
  const [alerts, jurisdictions] = await Promise.all([
    api<AdminAlert[]>("/v1/admin/alerts"),
    api<Jurisdiction[]>("/v1/jurisdictions"),
  ]);
  return (
    <>
      <header className="admin-head">
        <div>
          <span className="section-kicker">Pharmacovigilance</span>
          <h1>Alertes</h1>
          <p className="muted">
            Lecture seule. Le responsable réglementaire propose et clôt les alertes ; une seconde personne du circuit de
            validation les contrôle avant publication, dans l&apos;espace Validation, page « Alertes » (CT-ALR-01).
          </p>
        </div>
      </header>
      <AlertsManager initial={alerts} jurisdictions={jurisdictions} />
    </>
  );
}
