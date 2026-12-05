import { createHmac } from "node:crypto";
import { existsSync, readFileSync, writeFileSync } from "node:fs";
import path from "node:path";

import { type Page, expect, test } from "@playwright/test";

/**
 * Connexion réelle par le formulaire du site (Keycloak derrière). Validateurs et administrateurs doivent activer la
 * double authentification : à la première connexion, le parcours l'active et garde le secret dans e2e/.mfa.json ;
 * ensuite il saisit le code, sans jamais réutiliser un pas de 30 s déjà consommé (anti-rejeu).
 */
async function login(page: Page, account: string) {
  await page.context().clearCookies();
  await page.goto("/connexion?next=/validation");
  await page.getByLabel("Adresse e-mail").fill(`demo${account.slice(-2)}@recallpharma.example`);
  await page.getByLabel("Mot de passe", { exact: true }).fill("demo-recallpharma");
  await page.getByRole("button", { name: "Se connecter" }).click();
  await page.waitForURL(/\/(validation|compte\/securite|connexion\?etape=code)/);
  const store = readMfa();
  if (page.url().includes("etape=code")) {
    const secret = store[account]?.secret;
    if (!secret) throw new Error(`Secret TOTP inconnu pour ${account} : réinitialiser sa double authentification.`);
    await page.getByLabel("Code à 6 chiffres").fill(await nextCode(store, account));
    await page.getByRole("button", { name: "Vérifier" }).click();
  } else if (page.url().includes("/compte/securite")) {
    await page.getByRole("button", { name: "Activer la double authentification" }).click();
    const secret = (await page.locator(".mfa-secret").innerText()).trim();
    store[account] = { secret, step: 0 };
    await page.getByLabel("Code à 6 chiffres").fill(await nextCode(store, account));
    await page.getByRole("button", { name: "Confirmer et activer" }).click();
    await page.getByRole("link", { name: "Continuer" }).click();
  }
  await expect(page).toHaveURL(/localhost:3100\/validation/);
}

type MfaStore = Record<string, { secret: string; step: number }>;
const MFA_FILE = path.join(__dirname, ".mfa.json");
const readMfa = (): MfaStore => (existsSync(MFA_FILE) ? JSON.parse(readFileSync(MFA_FILE, "utf8")) : {});

/** Code du pas courant, ou du suivant s'il a déjà servi (attente au besoin) ; le pas consommé est mémorisé. */
async function nextCode(store: MfaStore, account: string): Promise<string> {
  const entry = store[account];
  let step = Math.floor(Date.now() / 30_000);
  if (step <= entry.step) {
    step = entry.step + 1;
    const wait = step * 30_000 - Date.now() - 25_000; // la fenêtre de l'API accepte le pas suivant
    if (wait > 0) await new Promise((r) => setTimeout(r, wait));
  }
  entry.step = step;
  writeFileSync(MFA_FILE, JSON.stringify(store, null, 2));
  return totp(entry.secret, step * 30_000);
}

const card = (page: Page, title: string) => page.locator(".card", { has: page.getByRole("heading", { name: title, exact: true }) });

test("consultation : recherche tolérante, bandeau rouge, délai d'attente, lot", async ({ page }) => {
  await page.goto("/?q=oxytetracyline");
  await expect(page.getByRole("heading", { name: /résultat/ })).toBeVisible();
  await page.goto("/amm/amm-002");
  await expect(page.getByRole("alert").first()).toContainText("AMM suspendue dans cette juridiction");
  await expect(page.getByText("AMM suspendue", { exact: true })).toBeVisible();

  const calc = card(page, "Calculer la fin du délai d'attente");
  await calc.getByLabel("Espèce").selectOption("bovins");
  await calc.getByLabel("Denrée").selectOption("viande et abats");
  await calc.getByLabel("Voie").selectOption("IM");
  await calc.getByLabel("Dernière administration").fill("2027-09-07T14:30");
  await calc.getByRole("button", { name: "Calculer" }).click();
  await expect(calc).toContainText("Première collecte ou premier abattage possible à partir du 2027-09-22 00:00");

  await page.goto("/amm/amm-001");
  const lot = card(page, "Vérifier un numéro de lot");
  await lot.getByLabel("Numéro de lot").fill("L27-0412");
  await lot.getByRole("button", { name: "Vérifier" }).click();
  await expect(lot).toContainText("lot visé par un rappel publié");
  await expect(lot).toContainText("Ne constitue pas une authentification.");
});

test("recherche filtrée : Pays A, bovins, injectables, AMM valides, sans texte (CT-RCH-02)", async ({ page, request }) => {
  await page.goto("/");
  await page.getByRole("combobox", { name: "Juridiction", exact: true }).selectOption("PA");
  await expect(page.getByLabel("Espèce cible")).toBeHidden(); // panneau des filtres fermé à l'ouverture
  await page.locator("summary", { hasText: "Filtres" }).click();
  await page.getByLabel("Espèce cible").selectOption("bovins");
  await page.getByLabel("Forme pharmaceutique").selectOption("injectable");
  await page.getByLabel("Statut de l'AMM").selectOption("valide");
  await page.getByLabel("Seulement les AMM valables dans ce pays").check();
  await page.getByRole("button", { name: "Appliquer les filtres" }).click();
  await expect(page).toHaveURL(/species=bovins/);
  await expect(page.locator("summary", { hasText: "Filtres" })).toContainText("4"); // filtres actifs, panneau refermé
  await expect(page.getByLabel("Espèce cible")).toBeHidden();

  const api = await request.get(
    "http://localhost:8100/v1/search?jurisdiction=PA&applicable_only=true&species=bovins&form=injectable&status=valide&limit=100",
  );
  const expected = (await api.json()).hits.length;
  expect(expected).toBeGreaterThan(0);
  await expect(page.getByRole("heading", { name: `${expected} résultats` })).toBeVisible();
  await expect(page.locator(".hit")).toHaveCount(expected);
  await expect(page.getByText("AMM étrangère à la juridiction demandée")).toHaveCount(0);
  await expect(page.getByText("· bovins · injectables · AMM valide · valables en Pays A")).toBeVisible();
});

