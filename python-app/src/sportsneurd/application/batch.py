"""Bounded in-process batch training executor."""

import gc
import logging
import statistics
import threading
import time
import uuid
from collections.abc import Callable, Mapping
from concurrent.futures import Future, ThreadPoolExecutor, wait
from contextlib import nullcontext
from dataclasses import dataclass, replace
from time import monotonic as activity_clock

from sportsneurd.application.training import (
    TrainingOutcome,
    TrainingRequest,
    TrainingService,
    dataset_locations,
    random_seed,
)
from sportsneurd.domain.errors import TrainingCancelled, ValidationError
from sportsneurd.domain.metrics import format_metrics
from sportsneurd.status import Outcome, Progress, RunType, StatusService

logger = logging.getLogger(__name__)


class BatchService:
    def __init__(
        self,
        *,
        training: TrainingService,
        max_workers: int = 1,
        queue_capacity: int = 10,
        max_iterations: int = 10000,
        continue_on_failure: bool = False,
        id_factory: Callable[[], str] | None = None,
        status: StatusService | None = None,
    ) -> None:
        if max_workers < 1 or queue_capacity < 0 or max_iterations < 1:
            raise ValidationError(
                "batch worker, queue, and iteration limits are invalid"
            )
        self.training = training
        self.max_iterations = max_iterations
        self.continue_on_failure = continue_on_failure
        self.id_factory = id_factory or (lambda: str(uuid.uuid4()))
        self.status = status or StatusService()
        self._executor = ThreadPoolExecutor(
            max_workers=max_workers, thread_name_prefix="sportsneurd-training"
        )
        self._capacity = threading.BoundedSemaphore(max_workers + queue_capacity)
        self._active: dict[str, threading.Event] = {}
        self._futures: set[Future[None]] = set()
        self._last_future_end = 0.0
        self._lock = threading.Lock()
        self._accepting = True

    def submit(
        self,
        request: TrainingRequest,
        *,
        number_of_iterations: int,
        request_body: Mapping[str, object] | None = None,
    ) -> dict[str, object]:
        if not 1 <= number_of_iterations <= self.max_iterations:
            raise ValidationError(
                f"batch iterations must be in [1, {self.max_iterations}]"
            )
        with self._lock:
            if not self._accepting:
                raise ValidationError("batch service is shutting down")
            if not self._capacity.acquire(blocking=False):
                raise ValidationError("batch queue capacity is full")
            run_id = self.id_factory()
            cancellation = threading.Event()
            try:
                self._active[run_id] = cancellation
                future = self._executor.submit(
                    self._run,
                    run_id,
                    request,
                    number_of_iterations,
                    cancellation,
                    request_body=request_body,
                )
                self._futures.add(future)
            except Exception:
                self._active.pop(run_id, None)
                self._capacity.release()
                raise
        future.add_done_callback(self._forget_future)
        return {
            "networkType": request.sport_id,
            "numberOfBatchIterations": number_of_iterations,
            "batchTrainingRunId": run_id,
        }

    def shutdown(self, timeout_seconds: float = 30.0) -> bool:
        if timeout_seconds <= 0:
            raise ValidationError("shutdown timeout must be positive")
        with self._lock:
            self._accepting = False
            for cancellation in self._active.values():
                cancellation.set()
            futures = tuple(self._futures)
            self._executor.shutdown(wait=False, cancel_futures=False)
        _, pending = wait(futures, timeout=timeout_seconds)
        return not pending

    def cancel(self, run_id: str) -> bool:
        """Request cancellation of an active run. Returns False if it is not active."""
        with self._lock:
            cancellation = self._active.get(run_id)
        if cancellation is None:
            return False
        cancellation.set()
        return True

    def _forget_future(self, future: Future[None]) -> None:
        with self._lock:
            self._futures.discard(future)
            self._last_future_end = activity_clock()

    def activity(self) -> tuple[bool, float]:
        with self._lock:
            return bool(self._futures), self._last_future_end

    def _run(
        self,
        run_id: str,
        request: TrainingRequest,
        iterations: int,
        cancellation: threading.Event,
        *,
        request_body: Mapping[str, object] | None = None,
    ) -> None:
        batch_data = getattr(self.training, "batch_data", None)
        with batch_data() if batch_data is not None else nullcontext():
            self._run_iterations(
                run_id, request, iterations, cancellation, request_body=request_body
            )

    def _run_iterations(
        self,
        run_id: str,
        request: TrainingRequest,
        iterations: int,
        cancellation: threading.Event,
        *,
        request_body: Mapping[str, object] | None = None,
    ) -> None:
        persisted = below_threshold = failed = cancelled = 0
        started = trained = training_target_not_met = evaluation_below_threshold = 0
        hidden_layer_counts_mask = 0
        total_iteration_seconds = 0.0
        accuracy_results: list[tuple[float, int, str]] = []
        escaped = False
        self.status.start_run(
            RunType.BATCH_TRAINING,
            request.sport_id,
            run_id,
            request_body=request_body,
            data_locations=dataset_locations(
                getattr(self.training, "data", None), request.sport_id
            ),
        )
        try:
            for iteration in range(1, iterations + 1):
                if cancellation.is_set():
                    cancelled += 1
                    logger.warning(
                        "Batch training cancelled before iteration "
                        "run_id=%s sport=%s iteration=%d",
                        run_id,
                        request.sport_id,
                        iteration,
                    )
                    break
                started += 1
                eta_seconds = _estimated_remaining_seconds(
                    completed=iteration - 1,
                    remaining=iterations - iteration + 1,
                    total_seconds=total_iteration_seconds,
                )
                self.status.set_activity(
                    run_id,
                    "training",
                    Progress(iteration, iterations),
                    estimated_remaining_seconds=eta_seconds,
                )
                iteration_started = time.monotonic()
                seed = (
                    request.seed + iteration
                    if request.seed is not None
                    else random_seed()
                )
                logger.info(
                    "Batch iteration started run_id=%s sport=%s iteration=%d/%d "
                    "remaining_after=%d seed=%d",
                    run_id,
                    request.sport_id,
                    iteration,
                    iterations,
                    iterations - iteration,
                    seed,
                )
                iteration_seconds: float | None = None
                outcome: TrainingOutcome | None = None
                try:
                    outcome = self.training.train(
                        replace(request, seed=seed),
                        cancellation,
                        correlation_id=run_id,
                        batch=True,
                    )
                    if outcome.status == "persisted":
                        persisted += 1
                        self.status.record_saved_network(run_id)
                    elif outcome.status == "completed_below_threshold":
                        below_threshold += 1
                    else:
                        failed += 1
                        logger.error(
                            "Batch training returned unexpected outcome "
                            "run_id=%s sport=%s iteration=%d status=%s",
                            run_id,
                            request.sport_id,
                            iteration,
                            outcome.status,
                        )
                    if outcome.status in ("persisted", "completed_below_threshold"):
                        hidden_layer_counts_mask |= 1 << (len(outcome.layout) - 2)
                        if outcome.stop_reason == "max_network_error_reached":
                            trained += 1
                            if outcome.status == "completed_below_threshold":
                                evaluation_below_threshold += 1
                        elif outcome.stop_reason == "maximum_epochs_reached":
                            training_target_not_met += 1
                    iteration_seconds = max(0.0, time.monotonic() - iteration_started)
                    total_iteration_seconds += iteration_seconds
                    elapsed_time_millis = int(iteration_seconds * 1000)
                    evaluation_accuracy = (
                        outcome.metrics.accuracy
                        if outcome.metrics is not None
                        and outcome.status in ("persisted", "completed_below_threshold")
                        else None
                    )
                    if evaluation_accuracy is not None:
                        accuracy_results.append(
                            (evaluation_accuracy, iteration, outcome.model_id)
                        )
                    logger.info(
                        "Batch iteration completed run_id=%s sport=%s "
                        "iteration=%d/%d remaining=%d status=%s model_id=%s "
                        "epochs=%d stop_reason=%s layout=%s "
                        "iteration_elapsed_ms=%d total_training_elapsed_ms=%d "
                        "estimated_time_remaining=%s\n%s",
                        run_id,
                        request.sport_id,
                        iteration,
                        iterations,
                        iterations - iteration,
                        outcome.status,
                        outcome.model_id,
                        outcome.epochs,
                        outcome.stop_reason,
                        "x".join(map(str, outcome.layout)),
                        elapsed_time_millis,
                        int(total_iteration_seconds * 1000),
                        _estimate_remaining(
                            completed=iteration,
                            remaining=iterations - iteration,
                            total_seconds=total_iteration_seconds,
                        ),
                        _iteration_metrics(outcome, request),
                    )
                except TrainingCancelled:
                    if iteration_seconds is None:
                        iteration_seconds = max(
                            0.0, time.monotonic() - iteration_started
                        )
                        total_iteration_seconds += iteration_seconds
                    cancelled += 1
                    logger.warning(
                        "Batch training cancelled run_id=%s sport=%s iteration=%d "
                        "iteration_elapsed_ms=%d total_training_elapsed_ms=%d",
                        run_id,
                        request.sport_id,
                        iteration,
                        int(iteration_seconds * 1000),
                        int(total_iteration_seconds * 1000),
                        exc_info=True,
                    )
                    break
                except Exception:
                    if iteration_seconds is None:
                        iteration_seconds = max(
                            0.0, time.monotonic() - iteration_started
                        )
                        total_iteration_seconds += iteration_seconds
                    failed += 1
                    logger.exception(
                        "Batch training iteration failed "
                        "run_id=%s sport=%s iteration=%d seed=%d "
                        "iteration_elapsed_ms=%d total_training_elapsed_ms=%d",
                        run_id,
                        request.sport_id,
                        iteration,
                        seed,
                        int(iteration_seconds * 1000),
                        int(total_iteration_seconds * 1000),
                    )
                    if not self.continue_on_failure:
                        break
                finally:
                    outcome = None
                    gc.collect()
        except BaseException:
            escaped = True
            raise
        finally:
            self.status.set_activity(run_id, "summarizing")
            accuracy = _summarize_accuracy(accuracy_results)
            hidden_layer_counts = [
                count
                for count in range(hidden_layer_counts_mask.bit_length())
                if hidden_layer_counts_mask & (1 << count)
            ]
            average_iteration_millis = (
                total_iteration_seconds * 1000 / started if started else None
            )
            logger.info(
                "Batch training summary run_id=%s sport=%s\n"
                "  Training years:                   %s\n"
                "  Evaluation years:                 %s\n"
                "  Structure algorithm:              %s\n"
                "  Hidden layers (completed):        %s\n"
                "  Updater (optimizer):              %s\n"
                "  Hidden activation:                %s\n"
                "  Output activation:                %s\n"
                "  L2 regularization lambda:         %s\n"
                "  Learning rate:                    %s\n"
                "  Iterations requested:             %d\n"
                "  Iterations started:               %d\n"
                "  Iterations not started:           %d\n"
                "  Networks trained:                 %d\n"
                "  Networks saved:                   %d\n"
                "  Training target not met:          %d\n"
                "  Below evaluation threshold:       %d\n"
                "  Failed:                           %d\n"
                "  Cancelled:                        %d\n"
                "  Evaluated networks:               %d\n"
                "  Highest accuracy:                 %s\n"
                "  Lowest accuracy:                  %s\n"
                "  Mean accuracy:                    %s\n"
                "  Median accuracy:                  %s\n"
                "  Total training time (HH:MM:SS):   %s\n"
                "  Average time per iteration (ms):  %s",
                run_id,
                request.sport_id,
                ", ".join(map(str, request.training_years)),
                ", ".join(map(str, request.evaluation_years)),
                request.algorithm if request.algorithm is not None else "not specified",
                (
                    ", ".join(map(str, hidden_layer_counts))
                    if hidden_layer_counts
                    else "N/A (no completed iterations)"
                ),
                request.optimizer,
                request.hidden_activation,
                request.output_activation,
                request.l2,
                request.learning_rate,
                iterations,
                started,
                iterations - started,
                trained,
                persisted,
                training_target_not_met,
                evaluation_below_threshold,
                failed,
                cancelled,
                accuracy.count,
                _format_extreme(accuracy.highest_accuracy, accuracy.highest_id),
                _format_extreme(accuracy.lowest_accuracy, accuracy.lowest_id),
                _format_accuracy(accuracy.mean),
                _format_accuracy(accuracy.median),
                _format_duration(total_iteration_seconds),
                (
                    f"{average_iteration_millis:.2f}"
                    if average_iteration_millis is not None
                    else "N/A (no iterations started)"
                ),
            )
            with self._lock:
                self._active.pop(run_id, None)
                self._capacity.release()
                self.status.end_run(
                    run_id,
                    Outcome.FAILED
                    if failed or escaped
                    else Outcome.CANCELLED
                    if cancelled
                    else Outcome.COMPLETED,
                )


