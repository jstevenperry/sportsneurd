import type { RankingRow } from "@/lib/ranking-table";

export const TIE = "TIE";

export const PREDICTION_TITLES = {
  incorrect: "SportsNeurd has spawned an agent to re-examine its purpose in life 😭",
  bookWrong: "Bookmaker was also wrong on this pick",
  upset: "SportsNeurd will try not to rub this in any bookmaker's face",
  payout: "TOTAL PAYOUT: total returned on settled bets (stake plus winnings on wins, stake back on pushes).",
  net: "NET: TOTAL PAYOUT minus TOTAL WAGERED. Positive means the bettor is up; negative means the bettor is down.",
} as const;

export interface ScheduleGame {
  id: number;
  date: string;
  homeTeam: string;
  awayTeam: string;
  homeScore: number | null;
  awayScore: number | null;
  invalid?: boolean;
  // DraftKings American moneyline prices from the latest odds snapshot. Absent or null when unavailable.
  h2h?: H2hPrices | null;
  spreads?: SpreadPoints | null;
}

export interface H2hPrices {
  home: number;
  away: number;
  // Bookmaker links from the odds response. Absent when the API did not return them.
  event_link?: string;
  home_link?: string;
  away_link?: string;
}

export interface SpreadPoints {
  home: number;
  away: number;
  home_price?: number;
  away_price?: number;
  home_link?: string;
  away_link?: string;
}

// Formats a DraftKings price as American odds, or "--" when unavailable.
export function formatPrice(price: number | undefined): string {
  if (price === undefined) return "--";
  return price > 0 ? `+${price}` : `${price}`;
}

export function formatSpread(point: number | undefined, price: number | undefined): string {
  const formattedPoint = formatPrice(point);
  return point === undefined || price === undefined
    ? formattedPoint
    : `${formattedPoint} (${formatPrice(price)})`;
}

// True when the predicted winner's h2h price is positive (an underdog), so the pick is a potential upset.
export function isPotentialUpset(game: ScheduleGame, prediction: Prediction): boolean {
  if (prediction.winner === game.awayTeam) return (game.h2h?.away ?? 0) > 0;
  if (prediction.winner === game.homeTeam) return (game.h2h?.home ?? 0) > 0;
  return false;
}

export function upsetTooltip(game: ScheduleGame, prediction: Prediction): string {
  const awayWins = prediction.winner === game.awayTeam;
  const winner = awayWins ? game.awayTeam : game.homeTeam;
  const opponent = awayWins ? game.homeTeam : game.awayTeam;
  const winnerOdds = formatPrice(awayWins ? game.h2h?.away : game.h2h?.home);
  const opponentOdds = formatPrice(awayWins ? game.h2h?.home : game.h2h?.away);
  return `Possible upset: SportsNeurd picks ${winner} (${winnerOdds}) to beat ${opponent} (${opponentOdds}). Positive odds show profit on a $1 bet; negative odds show the amount needed to win $1 profit.`;
}

export function roadWinTooltip(game: ScheduleGame): string {
  return `The ${game.awayTeam} should win this one on the road`;
}

// Matchup text with each team's moneyline, spread, and CONFIDENCE score.
export function matchupWithH2h(game: ScheduleGame, prediction: Prediction): string {
  const away = formatPrice(game.h2h?.away);
  const home = formatPrice(game.h2h?.home);
  return `${game.awayTeam} (${away},${formatSpread(game.spreads?.away, game.spreads?.away_price)},${prediction.awayScore ?? "-"}) at ${game.homeTeam} (${home},${formatSpread(game.spreads?.home, game.spreads?.home_price)},${prediction.homeScore ?? "-"})`;
}

export interface PredictionSchedule {
  tournamentYear: number;
  today: string;
  lookbackDays: number;
  windowStart: string;
  dataDate: string | null;
  bdlDataDate: string | null;
  // Eastern time with offset, e.g. 2026-10-28T11:30-04:00. Null when there are no odds files.
  oddsDataDate: string | null;
  recent: ScheduleGame[];
  upcoming: ScheduleGame[];
}

