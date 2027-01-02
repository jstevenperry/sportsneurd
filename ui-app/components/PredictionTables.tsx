import { formatDuration } from "@/lib/format-duration";
import {
  bookmakerPickedWrong,
  hasOdds,
  betCellPayout,
  betPayout,
  betTotal,
  betWagered,
  formatDollars,
  formatBetAmount,
  formatDataDate,
  formatOddsDateTime,
  formatPrice,
  formatSpread,
  h2hBet,
  isPotentialUpset,
  netPayout,
  NEURDQ_TOOLTIP,
  PREDICTION_TITLES,
  predict,
  recentPickTone,
  roadWinTooltip,
  spreadBet,
  upsetTooltip,
  winnerLabel,
  type BetCell,
  type Prediction,
  type PredictionSchedule,
  type ScheduleGame,
} from "@/lib/predictions";


interface PredictionTablesProps {
  schedule: PredictionSchedule;
  scores: ReadonlyMap<string, string>;
  sport: string;
  networksUsed?: number | null;
  elapsedMillis?: number | null;
  hideRecentNoOdds: boolean;
  onToggleRecentNoOdds: () => void;
  hideNoOdds: boolean;
  onToggleNoOdds: () => void;
}

function LinkedText({ text, href }: { text: string; href?: string }) {
  if (!href) return <>{text}</>;
  return (
    <a href={href} target="_blank" rel="noopener noreferrer" className="odds-link">
      {text}
    </a>
  );
}

// Same text as matchupWithH2h, with each market linked when its link is available.
function MatchupCell({ game, prediction }: { game: ScheduleGame; prediction: Prediction }) {
  const h2h = game.h2h;
  const spreads = game.spreads;
  return (
    <>
      {game.awayTeam} (<LinkedText text={formatPrice(h2h?.away)} href={h2h?.away_link} />,<LinkedText text={formatSpread(spreads?.away, spreads?.away_price)} href={spreads?.away_link} />,{prediction.awayScore ?? "-"}) at{" "}
      {game.homeTeam} (<LinkedText text={formatPrice(h2h?.home)} href={h2h?.home_link} />,<LinkedText text={formatSpread(spreads?.home, spreads?.home_price)} href={spreads?.home_link} />,{prediction.homeScore ?? "-"})
    </>
  );
}

function DateCell({ game }: { game: ScheduleGame }) {
  return (
    <td>
      <LinkedText text={game.date} href={game.h2h?.event_link} />
    </td>
  );
}

// A labeled cell (NO ODDS, NO SCORE, NO FINAL SCORE) with its reason as a tooltip, a NO BET pill when a rule blocks it, otherwise the settled amount.
function BetCellView({ cell }: { cell: BetCell }) {
  if (cell.kind === "unavailable") return <td><span className="pill-label prediction-indicator unavailable-pill" title={cell.tooltip}>{cell.label}</span></td>;
  if (cell.kind === "blocked") {
    return (
      <td>
        <span className="pill-label prediction-indicator no-bet-pill" title={cell.reasons.join("\n")}>NO BET</span>
      </td>
    );
  }
  return <td>{formatBetAmount(betCellPayout(cell))}</td>;
}


function NoDataSwitch({ hidden, onToggle, subject }: { hidden: boolean; onToggle: () => void; subject: string }) {
  return (
    <label className="nd-switch-label">
      <input
        type="radio"
        className="nd-switch"
        checked={hidden}
        onChange={() => undefined}
        onClick={onToggle}
      />
      {hidden ? `Show NO ${subject} games` : `Hide NO ${subject} games`}
    </label>
  );
}

