"use client";

import { Fragment, useMemo, useState } from "react";

import { CheckShieldIcon, CloseIcon, KeyIcon, PlusIcon, PowerIcon, SearchIcon, UsersIcon } from "@/components/icons";
import type { AdminAccount } from "@/lib/admin";
import type { Jurisdiction } from "@/lib/api";
import { bff, describe } from "@/lib/bff";

type Props = {
  initial: AdminAccount[];
  roles: string[];
  jurisdictions: Jurisdiction[];
  canManage: boolean;
  selfId: string;
};

type Pending = { account: AdminAccount; kind: "toggle" | "reset" | "mfa" };

const PENDING_LABELS: Record<Pending["kind"], (a: AdminAccount) => string> = {
  toggle: (a) => `${a.active ? "Désactiver" : "Réactiver"} ${a.display_name}`,
  reset: (a) => `Réinitialiser le mot de passe de ${a.display_name}`,
  mfa: (a) => `Réinitialiser la double authentification de ${a.display_name}`,
};

const sameSet = (a: string[], b: string[]) => a.length === b.length && a.every((x) => b.includes(x));

const initials = (name: string) =>
  name
    .split(/\s+/)
    .filter((w) => /^\p{L}/u.test(w))
    .map((w) => w[0])
    .join("")
    .slice(0, 2)
    .toUpperCase();

