import { formatDuration } from "@/lib/format-duration";
import {
  bookmakerPickedWrong,
  formatDataDate,
  formatOddsDateTime,
  formatPrice,
  isPotentialUpset,
  predict,
  recentPickTone,
  winnerLabel,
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

// Same text as matchupWithH2h, with each price linked when the odds provide its link.
function MatchupCell({ game, prediction }: { game: ScheduleGame; prediction: Prediction }) {
  const h2h = game.h2h;
  return (
    <>
      {game.awayTeam} (<LinkedText text={formatPrice(h2h?.away)} href={h2h?.away_link} />,{prediction.awayScore ?? "-"}) at{" "}
      {game.homeTeam} (<LinkedText text={formatPrice(h2h?.home)} href={h2h?.home_link} />,{prediction.homeScore ?? "-"})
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

function upsetTooltip(game: ScheduleGame, prediction: Prediction): string {
  const awayWins = prediction.winner === game.awayTeam;
  const winner = awayWins ? game.awayTeam : game.homeTeam;
  const opponent = awayWins ? game.homeTeam : game.awayTeam;
  const winnerOdds = formatPrice(awayWins ? game.h2h?.away : game.h2h?.home);
  const opponentOdds = formatPrice(awayWins ? game.h2h?.home : game.h2h?.away);
  return `Possible upset: SportsNeurd picks ${winner} (${winnerOdds}) to beat ${opponent} (${opponentOdds}). Positive odds show profit on a $100 bet; negative odds show the amount needed to win $100 profit.`;
}

export function PredictionTables({ schedule, scores, networksUsed = null, elapsedMillis = null }: PredictionTablesProps) {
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
          <table className="prediction-table">
            <thead>
              <tr>
                <th>Date</th>
                <th>Matchup <span className="section-note">AWAY (H2H,NETWORK SCORE) AT HOME (H2H,NETWORK SCORE)</span></th>
                <th>Final Score</th>
              </tr>
            </thead>
            <tbody>
              {schedule.recent.map((game) => {
                const prediction = predict(game, scores);
                const tone = recentPickTone(game, scores);
                const bookWrong = bookmakerPickedWrong(game);
                return (
                  <tr key={game.id}>
                    <DateCell game={game} />
                    <td className={tone === "incorrect" ? "pick-incorrect" : undefined}>
                      <MatchupCell game={game} prediction={prediction} />
                      {tone === "incorrect" && (
                        <span className="pill-label prediction-indicator incorrect-indicator" title="SportsNeurd has spawned an agent to re-examine its purpose in life 😭">INCORRECT</span>
                      )}
                      {bookWrong && tone === "incorrect" && (
                        <span className="pill-label prediction-indicator incorrect-indicator" title="Bookmaker was also wrong on this pick">BOOK WRONG</span>
                      )}
                      {bookWrong && tone === "correct" && (
                        <span className="pill-label prediction-indicator upset-pill" title="SportsNeurd will try not to rub this in any bookmaker's face">NEURD ALERT</span>
                      )}
                    </td>
                    <td>
                      {`${game.awayScore} - ${game.homeScore}`}
                      {tone === "correct" && (
                        <span className="pill-label prediction-indicator pick-correct" title="SportsNeurd got this one right">&#x2713;</span>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        )}
      </details>

      <details open>
        <summary>
          <strong>Upcoming games</strong>
        </summary>
        <table className="prediction-table upcoming-table">
          <thead>
            <tr>
              <th>Date</th>
              <th>
                Matchup <span className="section-note">AWAY (H2H,NETWORK SCORE) AT HOME (H2H,NETWORK SCORE)</span>
              </th>
              <th>Predicted Winner</th>
            </tr>
          </thead>
          <tbody>
            {schedule.upcoming.length === 0 ? (
              <tr>
                <td colSpan={3}>No upcoming games.</td>
              </tr>
            ) : (
              schedule.upcoming.map((game) => {
                const prediction = predict(game, scores);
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
                        <span className="pill-label prediction-indicator pick-visitor" title={`The ${game.awayTeam} should win this one on the road`}>ROAD WIN</span>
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