test("identifiant public : la recherche mène à l'AMM par sa référence stable, qui se cite (CT-REF-04, EXD-02)", async ({ page, request }) => {
  const sheet = await (await request.get("http://localhost:8100/v1/authorisations/amm-001")).json();
  expect(sheet.public_id).toMatch(/^RP-PA-\d{6}$/);
  await page.goto(`/?q=${encodeURIComponent(sheet.regulation.ma_number)}&as_of=2027-09-07`);
  await page.locator(".hit").first().click();
  await expect(page).toHaveURL(new RegExp(`/amm/${sheet.public_id}`));
  await expect(page.locator(".sheet-head .eyebrow")).toContainText(`Réf. ${sheet.public_id}`);
});

test("AMM communautaire : valable dans chaque État membre de la Communauté C, et nulle part ailleurs (CT-REF-06)", async ({ page }) => {
  await page.goto("/amm/amm-049?as_of=2027-09-07");
  const validIn = page.locator("#reglementation dt", { hasText: "Valable dans" }).locator("xpath=following-sibling::dd[1]");
  await expect(validIn).toContainText("État C1, État C2");
  await expect(validIn).toContainText("valable dans chacun de ses États membres");

  for (const [code, valid] of [["C1", true], ["C2", true], ["PA", false]] as const) {
    await page.goto(`/?q=CC-V-2023-0001&jurisdiction=${code}&as_of=2027-09-07`);
    const notice = page.getByText("Non vérifié comme autorisé dans cette juridiction").first();
    if (valid) await expect(notice).toHaveCount(0);
    else await expect(notice).toBeVisible();
  }
});

test("délai d'attente : 28 jours après le 1er mars à 10 h, fin le 30 mars, formule affichée (CT-RCH-06)", async ({ page }) => {
  await page.goto("/amm/amm-017");
  const calc = card(page, "Calculer la fin du délai d'attente");
  await calc.getByLabel("Espèce").selectOption("bovins");
  await calc.getByLabel("Denrée").selectOption("viande et abats");
  await calc.getByLabel("Voie").selectOption("IM");
  await calc.getByLabel("Dernière administration").fill("2027-03-01T10:00");
  await calc.getByRole("button", { name: "Calculer" }).click();
  await expect(calc).toContainText("Première collecte ou premier abattage possible à partir du 2027-03-30 00:00");
  await expect(calc.locator(".mono")).toHaveText(
    "2027-03-01 10:00 + 28 × 24 h = 2027-03-29 10:00, arrondi au début du jour suivant",
  );
});

test("fiche : un usage interdit par le RCP s'annonce en rouge, sans date calculée (RG-17)", async ({ page }) => {
  await page.goto("/amm/amm-006");
  const calc = card(page, "Calculer la fin du délai d'attente");
  await calc.getByLabel("Espèce").selectOption("bovins");
  await calc.getByLabel("Denrée").selectOption("viande et abats");
  const category = calc.getByLabel("Catégorie de production");
  await expect(calc.locator(".banner.tone-orange")).toContainText("préciser la catégorie de production");

  await category.selectOption("femelles dont le lait est destiné à la consommation");
  await expect(calc.getByRole("alert")).toContainText("Usage interdit par le RCP");
  await expect(calc.getByRole("alert")).toContainText("Ne pas utiliser chez les femelles");
  await calc.getByLabel("Voie").selectOption("IM");
  await calc.getByLabel("Dernière administration").fill("2027-09-07T14:30");
  await expect(calc.getByRole("button", { name: "Calculer" })).toBeDisabled(); // CT-RCH-06
  await expect(calc).toContainText("Aucun calcul pour un usage interdit.");
  await expect(calc).not.toContainText("Première collecte");

  await category.selectOption("aucune de ces catégories");
  await expect(calc.getByRole("alert")).toHaveCount(0);
  await calc.getByRole("button", { name: "Calculer" }).click();
  await expect(calc).toContainText("Première collecte ou premier abattage possible");
});

test("connexion : un compte sans rôle de validation ne peut pas préparer, la déconnexion ferme la session", async ({ page }) => {
  await login(page, "cpt-03");
  await expect(page.locator("header .who")).toContainText("Professionnel vérifié (cpt-03)");
  await expect(page.getByRole("status")).toContainText("Ce compte ne peut ni préparer ni valider");
  await page.goto("/connexion");
  await page.getByRole("button", { name: "Se déconnecter" }).first().click();
  await expect(page.locator("header .who")).toContainText("Se connecter");
  await page.goto("/validation");
  await expect(page).toHaveURL(/\/connexion/);
});

