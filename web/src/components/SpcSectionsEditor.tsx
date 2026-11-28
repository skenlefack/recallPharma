"use client";

import { useState } from "react";

import { DocumentIcon, SparkIcon, TrashIcon } from "@/components/icons";
import type { components } from "@/lib/api-types";
import { bff, describe } from "@/lib/bff";
import type { DocumentOut } from "@/lib/proposal";

export type SpcSectionIn = components["schemas"]["SpcSectionIn"];
type Extraction = components["schemas"]["SpcExtractionOut"];

/** Rubriques retenues (modèle QRD vétérinaire), comme `RUBRICS` dans domain/passages.py. */
export const RUBRIC_TITLES: Record<string, string> = {
  "1": "Dénomination du médicament vétérinaire",
  "2": "Composition qualitative et quantitative",
  "3.1": "Espèces cibles",
  "3.2": "Indications d'utilisation pour chaque espèce cible",
  "3.3": "Contre-indications",
  "3.4": "Mises en garde particulières",
  "3.5": "Précautions particulières d'emploi",
  "3.9": "Voies d'administration et posologie",
  "3.11": "Restrictions particulières d'utilisation et conditions particulières d'emploi",
  "3.12": "Temps d'attente",
  "6": "Nom du titulaire de l'autorisation de mise sur le marché",
  "7": "Numéro(s) d'autorisation de mise sur le marché",
};

type Props = {
  sections: SpcSectionIn[];
  documents: DocumentOut[];
  onChange: (sections: SpcSectionIn[]) => void;
  /** Reprend le texte d'une rubrique dans un champ structuré (posologie, contre-indications). */
  onCopy?: (rubric: string, text: string) => void;
};

/**
 * Texte des rubriques du RCP : extrait d'un PDF déposé, puis relu et corrigé par le préparateur. Chaque rubrique garde
 * son document et sa page ; le second validateur ne la voit pas (elle révélerait les valeurs à ressaisir).
 */
export function SpcSectionsEditor({ sections, documents, onChange, onCopy }: Props) {
  const [documentId, setDocumentId] = useState<number>(documents[0]?.id ?? 0);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ tone: "ok" | "error"; text: string } | null>(null);

  async function extract() {
    if (sections.length && !window.confirm("Remplacer les rubriques déjà saisies par celles du document ?")) return;
    setBusy(true);
    setMessage(null);
    try {
      const r = await bff<Extraction>(`/v1/curation/documents/${documentId}/spc-extraction`, { method: "POST" });
      onChange(
        r.sections.map(({ rubric, language, text, page, document_id }) => ({ rubric, language, text, page, document_id })),
      );
      const missing = r.missing.length
        ? ` Non trouvées : ${r.missing.join(", ")} (à saisir ou à vérifier).`
        : " Toutes les rubriques retenues sont présentes.";
      setMessage({
        tone: r.sections.length ? "ok" : "error",
        text: `${r.sections.length} rubrique${r.sections.length > 1 ? "s" : ""} extraite${r.sections.length > 1 ? "s" : ""} sur ${r.page_count} page${r.page_count > 1 ? "s" : ""}.${missing} Relisez chaque texte avant de soumettre.`,
      });
    } catch (e) {
      setMessage({ tone: "error", text: describe(e) });
    } finally {
      setBusy(false);
    }
  }

  const update = (i: number, patch: Partial<SpcSectionIn>) => onChange(sections.map((s, j) => (j === i ? { ...s, ...patch } : s)));
  const present = new Set(sections.map((s) => s.rubric));
  const absent = Object.keys(RUBRIC_TITLES).filter((r) => !present.has(r));

  return (
    <div className="spc-sections">
      <div className="spc-sections-head">
        <div>
          <h3>Texte des rubriques</h3>
          <p className="muted small">
            Cité tel quel par la fiche et le Copilot. Extrait du PDF, puis relu : la mise en page d&apos;un PDF peut couper
            ou mêler des lignes.
          </p>
        </div>
        {documents.length > 0 && (
          <div className="spc-extract">
            <label className="field">
              Document source
              <select value={documentId} onChange={(e) => setDocumentId(Number(e.target.value))}>
                {documents.map((d) => (
                  <option key={d.id} value={d.id}>
                    n° {d.id} — {d.title}
                  </option>
                ))}
              </select>
            </label>
            <button type="button" className="secondary spc-extract-btn" onClick={extract} disabled={busy || !documentId}>
              <SparkIcon size={16} /> {busy ? "Lecture du PDF…" : "Extraire les rubriques"}
            </button>
          </div>
        )}
      </div>

      {message && (
        <p className={message.tone === "ok" ? "spc-flash ok" : "spc-flash error"} role="status">
          {message.text}
        </p>
      )}

      {sections.length === 0 ? (
        <p className="spc-empty">
          <DocumentIcon size={18} /> Aucune rubrique : déposez le RCP en PDF, puis « Extraire les rubriques ».
        </p>
      ) : (
        <ol className="spc-list">
          {sections.map((s, i) => (
            <li key={`${s.rubric}-${s.language}-${i}`} className="spc-item">
              <div className="spc-item-head">
                <span className="spc-rubric">{s.rubric}</span>
                <strong>{RUBRIC_TITLES[s.rubric] ?? s.rubric}</strong>
                <span className="spc-lang">{s.language}</span>
                <label className="spc-page">
                  p.
                  <input
                    type="number"
                    min={1}
                    value={s.page ?? ""}
                    aria-label={`Page de la rubrique ${s.rubric}`}
                    onChange={(e) => update(i, { page: e.target.value ? Number(e.target.value) : null })}
                  />
                </label>
                {onCopy && (s.rubric === "3.9" || s.rubric === "3.3") && (
                  <button type="button" className="spc-copy" onClick={() => onCopy(s.rubric, s.text)}>
                    {s.rubric === "3.9" ? "Reprendre en posologie" : "Reprendre en contre-indications"}
                  </button>
                )}
                <button
                  type="button"
                  className="spc-remove"
                  aria-label={`Retirer la rubrique ${s.rubric}`}
                  onClick={() => onChange(sections.filter((_, j) => j !== i))}
                >
                  <TrashIcon size={15} />
                </button>
              </div>
              <textarea
                value={s.text}
                aria-label={`Texte de la rubrique ${s.rubric}`}
                rows={Math.min(10, Math.max(2, Math.ceil(s.text.length / 110)))}
                onChange={(e) => update(i, { text: e.target.value })}
              />
            </li>
          ))}
        </ol>
      )}

      {absent.length > 0 && (
        <div className="spc-add">
          <label className="field">
            Ajouter une rubrique à la main
            <select
              value=""
              onChange={(e) =>
                e.target.value &&
                onChange([...sections, { rubric: e.target.value, language: "fr", text: "", page: null, document_id: documentId || null }])
              }
            >
              <option value="">— choisir —</option>
              {absent.map((r) => (
                <option key={r} value={r}>
                  {r} · {RUBRIC_TITLES[r]}
                </option>
              ))}
            </select>
          </label>
        </div>
      )}
    </div>
  );
}
