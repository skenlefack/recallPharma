import { AccountsManager } from "@/components/admin/AccountsManager";
import { type AdminAccount, type Overview } from "@/lib/admin";
import { type Jurisdiction, api, currentAccount } from "@/lib/api";

export default async function AdminAccounts() {
  const [accounts, roles, jurisdictions, overview, me] = await Promise.all([
    api<AdminAccount[]>("/v1/admin/accounts"),
    api<string[]>("/v1/admin/roles"),
    api<Jurisdiction[]>("/v1/jurisdictions"),
    api<Overview>("/v1/admin/overview"),
    currentAccount(),
  ]);
  return (
    <>
      <header className="admin-head">
        <div>
          <span className="section-kicker">Annuaire</span>
          <h1>Comptes et rôles</h1>
          <p className="muted">
            Les comptes sont tenus dans Keycloak, le périmètre d&apos;écriture (juridictions) par RecallPharma. Chaque
            création, changement de rôle ou de périmètre, désactivation et écriture refusée hors périmètre est tracée dans
            le journal d&apos;audit.
          </p>
        </div>
      </header>
      <AccountsManager
        initial={accounts}
        roles={roles}
        jurisdictions={jurisdictions}
        canManage={overview.permissions.includes("comptes")}
        selfId={me?.id ?? ""}
      />
    </>
  );
}
