"use client";

import { DocumentIcon, EyeIcon } from "@/components/icons";

export type SourceRef = {
  field: string;
  document_id: number;
  title: string;
  page: number;
  sha256: string | null;
  media_type?: string | null;
};

/**
 * Page source affichée à côté de la saisie : le PDF s'ouvre directement à la page citée (les images s'affichent telles
 * quelles). Le fichier vient de l'API par le BFF, réservé aux rôles du circuit de validation.
 */
export function SourceViewer({
  source,
  label,
  value,
}: {
  source: SourceRef | null;
  label?: string;
  value?: string;
}) {
  if (!source) {
    return (
      <aside className="source-viewer empty" aria-label="Document source">
        <span className="source-viewer-empty-icon" aria-hidden>
          <DocumentIcon size={28} />
        </span>
        <p>
          <strong>La page source s&apos;affiche ici.</strong>
          <br />
          Cliquez sur « Afficher la source » pour un champ : le document
          s&apos;ouvre à la page citée.
        </p>
      </aside>
    );
  }
  const url = `/api/bff/v1/curation/documents/${source.document_id}/file`;
  const image = source.media_type?.startsWith("image/");
  return (
    <aside
      className="source-viewer"
      aria-label={`Source du champ ${label ?? source.field}`}
    >
      <header className="source-viewer-head">
        <div>
          <span className="source-viewer-kicker">{label ?? source.field}</span>
          {value && <strong className="source-viewer-value">{value}</strong>}
          <span className="source-viewer-meta">
            Doc. n° {source.document_id} · <b>page {source.page}</b> ·{" "}
            {source.title}
          </span>
        </div>
        <a
          href={`${url}#page=${source.page}`}
          target="_blank"
          rel="noreferrer"
          className="source-viewer-open"
        >
          <EyeIcon size={15} /> Ouvrir
        </a>
      </header>
      {image ? (
        // eslint-disable-next-line @next/next/no-img-element -- document source servi par l'API, pas une image du site
        <img
          className="source-viewer-frame"
          src={url}
          alt={`Document source n° ${source.document_id}`}
        />
      ) : (
        <iframe
          key={`${source.document_id}-${source.page}`}
          className="source-viewer-frame"
          src={`${url}#page=${source.page}&view=FitH`}
          title={`Document source n° ${source.document_id}, page ${source.page}`}
        />
      )}
      {source.sha256 && (
        <p className="source-viewer-hash">
          Empreinte SHA-256 : {source.sha256.slice(0, 16)}…
        </p>
      )}
    </aside>
  );
}