@dataclass(frozen=True, slots=True)
class _AccuracySummary:
    count: int
    highest_accuracy: float | None = None
    highest_id: str | None = None
    lowest_accuracy: float | None = None
    lowest_id: str | None = None
    mean: float | None = None
    median: float | None = None


def _summarize_accuracy(
    results: list[tuple[float, int, str]],
) -> _AccuracySummary:
    if not results:
        return _AccuracySummary(0)
    lowest = min(results, key=lambda result: (result[0], result[1]))
    highest = min(results, key=lambda result: (-result[0], result[1]))
    values = [result[0] for result in results]
    return _AccuracySummary(
        count=len(results),
        highest_accuracy=highest[0],
        highest_id=highest[2],
        lowest_accuracy=lowest[0],
        lowest_id=lowest[2],
        mean=statistics.fmean(values),
        median=statistics.median(values),
    )


def _format_duration(seconds: float) -> str:
    total = max(0, int(round(seconds)))
    hours, remainder = divmod(total, 3600)
    minutes, secs = divmod(remainder, 60)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}"


# Average time per iteration is too noisy to estimate from before this point.
ETA_MIN_COMPLETED_ITERATIONS = 10


def _estimated_remaining_seconds(
    *, completed: int, remaining: int, total_seconds: float
) -> float | None:
    if completed <= ETA_MIN_COMPLETED_ITERATIONS:
        return None
    return (total_seconds / completed) * remaining


