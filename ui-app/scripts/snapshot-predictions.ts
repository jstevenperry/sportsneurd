// Captures the Predictions screen for each sport and writes static snapshot pages.
// Usage: npm run snapshot:predictions -- [nfl nba ncaabb]
// Env: SNAPSHOT_UI_URL (default http://localhost:3000)

import { mkdir, readdir, writeFile } from "node:fs/promises";
import path from "node:path";
import { chromium, type Browser } from "playwright";
import {
  buildSnapshotPage,
  buildSportPage,
  noOddsSwitchHtml,
  snapshotFileName,
} from "../lib/prediction-snapshots";

const DEFAULT_SPORTS = ["nfl", "nba", "ncaabb"];
const RUN_TIMEOUT_MS = 60 * 60 * 1000;

const uiUrl = process.env.SNAPSHOT_UI_URL ?? "http://localhost:3000";
const outputRoot = path.resolve(process.cwd(), "../cloudflare-pages/public");
const requestedSports = process.argv.slice(2);
const sports = requestedSports.length > 0 ? requestedSports : DEFAULT_SPORTS;

async function captureSport(browser: Browser, sport: string) {
  const page = await browser.newPage();
  try {
    await page.goto(uiUrl);
    await page
      .locator('h2:text-is("Predictions") + ul')
      .getByRole("button", { name: sport.toUpperCase(), exact: true })
      .click();
    await page.getByRole("button", { name: "Run predictions" }).click();

    const download = page.getByRole("button", { name: "Download Results" });
    const failure = page.locator('p[role="alert"]');
    await download.or(failure).first().waitFor({ timeout: RUN_TIMEOUT_MS });
    if (!(await download.isVisible())) {
      throw new Error(`${sport}: run failed: ${await failure.innerText()}`);
    }

    await Promise.all([page.waitForEvent("download"), download.click()]);
    const fileName = snapshotFileName(sport, new Date());

    const bodyHtml = await page.locator("section.predictions").evaluate((section) => {
      const clone = section.cloneNode(true) as HTMLElement;
      clone.querySelectorAll(".predictions-controls").forEach((node) => node.remove());
      // The live React switches do nothing in a static file. Mark each with a placeholder, in table order (recent, then upcoming).
      // Query once: replacing a node shifts the indexes of a live query.
      const labels = Array.from(clone.querySelectorAll(".nd-switch-label"));
      ["recent", "upcoming"].forEach((table, index) => {
        const node = labels[index];
        if (node) node.outerHTML = `<span data-no-odds-switch="${table}"></span>`;
      });
      return clone.outerHTML;
    });
    const filledHtml = bodyHtml.replace(
      /<span data-no-odds-switch="(recent|upcoming)"><\/span>/g,
      (_, table: "recent" | "upcoming") => noOddsSwitchHtml(table),
    );


    const sportDir = path.join(outputRoot, "predictions", sport);
    await mkdir(sportDir, { recursive: true });
    await writeFile(path.join(sportDir, fileName), buildSnapshotPage({ sport, bodyHtml: filledHtml }));

    const fileNames = (await readdir(sportDir)).filter((name) => name.endsWith(".html"));
    await writeFile(
      path.join(outputRoot, "predictions", `${sport}.html`),
      buildSportPage({ sport, fileNames }),
    );
    console.log(`${sport}: wrote ${fileName}`);
  } finally {
    await page.close();
  }
}

async function main() {
  const browser = await chromium.launch();
  try {
    for (const sport of sports) {
      await captureSport(browser, sport);
    }
  } finally {
    await browser.close();
  }
}

main().catch((error: unknown) => {
  console.error(error);
  process.exitCode = 1;
});