// Formats an ISO date (YYYY-MM-DD) as MM/DD/YYYY. Returns "unknown" when missing.
export function formatDataDate(isoDate: string | null): string {
  if (!isoDate) return "unknown";
  const [year, month, day] = isoDate.split("-");
  return `${month}/${day}/${year}`;
}

// Formats an odds timestamp (YYYY-MM-DDTHH:MM-04:00) as MM/DD/YYYY HH:MM, keeping its Eastern wall-clock time.
export function formatOddsDateTime(stamp: string): string {
  const [isoDate, time] = stamp.split("T");
  const [year, month, day] = isoDate.split("-");
  return `${month}/${day}/${year} ${time.slice(0, 5)}`;
}

export interface Prediction {
  homeScore: string | null;
  awayScore: string | null;
  // A team name, TIE, or null when a team is missing from the ranking.
  winner: string | null;
}

export interface RecentResult {
  label: "Correct" | "Incorrect" | "Invalid" | "No prediction";
  prediction: Prediction;
  actual: string | null;
}

export function scoreByTeam(rows: RankingRow[]): Map<string, string> {
  return new Map(rows.map((row) => [row.team, row.score]));
}

// Tournament scores have four decimal places; equal values at that precision are a tie.
function scoreKey(score: string): number {
  return Math.round(Number(score) * 10000);
}

export function predict(game: ScheduleGame, scores: ReadonlyMap<string, string>): Prediction {
  const homeScore = scores.get(game.homeTeam) ?? null;
  const awayScore = scores.get(game.awayTeam) ?? null;
  if (homeScore === null && awayScore === null) return { homeScore, awayScore, winner: null };
  if (homeScore === null) return { homeScore, awayScore, winner: game.awayTeam };
  if (awayScore === null) return { homeScore, awayScore, winner: game.homeTeam };
  const home = scoreKey(homeScore);
  const away = scoreKey(awayScore);
  let winner: string;
  if (home === away) winner = TIE;
  else winner = home > away ? game.homeTeam : game.awayTeam;
  return { homeScore, awayScore, winner };
}

export function actualWinner(game: ScheduleGame): string | null {
  if (game.homeScore === null || game.awayScore === null) return null;
  if (game.homeScore === game.awayScore) return TIE;
  return game.homeScore > game.awayScore ? game.homeTeam : game.awayTeam;
}

export function bookmakerPickedWrong(game: ScheduleGame): boolean {
  if (!game.h2h) return false;
  const probability = (price: number) => price < 0
    ? -price / (100 - price)
    : 100 / (100 + price);
  const home = probability(game.h2h.home);
  const away = probability(game.h2h.away);
  const winner = actualWinner(game);
  return (winner === game.homeTeam && home < away) ||
    (winner === game.awayTeam && away < home);
}

export function recentResult(game: ScheduleGame, scores: ReadonlyMap<string, string>): RecentResult {
  const prediction = predict(game, scores);
  const actual = actualWinner(game);
  if (game.invalid) return { label: "Invalid", prediction, actual };
  if (prediction.winner === null) return { label: "No prediction", prediction, actual };
  return {
    label: prediction.winner === actual ? "Correct" : "Incorrect",
    prediction,
    actual,
  };
}

export const BET_STAKE = 1;
// Spread bets are skipped when the predicted winner's line is wider than this many points, by sport key.
const MAX_SPREAD_LINE: Partial<Record<string, number>> = {
  nfl: 12.5,
  nba: 8.5,
  ncaabb: 8.5,
  mlb: 2.5,
  cfb: 12.5,
};
// Bets are blocked when the CONFIDENCE total of the teams with scores is below this.
const MIN_CONFIDENCE = 1000;

// NO BET reason for a sport's spread limit; empty when the sport has no limit.
export function spreadRule(sport: string, line: number): string {
  const limit = MAX_SPREAD_LINE[sport.toLowerCase()];
  return limit === undefined ? "" : `No bet: spread ${Math.abs(line)} is over the ${sport.toUpperCase()} limit of ${limit}.`;
}

