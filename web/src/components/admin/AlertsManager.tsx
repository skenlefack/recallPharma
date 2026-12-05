"use client";

import Link from "next/link";
import { useState } from "react";

import { CloseIcon, PlusIcon } from "@/components/icons";
import type { AdminAlert } from "@/lib/admin";
import type { Jurisdiction } from "@/lib/api";
import { bff, describe } from "@/lib/bff";

/** Double contrôle (EXF-ALR-01, CT-ALR-01) : le responsable réglementaire propose et clôt ; une seconde personne du
 * circuit de validation publie ou rejette. Sans ces droits (administration), la liste est en lecture seule. */
type Props = {
  initial: AdminAlert[];
  jurisdictions: Jurisdiction[];
  me?: string;
  canPropose?: boolean;
  canControl?: boolean;
};
type View = "à contrôler" | "ouvertes" | "closes" | "rejetées" | "toutes";
const PENDING = "en attente de contrôle";

function inView(a: AdminAlert, v: View): boolean {
  if (v === "toutes") return true;
  if (v === "à contrôler") return a.state === PENDING;
  if (v === "rejetées") return a.state === "rejetée";
  if (a.state !== "publiée") return false;
  return v === "closes" ? !!a.closed_at : !a.closed_at;
}

const TYPES = [
  "suspension d'AMM",
  "retrait d'AMM",
  "rappel de lot",
  "produit signalé falsifié ou sous-norme",
  "information de sécurité",
];
const LEVELS = [
  { value: "rouge", label: "Critique (rouge)" },
  { value: "orange", label: "À surveiller (orange)" },
  { value: "gris", label: "Information (gris)" },
];
const list = (v: FormDataEntryValue | null) =>
  String(v ?? "")
    .split(/[,;\s]+/)
    .map((s) => s.trim())
    .filter(Boolean);