export function PredictionTables({
  schedule,
  scores,
  sport,
  networksUsed = null,
  elapsedMillis = null,
  hideRecentNoOdds,
  onToggleRecentNoOdds,
  hideNoOdds,
  onToggleNoOdds,
}: PredictionTablesProps) {
  const recentBets = schedule.recent
    .filter((game) => !hideRecentNoOdds || hasOdds(game))
    .map((game) => ({
      game,
      prediction: predict(game, scores),
      tone: recentPickTone(game, scores),
      h2h: h2hBet(game, scores),
      spread: spreadBet(game, scores, sport),
    }));
  const recentH2hTotal = betTotal(recentBets.map((bet) => bet.h2h));
  const recentSpreadTotal = betTotal(recentBets.map((bet) => bet.spread));
  const recentBetCells = [...recentBets.map((bet) => bet.h2h), ...recentBets.map((bet) => bet.spread)];
  const recentWagered = betWagered(recentBetCells);
  const recentPayout = betPayout(recentBetCells);
  const recentNet = netPayout(recentPayout, recentWagered);
  const upcomingRows = schedule.upcoming
    .map((game) => ({ game, prediction: predict(game, scores) }))
    .filter(({ game, prediction }) => prediction.winner !== null && (!hideNoOdds || hasOdds(game)));
  return (
    <>
      <p className="predictions-meta">
        {networksUsed !== null && (
          <span>
            <span className="pill-label">Number of networks used</span> <strong>{networksUsed}</strong>
          </span>
        )}
        {elapsedMillis !== null && (
          <span>
            <span className="pill-label">Elapsed time</span> <strong>{formatDuration(elapsedMillis / 1000)}</strong>
          </span>
        )}
        {schedule.dataDate && (
          <span>
            <span className="pill-label">CSV data date</span> {formatDataDate(schedule.dataDate)}
          </span>
        )}
        {schedule.bdlDataDate && (
          <span>
            <span className="pill-label">BDL data date</span> {formatDataDate(schedule.bdlDataDate)}
          </span>
        )}
        {schedule.oddsDataDate && (
          <span>
            <span className="pill-label">Odds data date</span> {formatOddsDateTime(schedule.oddsDataDate)}
          </span>
        )}
      </p>

      <details>
        <summary>
          <strong>Recent games ({schedule.windowStart} to {schedule.today})</strong>
          <NoDataSwitch hidden={hideRecentNoOdds} onToggle={onToggleRecentNoOdds} subject="ODDS" />
        </summary>
        {schedule.recent.length === 0 ? (
          <p>No final games in the lookback window.</p>
        ) : (
          <>
            <p className="predictions-meta">
              <span>{`Total wagered: ${formatDollars(recentWagered)}`}</span>
              <span title={PREDICTION_TITLES.payout}>{`TOTAL PAYOUT: ${formatDollars(recentPayout)}`}</span>
              <span title={PREDICTION_TITLES.net}>{`NET: ${formatDollars(recentNet)}`}</span>
            </p>
          <table className="prediction-table">
            <thead>
              <tr>
                <th>Date</th>
                <th>Matchup <span className="section-note">AWAY (H2H,SPREAD,<span title={NEURDQ_TOOLTIP}>NEURDQ</span>) AT HOME (H2H,SPREAD,<span title={NEURDQ_TOOLTIP}>NEURDQ</span>)</span></th>
                <th>Final Score</th>
                <th>H2H ($1)</th>
                <th>Spread ($1)</th>
              </tr>
            </thead>
            <tbody>
              {recentBets.map(({ game, prediction, tone, h2h, spread }) => {
                const bookWrong = bookmakerPickedWrong(game);
                return (
                  <tr key={game.id} data-no-odds={hasOdds(game) ? undefined : "recent"}>
                    <DateCell game={game} />
                    <td className={tone === "incorrect" ? "pick-incorrect" : undefined}>
                      <MatchupCell game={game} prediction={prediction} />
                      {bookWrong && tone === "incorrect" && (
                        <span className="pill-label prediction-indicator incorrect-indicator" title={PREDICTION_TITLES.bookWrong}>BOOK WRONG</span>
                      )}
                      {bookWrong && tone === "correct" && (
                        <span className="pill-label prediction-indicator upset-pill" title={PREDICTION_TITLES.upset}>NEURD ALERT</span>
                      )}
                    </td>
                    <td>
                      {`${game.awayScore} - ${game.homeScore}`}
                    </td>
                    <BetCellView cell={h2h} />
                    <BetCellView cell={spread} />
                  </tr>
                );
              })}
            </tbody>
            <tfoot>
              <tr>
                <td colSpan={3} />
                <td><strong>{formatBetAmount(recentH2hTotal)}</strong></td>
                <td><strong>{formatBetAmount(recentSpreadTotal)}</strong></td>
              </tr>
            </tfoot>
          </table>
          </>
        )}

      </details>

      <details open>
        <summary>
          <strong>Upcoming games</strong>
          <NoDataSwitch hidden={hideNoOdds} onToggle={onToggleNoOdds} subject="ODDS" />
        </summary>
        <table className="prediction-table upcoming-table">
          <thead>
            <tr>
              <th>Date</th>
              <th>
                Matchup <span className="section-note">AWAY (H2H,SPREAD,<span title={NEURDQ_TOOLTIP}>NEURDQ</span>) AT HOME (H2H,SPREAD,<span title={NEURDQ_TOOLTIP}>NEURDQ</span>)</span>
              </th>
              <th>Predicted Winner</th>
            </tr>
          </thead>
          <tbody>
            {upcomingRows.length === 0 ? (
              <tr>
                <td colSpan={3}>No upcoming games.</td>
              </tr>
            ) : (
              upcomingRows.map(({ game, prediction }) => {
                return (
                  <tr key={game.id} data-no-odds={hasOdds(game) ? undefined : "upcoming"}>
                    <DateCell game={game} />
                    <td>
                      <MatchupCell game={game} prediction={prediction} />
                      {isPotentialUpset(game, prediction) && (
                        <span className="pill-label prediction-indicator upset-pill" title={upsetTooltip(game, prediction)}>NEURD ALERT</span>
                      )}
                    </td>
                    <td>
                      {winnerLabel(prediction.winner)}
                      {prediction.winner === game.awayTeam && (
                        <span className="pill-label prediction-indicator pick-visitor" title={roadWinTooltip(game)}>ROAD WIN</span>
                      )}
                    </td>
                  </tr>
                );
              })
            )}
          </tbody>
        </table>
      </details>
    </>
  );
}