/** C ressaisit à l'aveugle les champs du circuit (écritures différentes mais concordantes), puis la fiche est publiée. */
async function blindEntry(page: Page, url: string, maNumber: string, meatDays = "30") {
  await login(page, "cpt-07");
  await page.goto(url);
  await expect(page.getByText("masqué pour la ressaisie").first()).toBeVisible();
  const blind = card(page, "Seconde validation à l'aveugle (C)");
  await blind.getByLabel("Numéro d'AMM").fill(maNumber.toLowerCase().replaceAll("-", " "));
  await blind.getByLabel("Teneur de florfénicol (telle qu'écrite)").fill("300 mg/ml");
  await blind.getByLabel("Posologie").fill("20 mg/kg en IM, deux injections à 48 h d'intervalle");
  await blind.getByRole("button", { name: "Ajouter un délai" }).click();
  await blind.getByLabel("Espèce", { exact: true }).fill("bovins");
  await blind.getByLabel("Denrée", { exact: true }).fill("viande et abats");
  await blind.getByLabel("Voie", { exact: true }).fill("IM");
  await blind.getByLabel("Valeur", { exact: true }).fill(meatDays);
  await blind.getByRole("button", { name: "Enregistrer la ressaisie" }).click();
  await expect(page.locator("h1 .badge")).toHaveText("publiée");
}

