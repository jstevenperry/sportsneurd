import { useState } from "react";
import { formatDuration } from "@/lib/format-duration";
import {
  bookmakerPickedWrong,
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
  networksUsed?: number | null;
  elapsedMillis?: number | null;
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

// A "--" cell when no bet can be placed, a NO BET pill when a rule blocks it, otherwise the settled amount.
function BetCellView({ cell }: { cell: BetCell }) {
  if (cell.kind === "none") return <td>--</td>;
  if (cell.kind === "blocked") {
    return (
      <td>
        <span className="pill-label prediction-indicator no-bet-pill" title={cell.reasons.join(" ")}>NO BET</span>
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

export function PredictionTables({ schedule, scores, networksUsed = null, elapsedMillis = null }: PredictionTablesProps) {
  const [hideNoOdds, setHideNoOdds] = useState(false);
  const recentBets = schedule.recent.map((game) => ({
    game,
    prediction: predict(game, scores),
    tone: recentPickTone(game, scores),
    h2h: h2hBet(game, scores),
    spread: spreadBet(game, scores),
  }));
  const recentH2hTotal = betTotal(recentBets.map((bet) => bet.h2h));
  const recentSpreadTotal = betTotal(recentBets.map((bet) => bet.spread));
  const recentBetCells = [...recentBets.map((bet) => bet.h2h), ...recentBets.map((bet) => bet.spread)];
  const recentWagered = betWagered(recentBetCells);
  const recentPayout = betPayout(recentBetCells);
  const upcomingRows = schedule.upcoming
    .map((game) => ({ game, prediction: predict(game, scores) }))
    .filter(({ game, prediction }) => prediction.winner !== null && (!hideNoOdds || game.h2h != null || game.spreads != null));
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
        </summary>
        {schedule.recent.length === 0 ? (
          <p>No final games in the lookback window.</p>
        ) : (
          <>
            <p className="predictions-meta">
              <span>{`Total wagered: ${formatDollars(recentWagered)}`}</span>
              <span>{`Total payout: ${formatDollars(recentPayout)}`}</span>
              <span>{`H2H total: ${formatBetAmount(recentH2hTotal)}`}</span>
              <span>{`Spread total: ${formatBetAmount(recentSpreadTotal)}`}</span>
            </p>
          <table className="prediction-table">
            <thead>
              <tr>
                <th>Date</th>
                <th>Matchup <span className="section-note">AWAY (H2H,SPREAD,NETWORK SCORE) AT HOME (H2H,SPREAD,NETWORK SCORE)</span></th>
                <th>Final Score</th>
                <th>H2H ($100)</th>
                <th>Spread ($100)</th>
              </tr>
            </thead>
            <tbody>
              {recentBets.map(({ game, prediction, tone, h2h, spread }) => {
                const bookWrong = bookmakerPickedWrong(game);
                return (
                  <tr key={game.id}>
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
          </table>
          </>
        )}

      </details>

      <details open>
        <summary>
          <strong>Upcoming games</strong>
          <NoDataSwitch hidden={hideNoOdds} onToggle={() => setHideNoOdds((hidden) => !hidden)} subject="ODDS" />
        </summary>
        <table className="prediction-table upcoming-table">
          <thead>
            <tr>
              <th>Date</th>
              <th>
                Matchup <span className="section-note">AWAY (H2H,SPREAD,NETWORK SCORE) AT HOME (H2H,SPREAD,NETWORK SCORE)</span>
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
                  <tr key={game.id}>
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
