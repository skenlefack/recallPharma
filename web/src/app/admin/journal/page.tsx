import Link from "next/link";

import { AlertTriangleIcon, ArrowRightIcon, CheckShieldIcon, DownloadIcon } from "@/components/icons";
import { type AuditPage, type Integrity, actionLabel, formatDateTime } from "@/lib/admin";
import { api, query } from "@/lib/api";

type Filters = { object_type?: string; object_id?: string; who?: string; since?: string; until?: string };
type Props = { searchParams: Promise<Filters & { before?: string }> };

const TYPES: Record<string, string> = {
  account: "Comptes",
  alert: "Alertes",
  parameter: "Paramètres",
  proposal: "Propositions",
  source_document: "Documents sources",
  juridiction: "Refus hors périmètre",
  copilot_message: "Copilot",
};

/** EXF-ADM-03 : journal consultable par objet, auteur et période, exportable ; contrôle de la chaîne (ENF-SEC-03). */
export default async function AdminJournal({ searchParams }: Props) {
  const { before = "", object_type = "", object_id = "", who = "", since = "", until = "" } = await searchParams;
  const filters = { object_type, object_id, who, since, until };
  const [page, check] = await Promise.all([
    api<AuditPage>(`/v1/admin/audit${query({ ...filters, before, limit: "40" })}`),
    api<Integrity>("/v1/admin/audit/integrity"),
  ]);
  return (
    <>
      <header className="admin-head">
        <div>
          <span className="section-kicker">Traçabilité</span>
          <h1>Journal d&apos;audit</h1>
          <p className="muted">
            Journal en ajout seul, chaque maillon scellé par l&apos;empreinte du précédent (SHA-256). Chaque écriture
            porte son auteur, la valeur avant, la valeur après et le motif.
          </p>
        </div>
        <div className={`admin-integrity ${check.intact ? "ok" : "danger"}`} role="status">
          {check.intact ? <CheckShieldIcon size={18} /> : <AlertTriangleIcon size={18} />}
          <span>
            {check.intact ? "Chaîne intacte" : `Chaîne rompue au maillon n° ${check.first_broken_seq}`}
            <span className="admin-integrity-detail">
              {check.events} maillons recalculés · {formatDateTime(check.checked_at)}
            </span>
          </span>
        </div>
      </header>

      <form className="admin-toolbar admin-journal-filters" action="/admin/journal">
        <select name="object_type" defaultValue={object_type} className="admin-select" aria-label="Type d'objet">
          <option value="">Tous les objets</option>
          {Object.entries(TYPES).map(([value, label]) => (
            <option key={value} value={value}>
              {label}
            </option>
          ))}
        </select>
        <input name="object_id" defaultValue={object_id} placeholder="Objet (ex. cpt-08)" className="admin-input" aria-label="Identifiant de l'objet" />
        <input name="who" defaultValue={who} placeholder="Auteur (ex. cpt-09)" className="admin-input" aria-label="Auteur" />
        <label className="admin-date">
          Du
          <input name="since" type="date" defaultValue={since} className="admin-input" />
        </label>
        <label className="admin-date">
          au
          <input name="until" type="date" defaultValue={until} className="admin-input" />
        </label>
        <button type="submit" className="admin-btn primary">
          Filtrer
        </button>
        <a className="admin-btn" href={`/api/bff/v1/admin/audit/export${query(filters)}`} download>
          <DownloadIcon size={16} /> Exporter (CSV)
        </a>
      </form>

      <div className="admin-card admin-table-card">
        <table className="admin-table">
          <thead>
            <tr>
              <th>N°</th>
              <th>Date</th>
              <th>Action</th>
              <th>Objet</th>
              <th>Auteur</th>
              <th>Détail</th>
            </tr>
          </thead>
          <tbody>
            {page.events.map((e) => (
              <tr key={e.seq} className={e.seq === check.first_broken_seq ? "broken" : undefined}>
                <td className="mono small">{e.seq}</td>
                <td className="small">{formatDateTime(e.created_at)}</td>
                <td>
                  <strong>{actionLabel(e.action)}</strong>
                  {e.reason && <div className="small muted">Motif : {e.reason}</div>}
                </td>
                <td className="small">
                  {TYPES[e.object_type] ?? e.object_type} <span className="mono">{e.object_id}</span>
                </td>
                <td className="mono small">{e.actor}</td>
                <td>
                  {(e.before || e.after) && (
                    <details className="admin-diff">
                      <summary>Avant / après</summary>
                      <pre>{e.before ? JSON.stringify(e.before, null, 2) : "(création)"}</pre>
                      {e.after && <pre>{JSON.stringify(e.after, null, 2)}</pre>}
                    </details>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {page.events.length === 0 && <p className="muted admin-empty">Aucune écriture pour ces filtres.</p>}
      </div>
      <div className="admin-pager">
        {before && (
          <Link href={`/admin/journal${query(filters)}`} className="admin-btn">
            Plus récentes
          </Link>
        )}
        {page.next_before && (
          <Link href={`/admin/journal${query({ ...filters, before: String(page.next_before) })}`} className="admin-btn">
            Plus anciennes <ArrowRightIcon size={14} />
          </Link>
        )}
      </div>
    </>
  );
}