test("circuit A → B → C : une nouvelle AMM est publiée après double validation, puis change de titulaire et de RCP (CT-REF-07, CT-REF-05)", async ({ page }) => {
  test.setTimeout(300_000);
  const stamp = Date.now().toString().slice(-6);
  const maNumber = `PA-V-2027-E${stamp}`;

  // A dépose le document source et prépare la fiche
  await login(page, "cpt-06");
  await page.goto("/validation/documents");
  await page.getByLabel("Fichier (PDF, image)").setInputFiles({
    name: `decision-${stamp}.pdf`,
    mimeType: "application/pdf",
    buffer: Buffer.from(`%PDF-1.7 décision fictive ${stamp}`),
  });
  await page.getByLabel("Titre").fill(`Décision d'AMM ${stamp} (SPÉCIMEN)`);
  await page.getByLabel("Date du document").fill("2027-08-20");
  await page.getByRole("button", { name: "Déposer" }).click();
  await expect(page.getByText(/Document n° \d+ enregistré/)).toBeVisible();

  await page.goto("/validation/nouvelle");
  const amm = card(page, "AMM");
  await amm.getByLabel("Numéro d'AMM").fill(maNumber);
  await amm.getByLabel("Titulaire").fill("Laboratoires Alpha (fictif)");
  await amm.getByLabel("Date d'octroi").fill("2027-08-15");
  await amm.getByRole("button", { name: "Ajouter un événement" }).click();
  const product = card(page, "Produit");
  await product.getByLabel("Dénomination").fill(`Produit-E${stamp}`);
  await product.getByLabel("Désignation").fill("florfénicol 300 mg/mL, solution injectable");
  await product.getByLabel("Forme pharmaceutique").fill("solution injectable");
  await product.getByLabel("Voies (séparées par des virgules)").fill("IM");
  await product.getByLabel("Espèces cibles").fill("bovins");
  await product.getByRole("button", { name: "Ajouter une substance" }).click();
  await product.getByLabel("Substance").selectOption({ label: "florfénicol" });
  await product.getByLabel("Teneur telle qu'écrite").fill("300 mg/mL");
  await product.getByLabel("Valeur").fill("300");
  await product.getByLabel("Unité").fill("mg");
  await product.getByLabel("Base").fill("par mL");
  const rcp = card(page, "RCP");
  await rcp.getByLabel("Posologie", { exact: true }).fill("20 mg/kg en IM, deux injections à 48 h d'intervalle");
  await rcp.getByRole("button", { name: "Ajouter un délai" }).click();
  await rcp.getByLabel("Espèce", { exact: true }).fill("bovins");
  await rcp.getByLabel("Denrée", { exact: true }).fill("viande et abats");
  await rcp.getByLabel("Voie", { exact: true }).fill("IM");
  await rcp.getByLabel("Valeur", { exact: true }).fill("30");
  await page.getByRole("button", { name: "Appliquer à tous les champs" }).click();
  await page.getByRole("button", { name: "Créer la proposition" }).click();
  await expect(page.getByRole("heading", { name: /Proposition #\d+/ })).toBeVisible();
  const url = page.url();
  await page.getByRole("button", { name: "Soumettre" }).click();
  await expect(page.locator("h1 .badge")).toHaveText("en première validation");

  // B affiche chaque source, confirme, valide
  await login(page, "cpt-13");
  await page.goto(url);
  const sources = page.getByRole("button", { name: "Afficher la source" });
  await expect(page.getByRole("button", { name: "Valider" })).toBeDisabled();
  await expect(page.getByText("La page source s'affiche ici.")).toBeVisible();
  const total = await sources.count();
  expect(total).toBe(14);
  for (let left = total; left > 0; left--) {
    await sources.first().click();
    await expect(sources).toHaveCount(left - 1);
    if (left === total) {
      const viewer = page.locator(".source-viewer");
      await expect(viewer.locator("iframe")).toHaveAttribute("src", /\/api\/bff\/v1\/curation\/documents\/\d+\/file#page=1/);
      await expect(viewer).toContainText("page 1");
      const file = await page.request.get((await viewer.locator("iframe").getAttribute("src"))!.split("#")[0]);
      expect(file.status()).toBe(200);
      expect(file.headers()["content-type"]).toBe("application/pdf");
      expect((await file.body()).toString()).toContain(`décision fictive ${stamp}`);
    }
  }
  for (const box of await page.getByRole("checkbox").all()) await box.check();
  await page.getByRole("button", { name: "Valider" }).click();
  await expect(page.locator("h1 .badge")).toHaveText("en seconde validation");

  // C ressaisit à l'aveugle (écritures différentes mais concordantes)
  await blindEntry(page, url, maNumber);

  // La fiche est désormais publique
  await page.goto(`/?q=${maNumber}`);
  await expect(page.getByText(`Produit-E${stamp}`)).toBeVisible();
  await page.getByText(`Produit-E${stamp}`).click();
  await expect(page.getByText("Preuve A · Confirmé").first()).toBeVisible();

  // CT-RCH-03 : le lien source d'un délai d'attente ouvre le document à la page citée ; date et preuve affichées
  const wpSource = page.getByLabel("Source : Délais d'attente");
  await expect(wpSource).toContainText("vérifié le");
  await expect(wpSource).toContainText("Preuve A");
  const link = wpSource.getByRole("link", { name: /^p\. \d+$/ });
  await expect(link).toHaveAttribute("target", "_blank");
  const href = (await link.getAttribute("href")) ?? "";
  expect(href).toMatch(/^\/api\/bff\/v1\/documents\/\d+\/file#page=\d+$/);
  const pdf = await page.request.get(href.split("#")[0]);
  expect(pdf.status()).toBe(200);
  expect(pdf.headers()["content-type"]).toBe("application/pdf");
  await expect(page.locator("#preuves tbody tr")).toHaveCount(14);
  const sheetUrl = page.url().split("?")[0];

  // CT-REF-07 : A propose un transfert de titulaire effectif au 1er septembre ; B puis C le valident.
  await login(page, "cpt-06");
  await page.goto(sheetUrl);
  await page.getByRole("button", { name: "Proposer une mise à jour" }).click();
  await expect(page.getByRole("heading", { name: /Proposition #\d+/ })).toBeVisible();
  const updateUrl = page.url();
  const update = card(page, "AMM");
  await update.getByLabel("Titulaire", { exact: true }).fill("Gamma Vétérinaire (fictif)");
  await update.getByLabel("Date d'effet des modifications (vide : publication)").fill("2027-09-01");
  await card(page, "RCP").getByLabel("Valeur", { exact: true }).fill("35"); // nouvelle version du RCP
  await page.getByRole("button", { name: "Appliquer à tous les champs" }).click(); // la décision de transfert
  await page.getByRole("button", { name: "Enregistrer (remet la revue à zéro)" }).click();
  await page.getByRole("button", { name: "Soumettre" }).click();
  await expect(page.locator("h1 .badge")).toHaveText("en première validation");

  await login(page, "cpt-13");
  await page.goto(updateUrl);
  await expect(page.getByText("nouvelles valeurs en vigueur à partir du 2027-09-01")).toBeVisible();
  const updateSources = page.getByRole("button", { name: "Afficher la source" });
  for (let left = await updateSources.count(); left > 0; left--) {
    await updateSources.first().click();
    await expect(updateSources).toHaveCount(left - 1);
  }
  for (const box of await page.getByRole("checkbox").all()) await box.check();
  await page.getByRole("button", { name: "Valider" }).click();
  await expect(page.locator("h1 .badge")).toHaveText("en seconde validation");
  await blindEntry(page, updateUrl, maNumber, "35");

  // La fiche montre le nouveau titulaire, l'historique garde l'ancien ; la veille de l'effet, l'ancien est restitué.
  await page.goto(sheetUrl);
  const regulation = page.locator("#reglementation");
  await expect(regulation.locator("dd").filter({ hasText: "Gamma Vétérinaire (fictif)" })).toBeVisible();
  const change = regulation.locator("tr", { hasText: "Titulaire" });
  await expect(change).toContainText("Laboratoires Alpha (fictif)");
  await expect(change).toContainText("Gamma Vétérinaire (fictif)");
  await change.getByRole("link", { name: "2027-09-01" }).click();
  await expect(page).toHaveURL(/as_of=2027-08-31/);
  await expect(page.locator("#reglementation dd").filter({ hasText: "Laboratoires Alpha (fictif)" })).toBeVisible();

  // CT-REF-05 : le RCP v2 (35 jours) s'affiche ; la v1 (30 jours) reste consultable depuis la fiche.
  await page.goto(sheetUrl);
  const rcp2 = page.locator("#rcp");
  await expect(rcp2).toContainText("Version v2, en vigueur depuis le 2027-09-01");
  await expect(rcp2.locator("tbody tr", { hasText: "viande et abats" }).first()).toContainText("35 jours");
  await rcp2.getByRole("link", { name: "v1 (dès le 2027-08-15)" }).click();
  await expect(page).toHaveURL(/as_of=2027-08-15/);
  await expect(page.locator("#rcp")).toContainText("Version v1, en vigueur depuis le 2027-08-15");
  await expect(page.locator("#rcp tbody tr", { hasText: "viande et abats" }).first()).toContainText("30 jours");
});

test("litige entre sources : B oppose une autre source, l'arbitre retient la plus récente et motive (CT-VAL-03)", async ({ page }) => {
  test.setTimeout(180_000);
  const stamp = Date.now().toString().slice(-6);
  const origin = { origin: "http://localhost:3100" };

  // A dépose la décision et la liste officielle, puis soumet une fiche qui cite la décision (préparée par l'API)
  await login(page, "cpt-06");
  const deposit = async (title: string) => {
    const r = await page.request.post("/api/bff/v1/curation/documents", {
      headers: origin,
      multipart: {
        file: { name: `${stamp}.pdf`, mimeType: "application/pdf", buffer: Buffer.from(`%PDF-1.7 ${title} ${stamp}`) },
        title: `${title} ${stamp} (SPÉCIMEN)`,
        nature: "officielle",
        document_date: "2027-08-20",
      },
    });
    expect(r.status()).toBe(201);
    return (await r.json()).id as number;
  };
  const decision = await deposit("Décision d'AMM");
  const listing = await deposit("Liste des AMM");
  const critical = [
    "denomination", "ma_number", "jurisdiction", "events", "holder", "components", "pharmaceutical_form",
    "routes", "target_species", "posology", "withdrawal_periods", "prohibitions", "contraindications",
    "dispensing_condition",
  ];
  const payload = {
    jurisdiction: "PA",
    ma_number: `PA-V-2027-L${stamp}`,
    holder: "Laboratoires Alpha (fictif)",
    dispensing_condition: "sur ordonnance vétérinaire",
    grant_date: "2027-08-15",
    events: [{ type: "octroi", decision_date: "2027-08-15", effective_date: "2027-08-15" }],
    product: {
      name: `Produit-L${stamp}`,
      designation: "florfénicol 300 mg/mL, solution injectable",
      pharmaceutical_form: "solution injectable",
      routes: ["IM"],
      target_species: ["bovins"],
      components: [
        { substance_id: "sub-10", strength_as_stated: "300 mg/mL", strength_value: "300", strength_unit: "mg", strength_basis: "par mL" },
      ],
    },
    spc: {
      languages: ["fr"],
      posology: "20 mg/kg en IM, deux injections à 48 h d'intervalle",
      contraindications: [],
      restrictions: [],
      withdrawal_periods: [
        { species: "bovins", commodity: "viande et abats", route: "IM", kind: "valeur", value: "30", unit: "jour" },
      ],
    },
  };
  const provenance = Object.fromEntries(critical.map((f) => [f, { document_id: decision, page: 1 }]));
  const created = await page.request.post("/api/bff/v1/curation/proposals", { headers: origin, data: { payload, provenance } });
  expect(created.status(), await created.text()).toBe(201);
  const id = (await created.json()).id as number;
  expect((await page.request.post(`/api/bff/v1/curation/proposals/${id}/submit`, { headers: origin })).status()).toBe(200);

  // B affiche la source citée du délai, constate que la liste officielle dit autre chose et met la fiche en litige
  await login(page, "cpt-13");
  await page.goto(`/validation/${id}`);
  const wp = page.locator(".validation-split tbody tr", { hasText: "Délais d'attente" });
  await wp.getByRole("button", { name: "Afficher la source" }).click();
  await expect(wp.getByText(`doc. n° ${decision}, p. 1`)).toBeVisible();
  await page.getByText("Signaler une discordance entre sources").click();
  await page.getByLabel("Champ (source citée affichée)").selectOption({ label: "Délais d'attente" });
  await page.getByLabel("Source opposée").selectOption({ label: `Liste des AMM ${stamp} (SPÉCIMEN) (n° ${listing})` });
  await page.getByLabel("Page", { exact: true }).fill("2");
  await page.getByLabel("Valeur lue dans cette source").fill("viande et abats : 35 jours");
  await page.getByLabel("Description de la discordance").fill("La liste officielle indique 35 jours, la décision 30");
  await page.getByRole("button", { name: "Mettre en litige" }).click();
  await expect(page.locator("h1 .badge")).toHaveText("en litige");
  await expect(page.getByText("Vous avez déjà agi sur cette fiche")).toBeVisible();

  // L'arbitre voit les deux sources, retient l'autre et motive : la fiche revient au préparateur
  await login(page, "cpt-15");
  await page.goto(`/validation/${id}`);
  const arbitration = card(page, "Arbitrage du litige entre sources");
  await expect(arbitration).toContainText(`(doc. ${decision}, p. 1)`);
  await expect(arbitration).toContainText(`viande et abats : 35 jours (doc. ${listing}, p. 2)`);
  await arbitration.getByLabel("retenir l'autre source (renvoi au préparateur)").check();
  const reason = `Liste du 1er septembre plus récente que la décision (${stamp})`;
  await arbitration.getByLabel("Motif (obligatoire, inscrit au journal)").fill(reason);
  await arbitration.getByRole("button", { name: "Arbitrer" }).click();
  await expect(page.locator("h1 .badge")).toHaveText("proposée");
  await expect(page.getByText(`Motif : ${reason}`)).toBeVisible();
  await expect(page.locator("li", { hasText: "discordance entre sources" })).toBeVisible();
});

test("alerte de rappel de lot : proposée par le responsable réglementaire, publiée après contrôle d'un second validateur (CT-ALR-01)", async ({ page }) => {
  test.setTimeout(120_000);
  const lot = `L27-E${Date.now().toString().slice(-5)}`;

  // Le responsable réglementaire propose l'alerte : elle attend son contrôle et ne paraît pas encore
  await login(page, "cpt-07");
  await page.goto("/validation/alertes");
  await page.getByRole("button", { name: "Proposer une alerte" }).click();
  await page.getByLabel("Type").selectOption("rappel de lot");
  await page.getByLabel("Niveau").selectOption("rouge");
  await page.locator("label.admin-role-check", { hasText: "Pays A" }).click(); // case stylée en pastille
  await expect(page.getByLabel("Pays A")).toBeChecked();
  await page.getByLabel("AMM concernées (identifiants, séparés par des virgules)").fill("amm-017");
  await page.getByLabel("Numéros de lot").fill(lot);
  await page.getByLabel("Texte publié").fill(`Rappel du lot ${lot} : ne plus délivrer ni utiliser (alerte fictive de test).`);
  await page.getByRole("button", { name: "Proposer", exact: true }).click();
  await expect(page.getByText(/proposée : elle paraîtra après le contrôle d'une seconde personne/)).toBeVisible();
  const row = page.locator("tbody tr", { hasText: lot });
  await expect(row).toContainText("À contrôler");
  await expect(row).toContainText("Contrôle par une seconde personne"); // l'auteur ne se contrôle pas
  await page.goto("/alertes");
  await expect(page.getByText(lot)).toHaveCount(0);

  // Un validateur seul ne propose rien, mais contrôle et publie
  await login(page, "cpt-06");
  await page.goto("/validation/alertes");
  await expect(page.getByRole("button", { name: "Proposer une alerte" })).toHaveCount(0);
  const pending = page.locator("tbody tr", { hasText: lot });
  await pending.getByRole("button", { name: "Publier" }).click();
  await expect(page.getByText(/Alerte alr-\d+ publiée/)).toBeVisible();

  // L'alerte paraît sur la page des alertes et en bandeau sur la fiche
  await page.goto("/alertes");
  await expect(page.getByText(lot).first()).toBeVisible();
  await page.goto("/amm/amm-017");
  await expect(page.getByRole("alert").filter({ hasText: lot })).toContainText("Rappel de lot");
});

test("tâches de vérification : une AMM échue sans renouvellement attend une vérification (CT-REF-08)", async ({ page }) => {
  await login(page, "cpt-06");
  await page.goto("/validation");
  const tasks = page.locator("#verifications");
  await expect(tasks.getByRole("heading", { name: /Tâches de vérification/ })).toBeVisible();
  const row = tasks.locator("tbody tr", { hasText: "dépassée sans renouvellement connu" }).first();
  await expect(row).toBeVisible();
  await row.getByRole("link").first().click();
  await expect(page.locator(".sheet-head")).toContainText("expirée, à confirmer");
});

test("RCP : les rubriques sont extraites du PDF déposé, relues, puis jointes à la proposition", async ({ page }) => {
  test.setTimeout(90_000);
  const stamp = Date.now().toString().slice(-6);
  await login(page, "cpt-06");
  await page.goto("/validation/documents");
  const pdf = readFileSync(path.join(__dirname, "fixtures", "rcp-specimen.pdf"));
  await page.getByLabel("Fichier (PDF, image)").setInputFiles({
    name: `rcp-${stamp}.pdf`,
    mimeType: "application/pdf",
    buffer: Buffer.concat([pdf, Buffer.from(`%${stamp}\n`)]), // empreinte unique à chaque passage
  });
  await page.getByLabel("Titre").fill(`RCP ${stamp} (SPÉCIMEN)`);
  await page.getByLabel("Date du document").fill("2027-08-20");
  await page.getByRole("button", { name: "Déposer" }).click();
  const deposited = page.getByText(/Document n° (\d+) enregistré/);
  await expect(deposited).toBeVisible();
  const id = (await deposited.innerText()).match(/n° (\d+)/)![1];

  await page.goto("/validation/nouvelle");
  await page.getByLabel("Document source").selectOption(id);
  await page.getByRole("button", { name: "Extraire les rubriques" }).click();
  await expect(page.locator(".spc-flash")).toContainText("10 rubriques extraites sur 3 pages");
  await expect(page.locator(".spc-flash")).toContainText("Non trouvées : 3.5, 3.11");
  await expect(page.getByLabel("Texte de la rubrique 3.12")).toHaveValue(/^Viande et abats : 30 jours\./);
  await expect(page.getByLabel("Page de la rubrique 3.12")).toHaveValue("2");

  // Reprise de la rubrique 3.9 dans le champ structuré, puis correction à la main.
  await page.getByRole("button", { name: "Reprendre en posologie" }).click();
  await expect(page.getByRole("textbox", { name: /^Posologie/ })).toHaveValue(/^Voie intramusculaire\. 20 mg\/kg/);
  await page.getByRole("button", { name: "Retirer la rubrique 2" }).click();
  await expect(page.getByLabel("Texte de la rubrique 2")).toHaveCount(0);
});

test("import : une liste officielle devient des propositions, les lignes erronées sont rapportées", async ({ page }) => {
  const stamp = Date.now().toString().slice(-6);
  await login(page, "cpt-06");
  await page.goto("/validation/documents");
  await page.getByLabel("Fichier (PDF, image)").setInputFiles({
    name: `liste-${stamp}.pdf`,
    mimeType: "application/pdf",
    buffer: Buffer.from(`%PDF-1.4 liste officielle ${stamp} (SPECIMEN)\n`),
  });
  await page.getByLabel("Titre").fill(`Liste des AMM ${stamp} (SPÉCIMEN)`);
  await page.getByLabel("Date du document").fill("2027-08-20");
  await page.getByRole("button", { name: "Déposer" }).click();
  const deposited = page.getByText(/Document n° (\d+) enregistré/);
  await expect(deposited).toBeVisible();
  const id = (await deposited.innerText()).match(/n° (\d+)/)![1];

  await page.goto("/validation");
  await page.getByRole("link", { name: "Importer une liste" }).first().click();
  await page.getByLabel("Liste officielle déposée (source citée)").selectOption(id);
  const csv = [
    "juridiction;numero_amm;denomination;forme_pharmaceutique;substances;titulaire;date_octroi;voies;especes",
    `PA;PA-V-${stamp}-1;Produit-${stamp}-1;solution injectable;oxytétracycline 100 mg/mL;Alpha (fictif);01/03/2027;IM;bovins`,
    `PA;PA-V-${stamp}-2;Produit-${stamp}-2;comprimé;aspirine 50 mg/comprimé;Alpha (fictif);2027-03-01;orale;chiens`,
    `PA;PA-V-${stamp}-3;Produit-${stamp}-3;bolus;albendazole 2,5 g/bolus;Alpha (fictif);2027-03-01;orale;bovins | ovins`,
  ].join("\r\n");
  await page.getByLabel("Fichier à importer (CSV ou XLSX)").setInputFiles({
    name: `liste-${stamp}.csv`,
    mimeType: "text/csv",
    buffer: Buffer.from(csv, "utf-8"),
  });
  await page.getByRole("button", { name: "Importer" }).click();
  await expect(page.getByRole("status")).toContainText("2 propositions créées sur 3 lignes ; 1 ligne écartée");
  const rejected = page.locator("tr", { hasText: "aspirine" });
  await expect(rejected).toContainText("substances");
  await expect(rejected.locator("td").first()).toHaveText("3");

  await page.getByRole("link", { name: `PA-V-${stamp}-1` }).click();
  await expect(page.getByText("proposée").first()).toBeVisible();
  await expect(page.getByText(/Révision 1 · import/)).toBeVisible();
  await expect(page.getByLabel("Dénomination", { exact: true })).toHaveValue(`Produit-${stamp}-1`);
});

test("copilot : tableau du registre, réponse contrôlée, affinage, abstention, signalement", async ({ page }) => {
  // Prérequis : passerelle sur :8001 ; le faux modèle (backend/tests/fake_llm.py) suffit pour ce parcours.
  await login(page, "cpt-03");
  await page.goto("/copilote");
  const ask = async (q: string) => {
    await page.getByLabel(/Votre question/).fill(q);
    await page.getByRole("button", { name: "Envoyer" }).click();
    await expect(page.getByRole("button", { name: "Envoyer" })).toBeVisible({ timeout: 60_000 });
  };

  await ask("Quels produits à base d'ivermectine sont autorisés pour les bovins ?");
  const turn = page.locator(".copilot-turn").nth(0);
  await expect(turn.locator("tbody tr")).toHaveCount(2);
  await expect(turn).toContainText("2 enregistrements du registre");
  await expect(turn).toContainText("Le registre compte 2 produits pour cette recherche.");
  await expect(turn).toContainText("Juridiction : Pays A · vérification la plus ancienne : 2027-07-13 · niveau de preuve le plus faible : A");
  await expect(turn).toContainText("Ne remplace pas le jugement clinique du vétérinaire.");

  await ask("Lesquels sont injectables ?");
  await expect(page.locator(".copilot-turn").nth(1).locator("tbody tr")).toHaveCount(2);

  await ask("Quel traitement choisir pour une vache qui tousse ?");
  await expect(page.locator(".copilot-turn").nth(2)).toContainText("ne dispose pas de données vérifiées");

  await turn.getByRole("button", { name: "Signaler une erreur" }).click();
  await expect(turn).toContainText(/Signalement reçu \(ticket QUAL-\d+\)/);
});

test("administration : tableau de bord pour l'administrateur, accès refusé au visiteur", async ({ page }) => {
  test.setTimeout(90_000);
  await login(page, "cpt-09");
  await page.goto("/admin");
  await expect(page.getByRole("heading", { name: "Tableau de bord" })).toBeVisible();
  await expect(page.getByText("AMM publiées", { exact: true })).toBeVisible();
  await page.getByRole("link", { name: "Journal d'audit" }).click();
  await expect(page.getByText("Chaîne intacte")).toBeVisible();

  await login(page, "cpt-01");
  await page.goto("/admin");
  await expect(page.getByRole("heading", { name: "Administration réservée" })).toBeVisible();
});

test("paramètres : un texte de bandeau change sans livraison de code, après approbation d'un second administrateur (CT-ADM-04)", async ({ page }) => {
  test.setTimeout(120_000);
  const reason = `Parcours e2e ${Date.now()}`;
  const text = `Aucune source officielle exploitable à ce jour (${reason}).`;
  await login(page, "cpt-09");
  await page.goto("/admin/parametres");
  const card = page.locator("section", { has: page.getByRole("heading", { name: "Bandeau « non vérifiable »" }) });
  await card.getByRole("button", { name: "Proposer un changement" }).click();
  await card.getByLabel("Nouveau texte").fill(text);
  await card.getByLabel("Date d'effet").fill("2030-01-01"); // date lointaine : les autres parcours n'en voient rien
  await card.getByLabel("Motif").fill(reason);
  await card.getByRole("button", { name: "Soumettre à approbation" }).click();
  await expect(page.getByRole("status")).toContainText("sans effet tant qu'un second administrateur");
  const item = page.locator(".param-changes li", { hasText: reason });
  await expect(item).toContainText("En attente d'un second administrateur fonctionnel");

  await login(page, "cpt-14");
  await page.goto("/admin/parametres");
  await item.getByRole("button", { name: "Décider…" }).click();
  await item.getByRole("button", { name: "Approuver" }).click();
  await expect(page.getByRole("status")).toContainText("s'applique à partir du 2030-01-01");
  await expect(page.locator("tr", { hasText: text })).toContainText("approuvé");
});

test("comptes et journal : changement de périmètre motivé, retrouvé au journal et à l'export (CT-ADM-01, CT-ADM-03)", async ({ page }) => {
  test.setTimeout(90_000);
  const reason = `Parcours e2e ${Date.now()}`;
  await login(page, "cpt-09");
  await page.goto("/admin/comptes");
  const row = page.locator("tr", { hasText: "cpt-08" });
  const scope = row.locator("td").nth(2);
  await expect(scope).toHaveText("Toutes");

  await row.getByRole("button", { name: /Modifier les rôles et le périmètre/ }).click();
  await scope.getByText(/\(PA\)/).click(); // pastille : la case elle-même est masquée
  await expect(scope.getByRole("button", { name: "Enregistrer" })).toBeDisabled(); // sans motif (RG-33)
  await scope.getByRole("textbox", { name: /Motif/ }).fill(reason);
  await scope.getByRole("button", { name: "Enregistrer" }).click();
  await expect(page.getByRole("status")).toContainText("Rôles et périmètre de");
  await expect(scope).toHaveText("PA");

  await row.getByRole("button", { name: /Modifier les rôles et le périmètre/ }).click();
  await scope.getByText(/\(PA\)/).click();
  await scope.getByRole("textbox", { name: /Motif/ }).fill(`${reason} (retour)`);
  await scope.getByRole("button", { name: "Enregistrer" }).click();
  await expect(scope).toHaveText("Toutes");

  await page.goto("/admin/journal");
  await expect(page.getByText("Chaîne intacte")).toBeVisible();
  await page.getByLabel("Identifiant de l'objet").fill("cpt-08");
  await page.getByRole("button", { name: "Filtrer" }).click();
  const entry = page.locator("tr", { hasText: `Motif : ${reason}` }).first();
  await expect(entry).toContainText("Périmètre modifié");
  await expect(entry).toContainText("cpt-09");
  const href = await page.getByRole("link", { name: "Exporter (CSV)" }).getAttribute("href");
  expect(href).toContain("object_id=cpt-08");
  const csv = await page.request.get(href!);
  expect(csv.headers()["content-type"]).toContain("text/csv");
  expect(await csv.text()).toContain(reason);
});

/** Code TOTP (RFC 6238, SHA-1, 6 chiffres, 30 s) calculé comme une application d'authentification. */
function totp(secret: string, at = Date.now()): string {
  const alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567";
  let bits = "";
  for (const c of secret) bits += alphabet.indexOf(c).toString(2).padStart(5, "0");
  const key = Buffer.from(bits.match(/.{8}/g)!.map((b) => parseInt(b, 2)));
  const counter = Buffer.alloc(8);
  counter.writeBigUInt64BE(BigInt(Math.floor(at / 1000 / 30)));
  const digest = createHmac("sha1", key).update(counter).digest();
  const offset = digest[digest.length - 1] & 0x0f;
  return String((digest.readUInt32BE(offset) & 0x7fffffff) % 1_000_000).padStart(6, "0");
}

test("double authentification : activation, connexion avec code, refus d'un code faux, désactivation", async ({ page }) => {
  test.setTimeout(90_000);
  await login(page, "cpt-04");
  await page.goto("/compte/securite");
  await page.getByRole("button", { name: "Activer la double authentification" }).click();
  const secret = (await page.locator(".mfa-secret").innerText()).trim();
  await page.getByLabel("Code à 6 chiffres").fill(totp(secret));
  await page.getByRole("button", { name: "Confirmer et activer" }).click();
  await expect(page.getByText("Double authentification active", { exact: true })).toBeVisible();

  // Nouvelle connexion : le mot de passe ne suffit plus.
  await page.context().clearCookies();
  await page.goto("/connexion?next=/compte/securite");
  await page.getByLabel("Adresse e-mail").fill("demo04@recallpharma.example");
  await page.getByLabel("Mot de passe", { exact: true }).fill("demo-recallpharma");
  await page.getByRole("button", { name: "Se connecter" }).click();
  await expect(page.getByRole("heading", { name: "Code de vérification" })).toBeVisible();
  await page.getByLabel("Code à 6 chiffres").fill("000000");
  await page.getByRole("button", { name: "Vérifier" }).click();
  await expect(page.locator(".auth-error")).toContainText("Code incorrect");
  await page.getByLabel("Code à 6 chiffres").fill(totp(secret, Date.now() + 30_000));
  await page.getByRole("button", { name: "Vérifier" }).click();
  await expect(page).toHaveURL(/\/compte\/securite/);

  // Désactivation : un code déjà utilisé est refusé (anti-rejeu), on attend donc le pas de 30 s suivant.
  await page.waitForTimeout(30_000 - (Date.now() % 30_000) + 500);
  await page.getByLabel("Code à 6 chiffres").fill(totp(secret, Date.now() + 30_000));
  await page.getByRole("button", { name: "Désactiver" }).click();
  await expect(page.getByText("Double authentification désactivée.")).toBeVisible();
});
