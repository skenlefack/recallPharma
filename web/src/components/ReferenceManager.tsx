"use client";

import Link from "next/link";
import { useState } from "react";

import { CloseIcon, PlusIcon } from "@/components/icons";
import type { components } from "@/lib/api-types";
import { bff, describe } from "@/lib/bff";
import { formatQuantity } from "@/lib/quantity";

type Substance = components["schemas"]["SubstanceOut"];
type ProductRow = components["schemas"]["ProductRow"];
type Presentation = components["schemas"]["PresentationOut"];

type Props = {
  substances: Substance[];
  products: ProductRow[];
  canEditSubstances: boolean;
  canEditPresentations: boolean;
};

/** Catégories de la liste de l'OMS de 2024 (RG-20) et de la liste de l'OMSA (information seulement). */
const WHO = [
  "importance critique, priorité la plus élevée",
  "importance critique",
  "importance élevée",
  "importante",
  "autorisée chez l'homme uniquement",
];
const WOAH = [
  { value: "AICV", label: "AICV · importance critique" },
  { value: "ATIV", label: "ATIV · très important" },
  { value: "AIV", label: "AIV · important" },
];
const UNITS = ["mL", "L", "g", "kg", "comprimés", "doses"];

const text = (f: FormData, k: string) => String(f.get(k) ?? "").trim() || null;