export type UnavailableLabel = "NO ODDS" | "NO SCORE" | "NO PROFIT" | "NO FINAL SCORE";

export type BetCell =
  | { kind: "unavailable"; label: UnavailableLabel; tooltip: string }
  | { kind: "blocked"; reasons: string[] }
  | { kind: "settled"; amount: number };

function unavailable(label: UnavailableLabel, tooltip: string): BetCell {
  return { kind: "unavailable", label, tooltip };
}

function noScoreTooltip(game: ScheduleGame): string {
  return `No CONFIDENCE score for ${game.homeTeam} or ${game.awayTeam}.`;
}

// A bet is not placed when a win would profit no more than the market's vig on a $100 stake.
function profitVsVig(profit: number, overround: number | null, market: string): BetCell | null {
  const vig = roundDollars((overround ?? 0) * BET_STAKE);
  const won = roundDollars(profit);
  if (won > vig) return null;
  return unavailable(
    "NO PROFIT",
    `No bet: a win profits ${formatDollars(won)}, which does not exceed the ${formatDollars(vig)} ${market} vig.`,
  );
}

function roundDollars(value: number): number {
  return Math.round(value * 10000) / 10000;
}

// Profit on a $100 stake at an American price.
function profitFor(price: number): number {
  return price > 0 ? (BET_STAKE * price) / 100 : (BET_STAKE * 100) / -price;
}

// Returns the rule text when the CONFIDENCE total is below the minimum; a team missing a score counts as no score.
function confidenceReasons(game: ScheduleGame, scores: ReadonlyMap<string, string>): string[] {
  const home = scores.get(game.homeTeam);
  const away = scores.get(game.awayTeam);
  if (home === undefined && away === undefined) return [];
  const total = Number(home ?? 0) + Number(away ?? 0);
  if (total >= MIN_CONFIDENCE) return [];
  if (home === undefined || away === undefined) {
    const missing = home === undefined ? game.homeTeam : game.awayTeam;
    return [`No bet: CONFIDENCE ${total.toFixed(1)} is below 1000. ${missing} has no CONFIDENCE score.`];
  }
  return [`No bet: combined CONFIDENCE ${total.toFixed(1)} is below 1000.`];
}

// A recent game the bookmaker picked wrong and SportsNeurd picked right; these bets are always placed.
function isNeurdAlert(game: ScheduleGame, scores: ReadonlyMap<string, string>): boolean {
  return bookmakerPickedWrong(game) && recentPickTone(game, scores) === "correct";
}

// Hypothetical $100 bet on the SportsNeurd pick to win outright at the h2h price.
export function h2hBet(game: ScheduleGame, scores: ReadonlyMap<string, string>): BetCell {
  const reasons = isNeurdAlert(game, scores) ? [] : confidenceReasons(game, scores);
  if (reasons.length > 0) return { kind: "blocked", reasons };
  if (!game.h2h) return unavailable("NO ODDS", "No H2H odds for this game.");
  const { winner } = predict(game, scores);
  if (winner === null) return unavailable("NO SCORE", noScoreTooltip(game));
  const price = winner === game.homeTeam ? game.h2h.home : game.h2h.away;
  const noProfit = profitVsVig(profitFor(price), h2hOverround(game), "H2H");
  if (noProfit) return noProfit;
  const actual = actualWinner(game);
  if (actual === null) return unavailable("NO FINAL SCORE", "No final score for this game.");
  return { kind: "settled", amount: winner === actual ? roundDollars(profitFor(price)) : -BET_STAKE };
}

