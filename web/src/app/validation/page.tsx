import Link from "next/link";
import { redirect } from "next/navigation";
import { PageBanner } from "@/components/PageBanner";
import { ProposeUpdateButton } from "@/components/SheetTools";

import { type Proposal, type Schemas, api, currentAccount } from "@/lib/api";
import { CRITICAL_READERS, STATE_TONE, display } from "@/lib/proposal";

const STATES = ["proposée", "en première validation", "en seconde validation", "en litige", "publiée", "archivée"];

export default async function ValidationPage() {
  const me = await currentAccount();
  if (!me) redirect("/connexion?next=/validation");
  const user = me.id;
  const [proposals, tasks] = await Promise.all([
    api<Proposal[]>("/v1/curation/proposals"),
    api<Schemas["VerificationTaskOut"][]>("/v1/curation/verification-tasks"),
  ]);
  return (
    <>
      <PageBanner eyebrow="Back-office" title="Validation des données">
        Circuit A → B → C : préparation, validation champ par champ, ressaisie à l&apos;aveugle. Connecté :{" "}
        {me.display_name} ({me.roles.join(", ")}).{" "}
        {me.jurisdictions?.length
          ? `Périmètre d'écriture : ${me.jurisdictions.join(", ")} ; les autres juridictions sont en lecture seule.`
          : "Périmètre d'écriture : toutes les juridictions."}
      </PageBanner>
      {!me.can_curate && (
        <div className="banner tone-orange" role="status">
          <div>
            Ce compte ne peut ni préparer ni valider : il faut le rôle Validateur ou Responsable réglementaire, jamais
            celui d&apos;administrateur technique (RG-32). Les rôles se gèrent dans Keycloak.
          </div>
        </div>
      )}
      <div className="row">
        <Link className="button" href="/validation/nouvelle">
          Nouvelle proposition
        </Link>
        <Link className="button secondary" href="/validation/documents">
          Documents sources
        </Link>
        <Link className="button secondary" href="/validation/import">
          Importer une liste
        </Link>
        <Link className="button secondary" href="/validation/alertes">
          Alertes
        </Link>
        <Link className="button secondary" href="/validation/referentiel">
          Référentiel
        </Link>
      </div>
      {tasks.length > 0 && (
        <section id="verifications">
          <h2>
            Tâches de vérification <span className="muted small">{tasks.length}</span>
          </h2>
          <p className="muted small">
            Nées du cycle de vie : échéance dépassée sans renouvellement connu, suspension au-delà de son échéance prévue.
            Une mise à jour ou une revérification publiée les clôt.
          </p>
          <div className="table-scroll card" style={{ padding: 0 }}>
            <table>
              <thead>
                <tr>
                  <th>AMM</th>
                  <th>Produit</th>
                  <th>Depuis</th>
                  <th>À vérifier</th>
                  <th>Suite</th>
                </tr>
              </thead>
              <tbody>
                {tasks.map((t) => (
                  <tr key={t.authorisation_id}>
                    <td className="mono small">
                      <Link href={`/amm/${encodeURIComponent(t.public_id)}`}>{t.ma_number}</Link>
                    </td>
                    <td>{t.product}</td>
                    <td className="small">{t.since}</td>
                    <td className="small">{t.message}</td>
                    <td className="small">
                      {t.proposal_id ? (
                        <Link href={`/validation/${t.proposal_id}`}>Proposition #{t.proposal_id} en cours</Link>
                      ) : me.can_curate ? (
                        <ProposeUpdateButton authorisationId={t.authorisation_id} />
                      ) : (
                        "—"
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}
      {STATES.map((state) => {
        const items = proposals.filter((p) => p.state === state);
        if (!items.length) return null;
        return (
          <section key={state}>
            <h2>
              <span className={`badge tone-${STATE_TONE[state]}`}>{state}</span> <span className="muted small">{items.length}</span>
            </h2>
            <div className="table-scroll card" style={{ padding: 0 }}>
              <table>
                <thead>
                  <tr>
                    <th>N°</th>
                    <th>AMM</th>
                    <th>Produit</th>
                    <th>Origine</th>
                    <th>À faire</th>
                  </tr>
                </thead>
                <tbody>
                  {items.map((p) => (
                    <tr key={p.id}>
                      <td>
                        <Link href={`/validation/${p.id}`}>#{p.id}</Link>
                      </td>
                      <td className="mono small">{display(CRITICAL_READERS.ma_number(p.payload)).replace("—", "masqué")}</td>
                      <td>{display(CRITICAL_READERS.denomination(p.payload))}</td>
                      <td className="small">{p.origin}</td>
                      <td className="small">{nextStep(p, user)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        );
      })}
      {proposals.length === 0 && <p className="muted">Aucune proposition pour l&apos;instant.</p>}
    </>
  );
}

function nextStep(p: Proposal, user: string): string {
  switch (p.state) {
    case "proposée":
      return p.prepared_by === user ? "Compléter et soumettre" : `Préparation par ${p.prepared_by}`;
    case "en première validation":
      return p.prepared_by === user ? "Attente d'un premier validateur" : "Valider (B)";
    case "en seconde validation":
      return [p.prepared_by, p.first_validator].includes(user) ? "Attente d'un second validateur" : "Ressaisir à l'aveugle (C)";
    case "en litige":
      return [p.prepared_by, p.first_validator, p.second_validator].includes(user) ? "Attente d'un arbitre" : "Arbitrer";
    default:
      return "—";
  }
}
