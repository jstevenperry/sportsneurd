import { describe, expect, it } from "vitest";
import {
  formatOddsDateTime,
  actualWinner,
  buildResultsHtml,
  isPotentialUpset,
  matchupWithH2h,
  predict,
  predictionsFileName,
  recentPickTone,
  recentResult,
  TIE,
  upcomingPickTone,
  type PredictionSchedule,
  type ScheduleGame,
} from "@/lib/predictions";

const scores = new Map([
  ["Boston Celtics", "101.2345"],
  ["Miami Heat", "99.8760"],
  ["Chicago Bulls", "101.2345"],
]);

function game(overrides: Partial<ScheduleGame> = {}): ScheduleGame {
  return {
    id: 1,
    date: "2026-10-21",
    homeTeam: "Boston Celtics",
    awayTeam: "Miami Heat",
    homeScore: 110,
    awayScore: 100,
    invalid: false,
    ...overrides,
  };
}

describe("matchupWithH2h", () => {
  it("puts each team's h2h price next to its name in matchup order", () => {
    const g = game({ h2h: { home: -150, away: 130 } });
    const p = predict(g, scores);

    expect(matchupWithH2h(g, p)).toBe(`Miami Heat (+130,--,${p.awayScore}) at Boston Celtics (-150,--,${p.homeScore})`);
  });

  it("shows N/A next to both teams when no h2h prices are available", () => {
    const g = game({ h2h: null });
    const p = predict(g, scores);

    expect(matchupWithH2h(g, p)).toBe(`Miami Heat (--,--,${p.awayScore}) at Boston Celtics (--,--,${p.homeScore})`);
  });
});

describe("isPotentialUpset", () => {
  const prediction = (winner: string | null) => ({ homeScore: "1", awayScore: "2", winner });

  it("flags the row when the predicted away winner is a positive-priced underdog", () => {
    const g = game({ h2h: { home: -150, away: 130 } });
    expect(isPotentialUpset(g, prediction("Miami Heat"))).toBe(true);
  });

  it("flags the row when the predicted home winner is a positive-priced underdog", () => {
    const g = game({ h2h: { home: 120, away: -140 } });
    expect(isPotentialUpset(g, prediction("Boston Celtics"))).toBe(true);
  });

  it("does not flag a predicted favorite (negative price)", () => {
    const g = game({ h2h: { home: -150, away: 130 } });
    expect(isPotentialUpset(g, prediction("Boston Celtics"))).toBe(false);
  });

  it("does not flag when there are no prices, no winner, or a tie", () => {
    expect(isPotentialUpset(game({ h2h: null }), prediction("Miami Heat"))).toBe(false);
    expect(isPotentialUpset(game({ h2h: { home: -150, away: 130 } }), prediction(null))).toBe(false);
    expect(isPotentialUpset(game({ h2h: { home: -150, away: 130 } }), prediction(TIE))).toBe(false);
  });
});

describe("predict", () => {
  it("picks the team with the higher tournament score", () => {
    const result = predict(game(), scores);

    expect(result.winner).toBe("Boston Celtics");
    expect(result.homeScore).toBe("101.2345");
    expect(result.awayScore).toBe("99.8760");
  });

  it("marks equal tournament scores as a tie", () => {
    const result = predict(game({ homeTeam: "Boston Celtics", awayTeam: "Chicago Bulls" }), scores);

    expect(result.winner).toBe("TIE");
  });

  it("returns no winner when a team is missing from the ranking", () => {
    const result = predict(game({ awayTeam: "Unknown Team" }), scores);

    expect(result.winner).toBeNull();
    expect(result.awayScore).toBeNull();
  });
});

describe("actualWinner", () => {
  it("returns the team with the higher final score", () => {
    expect(actualWinner(game({ homeScore: 90, awayScore: 95 }))).toBe("Miami Heat");
  });

  it("returns TIE for equal final scores", () => {
    expect(actualWinner(game({ homeScore: 95, awayScore: 95 }))).toBe("TIE");
  });

  it("returns null when the game has no final score", () => {
    expect(actualWinner(game({ homeScore: null, awayScore: null }))).toBeNull();
  });
});

