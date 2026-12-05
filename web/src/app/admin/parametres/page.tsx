import { ParametersManager } from "@/components/admin/ParametersManager";
import type { Overview } from "@/lib/admin";
import { type Jurisdiction, type Schemas, api, currentAccount } from "@/lib/api";

export default async function AdminParameters() {
  const [data, jurisdictions, overview, me] = await Promise.all([
    api<Schemas["ParametersOut"]>("/v1/admin/parameters"),
    api<Jurisdiction[]>("/v1/jurisdictions"),
    api<Overview>("/v1/admin/overview"),
    currentAccount(),
  ]);
  return (
    <>
      <header className="admin-head">
        <div>
          <span className="section-kicker">Paramétrage</span>
          <h1>Paramètres</h1>
          <p className="muted">
            Textes des bandeaux, délai de revérification, durée de validité des AMM et liste des substances interdites par juridiction, modifiés sans livraison de code. Chaque changement est une
            version datée : il ne s&apos;applique qu&apos;après l&apos;approbation d&apos;un second administrateur
            fonctionnel, et seulement à partir de sa date d&apos;effet. Valeurs en vigueur au {data.as_of}.
          </p>
        </div>
      </header>
      <ParametersManager
        data={data}
        jurisdictions={jurisdictions}
        canManage={overview.permissions.includes("parametres")}
        selfId={me?.id ?? ""}
      />
    </>
  );
}
