"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import { type SourceRef, SourceViewer } from "@/components/SourceViewer";
import { bff, describe } from "@/lib/bff";
import {
  CRITICAL_READERS,
  display,
  type DocumentOut,
  type Proposal,
  type Substance,
  WITHDRAWAL_KINDS,
  WITHDRAWAL_UNITS,
  type WithdrawalIn,
} from "@/lib/proposal";

function useAction() {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  async function run(path: string, body?: unknown) {
    setBusy(true);
    setError(null);
    try {
      await bff(path, {
        method: "POST",
        body: body === undefined ? undefined : JSON.stringify(body),
      });
      router.refresh();
    } catch (e) {
      setError(describe(e));
    } finally {
      setBusy(false);
    }
  }
  return { busy, error, run };
}

export function SubmitPanel({ proposal }: { proposal: Proposal }) {
  const { busy, error, run } = useAction();
  return (
    <div className="card stack">
      <h3 style={{ margin: 0 }}>Soumettre à la première validation</h3>
      {proposal.issues.length > 0 ? (
        <ul className="error">
          {proposal.issues.map((i, k) => (
            <li key={k}>{i.message}</li>
          ))}
        </ul>
      ) : (
        <p className="muted">
          Tous les champs critiques sont renseignés et sourcés.
        </p>
      )}
      {error && <p className="error">{error}</p>}
      <div>
        <button
          disabled={busy || proposal.issues.length > 0}
          onClick={() => run(`/v1/curation/proposals/${proposal.id}/submit`)}
        >
          Soumettre
        </button>
      </div>
    </div>
  );
}

type SourceView = SourceRef;

