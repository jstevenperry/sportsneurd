import { describe, expect, it } from "vitest";
import {
  buildSnapshotPage,
  buildSportPage,
  noOddsSwitchHtml,
  parseSnapshotName,
  snapshotFileName,
} from "./prediction-snapshots";

describe("buildSnapshotPage", () => {
  it("wraps the captured body in the shared site shell", () => {
    const html = buildSnapshotPage({
      sport: "nfl",
      bodyHtml: "<section class=\"predictions\">TABLE</section>",
    });

    expect(html).toContain("<title>NFL Predictions | SportsNeurd</title>");
    expect(html).toContain('href="../../styles/globals.css"');
    expect(html).toContain('href="../../terms.html"');
    expect(html).toContain('href="../../predictions/nfl.html"');
    expect(html).toContain('src="../../images/SportsNeurdBanner.png"');
    expect(html).toContain('<section class="predictions">TABLE</section>');
  });

  it("builds a CSS-only switch for one table that works without JavaScript", () => {
    const html = noOddsSwitchHtml("upcoming");

    expect(html).toContain('<input type="checkbox" id="hide-upcoming-no-odds" class="nd-switch" />');
    expect(html).toContain('<label class="nd-switch-label" for="hide-upcoming-no-odds">');
    expect(html).toContain("Hide NO ODDS games");
  });
});

describe("buildSportPage", () => {
  it("lists snapshots newest first with links into the sport folder", () => {
    const html = buildSportPage({
      sport: "nfl",
      fileNames: [
        "nfl-predictions-20261230.html",
        "nfl-predictions-20261231.html",
      ],
    });

    const newer = html.indexOf("nfl-predictions-20261231.html");
    const older = html.indexOf("nfl-predictions-20261230.html");
    expect(newer).toBeGreaterThan(-1);
    expect(older).toBeGreaterThan(newer);
    expect(html).toContain('href="nfl/nfl-predictions-20261231.html"');
    expect(html).toContain('href="../styles/globals.css"');
    expect(html).toContain('class="site-section futuristic-text"');
    expect(html).toContain("SELECT A DATE TO OPEN THAT DAY");
    expect(html).not.toMatch(/href="\//);
    expect(html).toContain("2026-12-31");
  });

  it("ignores files that do not match the snapshot name", () => {
    const html = buildSportPage({
      sport: "nba",
      fileNames: ["notes.txt", "nba-predictions-2026-20261231-121425.html"],
    });

    expect(html).not.toContain("notes.txt");
    expect(html).not.toContain("nba-predictions-2026-20261231-121425.html");
    expect(html).toContain("No predictions saved yet.");
  });
});

describe("parseSnapshotName", () => {
  it("reads the date from the file name", () => {
    expect(parseSnapshotName("nfl-predictions-20261231.html")).toEqual({
      label: "2026-12-31",
    });
  });

  it("returns null for other file names", () => {
    expect(parseSnapshotName("notes.txt")).toBeNull();
    expect(parseSnapshotName("nfl-predictions-2026-20261231-121425.html")).toBeNull();
  });
});

describe("snapshotFileName", () => {
  it("uses the Central Time calendar day, so every run on that day has the same name", () => {
    const morning = new Date("2027-01-01T17:00:00Z");
    const evening = new Date("2027-01-02T04:30:00Z");

    expect(snapshotFileName("nfl", morning)).toBe("nfl-predictions-20270101.html");
    expect(snapshotFileName("nfl", evening)).toBe("nfl-predictions-20270101.html");
  });
});
