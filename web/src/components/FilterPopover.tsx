"use client";

import { useEffect, useRef } from "react";

import { CloseIcon } from "@/components/icons";

/**
 * Bouton « Filtres » de la barre de recherche : panneau fermé à l'ouverture de la page, refermé par un clic à
 * l'extérieur ou la touche Échap. Sans JavaScript, l'élément details reste utilisable (ouverture et fermeture au clic).
 */
export function FilterPopover({ count, children }: { count: number; children: React.ReactNode }) {
  const ref = useRef<HTMLDetailsElement>(null);

  useEffect(() => {
    const close = () => {
      if (ref.current) ref.current.open = false;
    };
    const onClick = (e: MouseEvent) => {
      if (ref.current?.open && !ref.current.contains(e.target as Node)) close();
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape" && ref.current?.open) {
        close();
        ref.current.querySelector("summary")?.focus();
      }
    };
    document.addEventListener("click", onClick);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("click", onClick);
      document.removeEventListener("keydown", onKey);
    };
  }, []);

  return (
    <details ref={ref} className="hero-filter-toggle">
      <summary aria-label={count ? `Filtres (${count} actif${count > 1 ? "s" : ""})` : "Filtres"}>
        <svg width={18} height={18} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.75} strokeLinecap="round" aria-hidden>
          <path d="M4 6h16M7 12h10M10 18h4" />
        </svg>
        <span>Filtres</span>
        {count > 0 && <span className="hero-filter-count">{count}</span>}
      </summary>
      <div className="hero-filter-panel" role="group" aria-label="Filtres de la recherche">
        <div className="hero-filter-head">
          <strong>Affiner la recherche</strong>
          <button
            type="button"
            className="hero-filter-close"
            aria-label="Fermer les filtres"
            onClick={() => {
              if (ref.current) ref.current.open = false;
            }}
          >
            <CloseIcon size={14} />
          </button>
        </div>
        {children}
      </div>
    </details>
  );
}