export function ReferenceManager({ substances: initial, products: initialProducts, canEditSubstances, canEditPresentations }: Props) {
  const [substances, setSubstances] = useState(initial);
  const [products, setProducts] = useState(initialProducts);
  const [editing, setEditing] = useState<Substance | "new" | null>(null);
  const [antimicrobial, setAntimicrobial] = useState(false);
  const [filter, setFilter] = useState("");
  const [productId, setProductId] = useState(initialProducts[0]?.id ?? "");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ tone: "ok" | "error"; text: string } | null>(null);

  const product = products.find((p) => p.id === productId);
  const needle = filter.trim().toLowerCase();
  const shown = needle
    ? substances.filter((s) => [s.inn_name, ...s.synonyms, s.cas_number ?? "", s.atcvet_code ?? ""].some((n) => n.toLowerCase().includes(needle)))
    : substances;

  function open(target: Substance | "new") {
    setEditing(target);
    setAntimicrobial(target !== "new" && target.is_antimicrobial);
    setMessage(null);
  }

  async function saveSubstance(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const f = new FormData(e.currentTarget);
    const amr = f.get("is_antimicrobial") === "on";
    const body = {
      inn_name: String(f.get("inn_name") ?? ""),
      synonyms: String(f.get("synonyms") ?? "")
        .split(/[\n;]+/)
        .map((s) => s.trim())
        .filter(Boolean),
      cas_number: text(f, "cas_number"),
      atcvet_code: text(f, "atcvet_code"),
      is_antimicrobial: amr,
      antimicrobial_class: amr ? text(f, "antimicrobial_class") : null,
      who_category: amr ? text(f, "who_category") : null,
      who_list_version: amr ? text(f, "who_list_version") : null,
      woah_category: amr ? text(f, "woah_category") : null,
      woah_list_version: amr ? text(f, "woah_list_version") : null,
      ...(editing !== "new" ? { reason: String(f.get("reason") ?? "") } : {}),
    };
    setBusy(true);
    setMessage(null);
    try {
      const saved =
        editing === "new"
          ? await bff<Substance>("/v1/curation/substances", { method: "POST", body: JSON.stringify(body) })
          : await bff<Substance>(`/v1/curation/substances/${editing?.id}`, { method: "PUT", body: JSON.stringify(body) });
      setSubstances((all) =>
        (editing === "new" ? [...all, saved] : all.map((s) => (s.id === saved.id ? saved : s))).sort((a, b) => a.inn_name.localeCompare(b.inn_name, "fr")),
      );
      setEditing(null);
      setMessage({ tone: "ok", text: `Substance « ${saved.inn_name} » ${editing === "new" ? "créée" : "modifiée"}.` });
    } catch (err) {
      setMessage({ tone: "error", text: describe(err) });
    } finally {
      setBusy(false);
    }
  }

  async function addPresentation(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const target = e.currentTarget;
    const f = new FormData(target);
    setBusy(true);
    setMessage(null);
    try {
      const added = await bff<Presentation>(`/v1/curation/products/${productId}/presentations`, {
        method: "POST",
        body: JSON.stringify({
          container: f.get("container"),
          pack_size_value: f.get("pack_size_value"),
          pack_size_unit: f.get("pack_size_unit"),
        }),
      });
      setProducts((all) => all.map((p) => (p.id === productId ? { ...p, presentations: [...p.presentations, added] } : p)));
      target.reset();
      setMessage({ tone: "ok", text: `Présentation ajoutée : ${added.container} de ${Number(added.pack_size_value)} ${added.pack_size_unit}.` });
    } catch (err) {
      setMessage({ tone: "error", text: describe(err) });
    } finally {
      setBusy(false);
    }
  }

  const current = editing && editing !== "new" ? editing : null;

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

      <h2>Substances</h2>
      <div className="admin-toolbar">
        <input
          type="search"
          value={filter}
          onChange={(e) => setFilter(e.target.value)}
          placeholder="Nom, synonyme, n° CAS, code ATCvet"
          aria-label="Filtrer les substances"
        />
        {canEditSubstances && (
          <button type="button" className="admin-btn primary" onClick={() => open("new")}>
            <PlusIcon size={16} /> Nouvelle substance
          </button>
        )}
      </div>

      {editing && (
        <form key={current?.id ?? "new"} className="admin-card admin-form" onSubmit={saveSubstance}>
          <h2>{current ? `Modifier « ${current.inn_name} »` : "Nouvelle substance"}</h2>
          <div className="admin-form-row">
            <label>
              Dénomination commune
              <input name="inn_name" required minLength={2} defaultValue={current?.inn_name} />
            </label>
            <label>
              Code ATCvet
              <input name="atcvet_code" placeholder="QJ01XB01" defaultValue={current?.atcvet_code ?? ""} className="mono" />
            </label>
            <label>
              Numéro CAS
              <input name="cas_number" placeholder="1066-17-7" defaultValue={current?.cas_number ?? ""} className="mono" />
            </label>
          </div>
          <label>
            Synonymes (un par ligne)
            <textarea name="synonyms" rows={2} defaultValue={current?.synonyms.join("\n")} />
          </label>
          <label className="admin-role-check">
            <input type="checkbox" name="is_antimicrobial" checked={antimicrobial} onChange={(e) => setAntimicrobial(e.target.checked)} />
            <span>Antimicrobien</span>
          </label>
          {antimicrobial && (
            <>
              <label>
                Classe
                <input name="antimicrobial_class" placeholder="polymyxines" defaultValue={current?.antimicrobial_class ?? ""} />
              </label>
              <div className="admin-form-row">
                <label>
                  Catégorie de l&apos;OMS
                  <select name="who_category" defaultValue={current?.who_category ?? ""}>
                    <option value="">non classée</option>
                    {WHO.map((w) => (
                      <option key={w}>{w}</option>
                    ))}
                  </select>
                </label>
                <label>
                  Version de la liste de l&apos;OMS
                  <input name="who_list_version" defaultValue={current?.who_list_version ?? "2024"} />
                </label>
              </div>
              <div className="admin-form-row">
                <label>
                  Catégorie de l&apos;OMSA
                  <select name="woah_category" defaultValue={current?.woah_category ?? ""}>
                    <option value="">non classée</option>
                    {WOAH.map((w) => (
                      <option key={w.value} value={w.value}>
                        {w.label}
                      </option>
                    ))}
                  </select>
                </label>
                <label>
                  Version de la liste de l&apos;OMSA
                  <input name="woah_list_version" defaultValue={current?.woah_list_version ?? "juin 2024"} />
                </label>
              </div>
            </>
          )}
          {current && (
            <label>
              Motif de la modification
              <input name="reason" required minLength={5} placeholder="Ex. synonyme relevé dans la liste officielle" />
            </label>
          )}
          <div className="admin-form-actions">
            <button type="button" className="admin-btn" onClick={() => setEditing(null)}>
              Annuler
            </button>
            <button type="submit" className="admin-btn primary" disabled={busy}>
              Enregistrer
            </button>
          </div>
        </form>
      )}

      <div className="admin-card admin-table-card">
        <table className="admin-table">
          <thead>
            <tr>
              <th>Substance</th>
              <th>ATCvet</th>
              <th>CAS</th>
              <th>Antimicrobien</th>
              {canEditSubstances && <th className="right">Action</th>}
            </tr>
          </thead>
          <tbody>
            {shown.map((s) => (
              <tr key={s.id}>
                <td>
                  <Link href={`/substances/${s.id}`}>
                    <strong>{s.inn_name}</strong>
                  </Link>
                  {s.synonyms.length > 0 && <div className="small muted">{s.synonyms.join(", ")}</div>}
                </td>
                <td className="mono small">{s.atcvet_code ?? "—"}</td>
                <td className="mono small">{s.cas_number ?? "—"}</td>
                <td className="small">
                  {s.is_antimicrobial ? (
                    <>
                      {s.antimicrobial_class ?? "classe non renseignée"}
                      <div className="muted">
                        OMS {s.who_list_version ?? ""} : {s.who_category ?? "—"} · OMSA {s.woah_list_version ?? ""} : {s.woah_category ?? "—"}
                      </div>
                    </>
                  ) : (
                    "non"
                  )}
                </td>
                {canEditSubstances && (
                  <td className="right">
                    <button type="button" className="admin-btn" onClick={() => open(s)}>
                      Modifier
                    </button>
                  </td>
                )}
              </tr>
            ))}
          </tbody>
        </table>
        {shown.length === 0 && <p className="muted admin-empty">Aucune substance ne correspond.</p>}
      </div>
      {!canEditSubstances && (
        <p className="muted small">
          Les substances sont communes à toutes les juridictions : seul un validateur sans limite de juridiction les modifie.
        </p>
      )}

      {canEditPresentations && (
        <>
          <h2>Présentations</h2>
          <div className="admin-card admin-form">
            <label>
              Produit
              <select value={productId} onChange={(e) => setProductId(e.target.value)}>
                {products.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name} — {p.designation}
                  </option>
                ))}
              </select>
            </label>
            {product && (
              <>
                {product.presentations.length === 0 ? (
                  <p className="muted small">Aucune présentation enregistrée pour ce produit.</p>
                ) : (
                  <table className="admin-table">
                    <thead>
                      <tr>
                        <th>Conditionnement</th>
                        <th>Contenance</th>
                        <th>Substance active par présentation (RG-31)</th>
                      </tr>
                    </thead>
                    <tbody>
                      {product.presentations.map((p) => (
                        <tr key={p.id}>
                          <td>{p.container}</td>
                          <td>
                            {Number(p.pack_size_value).toLocaleString("fr-FR")} {p.pack_size_unit}
                          </td>
                          <td className="small">
                            {p.quantities.map((q) => (
                              <div key={q.substance}>
                                {q.substance} :{" "}
                                {q.as_labelled !== null && q.unit ? formatQuantity(q.as_labelled, q.unit) : <span className="muted">{q.notice}</span>}
                              </div>
                            ))}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                )}
                <form key={product.id} onSubmit={addPresentation}>
                  <div className="admin-form-row">
                    <label>
                      Conditionnement
                      <input name="container" required minLength={2} placeholder="flacon" />
                    </label>
                    <label>
                      Contenance
                      <input name="pack_size_value" type="number" required min="0" step="any" placeholder="100" />
                    </label>
                    <label>
                      Unité
                      <input name="pack_size_unit" required list="pack-units" placeholder="mL" />
                      <datalist id="pack-units">
                        {UNITS.map((u) => (
                          <option key={u} value={u} />
                        ))}
                      </datalist>
                    </label>
                  </div>
                  <div className="admin-form-actions">
                    <button type="submit" className="admin-btn primary" disabled={busy}>
                      <PlusIcon size={16} /> Ajouter la présentation
                    </button>
                  </div>
                </form>
              </>
            )}
          </div>
        </>
      )}
    </div>
  );
}