// Hypothetical $100 bet on the SportsNeurd pick's side of the spread. A push returns zero.
export function spreadBet(game: ScheduleGame, scores: ReadonlyMap<string, string>, sport: string): BetCell {
  const alert = isNeurdAlert(game, scores);
  const reasons = alert ? [] : confidenceReasons(game, scores);
  const spreads = game.spreads;
  const { winner } = predict(game, scores);
  if (spreads && winner !== null && !alert) {
    const line = winner === game.homeTeam ? spreads.home : spreads.away;
    const limit = MAX_SPREAD_LINE[sport.toLowerCase()];
    if (limit !== undefined && Math.abs(line) > limit) reasons.push(spreadRule(sport, line));
  }
  if (reasons.length > 0) return { kind: "blocked", reasons };
  if (!spreads) return unavailable("NO ODDS", "No spread odds for this game.");
  if (winner === null) return unavailable("NO SCORE", noScoreTooltip(game));
  const price = winner === game.homeTeam ? spreads.home_price : spreads.away_price;
  if (price === undefined) return unavailable("NO ODDS", "No spread odds for this game.");
  const noProfit = profitVsVig(profitFor(price), spreadOverround(game), "spread");
  if (noProfit) return noProfit;
  if (game.homeScore === null || game.awayScore === null) {
    return unavailable("NO FINAL SCORE", "No final score for this game.");
  }
  const pickedHome = winner === game.homeTeam;
  const line = pickedHome ? spreads.home : spreads.away;
  const margin = pickedHome
    ? game.homeScore - game.awayScore + line
    : game.awayScore - game.homeScore + line;
  if (margin > 0) return { kind: "settled", amount: roundDollars(profitFor(price)) };
  if (margin < 0) return { kind: "settled", amount: -BET_STAKE };
  return { kind: "settled", amount: 0 };
}

// Sums the settled bets in a lookback window; missing bets are not counted.
export function betTotal(cells: BetCell[]): number {
  return roundDollars(
    cells.reduce((sum, cell) => (cell.kind === "settled" ? sum + cell.amount : sum), 0),
  );
}

// Dollars wagered: every settled bet risks the flat stake.
export function betWagered(cells: BetCell[]): number {
  return roundDollars(cells.filter((cell) => cell.kind === "settled").length * BET_STAKE);
}

// Money in hand for one settled bet: stake plus profit on wins, stake back on pushes, negative stake on losses.
export function betCellPayout(cell: Extract<BetCell, { kind: "settled" }>): number {
  if (cell.amount > 0) return roundDollars(BET_STAKE + cell.amount);
  if (cell.amount === 0) return BET_STAKE;
  return cell.amount;
}

// Gross payout: a win returns stake plus profit, a push returns the stake, a loss returns nothing.
export function betPayout(cells: BetCell[]): number {
  return roundDollars(
    cells.reduce((sum, cell) => {
      if (cell.kind !== "settled") return sum;
      if (cell.amount > 0) return sum + BET_STAKE + cell.amount;
      return cell.amount === 0 ? sum + BET_STAKE : sum;
    }, 0),
  );
}

export function formatDollars(amount: number): string {
  return `$${amount.toFixed(4)}`;
}

// Implied probability of an American price, including the bookmaker's margin.
export function impliedProbability(price: number): number {
  return price > 0 ? 100 / (price + 100) : Math.abs(price) / (Math.abs(price) + 100);
}

// Overround of a two-sided market: the implied probabilities added together, minus 1. Null when a price is missing.
function overround(first: number | undefined, second: number | undefined): number | null {
  if (first === undefined || second === undefined) return null;
  return impliedProbability(first) + impliedProbability(second) - 1;
}

export function h2hOverround(game: ScheduleGame): number | null {
  return game.h2h ? overround(game.h2h.home, game.h2h.away) : null;
}

export function spreadOverround(game: ScheduleGame): number | null {
  return game.spreads ? overround(game.spreads.home_price, game.spreads.away_price) : null;
}

// NET: TOTAL PAYOUT minus TOTAL WAGERED. Positive means the bettor is up; negative means down.
export function netPayout(payout: number, wagered: number): number {
  return roundDollars(payout - wagered);
}

export function formatBetAmount(amount: number): string {
  const magnitude = Math.abs(amount).toFixed(4);
  if (amount > 0) return `+$${magnitude}`;
  if (amount < 0) return `-$${magnitude}`;
  return `$${magnitude}`;
}

export function winnerLabel(winner: string | null): string {
  if (winner === null) return "No prediction";
  return winner === TIE ? "Tie" : winner;
}

export type PickTone = "correct" | "incorrect" | "visitor" | "none";

