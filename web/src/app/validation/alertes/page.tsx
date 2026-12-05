import Link from "next/link";
import { redirect } from "next/navigation";

import { AlertsManager } from "@/components/admin/AlertsManager";
import { PageBanner } from "@/components/PageBanner";
import type { AdminAlert } from "@/lib/admin";
import { type Jurisdiction, api, currentAccount } from "@/lib/api";

const LEAD = "Responsable réglementaire";

/** Alertes sous double contrôle (EXF-ALR-01, CT-ALR-01) : le responsable réglementaire propose, une seconde personne
 * du circuit publie ou rejette. */
export default async function ValidationAlerts() {
  const me = await currentAccount();
  if (!me) redirect("/connexion?next=/validation/alertes");
  const [alerts, jurisdictions] = await Promise.all([
    api<AdminAlert[]>("/v1/admin/alerts"),
    api<Jurisdiction[]>("/v1/jurisdictions"),
  ]);
  const lead = me.roles.includes(LEAD);
  return (
    <>
      <p className="small">
        <Link href="/validation">← Validation</Link>
      </p>
      <PageBanner eyebrow="Back-office" title="Alertes">
        Rappel de lot, produit falsifié, information de sécurité : le responsable réglementaire propose l&apos;alerte, un
        second validateur la contrôle, puis elle paraît sur la page des alertes et en bandeau sur les fiches. Les
        suspensions et retraits publiés par le circuit créent leur alerte d&apos;eux-mêmes.
      </PageBanner>
      <AlertsManager
        initial={alerts}
        jurisdictions={jurisdictions}
        me={me.id}
        canPropose={lead && me.can_curate}
        canControl={me.can_curate}
      />
    </>
  );
}
