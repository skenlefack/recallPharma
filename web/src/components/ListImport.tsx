"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { bff, describe } from "@/lib/bff";
import type { components } from "@/lib/api-types";
import type { DocumentOut } from "@/lib/proposal";

type Report = components["schemas"]["ImportReportOut"];

/** CU-13 : import d'une liste officielle ; chaque ligne valide devient une proposition, les autres sont rapportées. */
export function ListImport({ documents }: { documents: DocumentOut[] }) {
  const router = useRouter();
  const [report, setReport] = useState<Report | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    setReport(null);
    try {
      setReport(await bff<Report>("/v1/curation/imports", { method: "POST", body: new FormData(e.currentTarget) }));
      router.refresh();
    } catch (err) {
      setError(describe(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <form className="card stack" onSubmit={submit}>
        <div className="grid2">
          <label className="field">
            Liste officielle déposée (source citée)
            <select name="document_id" required defaultValue="">
              <option value="" disabled>
                — choisir —
              </option>
              {documents.map((d) => (
                <option key={d.id} value={d.id}>
                  n° {d.id} — {d.title}
                </option>
              ))}
            </select>
          </label>
          <label className="field">
            Fichier à importer (CSV ou XLSX)
            <input
              type="file"
              name="file"
              required
              accept=".csv,.xlsx,text/csv,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            />
          </label>
        </div>
        {!documents.length && (
          <p className="small">
            Aucun document déposé : <Link href="/validation/documents">déposer d&apos;abord la liste officielle</Link>.
          </p>
        )}
        {error && <p className="error">{error}</p>}
        <div className="row">
          <button type="submit" disabled={busy}>
            {busy ? "Import en cours…" : "Importer"}
          </button>
          <a className="button secondary" href="/api/bff/v1/curation/imports/template" download="modele-liste-amm.csv">
            Télécharger le modèle
          </a>
        </div>
      </form>

      {report && (
        <section className="stack" aria-live="polite">
          <div className={`banner ${report.errors.length ? "tone-orange" : "tone-vert"}`} role="status">
            <div>
              <strong>
                {report.created.length} proposition{report.created.length > 1 ? "s" : ""} créée
                {report.created.length > 1 ? "s" : ""} sur {report.rows} ligne{report.rows > 1 ? "s" : ""}
                {report.errors.length > 0 && ` ; ${report.errors.length} ligne${report.errors.length > 1 ? "s" : ""} écartée${report.errors.length > 1 ? "s" : ""}`}
                .
              </strong>
              <div className="small">Rien n&apos;est publié : chaque proposition suit le circuit de validation.</div>
            </div>
          </div>
          {report.errors.length > 0 && (
            <>
              <h2>Lignes écartées</h2>
              <div className="table-scroll card" style={{ padding: 0 }}>
                <table>
                  <thead>
                    <tr>
                      <th>Ligne</th>
                      <th>Colonne</th>
                      <th>Motif</th>
                    </tr>
                  </thead>
                  <tbody>
                    {report.errors.map((e) => (
                      <tr key={e.line}>
                        <td>{e.line}</td>
                        <td className="mono small">{e.column ?? "—"}</td>
                        <td>{e.message}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </>
          )}
          {report.created.length > 0 && (
            <>
              <h2>Propositions créées</h2>
              <div className="table-scroll card" style={{ padding: 0 }}>
                <table>
                  <thead>
                    <tr>
                      <th>Ligne</th>
                      <th>Numéro d&apos;AMM</th>
                      <th>Nom</th>
                      <th>À compléter</th>
                    </tr>
                  </thead>
                  <tbody>
                    {report.created.map((c) => (
                      <tr key={c.proposal_id}>
                        <td>{c.line}</td>
                        <td>
                          <Link href={`/validation/${c.proposal_id}`}>{c.ma_number}</Link>
                        </td>
                        <td>{c.name}</td>
                        <td className="small">{c.issues ? `${c.issues} point${c.issues > 1 ? "s" : ""}` : "—"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </>
          )}
        </section>
      )}
    </>
  );
}