/** B : chaque champ critique se confirme après affichage de sa page source (CT-VAL-01). */
export function FirstValidationPanel({
  proposal,
  documents,
}: {
  proposal: Proposal;
  documents: DocumentOut[];
}) {
  const { busy, error, run } = useAction();
  const [viewed, setViewed] = useState<Record<string, SourceView>>({});
  const [confirmed, setConfirmed] = useState<Record<string, boolean>>({});
  const [reason, setReason] = useState("");
  const [viewError, setViewError] = useState<string | null>(null);
  const [active, setActive] = useState<string | null>(null);
  const fields = Object.entries(proposal.critical_fields);
  const allConfirmed = fields.every(([k]) => confirmed[k]);

  async function view(field: string) {
    setViewError(null);
    try {
      const v = await bff<SourceView>(
        `/v1/curation/proposals/${proposal.id}/fields/${field}/source-view`,
        { method: "POST" },
      );
      setViewed((s) => ({ ...s, [field]: v }));
      setActive(field);
    } catch (e) {
      setViewError(describe(e));
    }
  }

  return (
    <div className="card stack">
      <h3 style={{ margin: 0 }}>Première validation (B)</h3>
      <p className="muted small">
        Afficher la page source de chaque champ, comparer, puis cocher «
        conforme ».
      </p>
      {proposal.authorisation_id && (
        <p className="small">
          Mise à jour d&apos;une AMM publiée : nouvelles valeurs en vigueur à partir du{" "}
          <strong>{String(proposal.payload?.effective_from ?? "jour de la publication")}</strong>. Les anciennes restent à
          l&apos;historique de la fiche.
        </p>
      )}
      <div className="validation-split">
        <div className="table-scroll">
          <table>
            <thead>
              <tr>
                <th>Champ</th>
                <th>Valeur saisie</th>
                <th>Source</th>
                <th>Conforme</th>
              </tr>
            </thead>
            <tbody>
              {fields.map(([key, label]) => (
                <tr
                  key={key}
                  className={active === key ? "source-active" : undefined}
                >
                  <td>{label}</td>
                  <td className="small">
                    {display(CRITICAL_READERS[key]?.(proposal.payload))}
                  </td>
                  <td className="small">
                    {viewed[key] ? (
                      <button
                        type="button"
                        className="source-link"
                        onClick={() => setActive(key)}
                      >
                        doc. n° {viewed[key].document_id}, p. {viewed[key].page}
                        <span className="muted">
                          {active === key ? "affichée" : "revoir"}
                        </span>
                      </button>
                    ) : (
                      <button
                        type="button"
                        className="secondary"
                        onClick={() => view(key)}
                      >
                        Afficher la source
                      </button>
                    )}
                  </td>
                  <td>
                    <input
                      type="checkbox"
                      aria-label={`${label} conforme`}
                      disabled={!viewed[key]}
                      checked={!!confirmed[key]}
                      onChange={(e) =>
                        setConfirmed({ ...confirmed, [key]: e.target.checked })
                      }
                    />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <SourceViewer
          source={active ? viewed[active] : null}
          label={active ? proposal.critical_fields[active] : undefined}
          value={
            active
              ? display(CRITICAL_READERS[active]?.(proposal.payload))
              : undefined
          }
        />
      </div>
      {viewError && <p className="error">{viewError}</p>}
      {error && <p className="error">{error}</p>}
      <div className="row">
        <button
          disabled={busy || !allConfirmed}
          onClick={() =>
            run(`/v1/curation/proposals/${proposal.id}/first-validation`, {
              approve: true,
              confirmed_fields: Object.keys(confirmed).filter(
                (k) => confirmed[k],
              ),
            })
          }
        >
          Valider
        </button>
        <label className="field" style={{ flex: "1 1 240px" }}>
          Motif du renvoi au préparateur
          <input value={reason} onChange={(e) => setReason(e.target.value)} />
        </label>
        <button
          className="danger"
          disabled={busy || !reason.trim()}
          onClick={() =>
            run(`/v1/curation/proposals/${proposal.id}/first-validation`, {
              approve: false,
              reason,
            })
          }
        >
          Renvoyer
        </button>
      </div>
      <SourceDisputeForm
        proposal={proposal}
        documents={documents}
        viewed={Object.keys(viewed)}
      />
    </div>
  );
}

/** B : une autre source officielle contredit la source citée ; la fiche passe en litige (EXF-VAL-03). */
function SourceDisputeForm({
  proposal,
  documents,
  viewed,
}: {
  proposal: Proposal;
  documents: DocumentOut[];
  viewed: string[];
}) {
  const { busy, error, run } = useAction();
  const [field, setField] = useState("");
  const [documentId, setDocumentId] = useState("");
  const [page, setPage] = useState("1");
  const [value, setValue] = useState("");
  const [reason, setReason] = useState("");
  const ready =
    field && documentId && Number(page) >= 1 && value.trim() && reason.trim().length >= 3;
  return (
    <details>
      <summary>Signaler une discordance entre sources</summary>
      <div className="stack" style={{ marginTop: 8 }}>
        <p className="muted small">
          Une autre source officielle contredit la source citée : la fiche passe en litige et un
          responsable réglementaire arbitre.
        </p>
        <div className="grid2">
          <label className="field">
            Champ (source citée affichée)
            <select value={field} onChange={(e) => setField(e.target.value)}>
              <option value="">—</option>
              {viewed.map((k) => (
                <option key={k} value={k}>
                  {proposal.critical_fields[k] ?? k}
                </option>
              ))}
            </select>
          </label>
          <label className="field">
            Source opposée
            <select value={documentId} onChange={(e) => setDocumentId(e.target.value)}>
              <option value="">—</option>
              {documents.map((d) => (
                <option key={d.id} value={d.id}>
                  {d.title} (n° {d.id})
                </option>
              ))}
            </select>
          </label>
          <label className="field">
            Page
            <input type="number" min={1} value={page} onChange={(e) => setPage(e.target.value)} />
          </label>
          <label className="field">
            Valeur lue dans cette source
            <input value={value} onChange={(e) => setValue(e.target.value)} />
          </label>
        </div>
        <label className="field">
          Description de la discordance
          <textarea value={reason} onChange={(e) => setReason(e.target.value)} />
        </label>
        {error && <p className="error">{error}</p>}
        <div>
          <button
            className="danger"
            disabled={busy || !ready}
            onClick={() =>
              run(`/v1/curation/proposals/${proposal.id}/source-dispute`, {
                field,
                document_id: Number(documentId),
                page: Number(page),
                value,
                reason,
              })
            }
          >
            Mettre en litige
          </button>
        </div>
      </div>
    </details>
  );
}

/** C : ressaisie à l'aveugle du numéro d'AMM, des teneurs, de la posologie et des délais (RG-10). */
export function BlindEntryPanel({
  proposal,
  substances,
}: {
  proposal: Proposal;
  substances: Substance[];
}) {
  const { busy, error, run } = useAction();
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  const masked = proposal.payload as any;
  const ids: string[] = (masked?.product?.components ?? []).map(
    (c: { substance_id: string }) => c.substance_id,
  );
  const name = (id: string) =>
    substances.find((s) => s.id === id)?.inn_name ?? id;
  const [maNumber, setMaNumber] = useState("");
  const [strengths, setStrengths] = useState<Record<string, string>>({});
  const [posology, setPosology] = useState("");
  const [periods, setPeriods] = useState<WithdrawalIn[]>([]);
  const setPeriod = (i: number, patch: Partial<WithdrawalIn>) =>
    setPeriods(periods.map((w, j) => (j === i ? { ...w, ...patch } : w)));

  return (
    <div className="card stack">
      <h3 style={{ margin: 0 }}>Seconde validation à l&apos;aveugle (C)</h3>
      <p className="muted small">
        Ressaisir depuis le document source, sans voir la saisie du préparateur.
        Une discordance met la fiche en litige.
      </p>
      <div className="grid2">
        <label className="field">
          Numéro d&apos;AMM
          <input
            value={maNumber}
            onChange={(e) => setMaNumber(e.target.value)}
          />
        </label>
        {ids.map((id) => (
          <label key={id} className="field">
            Teneur de {name(id)} (telle qu&apos;écrite)
            <input
              value={strengths[id] ?? ""}
              onChange={(e) =>
                setStrengths({ ...strengths, [id]: e.target.value })
              }
            />
          </label>
        ))}
      </div>
      <label className="field">
        Posologie
        <textarea
          value={posology}
          onChange={(e) => setPosology(e.target.value)}
        />
      </label>
      <h3>Délais d&apos;attente</h3>
      {periods.map((w, i) => (
        <div key={i} className="row">
          <label className="field">
            Espèce
            <input
              value={w.species}
              onChange={(e) => setPeriod(i, { species: e.target.value })}
            />
          </label>
          <label className="field">
            Denrée
            <input
              value={w.commodity}
              onChange={(e) => setPeriod(i, { commodity: e.target.value })}
            />
          </label>
          <label className="field">
            Voie
            <input
              value={w.route ?? ""}
              onChange={(e) => setPeriod(i, { route: e.target.value || null })}
            />
          </label>
          <label className="field">
            Nature
            <select
              value={w.kind}
              onChange={(e) => {
                const kind = e.target.value as WithdrawalIn["kind"];
                setPeriod(
                  i,
                  kind === "valeur"
                    ? { kind, unit: w.unit ?? "jour" }
                    : { kind, value: null, unit: null },
                );
              }}
            >
              {WITHDRAWAL_KINDS.map((k) => (
                <option key={k}>{k}</option>
              ))}
            </select>
          </label>
          {w.kind === "valeur" && (
            <>
              <label className="field">
                Valeur
                <input
                  value={w.value ?? ""}
                  onChange={(e) => setPeriod(i, { value: e.target.value })}
                />
              </label>
              <label className="field">
                Unité
                <select
                  value={w.unit ?? "jour"}
                  onChange={(e) =>
                    setPeriod(i, {
                      unit: e.target.value as WithdrawalIn["unit"],
                    })
                  }
                >
                  {WITHDRAWAL_UNITS.map((u) => (
                    <option key={u}>{u}</option>
                  ))}
                </select>
              </label>
            </>
          )}
        </div>
      ))}
      <div>
        <button
          type="button"
          className="secondary"
          onClick={() =>
            setPeriods([
              ...periods,
              {
                species: "",
                commodity: "",
                kind: "valeur",
                value: "",
                unit: "jour",
              },
            ])
          }
        >
          Ajouter un délai
        </button>
      </div>
      {error && <p className="error">{error}</p>}
      <div>
        <button
          disabled={busy || !maNumber.trim()}
          onClick={() =>
            run(`/v1/curation/proposals/${proposal.id}/blind-entry`, {
              ma_number: maNumber,
              components: ids.map((id) => ({
                substance_id: id,
                strength_as_stated: strengths[id] ?? "",
              })),
              posology: posology || null,
              withdrawal_periods: periods,
            })
          }
        >
          Enregistrer la ressaisie
        </button>
      </div>
    </div>
  );
}

type Decision = "retenir la préparation" | "retenir la ressaisie" | "renvoyer au préparateur" | "rejeter";
type SourceCite = { document_id: number; page: number };

/** Arbitrage motivé par un responsable qui n'est aucun des acteurs de la fiche (RG-11). Un litige entre sources
 * (EXF-VAL-03) n'a pas de ressaisie : la source citée retenue, le double contrôle reprend. */
export function ArbitrationPanel({ proposal }: { proposal: Proposal }) {
  const { busy, error, run } = useAction();
  const discrepancies = proposal.discrepancies ?? [];
  const sources = discrepancies.some((d) => d.kind === "sources");
  const decisions: { value: Decision; label: string }[] = sources
    ? [
        { value: "retenir la préparation", label: "retenir la source citée (reprise du double contrôle)" },
        { value: "renvoyer au préparateur", label: "retenir l'autre source (renvoi au préparateur)" },
        { value: "rejeter", label: "rejeter" },
      ]
    : [
        { value: "retenir la préparation", label: "retenir la préparation" },
        { value: "retenir la ressaisie", label: "retenir la ressaisie" },
        { value: "renvoyer au préparateur", label: "renvoyer au préparateur" },
        { value: "rejeter", label: "rejeter" },
      ];
  const [decision, setDecision] = useState<Decision>(sources ? "retenir la préparation" : "retenir la ressaisie");
  const [reason, setReason] = useState("");
  const cite = (c: unknown) => {
    const ref = c as SourceCite | undefined;
    return ref ? ` (doc. ${ref.document_id}, p. ${ref.page})` : "";
  };
  return (
    <div className="card stack">
      <h3 style={{ margin: 0 }}>Arbitrage du litige{sources ? " entre sources" : ""}</h3>
      <div className="table-scroll">
        <table>
          <thead>
            <tr>
              <th>Champ</th>
              <th>{sources ? "Source citée (A)" : "Préparation (A)"}</th>
              <th>{sources ? "Autre source (B)" : "Ressaisie (C)"}</th>
            </tr>
          </thead>
          <tbody>
            {discrepancies.map((d, i) => (
              <tr key={i}>
                <td>{proposal.critical_fields[String(d.field)] ?? String(d.field)}</td>
                <td className="small">
                  {display(d.prepared)}
                  {cite(d.cited)}
                </td>
                <td className="small">
                  {display(d.entered)}
                  {cite(d.source)}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <fieldset className="row" style={{ border: 0, padding: 0 }}>
        <legend className="muted small">Décision</legend>
        {decisions.map(({ value: d, label }) => (
          <label
            key={d}
            className="row"
            style={{ gap: 6, alignItems: "center" }}
          >
            <input
              type="radio"
              name="decision"
              checked={decision === d}
              onChange={() => setDecision(d)}
            />
            {label}
          </label>
        ))}
      </fieldset>
      <label className="field">
        Motif (obligatoire, inscrit au journal)
        <textarea value={reason} onChange={(e) => setReason(e.target.value)} />
      </label>
      {error && <p className="error">{error}</p>}
      <div>
        <button
          disabled={busy || reason.trim().length < 3}
          onClick={() =>
            run(`/v1/curation/proposals/${proposal.id}/arbitration`, {
              decision,
              reason,
            })
          }
        >
          Arbitrer
        </button>
      </div>
    </div>
  );
}
