import type { RankingRow } from "@/lib/ranking-table";

export const TIE = "TIE";

export const PREDICTION_TITLES = {
  incorrect: "SportsNeurd has spawned an agent to re-examine its purpose in life 😭",
  bookWrong: "Bookmaker was also wrong on this pick",
  upset: "SportsNeurd will try not to rub this in any bookmaker's face",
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
  return `Possible upset: SportsNeurd picks ${winner} (${winnerOdds}) to beat ${opponent} (${opponentOdds}). Positive odds show profit on a $100 bet; negative odds show the amount needed to win $100 profit.`;
}

export function roadWinTooltip(game: ScheduleGame): string {
  return `The ${game.awayTeam} should win this one on the road`;
}

// Matchup text with each team's moneyline, spread, and network score.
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
  if (homeScore === null || awayScore === null) {
    return { homeScore, awayScore, winner: null };
  }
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

export const BET_STAKE = 100;
// Spread bets are skipped when the predicted winner's line is wider than this many points.
const MAX_SPREAD_LINE = 10;

export const BET_RULES = {
  spread: "No bet: the spread must be 10 points or less.",
} as const;

export type BetCell =
  | { kind: "none" }
  | { kind: "blocked"; reasons: string[] }
  | { kind: "settled"; amount: number };

function roundCents(value: number): number {
  return Math.round(value * 100) / 100;
}

// Profit on a $100 stake at an American price.
function profitFor(price: number): number {
  return price > 0 ? (BET_STAKE * price) / 100 : (BET_STAKE * 100) / -price;
}

// Hypothetical $100 bet on the SportsNeurd pick to win outright at the h2h price.
export function h2hBet(game: ScheduleGame, scores: ReadonlyMap<string, string>): BetCell {
  if (!game.h2h) return { kind: "none" };
  const { winner } = predict(game, scores);
  const actual = actualWinner(game);
  if (winner === null || actual === null) return { kind: "none" };
  const price = winner === game.homeTeam ? game.h2h.home : game.h2h.away;
  return { kind: "settled", amount: winner === actual ? roundCents(profitFor(price)) : -BET_STAKE };
}

// Hypothetical $100 bet on the SportsNeurd pick's side of the spread. A push returns zero.
export function spreadBet(game: ScheduleGame, scores: ReadonlyMap<string, string>): BetCell {
  const spreads = game.spreads;
  if (!spreads || game.homeScore === null || game.awayScore === null) return { kind: "none" };
  const { winner } = predict(game, scores);
  if (winner === null) return { kind: "none" };
  const pickedHome = winner === game.homeTeam;
  const price = pickedHome ? spreads.home_price : spreads.away_price;
  if (price === undefined) return { kind: "none" };
  const line = pickedHome ? spreads.home : spreads.away;
  if (Math.abs(line) > MAX_SPREAD_LINE) return { kind: "blocked", reasons: [BET_RULES.spread] };
  const margin = pickedHome
    ? game.homeScore - game.awayScore + spreads.home
    : game.awayScore - game.homeScore + spreads.away;
  if (margin > 0) return { kind: "settled", amount: roundCents(profitFor(price)) };
  if (margin < 0) return { kind: "settled", amount: -BET_STAKE };
  return { kind: "settled", amount: 0 };
}

// Sums the settled bets in a lookback window; missing bets are not counted.
export function betTotal(cells: BetCell[]): number {
  return roundCents(
    cells.reduce((sum, cell) => (cell.kind === "settled" ? sum + cell.amount : sum), 0),
  );
}

// Dollars wagered: every settled bet risks the flat stake.
export function betWagered(cells: BetCell[]): number {
  return roundCents(cells.filter((cell) => cell.kind === "settled").length * BET_STAKE);
}

// Money in hand for one settled bet: stake plus profit on wins, stake back on pushes, negative stake on losses.
export function betCellPayout(cell: Extract<BetCell, { kind: "settled" }>): number {
  if (cell.amount > 0) return roundCents(BET_STAKE + cell.amount);
  if (cell.amount === 0) return BET_STAKE;
  return cell.amount;
}

// Gross payout: a win returns stake plus profit, a push returns the stake, a loss returns nothing.
export function betPayout(cells: BetCell[]): number {
  return roundCents(
    cells.reduce((sum, cell) => {
      if (cell.kind !== "settled") return sum;
      if (cell.amount > 0) return sum + BET_STAKE + cell.amount;
      return cell.amount === 0 ? sum + BET_STAKE : sum;
    }, 0),
  );
}

export function formatDollars(amount: number): string {
  return `$${amount.toFixed(2)}`;
}

export function formatBetAmount(amount: number): string {
  const magnitude = Math.abs(amount).toFixed(2);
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
export function buildResultsHtml({ sport, schedule, scores, generatedAt = new Date() }: ResultsReport): string {
  const recent = schedule.recent.map((game) => ({ game, result: recentResult(game, scores) }));
  const h2hBets = recent.map(({ game }) => h2hBet(game, scores));
  const spreadBets = recent.map(({ game }) => spreadBet(game, scores));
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
      `<p>Total wagered: ${formatDollars(betWagered([...h2hBets, ...spreadBets]))}. Total payout: ${formatDollars(betPayout([...h2hBets, ...spreadBets]))}. H2H total: ${formatBetAmount(betTotal(h2hBets))}. Spread total: ${formatBetAmount(betTotal(spreadBets))}.</p>`,
    ),
    table(
      [[{ text: "Date" }, { text: "Matchup", html: matchupHeaderHtml }, { text: "Final Score" }, { text: "H2H ($100)" }, { text: "Spread ($100)" }]],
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
          betCellContent(spreadBet(game, scores), rowStyle),
        ];
      }),
    ),
    block("heading", ' {"level":3}', '<h3 class="wp-block-heading">Upcoming Predictions</h3>'),
    table(
      [
        [{ text: "Date" }, { text: "Matchup", html: matchupHeaderHtml }, { text: "Predicted Winner" }],
      ],
      schedule.upcoming.map((game) => {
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
const matchupHeaderHtml = `Matchup <span style="font-size:0.65rem;font-weight:normal;text-transform:none;white-space:nowrap">AWAY (H2H,SPREAD,NETWORK SCORE) AT HOME (H2H,SPREAD,NETWORK SCORE)</span>`;

// A "--" cell when no bet can be placed, a NO BET pill when a rule blocks it, otherwise the settled amount.
function betCellContent(cell: BetCell, style: string): Cell {
  if (cell.kind === "none") return { text: "--", style };
  if (cell.kind === "blocked") {
    return { text: "", style, html: pill("NO BET", NO_BET_PILL_STYLE, cell.reasons.join(" ")) };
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

function table(headerRows: Cell[][], rows: Cell[][]): string {
  const head = headerRows.map((row) => `<tr>${row.map((cell) => cellHtml("th", cell)).join("")}</tr>`).join("");
  const body = rows.map((row) => `<tr>${row.map((cell) => cellHtml("td", cell)).join("")}</tr>`).join("");
  return block(
    "table",
    "",
    `<figure class="wp-block-table"><table style="border-collapse:collapse"><thead>${head}</thead><tbody>${body}</tbody></table></figure>`,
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
