// Builds the static snapshot pages. No path aliases, so the Node snapshot script can import it directly.

export interface SnapshotPageInput {
  sport: string;
  bodyHtml: string;
}

export interface SportPageInput {
  sport: string;
  fileNames: string[];
}

const SNAPSHOT_NAME = /^[a-z]+-predictions-(\d{4})(\d{2})(\d{2})\.html$/;

// One file per sport per day. The date is the Central Time calendar day.
export function snapshotFileName(sport: string, date: Date): string {
  const parts = new Intl.DateTimeFormat("en-CA", {
    timeZone: "America/Chicago",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(date);
  return `${sport}-predictions-${parts.replaceAll("-", "")}.html`;
}

export function parseSnapshotName(fileName: string): { label: string } | null {
  const match = SNAPSHOT_NAME.exec(fileName);
  if (!match) return null;
  const [, year, month, day] = match;
  return { label: `${year}-${month}-${day}` };
}

// Links are relative so the pages also work when opened from disk (file://).
// `root` is the relative path from the page back to the site root, e.g. "../../".
function shell(title: string, content: string, root: string): string {
  return `<!DOCTYPE html>
<html lang="en">
  <head>
    <meta charset="utf-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1" />
    <title>${title}</title>
    <link rel="stylesheet" href="${root}styles/fonts.css" />
    <link rel="stylesheet" href="${root}styles/globals.css" />
  </head>
  <body>
    <main>
      <div class="brand-header">
        <img src="${root}images/SportsNeurdBanner.png" alt="SportsNeurd banner" class="brand-banner" />
        <h1>SportsNeurd</h1>
        <img src="${root}images/brain-sports-analytics-icon.png" alt="Brain Sports Analytics icon" class="brand-icon" />
      </div>
      <nav class="site-nav">
        <a class="lcars-button" href="${root}index.html">Home</a>
        <a class="lcars-button" href="${root}predictions/index.html">Predictions</a>
        <a class="lcars-button" href="${root}terms.html">Terms</a>
      </nav>
${content}
    </main>
  </body>
</html>
`;
}

// Snapshot pages live in predictions/<sport>/, two levels below the site root.
export function buildSnapshotPage({ sport, bodyHtml }: SnapshotPageInput): string {
  const name = sport.toUpperCase();
  const root = "../../";
  const content = `      <p><a class="lcars-button" href="${root}predictions/${sport}.html">Back to ${name} predictions</a></p>
      ${bodyHtml}`;
  return shell(`${name} Predictions | SportsNeurd`, content, root);
}

// Sport pages live in predictions/, one level below the site root.
export function buildSportPage({ sport, fileNames }: SportPageInput): string {
  const name = sport.toUpperCase();
  const root = "../";
  const entries = fileNames
    .flatMap((fileName) => {
      const parsed = parseSnapshotName(fileName);
      return parsed ? [{ fileName, label: parsed.label }] : [];
    })
    .sort((a, b) => (a.label < b.label ? 1 : a.label > b.label ? -1 : 0));

  const items =
    entries.length === 0
      ? "<li>No predictions saved yet.</li>"
      : entries
          .map(
            (entry) =>
              `<li><a href="${sport}/${entry.fileName}">${entry.label}</a></li>`,
          )
          .join("\n          ");

  const content = `      <section class="site-section">
        <h2>Predictions: ${name}</h2>
        <ul class="snapshot-list">
          ${items}
        </ul>
      </section>`;
  return shell(`${name} Predictions | SportsNeurd`, content, root);
}
