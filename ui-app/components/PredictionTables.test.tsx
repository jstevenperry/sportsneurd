// @vitest-environment jsdom
import { fireEvent, render, screen, within } from "@testing-library/react";
import { useState, type ComponentProps } from "react";
import { describe, expect, it } from "vitest";
import { PredictionTables as BasePredictionTables } from "@/components/PredictionTables";
import type { PredictionSchedule, ScheduleGame } from "@/lib/predictions";

type TableProps = Omit<
  ComponentProps<typeof BasePredictionTables>,
  "sport" | "hideRecentNoOdds" | "onToggleRecentNoOdds" | "hideNoOdds" | "onToggleNoOdds"
> & { sport?: string };

// Defaults to NBA so the rendering tests keep their existing fixtures. Holds the toggle state the parent would own.
function PredictionTables({ sport = "nba", ...props }: TableProps) {
  const [hideRecentNoOdds, setHideRecentNoOdds] = useState(false);
  const [hideNoOdds, setHideNoOdds] = useState(false);
  return (
    <BasePredictionTables
      sport={sport}
      hideRecentNoOdds={hideRecentNoOdds}
      onToggleRecentNoOdds={() => setHideRecentNoOdds((hidden) => !hidden)}
      hideNoOdds={hideNoOdds}
      onToggleNoOdds={() => setHideNoOdds((hidden) => !hidden)}
      {...props}
    />
  );
}

