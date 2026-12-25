""" 📉 Curve compression: a curve costs rows where it bends, not one per step.

A training run writes its metrics far more often than anyone reads them back, and a viewer only ever draws
straight lines between the points it receives. Holding a point back is therefore free as long as the line
that will be drawn without it still passes within a tolerance of it. That tolerance is a fraction of the curve's own amplitude,
so a loss falling from 2.0 to 0.1 and an AUROC moving in the third decimal are both
thinned by the same rule.

This is the swinging door algorithm industrial historians have logged sensors with for decades.

.. image:: https://raw.githubusercontent.com/Stoupy51/stouputils/refs/heads/main/assets/compression_curve.svg
  :alt: A loss curve written at every step (1000 points) next to the 13 points CurveCompressor keeps to redraw it
"""

# Lazy imports (PEP 810), ignored before Python 3.15
from ..lazy import ALWAYS_LAZY

__lazy_modules__ = ALWAYS_LAZY

# Imports
import math
from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass, field

# Constants
METRIC_TOLERANCE: float = 0.01
""" Fraction of a curve's own amplitude the drawn line may sit away from the curve it stands in for. """


# Classes
# Each held point narrows the slopes, and each written point moves where the line starts
@dataclass
class MetricCurve:
	""" What one metric key has written so far, and the span of points it is holding back.

	The span is the range of slopes a line leaving :py:attr:`last_step` may still take while clearing every held point.
	It closes on the first point no such line reaches.
	"""
	last_step: int
	""" Step of the last point written, where the line currently being drawn starts. """
	last_val: float
	""" Value of that point. """
	low: float
	""" Smallest value seen, paired with :py:attr:`high` to scale the tolerance to the curve's own amplitude. """
	high: float
	""" Largest value seen. """
	pending: tuple[int, float] | None = None
	""" (step, value) last held back, written when the span closes and at flush() so a curve ends where the run did. """
	upper: float = math.inf
	""" Steepest slope the line may leave :py:attr:`last_step` on, above which a held point falls under it. """
	lower: float = -math.inf
	""" Shallowest slope it may leave on, below which a held point rises over it. """

	def admits(self, step: int, value: float) -> bool:
		""" Whether a straight line from the last written point to this one still clears every point held back.

		Reading the last two points instead asks a local question a smooth curve answers forever.
		A cosine sampled once per epoch is straight over one epoch, and would reach the UI as its two endpoints.

		>>> # A ramp holding steps 1 and 2, on a curve whose values span 0.0 to 2.0
		>>> curve = MetricCurve(last_step=0, last_val=0.0, low=0.0, high=2.0)
		>>> curve.hold(1, 1.0, tolerance=0.01)
		>>> curve.hold(2, 2.0, tolerance=0.01)
		>>> curve.admits(3, 3.0)
		True
		>>> curve.admits(3, 2.0)
		False
		"""
		return math.isfinite(self.last_val) and self.lower <= (value - self.last_val) / (step - self.last_step) <= self.upper

	def hold(self, step: int, value: float, tolerance: float) -> None:
		""" Keep a point back, narrowing the slopes a line may still leave the last written point on.

		The tolerance is read off the amplitude seen so far, which only ever grows.
		A span opened early is judged against a narrower band than its last points would allow, so it writes a spare row.
		"""
		margin: float = tolerance * (self.high - self.low)
		distance: int = step - self.last_step
		self.upper = min(self.upper, (value + margin - self.last_val) / distance)
		self.lower = max(self.lower, (value - margin - self.last_val) / distance)
		self.pending = (step, value)

	def anchor(self, step: int, value: float) -> None:
		""" Start the next line at a point that was just written, which is what stops the drawn one from drifting. """
		self.last_step, self.last_val = step, value
		self.upper, self.lower = math.inf, -math.inf
		self.pending = None