def _estimate_remaining(*, completed: int, remaining: int, total_seconds: float) -> str:
    seconds = _estimated_remaining_seconds(
        completed=completed, remaining=remaining, total_seconds=total_seconds
    )
    if seconds is None:
        return (
            "not enough data "
            f"(ETA starts after {ETA_MIN_COMPLETED_ITERATIONS} iterations)"
        )
    return _format_duration(seconds)


def _format_accuracy(value: float | None) -> str:
    return f"{value * 100:.2f}%" if value is not None else "N/A (no evaluations)"


def _format_extreme(value: float | None, network_id: str | None) -> str:
    if network_id is None:
        return _format_accuracy(None)
    return f"{_format_accuracy(value)} (network {network_id})"


def _iteration_metrics(outcome: TrainingOutcome, request: TrainingRequest) -> str:
    if outcome.stop_reason == "maximum_epochs_reached":
        decision = (
            "The network did not reach its training error target; "
            "evaluation was not run and the network was not saved."
        )
    elif (
        outcome.stop_reason == "max_network_error_reached"
        and outcome.status == "persisted"
    ):
        decision = (
            "The network reached its training error target and met the "
            "evaluation performance threshold; it was saved."
        )
    elif (
        outcome.stop_reason == "max_network_error_reached"
        and outcome.status == "completed_below_threshold"
    ):
        decision = (
            "The network reached its training error target but did not meet the "
            "evaluation performance threshold; it was not saved."
        )
    else:
        decision = (
            "Training returned an unexpected outcome; see status and stop reason above."
        )
    lines = [decision]
    if outcome.metrics is None:
        lines.extend(
            (
                f"Training loss={outcome.training_loss:.6f} "
                f"max_network_error={request.max_network_error:.6f}",
                format_metrics("Training", outcome.training_metrics, outcome.classes),
                "Evaluation: not run.",
            )
        )
    else:
        lines.extend(
            (
                f"Evaluation accuracy_percent={outcome.metrics.accuracy * 100:.6f} "
                f"performance_threshold={request.performance_threshold:.6f}",
                format_metrics("Evaluation", outcome.metrics, outcome.classes),
            )
        )
    return "\n".join(lines)