export function AlertsManager({ initial, jurisdictions, me, canPropose = false, canControl = false }: Props) {
  const canManage = canPropose || canControl;
  const [alerts, setAlerts] = useState(initial);
  const [creating, setCreating] = useState(false);
  const [closing, setClosing] = useState<string | null>(null);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ tone: "ok" | "error"; text: string } | null>(null);
  const [rejecting, setRejecting] = useState<string | null>(null);
  const [view, setView] = useState<View>(initial.some((a) => a.state === PENDING) && canControl ? "à contrôler" : "ouvertes");

  const shown = alerts.filter((a) => inView(a, view));

  async function publish(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const target = e.currentTarget;
    const f = new FormData(target);
    const body = {
      type: f.get("type"),
      level: f.get("level"),
      jurisdictions: f.getAll("jurisdictions").map(String),
      authorisation_ids: list(f.get("authorisation_ids")),
      batch_numbers: list(f.get("batch_numbers")),
      unlisted_product: String(f.get("unlisted_product") ?? "") || null,
      text: f.get("text"),
    };
    if (!body.jurisdictions.length) {
      setMessage({ tone: "error", text: "Choisir au moins une juridiction." });
      return;
    }
    setBusy(true);
    setMessage(null);
    try {
      const created = await bff<AdminAlert>("/v1/admin/alerts", { method: "POST", body: JSON.stringify(body) });
      setAlerts((all) => [created, ...all]);
      setView("à contrôler");
      setCreating(false);
      target.reset();
      setMessage({ tone: "ok", text: `Alerte ${created.id} proposée : elle paraîtra après le contrôle d'une seconde personne.` });
    } catch (err) {
      setMessage({ tone: "error", text: describe(err) });
    } finally {
      setBusy(false);
    }
  }

  async function control(a: AdminAlert, approve: boolean) {
    setBusy(true);
    setMessage(null);
    try {
      const done = await bff<AdminAlert>(`/v1/admin/alerts/${a.id}/control`, {
        method: "POST",
        body: JSON.stringify({ approve, reason: approve ? null : reason }),
      });
      setAlerts((all) => all.map((x) => (x.id === a.id ? done : x)));
      setRejecting(null);
      setReason("");
      setMessage({ tone: "ok", text: approve ? `Alerte ${a.id} publiée.` : `Alerte ${a.id} rejetée.` });
    } catch (err) {
      setMessage({ tone: "error", text: describe(err) });
    } finally {
      setBusy(false);
    }
  }

  async function close(a: AdminAlert) {
    setBusy(true);
    setMessage(null);
    try {
      const closed = await bff<AdminAlert>(`/v1/admin/alerts/${a.id}/close`, { method: "POST", body: JSON.stringify({ reason }) });
      setAlerts((all) => all.map((x) => (x.id === a.id ? closed : x)));
      setClosing(null);
      setReason("");
      setMessage({ tone: "ok", text: `Alerte ${a.id} close.` });
    } catch (err) {
      setMessage({ tone: "error", text: describe(err) });
    } finally {
      setBusy(false);
    }
  }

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

      <div className="admin-toolbar">
        <div className="admin-tabs" role="tablist" aria-label="Filtrer les alertes">
          {(["à contrôler", "ouvertes", "closes", "rejetées", "toutes"] as const).map((v) => (
            <button key={v} type="button" role="tab" aria-selected={view === v} onClick={() => setView(v)}>
              {v[0].toUpperCase() + v.slice(1)}
              <span>{alerts.filter((a) => inView(a, v)).length}</span>
            </button>
          ))}
        </div>
        {canPropose && (
          <button type="button" id="nouvelle" className="admin-btn primary" onClick={() => setCreating((c) => !c)}>
            <PlusIcon size={16} /> Proposer une alerte
          </button>
        )}
      </div>

      {creating && canPropose && (
        <form className="admin-card admin-form" onSubmit={publish}>
          <h2>Nouvelle alerte</h2>
          <div className="admin-form-row">
            <label>
              Type
              <select name="type" required>
                {TYPES.map((t) => (
                  <option key={t}>{t}</option>
                ))}
              </select>
            </label>
            <label>
              Niveau
              <select name="level" required>
                {LEVELS.map((l) => (
                  <option key={l.value} value={l.value}>
                    {l.label}
                  </option>
                ))}
              </select>
            </label>
          </div>
          <fieldset className="admin-roles">
            <legend>Juridictions concernées</legend>
            {jurisdictions.map((j) => (
              <label key={j.code} className="admin-role-check">
                <input type="checkbox" name="jurisdictions" value={j.code} />
                <span>{j.name}</span>
              </label>
            ))}
          </fieldset>
          <div className="admin-form-row">
            <label>
              AMM concernées (identifiants, séparés par des virgules)
              <input name="authorisation_ids" placeholder="amm-001, amm-002" />
            </label>
            <label>
              Numéros de lot
              <input name="batch_numbers" placeholder="L27-0412" />
            </label>
          </div>
          <label>
            Produit sans AMM (falsification)
            <input name="unlisted_product" placeholder="Nom du produit signalé" />
          </label>
          <label>
            Texte publié
            <textarea name="text" required minLength={10} maxLength={2000} rows={3} placeholder="Description de l'alerte, conduite à tenir…" />
          </label>
          <div className="admin-form-actions">
            <button type="button" className="admin-btn" onClick={() => setCreating(false)}>
              Annuler
            </button>
            <button type="submit" className="admin-btn primary" disabled={busy}>
              Proposer
            </button>
          </div>
        </form>
      )}

      <div className="admin-card admin-table-card">
        <table className="admin-table">
          <thead>
            <tr>
              <th>Alerte</th>
              <th>Juridictions</th>
              <th>Publiée</th>
              <th>État</th>
              {canManage && <th className="right">Action</th>}
            </tr>
          </thead>
          <tbody>
            {shown.map((a) => (
              <tr key={a.id}>
                <td>
                  <div className="admin-alert-cell">
                    <span className={`admin-level ${a.level}`} aria-hidden />
                    <div>
                      <strong>{a.type}</strong> <span className="mono small muted">{a.id}</span>
                      <div className="small">{a.text}</div>
                      {a.authorisation_ids.length > 0 && (
                        <div className="small">
                          {a.authorisation_ids.map((id) => (
                            <Link key={id} href={`/amm/${id}`} className="admin-chip link">
                              {id}
                            </Link>
                          ))}
                        </div>
                      )}
                    </div>
                  </div>
                </td>
                <td className="small">{a.jurisdictions.join(", ")}</td>
                <td className="small">{a.published_at}</td>
                <td>
                  <span
                    className={`admin-state ${a.state !== "publiée" || a.closed_at ? "off" : a.level === "rouge" ? "danger" : "pending"}`}
                  >
                    {a.state === PENDING
                      ? "À contrôler"
                      : a.state === "rejetée"
                        ? "Rejetée"
                        : a.closed_at
                          ? `Close le ${a.closed_at}`
                          : "Ouverte"}
                  </span>
                  <div className="small muted">
                    proposée par {a.proposed_by ?? "le circuit"}
                    {a.checked_by && ` · contrôlée par ${a.checked_by}`}
                    {a.check_reason && ` · ${a.check_reason}`}
                  </div>
                </td>
                {canManage && (
                  <td className="right">
                    {a.state === PENDING &&
                      canControl &&
                      (a.proposed_by === me ? (
                        <span className="small muted">Contrôle par une seconde personne</span>
                      ) : rejecting === a.id ? (
                        <div className="admin-close-form">
                          <input
                            value={reason}
                            onChange={(e) => setReason(e.target.value)}
                            placeholder="Motif du rejet"
                            aria-label={`Motif du rejet de ${a.id}`}
                          />
                          <button type="button" className="admin-btn" disabled={busy || reason.trim().length < 5} onClick={() => control(a, false)}>
                            Rejeter
                          </button>
                          <button type="button" className="admin-icon-btn" onClick={() => setRejecting(null)} aria-label="Annuler">
                            <CloseIcon size={14} />
                          </button>
                        </div>
                      ) : (
                        <div className="row" style={{ justifyContent: "flex-end", gap: 6 }}>
                          <button type="button" className="admin-btn primary" disabled={busy} onClick={() => control(a, true)}>
                            Publier
                          </button>
                          <button type="button" className="admin-btn" onClick={() => setRejecting(a.id)}>
                            Rejeter…
                          </button>
                        </div>
                      ))}
                    {a.state === "publiée" &&
                      canPropose &&
                      !a.closed_at &&
                      (closing === a.id ? (
                        <div className="admin-close-form">
                          <input
                            value={reason}
                            onChange={(e) => setReason(e.target.value)}
                            placeholder="Motif de clôture"
                            aria-label={`Motif de clôture de ${a.id}`}
                          />
                          <button type="button" className="admin-btn primary" disabled={busy || reason.trim().length < 5} onClick={() => close(a)}>
                            Clore
                          </button>
                          <button type="button" className="admin-icon-btn" onClick={() => setClosing(null)} aria-label="Annuler">
                            <CloseIcon size={14} />
                          </button>
                        </div>
                      ) : (
                        <button type="button" className="admin-btn" onClick={() => setClosing(a.id)}>
                          Clore…
                        </button>
                      ))}
                  </td>
                )}
              </tr>
            ))}
          </tbody>
        </table>
        {shown.length === 0 && <p className="muted admin-empty">Aucune alerte dans cette vue.</p>}
      </div>
    </div>
  );
}