# Every feed moves the corner it holds and the slopes still open
@dataclass
class CurveCompressor:
	""" Thin a stream of metrics down to the corners of the line a viewer will draw through them.

	:py:meth:`feed` takes the points a step produced and hands back only those worth writing, keyed by the step
	each one belongs to. A point is usually held until a later one proves the line cannot reach it,
	so the step handed back is rarely the step just fed. A NaN or an infinite value, which no line reaches, is written at once.
	:py:meth:`flush` releases what is still held, and every curve then ends where the run did.
	:py:meth:`compress` does both for a single curve already complete.

	>>> compressor = CurveCompressor()
	>>> compressor.feed({"loss": 1.0}, 0)
	{0: {'loss': 1.0}}
	>>> compressor.feed({"loss": 0.5}, 1)
	{}
	>>> compressor.feed({"loss": 0.0}, 2)
	{}
	>>> compressor.feed({"loss": 1.0}, 3)
	{2: {'loss': 0.0}}
	>>> compressor.flush()
	{3: {'loss': 1.0}}
	"""
	tolerance: float = METRIC_TOLERANCE
	""" Fraction of a curve's amplitude the drawn line may sit away from it, ``0.0`` writing every bend. """
	curves: dict[str, MetricCurve] = field(default_factory=dict[str, MetricCurve])
	""" What each key has written so far, and the span of points it is holding back. """

	@staticmethod
	def compress(points: Mapping[int, float], tolerance: float = METRIC_TOLERANCE) -> dict[int, float]:
		""" Thin a whole curve at once, keeping only the steps the line drawn through it needs.

		Args:
			points:    Value at each step, in increasing step order. A plain list of values goes in as ``dict(enumerate(values))``.
			tolerance: Fraction of the curve's amplitude the drawn line may sit away from it.

		>>> CurveCompressor.compress({0: 1.0, 1: 0.5, 2: 0.0, 3: 1.0})
		{0: 1.0, 2: 0.0, 3: 1.0}
		>>> CurveCompressor.compress(dict(enumerate([0.0, 1.0, 2.0, 3.0, 4.0])))
		{0: 0.0, 4: 4.0}
		>>> CurveCompressor.compress(dict(enumerate([math.inf, 1.0, 2.0, 3.0, math.nan, 4.0, 5.0, 6.0])))
		{0: inf, 1: 1.0, 3: 3.0, 4: nan, 5: 4.0, 7: 6.0}
		"""
		compressor = CurveCompressor(tolerance)
		kept: dict[int, float] = {}
		for step, value in points.items():
			kept.update({kept_step: metrics[""] for kept_step, metrics in compressor.feed({"": value}, step).items()})
		kept.update({kept_step: metrics[""] for kept_step, metrics in compressor.flush().items()})
		return kept

	def feed(self, metrics: Mapping[str, float], step: int = 0) -> dict[int, dict[str, float]]:
		""" Take one step's metrics and hand back what is now worth writing, grouped by the step it belongs to.

		Args:
			metrics: Values this step produced, one per key.
			step:    Step they were measured at, which has to grow for a key to ever write a second point.

		>>> compressor = CurveCompressor()
		>>> compressor.feed({"a": 1.0, "b": 2.0})
		{0: {'a': 1.0, 'b': 2.0}}
		>>> compressor.feed({"a": 1.0}, 0)
		{}
		"""
		batched: defaultdict[int, dict[str, float]] = defaultdict(dict)
		for key, value in metrics.items():
			# A key writes its first point straight away, which is what gives the next ones a line to leave from
			curve: MetricCurve | None = self.curves.get(key)
			if curve is None:
				curve = self.curves[key] = MetricCurve(last_step=step, last_val=value, low=math.inf, high=-math.inf)
				batched[step][key] = value

			finite: bool = math.isfinite(value)
			if finite:
				curve.low, curve.high = min(curve.low, value), max(curve.high, value)
			if step <= curve.last_step:
				continue

			held: tuple[int, float] | None = curve.pending
			if held is not None and not (finite and curve.admits(step, value)):
				batched[held[0]][key] = held[1]
				curve.anchor(held[0], held[1])
			if finite:
				curve.hold(step, value, self.tolerance)
			else:
				batched[step][key] = value
				curve.anchor(step, value)
		return dict(batched)

	def flush(self) -> dict[int, dict[str, float]]:
		""" Release the point every curve is holding, so each one ends where the run did.

		>>> CurveCompressor().flush()
		{}
		"""
		batched: defaultdict[int, dict[str, float]] = defaultdict(dict)
		for key, curve in self.curves.items():
			if curve.pending is not None:
				step, value = curve.pending
				batched[step][key] = value
				curve.anchor(step, value)
		return dict(batched)

