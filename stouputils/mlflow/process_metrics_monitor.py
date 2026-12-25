
# Imports
from __future__ import annotations

# Lazy imports (PEP 810), ignored before Python 3.15
from ..lazy import ALWAYS_LAZY

__lazy_modules__ = ALWAYS_LAZY

import os
import sys
import threading
from collections.abc import Mapping
from contextlib import suppress
from typing import Any, Self

import psutil

from ..compression import METRIC_TOLERANCE, CurveCompressor
from ..config import StouputilsConfig as Cfg
from ..ctx.common import AbstractBothContextManager
from ..print.message import debug, info, warning
from ..system import cpu_limit


# Classes
class ProcessMetricsMonitor(AbstractBothContextManager["ProcessMetricsMonitor"]):
	""" Monitor that collects CPU, memory, I/O, and thread metrics for a specific
	process and (optionally) all its children, then logs them to MLflow.

	This is the per-process counterpart of MLflow's built-in
	``log_system_metrics=True`` which only captures **system-wide** metrics.
	Here every metric is scoped to the process tree rooted at *pid*.

	Metrics collected (all prefixed with ``system/process/``):

	- ``cpu_usage_percentage`` - CPU % of the cores the process may use (see *max_cpu_count*)
	- ``memory_rss_megabytes`` - resident set size in MB
	- ``memory_vms_megabytes`` - virtual memory size in MB
	- ``memory_uss_megabytes`` - unique set size in MB (Linux only, falls back to RSS)
	- ``memory_usage_percentage`` - RSS as % of total available RAM (see *max_memory_megabytes*)
	- ``num_threads`` - total thread count across the tree
	- ``num_fds`` - total open file descriptors (Linux only, 0 on other OS)
	- ``io_read_megabytes`` - cumulative bytes read in MB (since process start)
	- ``io_write_megabytes`` - cumulative bytes written in MB (since process start)

	Args:
		pid:                    PID of the root process to monitor. Defaults to the current process (``os.getpid()``).
		children:               Whether to include child processes (recursively) in the metrics. Defaults to True.
		sampling_interval:      Seconds between each sample collection. Defaults to 10.
		samples_before_logging: Number of samples to average before logging. Defaults to 1.
		prefix:                 Metric name prefix. Defaults to ``"system/process/"``.
		verbose:                Whether to log verbose debug messages. Defaults to False.
		max_memory_megabytes:   Override the total memory in MB used to compute ``memory_usage_percentage``.
			Defaults to :py:attr:`~stouputils.config.StouputilsConfig.MEMORY_MEGABYTES`, the container's own cap
			wherever cgroup v2 states one and the host's total elsewhere.
		max_cpu_count:          Override the number of CPUs used to normalise ``cpu_usage_percentage``.
			Defaults to :py:func:`~stouputils.system.cpu_limit`, read the same way.
			It is the raw ceiling rather than :py:attr:`~stouputils.config.StouputilsConfig.CPU_COUNT`,
			which the thread-count environment variables override and which would then scale the percentage against a worker count.
		tolerance:              Fraction of a curve's own amplitude a sample may sit away from the line drawn
			without it, below which it is never written. ``0.0`` writes every sample.
		**kwargs:               Only ``deadband``, the deprecated name of ``tolerance``.
	.. code-block:: python

		> import mlflow
		> from stouputils.mlflow.process_metrics_monitor import ProcessMetricsMonitor
		> mlflow.set_experiment("my_experiment")
		> with mlflow.start_run():
		.     monitor = ProcessMetricsMonitor(pid=12345, children=True, sampling_interval=5)
		.     monitor.start()
		.     # ... do heavy work ...
		.     monitor.finish()

	Or as a context manager:

	.. code-block:: python

		> import mlflow
		> from stouputils.mlflow.process_metrics_monitor import ProcessMetricsMonitor
		> mlflow.set_experiment("my_experiment")
		> with mlflow.start_run(), ProcessMetricsMonitor(pid=12345):
		.     # ... do heavy work ...
		.     pass
	"""

	def __init__(
		self,
		pid: int | None = None,
		*,
		children: bool = True,
		sampling_interval: float = 10.0,
		samples_before_logging: int = 1,
		prefix: str = "system/process/",
		verbose: bool = False,
		max_memory_megabytes: float | None = None,
		max_cpu_count: float | None = None,
		tolerance: float = METRIC_TOLERANCE,
		**kwargs: float,
	) -> None:
		deadband: float | None = kwargs.pop("deadband", None)
		if kwargs:
			raise TypeError(f"ProcessMetricsMonitor got unexpected keyword arguments: {', '.join(kwargs)}")
		if deadband is not None:
			warning("ProcessMetricsMonitor's deadband has been renamed to tolerance, and is deprecated since v26.12.0.")
			tolerance = deadband

		self.pid: int = pid or os.getpid()
		""" PID of the root process to monitor. """
		self.children: bool = children
		""" Whether to include child processes recursively. """
		self.sampling_interval: float = sampling_interval
		""" Seconds between each sample collection. """
		self.samples_before_logging: int = max(1, samples_before_logging)
		""" Number of samples to average before logging. """
		self.prefix: str = prefix
		""" Metric name prefix. """
		self.verbose: bool = verbose
		""" Whether to log verbose debug messages. """
		self.max_memory_megabytes: float = max_memory_megabytes if max_memory_megabytes is not None else Cfg.MEMORY_MEGABYTES
		""" Total memory in MB used as the denominator for ``memory_usage_percentage``. """
		self.max_cpu_count: float = max_cpu_count if max_cpu_count is not None else cpu_limit()
		""" Number of CPUs used to normalise ``cpu_usage_percentage`` (psutil returns per-core %). """
		self.curve_compressor: CurveCompressor = CurveCompressor(tolerance)
		""" Thins each metric down to the samples the drawn curve cannot be read off without. """

		self.run_id: str | None = None
		""" MLflow run ID captured at start time, ensures metrics are logged to the correct run from the daemon thread. """
		self.shutdown_event: threading.Event = threading.Event()
		""" Event used to signal the monitoring thread to stop. """
		self.thread: threading.Thread | None = None
		""" Reference to the monitoring daemon thread. """
		self.step: int = 0
		""" Current logging step counter. """
		self.processes: dict[int, psutil.Process] = {}
		""" Persistent cache of monitored psutil.Process objects keyed by PID.
		Keeping the same objects across calls is required so that cpu_percent()
		has a non-zero interval to measure against (first call always returns 0).
		"""
		self.disk_bytes: dict[psutil.Process, tuple[int, int]] = {}
		""" Bytes read and written by each process when it was last seen, the ended ones included on Windows. """

	# Context manager interface
	def __enter__(self) -> Self:
		self.start()
		return self

	def __exit__(self, exc_type: type[BaseException] | None, exc_val: BaseException | None, exc_tb: Any | None) -> None:
		self.finish()

	async def __aenter__(self) -> Self:
		return self.__enter__()

	async def __aexit__(self, exc_type: type[BaseException] | None, exc_val: BaseException | None, exc_tb: Any | None) -> None:
		self.__exit__(exc_type, exc_val, exc_tb)



	# Public API
	def start(self) -> None:
		""" Start the background monitoring thread. """
		if self.thread is not None:
			warning("ProcessMetricsMonitor is already running.")
			return

		# Verify the target process exists before spawning the thread
		if not psutil.pid_exists(self.pid):
			warning(f"PID {self.pid} does not exist. ProcessMetricsMonitor will not start.")
			return

		# Prime cpu_percent for the root process (first call always returns 0)
		with suppress(psutil.NoSuchProcess, psutil.AccessDenied):
			psutil.Process(self.pid).cpu_percent()

		# Capture the active run ID so the daemon thread logs to the correct run
		import mlflow
		active_run = mlflow.active_run() # pyright: ignore[reportAttributeAccessIssue, reportUnknownMemberType, reportUnknownVariableType]
		if active_run is None:
			warning("No active MLflow run found. ProcessMetricsMonitor will not start.")
			return
		self.run_id = str(active_run.info.run_id) # pyright: ignore[reportUnknownArgumentType, reportUnknownMemberType]

		self.shutdown_event.clear()
		self.thread = threading.Thread(
			target=self.monitor_loop,
			daemon=True,
			name="ProcessMetricsMonitor",
		)
		self.thread.start()
		if self.verbose:
			info(f"Started process metrics monitoring for PID {self.pid} (children={self.children}).")

	def finish(self) -> None:
		""" Stop monitoring """
		if self.thread is None:
			return
		if self.verbose:
			info(f"Stopping process metrics monitoring for PID {self.pid}...")
		self.shutdown_event.set()
		self.thread.join(timeout=self.sampling_interval + 5)
		self.thread = None
		self.write(self.curve_compressor.flush())
		if self.verbose:
			info("Successfully terminated process metrics monitoring.")



	# Internal
	def collect_once(self) -> dict[str, float]:
		""" Collect one snapshot of metrics for the process tree.
		Returns:
			A dictionary of metric names to values.
		"""
		metrics: dict[str, float] = {
			"cpu_usage_percentage": 0.0,
			"memory_rss_megabytes": 0.0,
			"memory_vms_megabytes": 0.0,
			"memory_uss_megabytes": 0.0,
			"memory_usage_percentage": 0.0,
			"num_threads": 0.0,
			"num_fds": 0.0,
			"io_read_megabytes": 0.0,
			"io_write_megabytes": 0.0,
		}

		try:
			root: psutil.Process = psutil.Process(self.pid)
		except (psutil.NoSuchProcess, psutil.AccessDenied):
			return metrics

		for proc in self.refresh_processes(root):
			with suppress(psutil.NoSuchProcess, psutil.AccessDenied), proc.oneshot():
				self.add_process_metrics(proc, metrics)
		metrics["io_read_megabytes"] = sum(read for read, _ in self.disk_bytes.values()) / (1024 ** 2)
		metrics["io_write_megabytes"] = sum(written for _, written in self.disk_bytes.values()) / (1024 ** 2)

		# Compute percentages using the configured maximums, psutil summing one per-core percentage per process
		if self.max_cpu_count > 0:
			metrics["cpu_usage_percentage"] /= self.max_cpu_count
		total_rss: float = metrics["memory_rss_megabytes"]
		metrics["memory_usage_percentage"] = (total_rss / self.max_memory_megabytes * 100.0) if self.max_memory_megabytes > 0 else 0.0
		return metrics

	def refresh_processes(self, root: psutil.Process) -> list[psutil.Process]:
		""" Bring the tracked processes in line with the live tree under ``root``, and return them.

		A newly seen process has its CPU counter primed, so its first reading of 0 is not mistaken for idleness.
		"""
		current_procs: list[psutil.Process] = [root]
		if self.children:
			with suppress(psutil.NoSuchProcess, psutil.AccessDenied):
				current_procs.extend(root.children(recursive=True))

		current_pids: set[int] = {proc.pid for proc in current_procs}
		for pid in [pid for pid in self.processes if pid not in current_pids]:
			ended: psutil.Process = self.processes.pop(pid)
			# Linux adds what a child read and wrote to its parent's count when it ends, and Windows drops it
			if sys.platform != "win32":
				self.disk_bytes.pop(ended, None)

		for proc in current_procs:
			with suppress(psutil.NoSuchProcess, psutil.AccessDenied):
				if proc.pid not in self.processes:
					proc.cpu_percent()
					self.processes[proc.pid] = proc
		return list(self.processes.values())

	def add_process_metrics(self, proc: psutil.Process, metrics: dict[str, float]) -> None:
		""" Add one process's usage to the running totals, leaving out what the platform or its permissions withhold. """
		metrics["cpu_usage_percentage"] += proc.cpu_percent()
		mem = proc.memory_info()
		rss_mb: float = mem.rss / (1024 ** 2)
		metrics["memory_rss_megabytes"] += rss_mb
		metrics["memory_vms_megabytes"] += mem.vms / (1024 ** 2)
		try:
			metrics["memory_uss_megabytes"] += proc.memory_full_info().uss / (1024 ** 2)
		except (psutil.AccessDenied, AttributeError):
			metrics["memory_uss_megabytes"] += rss_mb
		metrics["num_threads"] += proc.num_threads()

		# File descriptors (Linux only)
		with suppress(AttributeError, psutil.AccessDenied):
			if os.name != "nt":
				metrics["num_fds"] += proc.num_fds()
		with suppress(psutil.AccessDenied, AttributeError):
			io = proc.io_counters()
			self.disk_bytes[proc] = io.read_bytes, io.write_bytes

	def aggregate(self, samples: list[dict[str, float]]) -> dict[str, float]:
		""" Average the collected samples.

		Args:
			samples: List of metric dictionaries.
		Returns:
			A dictionary of averaged metric values.
		"""
		if not samples:
			return {}
		n: int = len(samples)
		keys: set[str] = set(samples[0].keys())
		return {k: sum(s[k] for s in samples) / n for k in keys}

	def publish(self, metrics: dict[str, float]) -> None:
		""" Hand the aggregated metrics to the curve compressor and write whatever it releases.

		The step still counts every sample, so a curve keeps the shape it was measured with however few rows it costs.

		Args:
			metrics: Aggregated metric values.
		"""
		self.write(self.curve_compressor.feed({self.prefix + k: v for k, v in metrics.items()}, self.step))
		self.step += 1

	def write(self, batched: Mapping[int, Mapping[str, float]]) -> None:
		""" Send the released points to the active MLflow run, one round trip per step they belong to.

		Args:
			batched: Metric values keyed by the step each of them was measured at.
		"""
		import mlflow

		for step, released in batched.items():
			try:
				mlflow.log_metrics(dict(released), step=step, run_id=self.run_id) # pyright: ignore[reportAttributeAccessIssue, reportUnknownMemberType]
			except Exception as e:  # noqa: BLE001 # a failed log is reported and never stops the run
				warning(f"Failed to log process metrics at step {step}: {e}")

	def monitor_loop(self) -> None:
		""" Main monitoring loop running in a daemon thread. """
		if self.verbose:
			debug(f"ProcessMetricsMonitor loop started (interval={self.sampling_interval}s, samples={self.samples_before_logging}).")

		while not self.shutdown_event.is_set():
			# Collect samples_before_logging samples
			local_samples: list[dict[str, float]] = []
			for _ in range(self.samples_before_logging):
				if self.shutdown_event.is_set():
					break
				sample: dict[str, float] = self.collect_once()
				local_samples.append(sample)
				self.shutdown_event.wait(self.sampling_interval)

			if not local_samples:
				break

			# Aggregate and publish
			aggregated: dict[str, float] = self.aggregate(local_samples)
			if aggregated:
				self.publish(aggregated)

