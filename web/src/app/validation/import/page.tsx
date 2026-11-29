import Link from "next/link";
import { redirect } from "next/navigation";

import { ListImport } from "@/components/ListImport";
import { api, currentUser } from "@/lib/api";
import type { DocumentOut } from "@/lib/proposal";

const FORMAT = [
  ["juridiction", "code de la juridiction (PA, PB…)"],
  ["numero_amm", "numéro d'AMM, unique dans la juridiction"],
  ["denomination", "nom du médicament"],
  ["forme_pharmaceutique", "forme pharmaceutique"],
  ["substances", "substance puis teneur, « + » entre les substances : « florfénicol 300 mg/mL + flunixine 16,5 mg/mL »"],
  ["titulaire", "titulaire de l'AMM"],
  ["date_octroi", "AAAA-MM-JJ ou JJ/MM/AAAA"],
];

export default async function ImportPage() {
  if (!(await currentUser())) redirect("/connexion?next=/validation/import");
  const documents = await api<DocumentOut[]>("/v1/curation/documents");
  return (
    <>
      <p className="small">
        <Link href="/validation">← Validation</Link>
      </p>
      <h1>Importer une liste officielle</h1>
      <p className="muted">
        Chaque ligne du fichier devient une proposition qui cite la liste officielle déposée, à la page indiquée par la
        ligne. Les lignes erronées sont écartées avec leur motif. Rien n&apos;est publié : posologie, délais d&apos;attente et
        interdictions se complètent ensuite, et chaque proposition passe par les deux validateurs.
      </p>
      <ListImport documents={documents} />
      <details className="card">
        <summary>Colonnes obligatoires du modèle</summary>
        <dl className="import-format">
          {FORMAT.map(([key, text]) => (
            <div key={key}>
              <dt className="mono">{key}</dt>
              <dd>{text}</dd>
            </div>
          ))}
        </dl>
        <p className="small muted">
          Facultatives : date_expiration, voies et especes (séparées par « | »), fabricant, condition_delivrance, page. Le
          séparateur « ; » d&apos;Excel en français est reconnu, comme la virgule.
        </p>
      </details>
    </>
  );
}