export function AccountsManager({ initial, roles, jurisdictions, canManage, selfId }: Props) {
  const [accounts, setAccounts] = useState(initial);
  const [filter, setFilter] = useState("");
  const [role, setRole] = useState("");
  const [editing, setEditing] = useState<string | null>(null);
  const [draftRoles, setDraftRoles] = useState<string[]>([]);
  const [draftScope, setDraftScope] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ tone: "ok" | "error"; text: string; secret?: string } | null>(null);
  const [creating, setCreating] = useState(false);
  const [pending, setPending] = useState<Pending | null>(null);
  const [reason, setReason] = useState(""); // RG-33 : toute modification d'un compte est motivée et journalisée
  const motivated = reason.trim().length >= 5;

  const shown = useMemo(() => {
    const f = filter.trim().toLowerCase();
    return accounts.filter(
      (a) =>
        (!f || a.display_name.toLowerCase().includes(f) || a.login.includes(f) || a.id.includes(f)) &&
        (!role || a.roles.includes(role)),
    );
  }, [accounts, filter, role]);

  const replace = (a: AdminAccount) => setAccounts((all) => all.map((x) => (x.id === a.id ? a : x)));

  async function run<T>(action: () => Promise<T>, ok: (r: T) => void) {
    setBusy(true);
    setMessage(null);
    try {
      ok(await action());
      setReason("");
      setPending(null);
    } catch (e) {
      setMessage({ tone: "error", text: describe(e) });
    } finally {
      setBusy(false);
    }
  }

  // Rôles (annuaire) et périmètre (RecallPharma) se modifient ensemble ; seul ce qui a changé est envoyé.
  const save = (a: AdminAccount) =>
    run(
      async () => {
        let r = a;
        if (!sameSet(draftRoles, a.roles))
          r = await bff<AdminAccount>(`/v1/admin/accounts/${a.id}/roles`, {
            method: "PUT",
            body: JSON.stringify({ roles: draftRoles, reason }),
          });
        if (!sameSet(draftScope, a.jurisdictions ?? []))
          r = await bff<AdminAccount>(`/v1/admin/accounts/${a.id}/jurisdictions`, {
            method: "PUT",
            body: JSON.stringify({ jurisdictions: draftScope, reason }),
          });
        return r;
      },
      (r) => {
        replace(r);
        setEditing(null);
        setMessage({ tone: "ok", text: `Rôles et périmètre de ${r.display_name} mis à jour.` });
      },
    );

  const jurisdictionLabel = (j: Jurisdiction) => <span>{`${j.name} (${j.code})`}</span>;

  const toggle = (a: AdminAccount) =>
    run(
      () =>
        bff<AdminAccount>(`/v1/admin/accounts/${a.id}/active`, {
          method: "POST",
          body: JSON.stringify({ active: !a.active, reason }),
        }),
      (r) => {
        replace(r);
        setMessage({ tone: "ok", text: `${r.display_name} : compte ${r.active ? "réactivé" : "désactivé (sessions fermées)"}.` });
      },
    );

  const resetMfa = (a: AdminAccount) =>
    run(
      () => bff<AdminAccount>(`/v1/admin/accounts/${a.id}/mfa-reset`, { method: "POST", body: JSON.stringify({ reason }) }),
      (r) => {
        replace(r);
        setMessage({ tone: "ok", text: `Double authentification de ${r.display_name} retirée : à réactiver par l'utilisateur.` });
      },
    );

  const reset = (a: AdminAccount) =>
    run(
      () =>
        bff<{ temporary_password: string }>(`/v1/admin/accounts/${a.id}/password-reset`, {
          method: "POST",
          body: JSON.stringify({ reason }),
        }),
      (r) =>
        setMessage({
          tone: "ok",
          text: `Nouveau mot de passe provisoire de ${a.display_name}, à transmettre par un canal sûr :`,
          secret: r.temporary_password,
        }),
    );

  const ACTIONS = { toggle, reset, mfa: resetMfa };
  const ask = (account: AdminAccount, kind: Pending["kind"]) => {
    setEditing(null);
    setReason("");
    setPending({ account, kind });
  };

  async function create(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = new FormData(e.currentTarget);
    const body = {
      login: String(form.get("login")),
      display_name: String(form.get("display_name")),
      roles: form.getAll("roles").map(String),
      jurisdictions: form.getAll("jurisdictions").map(String),
      reason: String(form.get("reason") ?? "").trim() || null,
    };
    if (!body.roles.length) {
      setMessage({ tone: "error", text: "Choisir au moins un rôle." });
      return;
    }
    const target = e.currentTarget;
    await run(
      () => bff<AdminAccount & { temporary_password: string }>("/v1/admin/accounts", { method: "POST", body: JSON.stringify(body) }),
      (r) => {
        setAccounts((all) => [...all, r]);
        setCreating(false);
        target.reset();
        setMessage({
          tone: "ok",
          text: `Compte ${r.id} créé pour ${r.display_name}. Mot de passe provisoire, affiché une seule fois :`,
          secret: r.temporary_password,
        });
      },
    );
  }

  return (
    <div className="admin-stack">
      {message && (
        <div className={`admin-flash ${message.tone}`} role="status">
          <span>{message.text}</span>
          {message.secret && <code className="admin-secret">{message.secret}</code>}
          <button type="button" className="admin-icon-btn" onClick={() => setMessage(null)} aria-label="Fermer">
            <CloseIcon size={14} />
          </button>
        </div>
      )}

      <div className="admin-toolbar">
        <label className="admin-search">
          <SearchIcon size={16} />
          <input value={filter} onChange={(e) => setFilter(e.target.value)} placeholder="Nom, e-mail ou identifiant" aria-label="Filtrer les comptes" />
        </label>
        <select value={role} onChange={(e) => setRole(e.target.value)} aria-label="Filtrer par rôle" className="admin-select">
          <option value="">Tous les rôles</option>
          {roles.map((r) => (
            <option key={r}>{r}</option>
          ))}
        </select>
        <span className="muted small">
          {shown.length} compte{shown.length > 1 ? "s" : ""}
        </span>
        {canManage && (
          <button type="button" id="nouveau" className="admin-btn primary" onClick={() => setCreating((v) => !v)}>
            <PlusIcon size={16} /> Nouveau compte
          </button>
        )}
      </div>


      {creating && canManage && (
        <form className="admin-card admin-form" onSubmit={create}>
          <h2>Nouveau compte</h2>
          <div className="admin-form-row">
            <label>
              Nom affiché
              <input name="display_name" required minLength={2} placeholder="Prénom Nom" />
            </label>
            <label>
              Adresse e-mail (identifiant)
              <input name="login" type="email" required placeholder="nom@organisation.fr" />
            </label>
          </div>
          <fieldset className="admin-roles">
            <legend>Rôles</legend>
            {roles.map((r) => (
              <label key={r} className="admin-role-check">
                <input type="checkbox" name="roles" value={r} />
                <span>{r}</span>
              </label>
            ))}
          </fieldset>
          <fieldset className="admin-roles">
            <legend>Périmètre d&apos;écriture</legend>
            {jurisdictions.map((j) => (
              <label key={j.code} className="admin-role-check">
                <input type="checkbox" name="jurisdictions" value={j.code} />
                {jurisdictionLabel(j)}
              </label>
            ))}
          </fieldset>
          <label>
            Motif (facultatif)
            <input name="reason" maxLength={500} placeholder="Inscrit au journal d'audit" />
          </label>
          <p className="small muted">
            Juridictions où le compte prépare, valide et publie des alertes ; aucune case cochée : toutes. Un mot de passe
            provisoire est généré et affiché une seule fois après la création.
          </p>
          <div className="admin-form-actions">
            <button type="button" className="admin-btn" onClick={() => setCreating(false)}>
              Annuler
            </button>
            <button type="submit" className="admin-btn primary" disabled={busy}>
              Créer le compte
            </button>
          </div>
        </form>
      )}

      <div className="admin-card admin-table-card">
        <table className="admin-table">
          <thead>
            <tr>
              <th>Compte</th>
              <th>Rôles</th>
              <th>Périmètre</th>
              <th>État</th>
              {canManage && <th className="right">Actions</th>}
            </tr>
          </thead>
          <tbody>
            {shown.map((a) => (
              <Fragment key={a.id}>
                <tr className={a.active ? undefined : "inactive"}>
                  <td>
                    <div className="admin-person">
                      <span className="admin-avatar" aria-hidden>
                        {initials(a.display_name)}
                      </span>
                      <div>
                        <strong>{a.display_name}</strong>
                        <span className="small muted">
                          {a.login} · <span className="mono">{a.id}</span>
                          {a.id === selfId && " · vous"}
                        </span>
                      </div>
                    </div>
                  </td>
                  <td>
                    {editing === a.id ? (
                      <div className="admin-roles inline">
                        {roles.map((r) => (
                          <label key={r} className="admin-role-check">
                            <input
                              type="checkbox"
                              checked={draftRoles.includes(r)}
                              onChange={(e) =>
                                setDraftRoles((d) => (e.target.checked ? [...d, r] : d.filter((x) => x !== r)))
                              }
                            />
                            <span>{r}</span>
                          </label>
                        ))}
                      </div>
                    ) : (
                      <div className="admin-chips">
                        {a.roles.map((r) => (
                          <span key={r} className="admin-chip">
                            {r}
                          </span>
                        ))}
                      </div>
                    )}
                  </td>
                  <td>
                    {editing === a.id ? (
                      <div className="admin-roles inline">
                        {jurisdictions.map((j) => (
                          <label key={j.code} className="admin-role-check">
                            <input
                              type="checkbox"
                              checked={draftScope.includes(j.code)}
                              onChange={(e) =>
                                setDraftScope((d) => (e.target.checked ? [...d, j.code] : d.filter((x) => x !== j.code)))
                              }
                            />
                            {jurisdictionLabel(j)}
                          </label>
                        ))}
                        <span className="small muted">Aucune case cochée : toutes.</span>
                        <input
                          value={reason}
                          onChange={(e) => setReason(e.target.value)}
                          placeholder="Motif (inscrit au journal)"
                          aria-label={`Motif de la modification de ${a.display_name}`}
                          maxLength={500}
                        />
                        <div className="admin-form-actions">
                          <button type="button" className="admin-btn" onClick={() => setEditing(null)}>
                            Annuler
                          </button>
                          <button type="button" className="admin-btn primary" disabled={busy || !draftRoles.length || !motivated}
                            onClick={() => save(a)}
                          >
                            Enregistrer
                          </button>
                        </div>
                      </div>
                    ) : (
                      <div className="admin-chips">
                        {a.jurisdictions?.length ? (
                          a.jurisdictions.map((j) => (
                            <span key={j} className="admin-chip mono">
                              {j}
                            </span>
                          ))
                        ) : (
                          <span className="small muted">Toutes</span>
                        )}
                      </div>
                    )}
                  </td>
                  <td>
                    <span className={`admin-state ${a.active ? "on" : "off"}`}>{a.active ? "Actif" : "Désactivé"}</span>
                    {a.mfa_enabled && (
                      <span className="admin-state mfa" title="Double authentification active">
                        2FA
                      </span>
                    )}
                  </td>
                  {canManage && (
                    <td className="right">
                      <div className="admin-row-actions">
                        <button
                          type="button"
                          className="admin-icon-btn"
                          title="Modifier les rôles et le périmètre"
                          aria-label={`Modifier les rôles et le périmètre de ${a.display_name}`}
                          disabled={busy}
                          onClick={() => {
                            setPending(null);
                            setReason("");
                            setEditing(a.id);
                            setDraftRoles(a.roles);
                            setDraftScope(a.jurisdictions ?? []);
                          }}
                        >
                          <UsersIcon size={16} />
                        </button>
                        <button
                          type="button"
                          className="admin-icon-btn"
                          title="Réinitialiser le mot de passe"
                          aria-label={`Réinitialiser le mot de passe de ${a.display_name}`}
                          disabled={busy}
                          onClick={() => ask(a, "reset")}
                        >
                          <KeyIcon size={16} />
                        </button>
                        {a.mfa_enabled && (
                          <button
                            type="button"
                            className="admin-icon-btn"
                            title="Réinitialiser la double authentification (téléphone perdu)"
                            aria-label={`Réinitialiser la double authentification de ${a.display_name}`}
                            disabled={busy}
                            onClick={() => ask(a, "mfa")}
                          >
                            <CheckShieldIcon size={16} />
                          </button>
                        )}
                        <button
                          type="button"
                          className={`admin-icon-btn ${a.active ? "danger" : "ok"}`}
                          title={a.active ? "Désactiver" : "Réactiver"}
                          aria-label={`${a.active ? "Désactiver" : "Réactiver"} ${a.display_name}`}
                          disabled={busy || a.id === selfId}
                          onClick={() => ask(a, "toggle")}
                        >
                          <PowerIcon size={16} />
                        </button>
                      </div>
                    </td>
                  )}
                </tr>
                {pending?.account.id === a.id && (
                  <tr className="admin-confirm-row">
                    <td colSpan={5}>
                      <form
                        className="admin-confirm"
                        onSubmit={(e) => {
                          e.preventDefault();
                          void ACTIONS[pending.kind](a);
                        }}
                      >
                        <strong>{PENDING_LABELS[pending.kind](a)}</strong>
                        <input
                          value={reason}
                          onChange={(e) => setReason(e.target.value)}
                          required
                          minLength={5}
                          maxLength={500}
                          placeholder="Motif, inscrit au journal d'audit"
                          aria-label="Motif"
                          autoFocus
                        />
                        <button type="button" className="admin-btn" onClick={() => setPending(null)}>
                          Annuler
                        </button>
                        <button type="submit" className="admin-btn primary" disabled={busy || !motivated}>
                          Confirmer
                        </button>
                      </form>
                    </td>
                  </tr>
                )}
              </Fragment>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