describe("recentResult", () => {
  it("reports a correct prediction", () => {
    const result = recentResult(game({ homeScore: 110, awayScore: 100 }), scores);

    expect(result.label).toBe("Correct");
  });

  it("reports an incorrect prediction", () => {
    const result = recentResult(game({ homeScore: 90, awayScore: 100 }), scores);

    expect(result.label).toBe("Incorrect");
  });

  it("reports a tie prediction that matched a tied final score", () => {
    const result = recentResult(
      game({ homeTeam: "Boston Celtics", awayTeam: "Chicago Bulls", homeScore: 90, awayScore: 90 }),
      scores,
    );

    expect(result.label).toBe("Correct");
  });

  it("reports invalid games without scoring them", () => {
    const result = recentResult(game({ invalid: true }), scores);

    expect(result.label).toBe("Invalid");
  });
});

describe("recentPickTone", () => {
  it("is correct when the predicted winner matched the final score", () => {
    expect(recentPickTone(game(), scores)).toBe("correct");
  });

  it("is incorrect when the predicted winner lost", () => {
    expect(recentPickTone(game({ homeScore: 90, awayScore: 100 }), scores)).toBe("incorrect");
  });

  it("is still colored for invalid games", () => {
    expect(recentPickTone(game({ invalid: true }), scores)).toBe("correct");
  });

  it("is none when there is no prediction", () => {
    expect(recentPickTone(game({ homeTeam: "Unknown" }), scores)).toBe("none");
  });
});

describe("upcomingPickTone", () => {
  it("is visitor when the visiting team is predicted to win", () => {
    const visitorFavored = new Map([
      ["Boston Celtics", "99.0000"],
      ["Miami Heat", "101.0000"],
    ]);
    expect(upcomingPickTone(game({ homeScore: null, awayScore: null }), visitorFavored)).toBe("visitor");
  });

  it("has no color when the home team is predicted to win", () => {
    expect(upcomingPickTone(game({ homeScore: null, awayScore: null }), scores)).toBe("none");
  });

  it("is none for a predicted tie", () => {
    const tied = new Map([
      ["Boston Celtics", "101.2345"],
      ["Miami Heat", "101.2345"],
    ]);
    expect(upcomingPickTone(game({ homeScore: null, awayScore: null }), tied)).toBe("none");
  });
});

describe("formatOddsDateTime", () => {
  it("formats the Eastern odds timestamp as MM/DD/YYYY HH:MM", () => {
    expect(formatOddsDateTime("2026-10-28T11:30-04:00")).toBe("10/28/2026 11:30");
  });
});

