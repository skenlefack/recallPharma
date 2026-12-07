import Link from "next/link";
import { notFound } from "next/navigation";

import { Banners } from "@/components/regulatory";
import { ApiError, type SubstanceSheet, api, query } from "@/lib/api";

type Props = { params: Promise<{ id: string }> };

/** Fiche d'une substance (EXF-REF-01, EXF-AMR-01, CT-AMR-01) : codes, synonymes, classement antimicrobien avec la
 * version de chaque liste. La catégorie de l'OMSA est informative ; seul le classement de l'OMS déclenche un bandeau
 * (RG-20). */
export default async function SubstancePage({ params }: Props) {
  const { id } = await params;
  let s: SubstanceSheet;
  try {
    s = await api<SubstanceSheet>(`/v1/substances/${encodeURIComponent(id)}`);
  } catch (e) {
    if (e instanceof ApiError && e.status === 404) notFound();
    throw e;
  }
  const name = s.inn_name[0].toUpperCase() + s.inn_name.slice(1);
  return (
    <>
      <p className="breadcrumb">
        <Link href="/">Recherche</Link> / Substances / {name}
      </p>
      <div className="card sheet-head">
        <div className="eyebrow">Fiche substance · {s.is_antimicrobial ? "antimicrobien" : "substance active"}</div>
        <h1>{name}</h1>
        {s.synonyms.length > 0 && (
          <p className="muted" style={{ margin: "0 0 14px" }}>
            Autres noms : {s.synonyms.join(", ")}
          </p>
        )}
        <Banners banners={s.banners} />
        <dl className="facts">
          <div>
            <dt>Code ATCvet</dt>
            <dd className="mono">{s.atcvet_code ?? "—"}</dd>
          </div>
          <div>
            <dt>Numéro CAS</dt>
            <dd className="mono">{s.cas_number ?? "—"}</dd>
          </div>
          <div>
            <dt>AMM publiées</dt>
            <dd>{s.authorisations}</dd>
          </div>
        </dl>
      </div>

      <section>
        <h2>Classement ATCvet</h2>
        <div className="card">
          {s.atcvet_code ? (
            <>
              <ol className="atc-levels">
                {s.atcvet_levels.map((l) => (
                  <li key={l.code}>
                    <span className="mono">{l.code}</span> {l.label}
                  </li>
                ))}
                <li>
                  <strong>
                    <span className="mono">{s.atcvet_code}</span> {s.atcvet_label}
                  </strong>
                </li>
              </ol>
              <p className="muted small" style={{ marginBottom: 0 }}>
                Index ATCvet : {s.atcvet_edition}
              </p>
            </>
          ) : (
            <p className="muted" style={{ margin: 0 }}>
              Aucun code ATCvet enregistré.
            </p>
          )}
        </div>
      </section>

      {s.is_antimicrobial && (
        <section>
          <h2>Classement antimicrobien</h2>
          <div className="card">
            <dl className="kv">
              <dt>Classe</dt>
              <dd>{s.antimicrobial_class ?? "—"}</dd>
              <dt>Catégorie de l&apos;OMS</dt>
              <dd>
                {s.who_category ?? "non classée"}
                {s.who_list_version && <span className="muted"> (liste des antimicrobiens d&apos;importance médicale, {s.who_list_version})</span>}
              </dd>
              <dt>Catégorie de l&apos;OMSA</dt>
              <dd>
                {s.woah_category ? (
                  <>
                    {s.woah_category} · {s.woah_label}
                  </>
                ) : (
                  "non classée"
                )}
                {s.woah_list_version && <span className="muted"> (liste de l&apos;OMSA, {s.woah_list_version})</span>}
              </dd>
            </dl>
            <p className="muted small" style={{ marginBottom: 0 }}>
              La catégorie de l&apos;OMSA est donnée à titre d&apos;information ; le bandeau d&apos;usage prudent dépend de la
              seule catégorie de l&apos;OMS (RG-20).
            </p>
          </div>
        </section>
      )}

      <p>
        <Link className="button secondary" href={`/${query({ q: s.inn_name })}`}>
          Voir les AMM qui contiennent {s.inn_name}
        </Link>
      </p>
    </>
  );
}