// Colors a past prediction by whether it matched the final result. Invalid games keep their color.
export function recentPickTone(game: ScheduleGame, scores: ReadonlyMap<string, string>): PickTone {
  const { winner } = predict(game, scores);
  const actual = actualWinner(game);
  if (winner === null || actual === null) return "none";
  return winner === actual ? "correct" : "incorrect";
}

// Marks upcoming predictions that favor the visiting team. Home-team and predicted-tie picks are not marked.
export function upcomingPickTone(game: ScheduleGame, scores: ReadonlyMap<string, string>): PickTone {
  const { winner } = predict(game, scores);
  if (winner === game.awayTeam) return "visitor";
  return "none";
}

export interface ResultsReport {
  sport: string;
  schedule: PredictionSchedule;
  scores: ReadonlyMap<string, string>;
  generatedAt?: Date;
  // When true, games without H2H or spread odds are left out of that section.
  hideRecentNoOdds?: boolean;
  hideUpcomingNoOdds?: boolean;
}

// A game has odds when its H2H or spread market is available.
export function hasOdds(game: ScheduleGame): boolean {
  return game.h2h != null || game.spreads != null;
}

// Builds the downloadable file name with a local timestamp so repeat downloads do not overwrite.
export function predictionsFileName(sport: string, tournamentYear: unknown, now: Date): string {
  const pad = (value: number) => String(value).padStart(2, "0");
  const timestamp =
    `${now.getFullYear()}${pad(now.getMonth() + 1)}${pad(now.getDate())}` +
    `-${pad(now.getHours())}${pad(now.getMinutes())}${pad(now.getSeconds())}`;
  return `${sport.toLowerCase()}-predictions-${String(tournamentYear)}-${timestamp}.html`;
}

