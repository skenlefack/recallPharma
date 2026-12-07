import Link from "next/link";
import { redirect } from "next/navigation";

import { PageBanner } from "@/components/PageBanner";
import { ReferenceManager } from "@/components/ReferenceManager";
import { type ProductRow, type Substance, api, currentAccount } from "@/lib/api";

/** Référentiel (CU-01, EXF-REF-03) : substances avec synonymes, codes et classement antimicrobien ; présentations des
 * produits, dont la quantité de substance active est calculée (RG-31). */
export default async function ReferencePage() {
  const me = await currentAccount();
  if (!me) redirect("/connexion?next=/validation/referentiel");
  const [substances, products] = await Promise.all([
    api<Substance[]>("/v1/substances"),
    me.can_curate ? api<ProductRow[]>("/v1/curation/products") : Promise.resolve([] as ProductRow[]),
  ]);
  return (
    <>
      <p className="small">
        <Link href="/validation">← Validation</Link>
      </p>
      <PageBanner eyebrow="Back-office" title="Référentiel">
        Substances actives (dénomination commune, synonymes, numéro CAS, code ATCvet, classement des antimicrobiens avec la
        version des listes de l&apos;OMS et de l&apos;OMSA) et présentations des produits. Un code ATCvet absent de
        l&apos;index chargé est refusé ; chaque création ou modification est inscrite au journal d&apos;audit.
      </PageBanner>
      <ReferenceManager
        substances={substances}
        products={products}
        canEditSubstances={me.can_curate && !me.jurisdictions?.length}
        canEditPresentations={me.can_curate}
      />
    </>
  );
}
