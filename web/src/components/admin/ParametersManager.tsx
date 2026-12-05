"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import { CloseIcon } from "@/components/icons";
import type { Jurisdiction, Schemas } from "@/lib/api";
import { bff, describe } from "@/lib/bff";

type Parameters = Schemas["ParametersOut"];
type Parameter = Schemas["ParameterOut"];
type Change = Schemas["ParameterChangeOut"];
type Props = { data: Parameters; jurisdictions: Jurisdiction[]; canManage: boolean; selfId: string };

const PENDING = "en attente d'approbation";
const STATE_CLASS: Record<string, string> = { [PENDING]: "pending", approuvé: "on", rejeté: "off" };

/** EXF-ADM-04, CU-37 : proposer une version d'un paramètre ; un second administrateur fonctionnel l'approuve. */
/** Valeur lisible selon le type : jours, années (0 : illimitée), liste de substances ou texte. */
function shown(kind: string, value: unknown): string {
  if (kind === "jours") return `${value} jours`;
  if (kind === "années") return Number(value) === 0 ? "durée illimitée" : `${value} ans`;
  if (kind === "substances") return Array.isArray(value) && value.length ? value.join(", ") : "aucune substance interdite";
  return String(value);
}

export function ParametersManager({ data, jurisdictions, canManage, selfId }: Props) {
  const router = useRouter();
  const [changes, setChanges] = useState(data.changes); // tenues ici : la liste suit sans attendre le rafraîchissement
  const [editing, setEditing] = useState<string | null>(null);
  const [deciding, setDeciding] = useState<number | null>(null);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ tone: "ok" | "error"; text: string } | null>(null);

  const label = (key: string) => data.parameters.find((p) => p.key === key)?.label ?? key;
  const scope = (code: string | null) =>
    code === null ? "Toutes les juridictions" : (jurisdictions.find((j) => j.code === code)?.name ?? code);
  const pending = changes.filter((c) => c.state === PENDING);
  const history = changes.filter((c) => c.state !== PENDING);

  async function run(action: () => Promise<Change>, ok: (c: Change) => string) {
    setBusy(true);
    setMessage(null);
    try {
      const c = await action();
      setChanges((all) => [c, ...all.filter((x) => x.id !== c.id)]);
      setMessage({ tone: "ok", text: ok(c) });
      setEditing(null);
      setDeciding(null);
      setReason("");
      router.refresh(); // valeurs en vigueur, si la date d'effet est aujourd'hui
    } catch (e) {
      setMessage({ tone: "error", text: describe(e) });
    } finally {
      setBusy(false);
    }
  }

  function propose(p: Parameter, e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const f = new FormData(e.currentTarget);
    const body = {
      key: p.key,
      jurisdiction: p.per_jurisdiction ? String(f.get("jurisdiction")) : null,
      value:
        p.kind === "jours" || p.kind === "années"
          ? Number(f.get("value"))
          : p.kind === "substances"
            ? String(f.get("value") ?? "")
                .split(/[,;]+/)
                .map((x) => x.trim())
                .filter(Boolean)
            : String(f.get("value")),
      effective_from: String(f.get("effective_from")),
      reason: String(f.get("reason")),
    };
    void run(
      () => bff<Change>("/v1/admin/parameters/changes", { method: "POST", body: JSON.stringify(body) }),
      (c) => `Changement n° ${c.id} proposé : sans effet tant qu'un second administrateur fonctionnel ne l'a pas approuvé.`,
    );
  }

  const decide = (c: Change, approve: boolean) =>
    run(
      () =>
        bff<Change>(`/v1/admin/parameters/changes/${c.id}/decision`, {
          method: "POST",
          body: JSON.stringify({ approve, reason: reason.trim() || null }),
        }),
      (r) =>
        approve
          ? `Changement n° ${r.id} approuvé : il s'applique à partir du ${r.effective_from}.`
          : `Changement n° ${r.id} rejeté.`,
    );

  return (
    <div className="admin-stack">
      {message && (
        <div className={`admin-flash ${message.tone}`} role="status">
          <span>{message.text}</span>
          <button type="button" className="admin-icon-btn" onClick={() => setMessage(null)} aria-label="Fermer">
            <CloseIcon size={14} />
          </button>
        </div>
      )}

      <section className="admin-card">
        <h2>En attente d&apos;approbation</h2>
        {pending.length === 0 ? (
          <p className="muted small">Aucun changement en attente.</p>
        ) : (
          <ul className="param-changes">
            {pending.map((c) => (
              <li key={c.id}>
                <div>
                  <strong>{label(c.key)}</strong> · {scope(c.jurisdiction)} · à partir du {c.effective_from}
                  <div className="param-value">{shown(data.parameters.find((x) => x.key === c.key)?.kind ?? "texte", c.value)}</div>
                  <div className="small muted">
                    Proposé par {c.proposed_by} : {c.reason}
                  </div>
                </div>
                {canManage &&
                  (c.proposed_by === selfId ? (
                    <span className="small muted">En attente d&apos;un second administrateur fonctionnel</span>
                  ) : deciding === c.id ? (
                    <div className="admin-close-form">
                      <input
                        value={reason}
                        onChange={(e) => setReason(e.target.value)}
                        placeholder="Motif (obligatoire pour rejeter)"
                        aria-label={`Motif de la décision sur le changement ${c.id}`}
                      />
                      <button type="button" className="admin-btn primary" disabled={busy} onClick={() => decide(c, true)}>
                        Approuver
                      </button>
                      <button
                        type="button"
                        className="admin-btn"
                        disabled={busy || reason.trim().length < 5}
                        onClick={() => decide(c, false)}
                      >
                        Rejeter
                      </button>
                      <button type="button" className="admin-icon-btn" onClick={() => setDeciding(null)} aria-label="Annuler">
                        <CloseIcon size={14} />
                      </button>
                    </div>
                  ) : (
                    <button type="button" className="admin-btn" onClick={() => setDeciding(c.id)}>
                      Décider…
                    </button>
                  ))}
              </li>
            ))}
          </ul>
        )}
      </section>

      {data.parameters.map((p) => (
        <section key={p.key} className="admin-card" aria-labelledby={`param-${p.key}`}>
          <div className="param-head">
            <h2 id={`param-${p.key}`}>{p.label}</h2>
            <span className="admin-chip">{p.rule}</span>
            {canManage && editing !== p.key && (
              <button type="button" className="admin-btn" onClick={() => setEditing(p.key)}>
                Proposer un changement
              </button>
            )}
          </div>
          <table className="admin-table">
            <tbody>
              {p.values.map((v) => (
                <tr key={v.jurisdiction ?? "*"}>
                  <td className="small">{scope(v.jurisdiction)}</td>
                  <td className="param-value">
                    {shown(p.kind, v.value)}
                    {v.is_default && <span className="small muted"> · valeur par défaut</span>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {editing === p.key && (
            <form className="admin-form" onSubmit={(e) => propose(p, e)}>
              <div className="admin-form-row">
                {p.per_jurisdiction && (
                  <label>
                    Juridiction
                    <select name="jurisdiction" required>
                      {jurisdictions.map((j) => (
                        <option key={j.code} value={j.code}>
                          {j.name}
                        </option>
                      ))}
                    </select>
                  </label>
                )}
                {p.kind === "années" && (
                  <label>
                    Nouvelle durée (années ; 0 : illimitée)
                    <input name="value" type="number" required min={0} max={p.maximum ?? undefined} defaultValue={Number(p.values[0]?.value)} />
                  </label>
                )}
                {p.kind === "jours" && (
                  <label>
                    Nouvelle valeur (jours)
                    <input
                      name="value"
                      type="number"
                      required
                      min={p.minimum ?? undefined}
                      max={p.maximum ?? undefined}
                      defaultValue={Number(p.values[0]?.value)}
                    />
                  </label>
                )}
                <label>
                  Date d&apos;effet
                  <input name="effective_from" type="date" required min={data.as_of} defaultValue={data.as_of} />
                </label>
              </div>
              {p.kind === "substances" && (
                <label>
                  Nouvelle liste (dénominations communes, séparées par des virgules ; vide : aucune substance interdite)
                  <input name="value" placeholder="chloramphénicol, colistine" />
                </label>
              )}
              {p.kind === "texte" && (
                <label>
                  Nouveau texte
                  <textarea name="value" required minLength={10} maxLength={500} rows={3} defaultValue={String(p.values[0]?.value)} />
                </label>
              )}
              <label>
                Motif
                <input name="reason" required minLength={5} maxLength={500} placeholder="Pourquoi ce changement" />
              </label>
              <div className="admin-form-actions">
                <button type="button" className="admin-btn" onClick={() => setEditing(null)}>
                  Annuler
                </button>
                <button type="submit" className="admin-btn primary" disabled={busy}>
                  Soumettre à approbation
                </button>
              </div>
            </form>
          )}
        </section>
      ))}

      {history.length > 0 && (
        <section className="admin-card admin-table-card">
          <table className="admin-table">
            <caption className="param-caption">Versions décidées</caption>
            <thead>
              <tr>
                <th>Paramètre</th>
                <th>Valeur</th>
                <th>Effet</th>
                <th>État</th>
              </tr>
            </thead>
            <tbody>
              {history.map((c) => (
                <tr key={c.id}>
                  <td className="small">
                    <strong>{label(c.key)}</strong>
                    <div className="muted">{scope(c.jurisdiction)}</div>
                  </td>
                  <td className="small">{shown(data.parameters.find((x) => x.key === c.key)?.kind ?? "texte", c.value)}</td>
                  <td className="small">{c.effective_from}</td>
                  <td>
                    <span className={`admin-state ${STATE_CLASS[c.state] ?? ""}`}>{c.state}</span>
                    <div className="small muted">
                      {c.proposed_by} → {c.decided_by}
                      {c.decision_reason && ` : ${c.decision_reason}`}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      )}
    </div>
  );
}