// Builds post content as WordPress block markup for the block editor.
export function buildResultsHtml({
  sport,
  schedule,
  scores,
  generatedAt = new Date(),
  hideRecentNoOdds = false,
  hideUpcomingNoOdds = false,
}: ResultsReport): string {
  const recent = schedule.recent
    .filter((game) => !hideRecentNoOdds || hasOdds(game))
    .map((game) => ({ game, result: recentResult(game, scores) }));
  const h2hBets = recent.map(({ game }) => h2hBet(game, scores));
  const spreadBets = recent.map(({ game }) => spreadBet(game, scores, sport));
  const gross = betPayout([...h2hBets, ...spreadBets]);
  const wagered = betWagered([...h2hBets, ...spreadBets]);
  const valid = recent.filter(({ result }) => result.label === "Correct" || result.label === "Incorrect");
  const correct = valid.filter(({ result }) => result.label === "Correct").length;
  const generated = generatedAt.toLocaleString("en-US", { dateStyle: "medium", timeStyle: "short" });
  const blocks = [
    block("heading", ' {"level":2}', `<h2 class="wp-block-heading">${escapeHtml(sport)} Predictions: ${schedule.tournamentYear} Season</h2>`),
    block(
      "paragraph",
      "",
      `<p>Lookback window: ${schedule.windowStart} to ${schedule.today}. CSV data date: ${formatDataDate(schedule.dataDate)}. BDL data date: ${formatDataDate(schedule.bdlDataDate)}.</p>`,
    ),
    block("paragraph", "", `<p>Generated: ${escapeHtml(generated)}</p>`),
    block("heading", ' {"level":3}', '<h3 class="wp-block-heading">Recent Results</h3>'),
    block(
      "paragraph",
      "",
      `<p>Correct predictions: ${correct} of ${valid.length} valid games.</p>`,
    ),
    block(
      "paragraph",
      "",
      `<p>Total wagered: ${formatDollars(wagered)}. TOTAL PAYOUT: ${formatDollars(gross)}. NET: ${formatDollars(netPayout(gross, wagered))}.</p>`,
    ),
    table(
      [[{ text: "Date" }, { text: "Matchup", html: matchupHeaderHtml }, { text: "Final Score" }, { text: "H2H ($1)" }, { text: "Spread ($1)" }]],
      recent.map(({ game }) => {
          const pickTone = recentPickTone(game, scores);
          const rowStyle = pickTone === "incorrect" ? TONE_STYLES.incorrect : "";
          const prediction = predict(game, scores);
          const bookWrong = bookmakerPickedWrong(game);
          const flags = [
            bookWrong && pickTone === "incorrect" ? pill("BOOK WRONG", INCORRECT_PILL_STYLE, PREDICTION_TITLES.bookWrong) : "",
            bookWrong && pickTone === "correct" ? pill("NEURD ALERT", TONE_STYLES.correct, PREDICTION_TITLES.upset) : "",
          ].join("");
          const finalScore = `${game.awayScore} - ${game.homeScore}`;
          return [
            { text: game.date, style: rowStyle, html: linkHtml(game.date, game.h2h?.event_link) },
            { text: matchupWithH2h(game, prediction), style: rowStyle, html: matchupHtml(game, prediction) + flags },
            { text: finalScore, style: TONE_STYLES[pickTone], html: escapeHtml(finalScore) },
            betCellContent(h2hBet(game, scores), rowStyle),
            betCellContent(spreadBet(game, scores, sport), rowStyle),
          ];
        }),
      [
        [
          { text: "" },
          { text: "" },
          { text: "" },
          { text: formatBetAmount(betTotal(h2hBets)), style: "font-weight:bold" },
          { text: formatBetAmount(betTotal(spreadBets)), style: "font-weight:bold" },
        ],
      ],
    ),
    block("heading", ' {"level":3}', '<h3 class="wp-block-heading">Upcoming Predictions</h3>'),
    table(
      [
        [{ text: "Date" }, { text: "Matchup", html: matchupHeaderHtml }, { text: "Predicted Winner" }],
      ],
      schedule.upcoming.filter((game) => !hideUpcomingNoOdds || hasOdds(game)).map((game) => {
        const prediction = predict(game, scores);
        const isUpset = isPotentialUpset(game, prediction);
        const upset = isUpset ? TONE_STYLES.correct : "";
        const upsetFlag = isUpset ? pill("NEURD ALERT", TONE_STYLES.correct, upsetTooltip(game, prediction)) : "";
        const roadWin = prediction.winner === game.awayTeam
          ? pill("ROAD WIN", TONE_STYLES.visitor, roadWinTooltip(game))
          : "";
        return [
          { text: game.date, style: upset, html: linkHtml(game.date, game.h2h?.event_link) },
          { text: matchupWithH2h(game, prediction), style: upset, html: matchupHtml(game, prediction) + upsetFlag },
          { text: winnerLabel(prediction.winner), style: TONE_STYLES[upcomingPickTone(game, scores)], html: escapeHtml(winnerLabel(prediction.winner)) + roadWin },
        ];
      }),
    ),
  ];
  // Keep the WordPress fragment readable even when its file encoding is not detected.
  return `${blocks.join("\n\n")}\n`.replace(/[^\x00-\x7f]/gu, (character) => `&#${character.codePointAt(0)};`);
}

// Inline equivalents of the .pick-* classes in app/globals.css, because WordPress does not load that stylesheet.
const TONE_STYLES: Record<PickTone, string> = {
  correct: "background-color:#bbf7d0;color:#14532d",
  incorrect: "background-color:#fecaca;color:#7f1d1d",
  visitor: "background-color:#bfdbfe;color:#1e3a8a",
  none: "",
};
const INCORRECT_PILL_STYLE = "background-color:#b91c1c;color:#fff";
const NO_BET_PILL_STYLE = "background-color:#e5e7eb;color:#111827";
const CELL_STYLE = "border-bottom:1px solid #d4d4d8;padding:0.25rem 0.75rem;text-align:left";

const LINK_STYLE = "color:#1d4ed8;font-weight:bold;text-decoration:underline";

// Matches the view's table header colors (.prediction-table th in app/globals.css).
const HEADER_STYLE = "background-color:#6b7280;color:#fff";

// Matches the view's section-note text next to the Matchup header.
const matchupHeaderHtml = `Matchup <span style="font-size:0.65rem;font-weight:normal;text-transform:none;white-space:nowrap">AWAY (H2H,SPREAD,CONFIDENCE) AT HOME (H2H,SPREAD,CONFIDENCE)</span>`;