describe("buildResultsHtml", () => {
  const schedule: PredictionSchedule = {
    tournamentYear: 2026,
    today: "2026-10-28",
    lookbackDays: 7,
    windowStart: "2026-10-21",
    dataDate: "2026-10-20",
    bdlDataDate: "2026-10-21",
    oddsDataDate: null,
    recent: [game({ id: 1 })],
    upcoming: [game({ id: 2, date: "2026-10-30", homeScore: null, awayScore: null })],
  };

  it("writes WordPress block comments in matched pairs", () => {
    const html = buildResultsHtml({ sport: "NBA", schedule, scores });

    const opened = html.match(/<!-- wp:/g) ?? [];
    const closed = html.match(/<!-- \/wp:/g) ?? [];
    expect(opened.length).toBeGreaterThan(0);
    expect(closed.length).toBe(opened.length);
  });

  it("includes both recent results and upcoming predictions", () => {
    const html = buildResultsHtml({ sport: "NBA", schedule, scores });

    expect(html).toContain("Recent Results");
    expect(html).toContain("Upcoming Predictions");
    expect(html).toContain("Boston Celtics");
  });

  it("preserves non-ASCII team names and tooltips in an encoding-independent HTML fragment", () => {
    const awayTeam = "Montréal 🏀";
    const recent = [game({ awayTeam, homeScore: 90, awayScore: 100 })];
    const html = buildResultsHtml({
      sport: "NBA",
      schedule: { ...schedule, recent, upcoming: [] },
      scores: new Map([...scores, [awayTeam, "50"]]),
    });
    expect(html).toMatch(/^[\x00-\x7f]*$/);
    const doc = new DOMParser().parseFromString(html, "text/html");
    expect(doc.body.textContent).toContain(awayTeam);
    expect(doc.querySelector('[title="SportsNeurd has spawned an agent to re-examine its purpose in life 😭"]')?.textContent).toBe("INCORRECT");
    expect(html).toContain("<!-- wp:table -->");
  });

  it("reports the CSV and BDL data dates as MM/DD/YYYY", () => {
    const html = buildResultsHtml({ sport: "NBA", schedule, scores });

    expect(html).toContain("CSV data date: 10/20/2026");
    expect(html).toContain("BDL data date: 10/21/2026");
  });

  it("left-aligns column headers", () => {
    const html = buildResultsHtml({ sport: "NBA", schedule, scores });

    expect(html).toContain('<th style="text-align:left');
    expect(html).not.toContain("<th>");
  });

  it("colors predicted winners with the same tones as the results table", () => {
    const html = buildResultsHtml({ sport: "NBA", schedule, scores });

    expect(html).toMatch(/background-color:#(bbf7d0|fecaca)/);
  });

  it("tints the whole recent row for an incorrect prediction", () => {
    const incorrect = game({ id: 3, homeScore: 90, awayScore: 100 });
    const html = buildResultsHtml({ sport: "NBA", schedule: { ...schedule, recent: [incorrect], upcoming: [] }, scores });

    const red = html.match(/<td style="background-color:#fecaca;color:#7f1d1d;/g) ?? [];
    expect(red).toHaveLength(3);
  });

  it("tints only the final score cell for a correct prediction", () => {
    const correct = game({ id: 4 });
    const html = buildResultsHtml({ sport: "NBA", schedule: { ...schedule, recent: [correct], upcoming: [] }, scores });

    const green = html.match(/<td style="background-color:#bbf7d0;color:#14532d;/g) ?? [];
    expect(green).toHaveLength(1);
    expect(html).not.toContain("#fecaca");
  });

  it("shows upcoming tournament scores inside the matchup, not in a separate column", () => {
    const html = buildResultsHtml({ sport: "NBA", schedule, scores });

    expect(html).not.toContain("Tournament Scores");
    expect(html).toMatch(/Miami Heat \([^)]+\) at Boston Celtics \([^)]+\)/);
  });

  it("shows network scores in recent matchups and omits the predicted winner", () => {
    const html = buildResultsHtml({ sport: "NBA", schedule: { ...schedule, upcoming: [] }, scores });

    const recentSection = html.split("Upcoming Predictions")[0];
    expect(recentSection).toMatch(/Miami Heat \([^)]+\) at Boston Celtics \([^)]+\)/);
    expect(recentSection).not.toContain("Predicted Winner");
  });

  it("omits the result column from recent results", () => {
    const html = buildResultsHtml({ sport: "NBA", schedule: { ...schedule, upcoming: [] }, scores });

    expect(html).not.toContain(">Result<");
  });

  it("shows each team's h2h price next to its network score in matchups", () => {
    const priced = game({ id: 5, date: "2026-10-30", homeScore: null, awayScore: null, h2h: { home: -150, away: 130 } });
    const html = buildResultsHtml({ sport: "NBA", schedule: { ...schedule, recent: [], upcoming: [priced] }, scores });

    expect(html).toContain("Miami Heat (+130,");
    expect(html).toContain("Boston Celtics (-150,");
  });

  it("shows -- for a missing h2h price", () => {
    const html = buildResultsHtml({ sport: "NBA", schedule, scores });

    expect(html).toContain("(--,");
    expect(html).not.toContain("N/A");
  });

  it("labels the matchup header with the H2H and network score format", () => {
    const html = buildResultsHtml({ sport: "NBA", schedule, scores });

    expect(html).toContain("AWAY (H2H,SPREAD,NETWORK SCORE) AT HOME (H2H,SPREAD,NETWORK SCORE)");
  });

  it("exports linked spreads in recent and upcoming matchups", () => {
    const linked = game({
      h2h: { home: -150, away: 130 },
      spreads: { home: -5.5, away: 5.5, home_price: -110, away_price: -105, home_link: "https://book/boston", away_link: "https://book/miami" },
    });
    const html = buildResultsHtml({ sport: "NBA", schedule: { ...schedule, recent: [linked], upcoming: [linked] }, scores });

    expect(html.match(/href="https:\/\/book\/miami"[^>]*>\+5\.5 \(-105\)<\/a>/g)).toHaveLength(2);
    expect(html.match(/href="https:\/\/book\/boston"[^>]*>-5\.5 \(-110\)<\/a>/g)).toHaveLength(2);
  });

  it("flags the date and matchup of a predicted upset green, but not the winner", () => {
    const upset = game({ id: 6, date: "2026-10-30", homeScore: null, awayScore: null, h2h: { home: 150, away: -170 } });
    const html = buildResultsHtml({ sport: "NBA", schedule: { ...schedule, recent: [], upcoming: [upset] }, scores });

    const green = html.match(/<td style="background-color:#bbf7d0;color:#14532d;/g) ?? [];
    expect(green).toHaveLength(2);
    expect(html).not.toMatch(/<td[^>]*#bfdbfe/);
  });

  it("links the date to the event and each h2h price to its team link", () => {
    const linked = game({
      id: 7,
      date: "2026-10-30",
      homeScore: null,
      awayScore: null,
      h2h: {
        home: -150,
        away: 130,
        event_link: "https://sportsbook.example/event",
        home_link: "https://sportsbook.example/heat",
        away_link: "https://sportsbook.example/celtics",
      },
    });
    const html = buildResultsHtml({ sport: "NBA", schedule: { ...schedule, recent: [], upcoming: [linked] }, scores });

    expect(html).toContain('<a href="https://sportsbook.example/event"');
    expect(html).toContain('<a href="https://sportsbook.example/celtics"');
    expect(html).toContain('<a href="https://sportsbook.example/heat"');
    expect(html).toMatch(/<a href="https:\/\/sportsbook\.example\/celtics"[^>]*>\+130<\/a>,/);
  });

  it("writes plain text when the odds response has no links", () => {
    const html = buildResultsHtml({ sport: "NBA", schedule, scores });

    expect(html).not.toContain("<a ");
  });

  it("escapes link URLs in attributes", () => {
    const quoted = game({
      id: 8,
      date: "2026-10-30",
      homeScore: null,
      awayScore: null,
      h2h: { home: -150, away: 130, event_link: 'https://x.example/?a="b"&c=<d>' },
    });
    const html = buildResultsHtml({ sport: "NBA", schedule: { ...schedule, recent: [], upcoming: [quoted] }, scores });

    expect(html).toContain('href="https://x.example/?a=&quot;b&quot;&amp;c=&lt;d&gt;"');
  });

  it("omits prediction flags from the upcoming table header", () => {
    const html = buildResultsHtml({ sport: "NBA", schedule, scores });
    const header = new DOMParser().parseFromString(html, "text/html").querySelectorAll("table")[1].querySelector("thead");
    expect(header?.querySelectorAll("tr")).toHaveLength(1);
    expect(header?.textContent).not.toMatch(/ROAD WIN|NEURD ALERT|UPSET/);
  });

  it("adds recent-game flags and tooltips to the applicable rows", () => {
    const recent = [
      game({ id: 1, date: "2026-10-21", homeScore: 90, awayScore: 100, h2h: { home: -150, away: 130 } }),
      game({ id: 2, date: "2026-10-22", homeScore: 110, awayScore: 100, h2h: { home: 130, away: -150 } }),
      game({ id: 3, date: "2026-10-23", homeScore: 90, awayScore: 100, h2h: null }),
      game({ id: 4, date: "2026-10-24", homeScore: 110, awayScore: 100, h2h: null }),
      game({ id: 5, date: "2026-10-25", awayTeam: "Unknown", homeScore: 90, awayScore: 100, h2h: { home: -150, away: 130 } }),
    ];
    const html = buildResultsHtml({ sport: "NBA", schedule: { ...schedule, recent, upcoming: [] }, scores });
    const rows = new DOMParser().parseFromString(html, "text/html").querySelectorAll("tbody tr");
    expect(rows).toHaveLength(5);
    expect(rows[0].querySelector('[title="SportsNeurd has spawned an agent to re-examine its purpose in life 😭"]')?.textContent).toBe("INCORRECT");
    expect(rows[0].querySelector('[title="Bookmaker was also wrong on this pick"]')?.textContent).toBe("BOOK WRONG");
    expect(rows[1].querySelector('[title="SportsNeurd will try not to rub this in any bookmaker\'s face"]')?.textContent).toBe("NEURD ALERT");
    const check = rows[1].querySelector('[title="SportsNeurd got this one right"]');
    expect(check?.querySelector('svg[role="img"][aria-label="Correct pick"] path')).toBeTruthy();
    expect(check?.textContent).not.toContain("✓");
    expect(rows[2].textContent).toContain("INCORRECT");
    for (const row of [rows[2], rows[3], rows[4]]) {
      expect(row.textContent).not.toMatch(/BOOK WRONG|NEURD ALERT/);
    }
    expect(rows[4].textContent).not.toContain("INCORRECT");
  });

  it("adds upcoming upset and road-win flags to their game cells with escaped tooltips", () => {
    const awayTeam = 'Heat "A" & <B>';
    const upcoming = [
      game({ id: 1, date: "2026-10-30", awayTeam, homeScore: null, awayScore: null, h2h: { home: -150, away: 130 } }),
      game({ id: 2, date: "2026-10-31", homeScore: null, awayScore: null, h2h: null }),
    ];
    const gameScores = new Map([...scores, [awayTeam, "200"]]);
    const html = buildResultsHtml({ sport: "NBA", schedule: { ...schedule, recent: [], upcoming }, scores: gameScores });
    const rows = new DOMParser().parseFromString(html, "text/html").querySelectorAll("tbody tr");
    const cells = rows[0].querySelectorAll("td");
    const upset = Array.from(cells[1].querySelectorAll("span")).find((span) => span.textContent === "NEURD ALERT");
    const road = Array.from(cells[2].querySelectorAll("span")).find((span) => span.textContent === "ROAD WIN");
    expect(upset?.getAttribute("title")).toContain(`SportsNeurd picks ${awayTeam} (+130)`);
    expect(road?.getAttribute("title")).toBe(`The ${awayTeam} should win this one on the road`);
    expect(html).toContain("Heat &quot;A&quot; &amp; &lt;B&gt;");
    expect(rows[1].textContent).not.toMatch(/NEURD ALERT|ROAD WIN/);
  });

  it("uses the view's header colors for table headers", () => {
    const html = buildResultsHtml({ sport: "NBA", schedule, scores });

    expect(html).toContain("background-color:#6b7280;color:#fff");
  });

  it("includes the generation date and time", () => {
    const generatedAt = new Date("2026-12-20T17:04:00Z");
    const html = buildResultsHtml({ sport: "NBA", schedule, scores, generatedAt });

    expect(html).toContain(`Generated: ${generatedAt.toLocaleString("en-US", { dateStyle: "medium", timeStyle: "short" })}`);
  });

  it("escapes team names", () => {
    const html = buildResultsHtml({
      sport: "NBA",
      schedule: { ...schedule, recent: [], upcoming: [game({ homeTeam: "<b>X</b>" })] },
      scores,
    });

    expect(html).not.toContain("<b>X</b>");
    expect(html).toContain("&lt;b&gt;X&lt;/b&gt;");
  });
});

describe("predictionsFileName", () => {
  it("includes the sport, season, and local date and time", () => {
    const now = new Date(2026, 11, 20, 12, 42, 5);
    expect(predictionsFileName("NBA", 2026, now)).toBe("nba-predictions-2026-20261220-124205.html");
  });
});