function game(overrides: Partial<ScheduleGame>): ScheduleGame {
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


const teamScores = (games: { homeTeam: string; awayTeam: string }[]) =>
  new Map(games.flatMap((game) => [[game.homeTeam, "100"], [game.awayTeam, "90"]] as [string, string][]));

const schedule: PredictionSchedule = {
  tournamentYear: 2026,
  today: "2026-10-28",
  lookbackDays: 7,
  windowStart: "2026-10-21",
  dataDate: "2026-10-20",
  bdlDataDate: "2026-10-21",
  oddsDataDate: "2026-10-28T11:30-04:00",
  recent: [],
  upcoming: [],
};

describe("PredictionTables", () => {
  it("shows the data dates above the collapsed recent games section", () => {
    const { container } = render(<PredictionTables schedule={schedule} scores={new Map()} />);

    const details = container.querySelector("details");
    expect(details).not.toBeNull();
    expect(details?.open).toBe(false);
    const csv = screen.getByText("CSV data date").closest("p") as Node;
    expect(csv.compareDocumentPosition(details as Node) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it("shows the networks used, CSV data date, and BDL data date on one line", () => {
    render(<PredictionTables schedule={schedule} scores={new Map()} networksUsed={3} />);

    const line = screen.getByText("Number of networks used").closest("p");
    expect(line?.classList.contains("predictions-meta")).toBe(true);
    expect(line?.contains(screen.getByText("CSV data date"))).toBe(true);
    expect(line?.contains(screen.getByText("BDL data date"))).toBe(true);
    expect(line?.textContent).toContain("3");
  });

  it("shows the odds data date on the data-date line", () => {
    render(<PredictionTables schedule={schedule} scores={new Map()} />);

    const line = screen.getByText("CSV data date").closest("p");
    expect(line?.contains(screen.getByText("Odds data date"))).toBe(true);
    expect(line?.textContent).toContain("10/28/2026 11:30");
  });

  it("hides the odds data date when there are no odds", () => {
    render(<PredictionTables schedule={{ ...schedule, oddsDataDate: null }} scores={new Map()} />);

    expect(screen.queryByText("Odds data date")).toBeNull();
  });

  it("shows the elapsed time on the same line as the other run details", () => {
    render(<PredictionTables schedule={schedule} scores={new Map()} networksUsed={3} elapsedMillis={65_000} />);

    const line = screen.getByText("Elapsed time").closest("p");
    expect(line?.classList.contains("predictions-meta")).toBe(true);
    expect(line?.textContent).toContain("00:01:05");
  });

  it("expands the Upcoming games section by default and lets it be collapsed", () => {
    const { container } = render(<PredictionTables schedule={schedule} scores={new Map()} />);

    const details = container.querySelectorAll("details")[1];
    expect(details?.open).toBe(true);
    expect(details?.querySelector("summary strong")?.textContent).toBe("Upcoming games");
    fireEvent.click(screen.getByText("Upcoming games"));
    expect(details?.open).toBe(false);
  });

  it("does not show ROAD WIN or NEURD ALERT pills in the upcoming table header", () => {
    render(<PredictionTables schedule={schedule} scores={new Map()} />);

    expect(screen.queryByText("ROAD WIN")).toBeNull();
    expect(screen.queryByText("NEURD ALERT")).toBeNull();
    expect(screen.queryByRole("combobox")).toBeNull();
  });
  it("never shows upcoming games that have no prediction and has no NO PREDICTION switch", () => {
    const upcoming = [
      { id: 1, date: "2026-10-30", homeTeam: "Alpha", awayTeam: "Beta", homeScore: null, awayScore: null },
      { id: 2, date: "2026-10-31", homeTeam: "Gamma", awayTeam: "Delta", homeScore: null, awayScore: null },
    ];
    const scores = new Map([
      ["Alpha", "100"],
      ["Beta", "90"],
    ]);
    const { container } = render(<PredictionTables schedule={{ ...schedule, upcoming }} scores={scores} />);

    const upcomingTable = container.querySelector(".upcoming-table") as HTMLElement;
    expect(within(upcomingTable).queryAllByText("Alpha", { exact: false }).length).toBeGreaterThan(0);
    expect(within(upcomingTable).queryAllByText("Gamma", { exact: false })).toHaveLength(0);
    expect(screen.queryByRole("radio", { name: /NO PREDICTION/ })).toBeNull();
  });

  it("hides upcoming games without odds from a second switch in the Upcoming games header", () => {
    const upcoming = [
      { id: 1, date: "2026-10-30", homeTeam: "Alpha", awayTeam: "Beta", homeScore: null, awayScore: null, h2h: { home: -110, away: -110 } },
      { id: 2, date: "2026-10-31", homeTeam: "Gamma", awayTeam: "Delta", homeScore: null, awayScore: null, h2h: null },
      { id: 3, date: "2026-11-01", homeTeam: "Epsilon", awayTeam: "Zeta", homeScore: null, awayScore: null, h2h: null, spreads: { home: -3.5, away: 3.5 } },
    ];
    const { container } = render(<PredictionTables schedule={{ ...schedule, upcoming }} scores={teamScores(upcoming)} />);

    const upcomingDetails = container.querySelectorAll("details")[1] as HTMLElement;
    const upcomingTable = upcomingDetails.querySelector(".upcoming-table") as HTMLElement;
    const radio = within(upcomingDetails).getByRole("radio", { name: "Hide NO ODDS games" }) as HTMLInputElement;
    expect(radio.checked).toBe(false);
    expect(within(upcomingTable).queryAllByText("Gamma", { exact: false }).length).toBeGreaterThan(0);

    fireEvent.click(radio);
    expect(radio.checked).toBe(true);
    expect(within(upcomingDetails).getByRole("radio", { name: "Show NO ODDS games" })).not.toBeNull();
    expect(within(upcomingTable).queryAllByText("Gamma", { exact: false })).toHaveLength(0);
    expect(within(upcomingTable).queryAllByText("Alpha", { exact: false }).length).toBeGreaterThan(0);
    expect(within(upcomingTable).queryAllByText("Epsilon", { exact: false }).length).toBeGreaterThan(0);
  });

  it("marks rows without odds per table so a saved snapshot can hide them", () => {
    const recent = [
      game({ id: 1, date: "2026-10-22", homeTeam: "Alpha", awayTeam: "Beta", homeScore: 100, awayScore: 90, h2h: { home: -110, away: -110 }, spreads: null }),
      game({ id: 2, date: "2026-10-23", homeTeam: "Gamma", awayTeam: "Delta", homeScore: 100, awayScore: 90, h2h: null, spreads: null }),
    ];
    const upcoming = [
      game({ id: 3, date: "2026-10-30", homeTeam: "Epsilon", awayTeam: "Zeta", h2h: null, spreads: null }),
      game({ id: 4, date: "2026-10-31", homeTeam: "Eta", awayTeam: "Theta", h2h: { home: -110, away: -110 }, spreads: null }),
    ];
    const { container } = render(<PredictionTables schedule={{ ...schedule, recent, upcoming }} scores={teamScores([...recent, ...upcoming])} />);

    const recentMarked = container.querySelectorAll('tr[data-no-odds="recent"]');
    const upcomingMarked = container.querySelectorAll('tr[data-no-odds="upcoming"]');
    expect(recentMarked).toHaveLength(1);
    expect(recentMarked[0].textContent).toContain("Gamma");
    expect(upcomingMarked).toHaveLength(1);
    expect(upcomingMarked[0].textContent).toContain("Epsilon");
  });

  it("hides recent games without odds from a separate switch in the Recent games header", () => {
    const recent = [
      game({ id: 1, date: "2026-10-22", homeTeam: "Alpha", awayTeam: "Beta", homeScore: 100, awayScore: 90, h2h: { home: -110, away: -110 }, spreads: null }),
      game({ id: 2, date: "2026-10-23", homeTeam: "Gamma", awayTeam: "Delta", homeScore: 100, awayScore: 90, h2h: null, spreads: null }),
    ];
    const { container } = render(<PredictionTables schedule={{ ...schedule, recent, upcoming: [] }} scores={teamScores(recent)} />);

    const recentDetails = container.querySelectorAll("details")[0] as HTMLElement;
    const upcomingDetails = container.querySelectorAll("details")[1] as HTMLElement;
    const recentRadio = within(recentDetails).getByRole("radio", { name: "Hide NO ODDS games", hidden: true }) as HTMLInputElement;
    expect(recentRadio.checked).toBe(false);
    expect(within(recentDetails).queryAllByText("Gamma", { exact: false }).length).toBeGreaterThan(0);

    fireEvent.click(recentRadio);
    expect(recentRadio.checked).toBe(true);
    expect(within(recentDetails).getByRole("radio", { name: "Show NO ODDS games", hidden: true })).not.toBeNull();
    expect(within(recentDetails).queryAllByText("Gamma", { exact: false })).toHaveLength(0);
    expect(within(recentDetails).queryAllByText("Alpha", { exact: false }).length).toBeGreaterThan(0);
    expect(within(upcomingDetails).getByRole("radio", { name: "Hide NO ODDS games" })).not.toBeNull();
  });

  it("does not collapse Upcoming games when the radio button is clicked", () => {
    const { container } = render(<PredictionTables schedule={schedule} scores={new Map()} />);

    const details = container.querySelectorAll("details")[1];
    fireEvent.click(within(details as HTMLElement).getByRole("radio", { name: "Hide NO ODDS games" }));
    expect(details?.open).toBe(true);
  });

  it("shows the AWAY AT HOME legend in the Matchup column header", () => {
    const upcoming = [
      { id: 1, date: "2026-10-30", homeTeam: "Alpha", awayTeam: "Beta", homeScore: null, awayScore: null },
    ];
    render(<PredictionTables schedule={{ ...schedule, upcoming }} scores={new Map()} />);

    const legend = document.querySelector(".section-note");
    expect(legend?.textContent).toBe("AWAY (H2H,SPREAD,NEURDQ) AT HOME (H2H,SPREAD,NEURDQ)");
    expect(legend?.closest("th")?.textContent).toContain("Matchup");
    expect(screen.getByRole("columnheader", { name: "Predicted Winner" })).not.toBeNull();
    expect(legend?.classList.contains("section-note")).toBe(true);
    expect(screen.getAllByTitle("SportsNeurd network confidence score")).toHaveLength(2);
  });

  it("highlights incorrect matchups and shows result pills on recent games", () => {
    const recent = [
      { id: 1, date: "2026-10-22", homeTeam: "Alpha", awayTeam: "Beta", homeScore: 110, awayScore: 90 },
      { id: 2, date: "2026-10-23", homeTeam: "Gamma", awayTeam: "Delta", homeScore: 80, awayScore: 95 },
      { id: 3, date: "2026-10-24", homeTeam: "Unknown Home", awayTeam: "Unknown Away", homeScore: 110, awayScore: 90 },
    ];
    const scores = new Map([
      ["Alpha", "100"],
      ["Beta", "50"],
      ["Gamma", "100"],
      ["Delta", "50"],
    ]);
    render(<PredictionTables schedule={{ ...schedule, recent }} scores={scores} />);

    const correct = screen.getByText("2026-10-22").closest("tr") as HTMLElement;
    const incorrect = screen.getByText("2026-10-23").closest("tr") as HTMLElement;
    const noPrediction = screen.getByText("2026-10-24").closest("tr") as HTMLElement;
    expect(within(correct).queryByTitle("SportsNeurd got this one right")).toBeNull();
    expect(within(correct).queryByText("\u2713")).toBeNull();
    expect(within(incorrect).queryByText("INCORRECT")).toBeNull();
    expect(incorrect.querySelectorAll("td")[1].classList.contains("pick-incorrect")).toBe(true);
    expect(incorrect.querySelectorAll("td")[1].classList.contains("pick-incorrect")).toBe(true);
    expect(incorrect.querySelectorAll("td")[0].classList.contains("pick-incorrect")).toBe(false);
    expect(incorrect.querySelectorAll("td")[2].classList.contains("pick-incorrect")).toBe(false);
    for (const row of [correct, noPrediction]) {
      expect(row.classList.contains("pick-correct")).toBe(false);
      expect(row.classList.contains("pick-incorrect")).toBe(false);
      expect(Array.from(row.querySelectorAll("td")).every((cell) =>
        !cell.classList.contains("pick-correct") && !cell.classList.contains("pick-incorrect"),
      )).toBe(true);
    }
    expect(within(noPrediction).queryByTitle("SportsNeurd got this one right")).toBeNull();
    expect(within(noPrediction).queryByText("INCORRECT")).toBeNull();
  });

  it("flags a wrong bookmaker pick only when SportsNeurd was also wrong", () => {
    const recent = [
      { id: 1, date: "2026-10-21", homeTeam: "Alpha", awayTeam: "Beta", homeScore: 80, awayScore: 100, h2h: { home: -150, away: 130 } },
      { id: 2, date: "2026-10-22", homeTeam: "Beta", awayTeam: "Alpha", homeScore: 100, awayScore: 80, h2h: { home: 130, away: -150 } },
      { id: 3, date: "2026-10-23", homeTeam: "Alpha", awayTeam: "Beta", homeScore: 80, awayScore: 100, h2h: null },
      { id: 4, date: "2026-10-24", homeTeam: "Alpha", awayTeam: "Beta", homeScore: 100, awayScore: 80, h2h: { home: -150, away: 130 } },
      { id: 5, date: "2026-10-25", homeTeam: "Unknown Home", awayTeam: "Unknown Away", homeScore: 80, awayScore: 100, h2h: { home: -150, away: 130 } },
    ];
    const scores = new Map([["Alpha", "100"], ["Beta", "50"]]);
    render(<PredictionTables schedule={{ ...schedule, recent }} scores={scores} />);

    for (const date of ["2026-10-21", "2026-10-22"]) {
      const row = screen.getByText(date).closest("tr") as HTMLElement;
      expect(within(row).queryByText("INCORRECT")).toBeNull();
      expect(row.querySelectorAll("td")[1].classList.contains("pick-incorrect")).toBe(true);
      expect(within(row).getByTitle("Bookmaker was also wrong on this pick").textContent).toBe("BOOK WRONG");
      expect(within(row).queryByText("NEURD ALERT")).toBeNull();
    }
    for (const date of ["2026-10-23", "2026-10-24", "2026-10-25"]) {
      const row = screen.getByText(date).closest("tr") as HTMLElement;
      expect(within(row).queryByText("BOOK WRONG")).toBeNull();
      expect(within(row).queryByText("NEURD ALERT")).toBeNull();
    }
  });

  it("flags a correctly predicted upset only when the game has odds identifying an underdog", () => {
    const recent = [
      { id: 1, date: "2026-10-21", homeTeam: "Alpha", awayTeam: "Beta", homeScore: 80, awayScore: 100, h2h: { home: -150, away: 130 } },
      { id: 2, date: "2026-10-22", homeTeam: "Beta", awayTeam: "Alpha", homeScore: 100, awayScore: 80, h2h: { home: 130, away: -150 } },
      { id: 3, date: "2026-10-23", homeTeam: "Alpha", awayTeam: "Beta", homeScore: 80, awayScore: 100, h2h: null },
      { id: 4, date: "2026-10-24", homeTeam: "Alpha", awayTeam: "Beta", homeScore: 80, awayScore: 100, h2h: { home: -110, away: -110 } },
      { id: 5, date: "2026-10-25", homeTeam: "Alpha", awayTeam: "Beta", homeScore: 80, awayScore: 100, h2h: { home: 115, away: 105 } },
      { id: 6, date: "2026-10-26", homeTeam: "Alpha", awayTeam: "Beta", homeScore: 80, awayScore: 100, h2h: { home: -120, away: -105 } },
      { id: 7, date: "2026-10-27", homeTeam: "Alpha", awayTeam: "Beta", homeScore: 80, awayScore: 100, h2h: { home: 105, away: 115 } },
    ];
    const scores = new Map([["Alpha", "50"], ["Beta", "100"]]);
    render(<PredictionTables schedule={{ ...schedule, recent }} scores={scores} />);

    for (const date of ["2026-10-21", "2026-10-22", "2026-10-26", "2026-10-27"]) {
      const row = screen.getByText(date).closest("tr") as HTMLElement;
      expect(within(row).getByTitle("SportsNeurd will try not to rub this in any bookmaker's face").textContent).toBe("NEURD ALERT");
      expect(within(row).queryByText("BOOK WRONG")).toBeNull();
    }
    for (const date of ["2026-10-23", "2026-10-24", "2026-10-25"]) {
      const row = screen.getByText(date).closest("tr") as HTMLElement;
      expect(within(row).queryByText("NEURD ALERT")).toBeNull();
      expect(within(row).queryByText("BOOK WRONG")).toBeNull();
    }
  });

  it("shows each team's h2h price next to its name in the upcoming matchup and in the header", () => {
    const upcoming = [
      {
        id: 1,
        date: "2026-10-30",
        homeTeam: "Alpha",
        awayTeam: "Beta",
        homeScore: null,
        awayScore: null,
        h2h: { home: -150, away: 130 },
      },
    ];
    render(<PredictionTables schedule={{ ...schedule, upcoming }} scores={teamScores(upcoming)} />);

    expect(screen.getAllByTitle("SportsNeurd network confidence score")).toHaveLength(2);
    expect(screen.getByText(/Beta \(\+130,/)).toBeTruthy();
    expect(screen.getByText(/at Alpha \(-150,/)).toBeTruthy();
  });

  it("shows linked spreads in both tables and keeps zero and missing spreads visible", () => {
    const recent = [
      { id: 11, date: "2026-10-22", homeTeam: "Alpha", awayTeam: "Beta", homeScore: 100, awayScore: 90,
        h2h: { home: -150, away: 130 },
        spreads: { home: -5.5, away: 5.5, home_price: -110, away_price: -105, home_link: "https://book/alpha", away_link: "https://book/beta" } },
    ];
    const upcoming = [
      { id: 12, date: "2026-10-30", homeTeam: "Gamma", awayTeam: "Delta", homeScore: null, awayScore: null,
        spreads: { home: 0, away: 0 } },
      { id: 13, date: "2026-10-31", homeTeam: "Epsilon", awayTeam: "Zeta", homeScore: null, awayScore: null },
    ];
    render(<PredictionTables schedule={{ ...schedule, recent, upcoming }} scores={teamScores(upcoming)} />);
    fireEvent.click(screen.getByText(/Recent games/));

    expect(screen.getByRole("link", { name: "+5.5 (-105)" }).getAttribute("href")).toBe("https://book/beta");
    expect(screen.getByRole("link", { name: "-5.5 (-110)" }).getAttribute("href")).toBe("https://book/alpha");
    expect(screen.getByText("2026-10-30").closest("tr")?.textContent).toContain("Delta (--,0,90) at Gamma (--,0,100)");
    expect(screen.getByText("2026-10-31").closest("tr")?.textContent).toContain("Zeta (--,--,90) at Epsilon (--,--,100)");
  });

  it("shows -- next to each team in the recent matchup when no h2h prices exist", () => {
    const recent = [
      { id: 3, date: "2026-10-22", homeTeam: "Alpha", awayTeam: "Beta", homeScore: 100, awayScore: 90, h2h: null },
    ];
    render(<PredictionTables schedule={{ ...schedule, recent }} scores={new Map()} />);
    fireEvent.click(screen.getByText(/Recent games/));

    const recentTable = screen.getByText("2026-10-22").closest("table") as HTMLElement;
    expect(within(recentTable).getByText(/Beta \(--,/)).toBeTruthy();
    expect(within(recentTable).getByText(/at Alpha \(--,/)).toBeTruthy();
    expect(within(recentTable).queryByRole("columnheader", { name: "h2h" })).toBeNull();
  });

  it("links the game date to the bookmaker event link and each price to its outcome link", () => {
    const upcoming = [
      {
        id: 4,
        date: "2026-10-30",
        homeTeam: "Alpha",
        awayTeam: "Beta",
        homeScore: null,
        awayScore: null,
        h2h: {
          home: -150,
          away: 130,
          event_link: "https://book.example/event",
          home_link: "https://book.example/alpha",
          away_link: "https://book.example/beta",
        },
      },
    ];
    render(<PredictionTables schedule={{ ...schedule, upcoming }} scores={teamScores(upcoming)} />);

    expect(screen.getByRole("link", { name: "2026-10-30" }).getAttribute("href")).toBe("https://book.example/event");
    expect(screen.getByRole("link", { name: "+130" }).getAttribute("href")).toBe("https://book.example/beta");
    expect(screen.getByRole("link", { name: "-150" }).getAttribute("href")).toBe("https://book.example/alpha");
    expect(screen.getByRole("link", { name: "2026-10-30" }).classList.contains("odds-link")).toBe(true);
  });

  it("renders no links when the odds have no bookmaker links", () => {
    const upcoming = [
      {
        id: 5,
        date: "2026-10-30",
        homeTeam: "Alpha",
        awayTeam: "Beta",
        homeScore: null,
        awayScore: null,
        h2h: { home: -150, away: 130 },
      },
    ];
    render(<PredictionTables schedule={{ ...schedule, upcoming }} scores={new Map()} />);

    expect(screen.queryAllByRole("link")).toHaveLength(0);
  });

  it("shows small road win and upset pills beside the corresponding game data", () => {
    const upcoming = [
      { id: 1, date: "2026-10-30", homeTeam: "Alpha", awayTeam: "Beta", homeScore: null, awayScore: null, h2h: { home: -150, away: 130 } },
      { id: 2, date: "2026-10-31", homeTeam: "Gamma", awayTeam: "Delta", homeScore: null, awayScore: null, h2h: { home: -150, away: 130 } },
      { id: 3, date: "2026-11-01", homeTeam: "Epsilon", awayTeam: "Zeta", homeScore: null, awayScore: null, h2h: { home: 130, away: -150 } },
      { id: 4, date: "2026-11-02", homeTeam: "Eta", awayTeam: "Theta", homeScore: null, awayScore: null, h2h: null },
      { id: 5, date: "2026-11-03", homeTeam: "Iota", awayTeam: "Kappa", homeScore: null, awayScore: null, h2h: { home: 130, away: -150 } },
      { id: 6, date: "2026-11-04", homeTeam: "Unknown Home", awayTeam: "Unknown Away", homeScore: null, awayScore: null, h2h: { home: -150, away: 130 } },
    ];
    const scores = new Map([
      ["Beta", "101"],
      ["Alpha", "50"],
      ["Gamma", "101"],
      ["Delta", "50"],
      ["Epsilon", "101"],
      ["Zeta", "50"],
      ["Eta", "100"],
      ["Theta", "100"],
      ["Iota", "50"],
      ["Kappa", "101"],
    ]);
    render(<PredictionTables schedule={{ ...schedule, upcoming }} scores={scores} />);

    const roadUpset = screen.getByText("2026-10-30").closest("tr") as HTMLElement;
    const cells = roadUpset.querySelectorAll("td");
    const roadWin = within(roadUpset).getByText("ROAD WIN");
    const upset = within(roadUpset).getByText("NEURD ALERT");
    expect(roadWin.closest("td")).toBe(cells[2]);
    expect(cells[2].textContent).toContain("Beta");
    expect(roadWin.getAttribute("title")).toBe("The Beta should win this one on the road");
    expect(roadWin.classList.contains("pick-visitor")).toBe(true);
    expect(cells[2].classList.contains("pick-visitor")).toBe(false);
    expect(upset.closest("td")).toBe(cells[1]);
    expect(upset.getAttribute("title")).toBe(
      "Possible upset: SportsNeurd picks Beta (+130) to beat Alpha (-150). Positive odds show profit on a $1 bet; negative odds show the amount needed to win $1 profit.",
    );
    expect(upset.classList.contains("upset-pill")).toBe(true);
    expect(Array.from(cells).every((cell) => !cell.classList.contains("upset-cell"))).toBe(true);

    const homeFavorite = screen.getByText("2026-10-31").closest("tr") as HTMLElement;
    expect(within(homeFavorite).queryByText("ROAD WIN")).toBeNull();
    expect(within(homeFavorite).queryByText("NEURD ALERT")).toBeNull();
    const homeUpset = screen.getByText("2026-11-01").closest("tr") as HTMLElement;
    const homeUpsetPill = within(homeUpset).getByText("NEURD ALERT");
    expect(homeUpsetPill.closest("td")).toBe(homeUpset.querySelectorAll("td")[1]);
    expect(homeUpsetPill.getAttribute("title")).toBe(
      "Possible upset: SportsNeurd picks Epsilon (+130) to beat Zeta (-150). Positive odds show profit on a $1 bet; negative odds show the amount needed to win $1 profit.",
    );
    expect(within(homeUpset).queryByText("ROAD WIN")).toBeNull();
    const tie = screen.getByText("2026-11-02").closest("tr") as HTMLElement;
    expect(within(tie).queryByText("ROAD WIN")).toBeNull();
    expect(within(tie).queryByText("NEURD ALERT")).toBeNull();
    const roadFavorite = screen.getByText("2026-11-03").closest("tr") as HTMLElement;
    expect(within(roadFavorite).getByText("ROAD WIN").getAttribute("title"))
      .toBe("The Kappa should win this one on the road");
    expect(within(roadFavorite).queryByText("NEURD ALERT")).toBeNull();
    expect(screen.queryByText("2026-11-04")).toBeNull();
  });

  it("uses a smaller font class for the upcoming games table", () => {
    const upcoming = [
      { id: 1, date: "2026-10-30", homeTeam: "Alpha", awayTeam: "Beta", homeScore: null, awayScore: null, h2h: null },
    ];
    render(<PredictionTables schedule={{ ...schedule, upcoming }} scores={teamScores(upcoming)} />);

    const table = screen.getByText("2026-10-30").closest("table");
    expect(table?.classList.contains("upcoming-table")).toBe(true);
  });

  it("shows $1 bet results and separate lookback totals for recent games", () => {
    const recent = [
      game({
        id: 1,
        date: "2026-10-22",
        homeTeam: "Boston Celtics",
        awayTeam: "Miami Heat",
        homeScore: 110,
        awayScore: 100,
        h2h: { home: -150, away: 130 },
        spreads: { home: -3.5, away: 3.5, home_price: -110, away_price: -110 },
      }),
      game({
        id: 2,
        date: "2026-10-23",
        homeTeam: "Chicago Bulls",
        awayTeam: "Boston Celtics",
        homeScore: 90,
        awayScore: 100,
        h2h: { home: 120, away: -140 },
        spreads: { home: 3.5, away: -3.5, home_price: -110, away_price: -110 },
      }),
    ];
    const scores = new Map([
      ["Boston Celtics", "600.0000"],
      ["Miami Heat", "450.0000"],
      ["Chicago Bulls", "560.0000"],
    ]);
    render(<PredictionTables schedule={{ ...schedule, recent }} scores={scores} />);

    expect(screen.getByRole("columnheader", { name: "H2H ($1)" })).toBeTruthy();
    expect(screen.getByRole("columnheader", { name: "Spread ($1)" })).toBeTruthy();
    const recentTable = screen.getByText("2026-10-22").closest("table") as HTMLElement;
    expect(within(recentTable).getByText("+$1.6667")).toBeTruthy();
    expect(within(recentTable).getByText("+$1.7143")).toBeTruthy();
    expect(within(recentTable).getAllByText("+$1.9091")).toHaveLength(2);
    expect(within(recentTable).queryAllByText("NO BET")).toHaveLength(0);
    expect(screen.getByText(/Total wagered: \$4.0000/)).toBeTruthy();
    expect(screen.getByText(/TOTAL PAYOUT: \$7.1992/).getAttribute("title")).toMatch(/stake back on pushes/);
    expect(screen.getByText(/NET: \$3.1992/).getAttribute("title")).toMatch(/TOTAL WAGERED/);
    expect(screen.queryByRole("columnheader", { name: "VIG (H2H/Spread)" })).toBeNull();
    expect(within(recentTable).getByText("+$1.3810").closest("tfoot")).not.toBeNull();
    expect(within(recentTable).getByText("+$1.8182").closest("tfoot")).not.toBeNull();
  });

  it("labels the spread cell NO BET when the predicted winner's line is more than the NBA limit of 8.5 points", () => {
    const recent = [
      game({
        id: 1,
        date: "2026-10-22",
        homeTeam: "Boston Celtics",
        awayTeam: "Miami Heat",
        homeScore: 130,
        awayScore: 100,
        h2h: { home: -150, away: 130 },
        spreads: { home: -9.5, away: 9.5, home_price: -110, away_price: -110 },
      }),
    ];
    const scores = new Map([
      ["Boston Celtics", "600.0000"],
      ["Miami Heat", "450.0000"],
    ]);
    render(<PredictionTables schedule={{ ...schedule, recent }} scores={scores} />);

    const recentTable = screen.getByText("2026-10-22").closest("table") as HTMLElement;
    const noBet = within(recentTable).getByText("NO BET");
    expect(noBet.getAttribute("title")).toBe("No bet: spread 9.5 is over the NBA limit of 8.5.");
    expect(noBet.closest("td")).toBe(recentTable.querySelector("tbody tr")?.querySelectorAll("td")[4]);
    expect(within(recentTable).getByText("+$1.6667")).toBeTruthy();
  });

  it("labels a missing spread market NO ODDS with a tooltip", () => {
    const recent = [
      game({
        id: 1,
        date: "2026-10-22",
        homeScore: 130,
        awayScore: 100,
        h2h: { home: -150, away: 130 },
        spreads: null,
      }),
    ];
    const scores = new Map([
      ["Boston Celtics", "600.0000"],
      ["Miami Heat", "450.0000"],
    ]);
    render(<PredictionTables schedule={{ ...schedule, recent }} scores={scores} />);

    const recentTable = screen.getByText("2026-10-22").closest("table") as HTMLElement;
    const label = within(recentTable).getByText("NO ODDS");
    expect(label.getAttribute("title")).toBe("No spread odds for this game.");
    expect(label.className).toContain("pill-label");
    expect(label.className).toContain("unavailable-pill");
    expect(label.closest("td")).toBe(recentTable.querySelector("tbody tr")?.querySelectorAll("td")[4]);
  });
});