// A tooltip-labeled NO ODDS, NO SCORE, or NO FINAL SCORE cell, a NO BET pill when a rule blocks it, otherwise the settled amount.
function betCellContent(cell: BetCell, style: string): Cell {
  if (cell.kind === "unavailable") {
    return { text: cell.label, style, html: pill(cell.label, NO_BET_PILL_STYLE, cell.tooltip) };
  }
  if (cell.kind === "blocked") {
    return { text: "", style, html: pill("NO BET", NO_BET_PILL_STYLE, cell.reasons.join("\n")) };
  }
  return { text: formatBetAmount(betCellPayout(cell)), style };
}

function pill(label: string, tone: string, title?: string, contentHtml?: string): string {
  const titleAttribute = title ? ` title="${escapeHtml(title)}"` : "";
  return ` <span${titleAttribute} style="display:inline-block;white-space:nowrap;margin-left:0.4rem;padding:0.1rem 0.6rem;border-radius:999px;font-size:0.7rem;text-transform:uppercase;${tone}">${contentHtml ?? escapeHtml(label)}</span>`;
}

// Same text as matchupWithH2h, with each market linked when its link is available.
function matchupHtml(game: ScheduleGame, prediction: Prediction): string {
  const h2h = game.h2h;
  const spreads = game.spreads;
  const away = `${escapeHtml(game.awayTeam)} (${linkHtml(formatPrice(h2h?.away), h2h?.away_link)},${linkHtml(formatSpread(spreads?.away, spreads?.away_price), spreads?.away_link)},${escapeHtml(String(prediction.awayScore ?? "-"))})`;
  const home = `${escapeHtml(game.homeTeam)} (${linkHtml(formatPrice(h2h?.home), h2h?.home_link)},${linkHtml(formatSpread(spreads?.home, spreads?.home_price), spreads?.home_link)},${escapeHtml(String(prediction.homeScore ?? "-"))})`;
  return `${away} at ${home}`;
}

// Matches the on-screen odds links (.odds-link in app/globals.css). Plain text when no link is given.
function linkHtml(text: string, href: string | undefined): string {
  if (!href) return escapeHtml(text);
  return `<a href="${escapeHtml(href)}" target="_blank" rel="noopener noreferrer" style="${LINK_STYLE}">${escapeHtml(text)}</a>`;
}

function block(name: string, attributes: string, inner: string): string {
  return `<!-- wp:${name}${attributes} -->\n${inner}\n<!-- /wp:${name} -->`;
}

type Cell = string | { text: string; style?: string; html?: string };

function cellHtml(tag: "th" | "td", cell: Cell): string {
  const text = typeof cell === "string" ? cell : cell.text;
  const style = typeof cell === "string" ? "" : (cell.style ?? "");
  const inner = typeof cell === "string" || cell.html === undefined ? escapeHtml(text) : cell.html;
  const cssStyle = tag === "th" ? `text-align:left;${HEADER_STYLE}` : `${style ? `${style};` : ""}${CELL_STYLE}`;
  return `<${tag} style="${cssStyle}">${inner}</${tag}>`;
}

function table(headerRows: Cell[][], rows: Cell[][], footRows: Cell[][] = []): string {
  const head = headerRows.map((row) => `<tr>${row.map((cell) => cellHtml("th", cell)).join("")}</tr>`).join("");
  const body = rows.map((row) => `<tr>${row.map((cell) => cellHtml("td", cell)).join("")}</tr>`).join("");
  const foot = footRows.map((row) => `<tr>${row.map((cell) => cellHtml("td", cell)).join("")}</tr>`).join("");
  const tfoot = foot ? `<tfoot>${foot}</tfoot>` : "";
  return block(
    "table",
    "",
    `<figure class="wp-block-table"><table style="border-collapse:collapse"><thead>${head}</thead><tbody>${body}</tbody>${tfoot}</table></figure>`,
  );
}

function escapeHtml(value: string): string {
  return value
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}
