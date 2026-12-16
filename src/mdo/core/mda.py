"""Multidisciplinary analysis: fixed-point solvers on the coupling variables.

Only the cycles of the coupling graph are iterated. The disciplines are grouped into blocks
(strongly connected components of the graph "an output of d is an input of e"); the blocks run
in a topological order, the smallest given index first when several are ready. A block of one
discipline is evaluated once; a block of two or more is solved by the MDA's iteration on its
internal couplings (contract 2.2 §Multidisciplinary analysis and the MDA semantics of step #9).
"""

from __future__ import annotations

import abc
import heapq
import itertools
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

import numpy

from mdo.core.discipline import Discipline
from mdo.core.errors import (
    DisciplineEvaluationError,
    MDANotConverged,
    ProblemDefinitionError,
    UnitMismatchError,
)
from mdo.core.problem import Problem
from mdo.core.variables import Value, _coerce

_Evaluate = Callable[[Discipline, Mapping[str, Value]], dict[str, Value]]
_Step = Callable[[], tuple[dict[str, Value], dict[str, Value]]]

FD_PARTIALS_REL_STEP: float = 1e-7
"""Forward finite-difference step of the partials a discipline does not give:
``h = FD_PARTIALS_REL_STEP * max(|u_i|, ref)``."""


@dataclass(frozen=True)
class MDAResult:
    """State of a multidisciplinary analysis.

    Parameters
    ----------
    values : dict[str, Value]
        Design variables, parameters and every discipline output from the last call of its
        discipline.
    converged : bool
        ``False`` only inside :class:`~mdo.core.errors.MDANotConverged`.
    iterations : int
        Iterations summed over the iterated blocks (``0`` without cycles).
    residual_history : tuple[float, ...]
        Residual of every iteration, blocks concatenated in block order.
    n_evaluations : dict[str, int]
        Evaluations per discipline name during this solve.
    """

    values: dict[str, Value]
    converged: bool
    iterations: int
    residual_history: tuple[float, ...]
    n_evaluations: dict[str, int]


class MDA(abc.ABC):
    """Base class of the MDA solvers.

    Parameters
    ----------
    problem : Problem
        The problem whose disciplines are solved.
    tol : float
        Convergence tolerance on the relative residual (> 0).
    max_iter : int
        Iteration limit per iterated block (>= 1).

    Raises
    ------
    ValueError
        If ``tol <= 0`` or ``max_iter < 1``.
    """

    def __init__(self, problem: Problem, tol: float = 1e-8, max_iter: int = 100) -> None:
        if not tol > 0:
            raise ValueError(f"{type(self).__name__}: tol must be > 0, got {tol}")
        if max_iter < 1:
            raise ValueError(f"{type(self).__name__}: max_iter must be >= 1, got {max_iter}")
        self.problem = problem
        self.tol = tol
        self.max_iter = max_iter
        self._blocks = _blocks(problem)

    def solve(self, x: Mapping[str, Value], guess: Mapping[str, Value] | None = None) -> MDAResult:
        """Solve the coupled system at the design ``x``.

        Parameters
        ----------
        x : Mapping[str, Value]
            Exactly the design-variable names, unscaled.
        guess : Mapping[str, Value] or None
            Initial values of couplings; default ``ref`` times ones of the variable's shape.

        Returns
        -------
        MDAResult
            The converged state.

        Raises
        ------
        ProblemDefinitionError
            If ``x`` misses or adds a name, or a ``guess`` key is not a coupling.
        UnitMismatchError
            If a value of ``x`` or ``guess`` has the wrong shape.
        MDANotConverged
            If a block does not converge within ``max_iter`` iterations.
        """
        problem = self.problem
        values: dict[str, Value] = dict(problem.parameters)
        dv_names = [dv.name for dv in problem.design_variables]
        for name in dv_names:
            if name not in x:
                raise ProblemDefinitionError(f"design variable {name!r} is missing from x")
        for name in x:
            if name not in dv_names:
                raise ProblemDefinitionError(f"{name!r} in x is not a design variable")
            values[name] = self._convert(name, x[name])
        guess = dict(guess or {})
        for name in guess:
            if name not in problem.couplings:
                raise ProblemDefinitionError(f"guess {name!r} is not a coupling")

        counts = {discipline.name: 0 for discipline in problem.disciplines}

        def evaluate(discipline: Discipline, state: Mapping[str, Value]) -> dict[str, Value]:
            counts[discipline.name] += 1
            return discipline.evaluate(state)

        iterations = 0
        history: list[float] = []
        for block in self._blocks:
            if len(block) == 1:
                values.update(evaluate(block[0], values))
                continue
            internal = _internal_couplings(block)
            for name in internal:
                if name in guess:
                    values[name] = self._convert(name, guess[name])
                else:
                    variable = problem.variables[name]
                    values[name] = _coerce(
                        variable.ref * numpy.ones(variable.shape), variable.shape
                    )
            block_names = [discipline.name for discipline in block]
            try:
                step = self._start_block(block, internal, values, evaluate)
                for _ in range(self.max_iter):
                    old, new = step()
                    residuals = {
                        name: self._residual(name, old[name], new[name]) for name in internal
                    }
                    residual = max(residuals.values())
                    history.append(residual)
                    iterations += 1
                    if residual <= self.tol:
                        break
                else:
                    result = MDAResult(
                        dict(values), False, iterations, tuple(history), dict(counts)
                    )
                    worst = max(residuals, key=residuals.__getitem__)
                    raise MDANotConverged(
                        f"{type(self).__name__} did not converge on block {block_names} "
                        f"after {self.max_iter} iterations: residual {residual:.3e} > "
                        f"tol {self.tol:.1e}, largest on coupling {worst!r}",
                        result,
                    )
            except _SingularMatrixError as error:
                result = MDAResult(dict(values), False, iterations, tuple(history), dict(counts))
                raise MDANotConverged(
                    f"{type(self).__name__} stopped on block {block_names} at iteration "
                    f"{iterations + 1}: singular Jacobian ({error})",
                    result,
                ) from error
        return MDAResult(values, True, iterations, tuple(history), counts)

    @abc.abstractmethod
    def _start_block(
        self,
        block: Sequence[Discipline],
        internal: Sequence[str],
        values: dict[str, Value],
        evaluate: _Evaluate,
    ) -> _Step:
        """Prepare an iterated block and return its iteration.

        ``values`` holds the initial internal couplings. Each call of the returned function runs
        one iteration, keeps ``values`` holding every output from the last call of its
        discipline, and returns the internal couplings before and after the iteration (the
        residual is taken between them).
        """

    def _convert(self, name: str, value: object) -> Value:
        """Convert a value of ``x`` or ``guess`` to the variable's value type."""
        variable = self.problem.variables[name]
        try:
            return _coerce(value, variable.shape)
        except (TypeError, ValueError) as error:
            raise UnitMismatchError(f"value of {name!r}: {error}") from error

    def _residual(self, name: str, old: Value, new: Value) -> float:
        """``max_i |new_i - old_i| / max(|old_i|, ref)`` over the elements of one coupling."""
        ref = self.problem.variables[name].ref
        old_array = numpy.asarray(old)
        scale = numpy.maximum(numpy.abs(old_array), ref)
        return float(numpy.max(numpy.abs(numpy.asarray(new) - old_array) / scale, initial=0.0))


class GaussSeidel(MDA):
    """Nonlinear Gauss-Seidel: block disciplines in order, each with the newest values.

    Martins and Ning, *Engineering Design Optimization* (2021), §13.2.5, Alg. 13.2 without its
    Aitken acceleration step.
    """

    def _start_block(
        self,
        block: Sequence[Discipline],
        internal: Sequence[str],
        values: dict[str, Value],
        evaluate: _Evaluate,
    ) -> _Step:
        """Return the fixed-point iteration of the block."""
        return _fixed_point(self._iterate, block, internal, values, evaluate)

    def _iterate(
        self, block: Sequence[Discipline], values: dict[str, Value], evaluate: _Evaluate
    ) -> None:
        """Evaluate each block discipline in order and write its outputs at once."""
        for discipline in block:
            values.update(evaluate(discipline, values))


class Jacobi(MDA):
    """Nonlinear Jacobi: every block discipline with the values from the start of the iteration.

    The new outputs are written only after all block disciplines have run.
    Martins and Ning, *Engineering Design Optimization* (2021), §13.2.5, Alg. 13.1.
    """

    def _start_block(
        self,
        block: Sequence[Discipline],
        internal: Sequence[str],
        values: dict[str, Value],
        evaluate: _Evaluate,
    ) -> _Step:
        """Return the fixed-point iteration of the block."""
        return _fixed_point(self._iterate, block, internal, values, evaluate)

    def _iterate(
        self, block: Sequence[Discipline], values: dict[str, Value], evaluate: _Evaluate
    ) -> None:
        """Evaluate every block discipline on a snapshot, then write all outputs."""
        snapshot = dict(values)
        updates: dict[str, Value] = {}
        for discipline in block:
            updates.update(evaluate(discipline, snapshot))
        values.update(updates)


class Newton(MDA):
    """Newton's method on the residual ``r(y) = y - F(y)`` of the block's internal couplings.

    Iteration k evaluates ``F(y_k)`` and ``J(y_k) = I - dF/dy`` (analytic partials, forward
    finite differences when a discipline gives none), solves ``J s = -r(y_k)`` and sets
    ``y_{k+1} = y_k + s``; the residual is taken between ``y_k`` and ``y_{k+1}``. No line search.
    ``values`` holds the outputs evaluated at the last ``y_k``.
    Newton's method on the coupled residuals: Martins and Ning, *Engineering Design
    Optimization* (2021), §13.2.5 "Solving Coupled Numerical Models", subsection "Newton's
    Method" (Algs. 13.3-13.4 are its hierarchical forms; this is the flat reduced-space case).
    """

    def _start_block(
        self,
        block: Sequence[Discipline],
        internal: Sequence[str],
        values: dict[str, Value],
        evaluate: _Evaluate,
    ) -> _Step:
        """Return the Newton iteration of the block."""
        layout = _Layout(self.problem, internal)
        y = layout.pack(values)

        def step() -> tuple[dict[str, Value], dict[str, Value]]:
            nonlocal y
            outputs, jacobian = _evaluate_block(block, layout, y, values, evaluate, partials=True)
            residual = y - layout.pack(outputs)
            new = y + _solve(jacobian, -residual)
            old_values, new_values = layout.unpack(y), layout.unpack(new)
            y = new
            return old_values, new_values

        return step


class Broyden(MDA):
    """Broyden's "good" quasi-Newton method on ``r(y) = y - F(y)``.

    Before iterating, ``F(y_0)`` and ``B_0 = J(y_0)`` (the Newton Jacobian at the guess) are
    evaluated. Iteration k solves ``B_k s = -r(y_k)``, sets ``y_{k+1} = y_k + s`` and evaluates
    ``F(y_{k+1})``; the residual is taken between ``y_k`` and ``y_{k+1}``. Only if the iteration
    has not converged, the next one first updates
    ``B_{k+1} = B_k + ((Δr - B_k s) s^T) / (s^T s)`` with ``Δr = r(y_{k+1}) - r(y_k)`` (so a
    converging step ``s = 0`` never divides by zero). No line search.
    Broyden (1965), "A class of methods for solving nonlinear simultaneous equations",
    *Mathematics of Computation* 19(92), 577-593 ("good" update); Martins and Ning,
    *Engineering Design Optimization* (2021), §13.2.5 and its derivation in Appendix C.1.
    """

    def _start_block(
        self,
        block: Sequence[Discipline],
        internal: Sequence[str],
        values: dict[str, Value],
        evaluate: _Evaluate,
    ) -> _Step:
        """Evaluate ``F(y_0)`` and ``B_0``, then return the Broyden iteration of the block."""
        layout = _Layout(self.problem, internal)
        y = layout.pack(values)
        outputs, matrix = _evaluate_block(block, layout, y, values, evaluate, partials=True)
        residual = y - layout.pack(outputs)
        pending: tuple[numpy.ndarray, numpy.ndarray] | None = None

        def step() -> tuple[dict[str, Value], dict[str, Value]]:
            nonlocal y, residual, matrix, pending
            if pending is not None:
                s, change = pending
                matrix = matrix + numpy.outer(change - matrix @ s, s) / (s @ s)
            s = _solve(matrix, -residual)
            new = y + s
            outputs, _ = _evaluate_block(block, layout, new, values, evaluate, partials=False)
            new_residual = new - layout.pack(outputs)
            pending = (s, new_residual - residual)
            old_values, new_values = layout.unpack(y), layout.unpack(new)
            y, residual = new, new_residual
            return old_values, new_values

        return step


def _fixed_point(
    iterate: Callable[[Sequence[Discipline], dict[str, Value], _Evaluate], None],
    block: Sequence[Discipline],
    internal: Sequence[str],
    values: dict[str, Value],
    evaluate: _Evaluate,
) -> _Step:
    """Wrap a fixed-point sweep ``iterate`` (updates ``values`` in place) as a block step."""

    def step() -> tuple[dict[str, Value], dict[str, Value]]:
        old = {name: values[name] for name in internal}
        iterate(block, values, evaluate)
        return old, {name: values[name] for name in internal}

    return step


class _SingularMatrixError(Exception):
    """The Newton or Broyden matrix of an iterated block is singular."""


def _solve(matrix: numpy.ndarray, rhs: numpy.ndarray) -> numpy.ndarray:
    """Solve ``matrix @ s = rhs``; a singular matrix raises :class:`_SingularMatrixError`."""
    try:
        return numpy.linalg.solve(matrix, rhs)
    except numpy.linalg.LinAlgError as error:
        raise _SingularMatrixError(str(error)) from error


class _Layout:
    """Flattening of a block's internal couplings into one vector.

    Couplings in ``Problem.couplings`` order, arrays in C order.
    """

    def __init__(self, problem: Problem, internal: Sequence[str]) -> None:
        self.names = [name for name in problem.couplings if name in set(internal)]
        self.shapes = {name: problem.variables[name].shape for name in self.names}
        self.refs = {name: problem.variables[name].ref for name in self.names}
        self.slices: dict[str, slice] = {}
        start = 0
        for name in self.names:
            size = int(numpy.prod(self.shapes[name], dtype=int))
            self.slices[name] = slice(start, start + size)
            start += size
        self.size = start

    def pack(self, values: Mapping[str, Value]) -> numpy.ndarray:
        """Return the vector of the internal couplings in ``values``."""
        y = numpy.empty(self.size)
        for name in self.names:
            y[self.slices[name]] = numpy.ravel(values[name])
        return y

    def unpack(self, y: numpy.ndarray) -> dict[str, Value]:
        """Return the internal couplings of the vector ``y`` as values."""
        return {
            name: _coerce(y[self.slices[name]].reshape(self.shapes[name]), self.shapes[name])
            for name in self.names
        }


def _evaluate_block(
    block: Sequence[Discipline],
    layout: _Layout,
    y: numpy.ndarray,
    values: dict[str, Value],
    evaluate: _Evaluate,
    *,
    partials: bool,
) -> tuple[dict[str, Value], numpy.ndarray | None]:
    """Evaluate ``F(y)`` Jacobi-style and, if asked, ``J(y) = I - dF/dy``.

    Every block discipline runs once on the state with the internal couplings at ``y``; its
    outputs are written to ``values``. Returns the outputs of the block and the Jacobian (or
    ``None``).
    """
    state = dict(values)
    state.update(layout.unpack(y))
    outputs: dict[str, Value] = {}
    derivatives: dict[tuple[str, str], numpy.ndarray] = {}
    for discipline in block:
        result = evaluate(discipline, state)
        outputs.update(result)
        if partials:
            derivatives.update(_partials(discipline, state, result, layout, evaluate))
    values.update(outputs)
    if not partials:
        return outputs, None
    jacobian = numpy.eye(layout.size)
    for (output, variable), block_derivative in derivatives.items():
        jacobian[layout.slices[output], layout.slices[variable]] -= block_derivative
    return outputs, jacobian


def _partials(
    discipline: Discipline,
    state: Mapping[str, Value],
    outputs: Mapping[str, Value],
    layout: _Layout,
    evaluate: _Evaluate,
) -> dict[tuple[str, str], numpy.ndarray]:
    """Return the partials of internal-coupling outputs wrt internal-coupling inputs.

    ``compute_partials`` when it returns a mapping (shapes checked; missing pairs zero), forward
    finite differences through ``evaluate`` otherwise, step
    ``FD_PARTIALS_REL_STEP * max(|u_i|, ref)``.

    Raises
    ------
    DisciplineEvaluationError
        If a returned key is not a declared ``(output, input)`` pair or an array has the wrong
        shape or is not finite.
    """
    sizes = {
        variable.name: int(numpy.prod(variable.shape, dtype=int))
        for variable in (*discipline.inputs, *discipline.outputs)
    }
    output_names = [v.name for v in discipline.outputs if v.name in layout.slices]
    input_names = [v.name for v in discipline.inputs if v.name in layout.slices]
    local = {variable.name: state[variable.name] for variable in discipline.inputs}
    given = discipline.compute_partials(local)
    if given is not None:
        declared_outputs = {v.name for v in discipline.outputs}
        declared_inputs = {v.name for v in discipline.inputs}
        checked: dict[tuple[str, str], numpy.ndarray] = {}
        for key, array in given.items():
            output, variable = key
            if output not in declared_outputs or variable not in declared_inputs:
                raise DisciplineEvaluationError(
                    discipline.name, f"partial {key} is not a declared (output, input) pair"
                )
            expected = (sizes[output], sizes[variable])
            matrix = numpy.asarray(array, dtype=float)
            if matrix.shape != expected:
                raise DisciplineEvaluationError(
                    discipline.name, f"partial {key} has shape {matrix.shape}, expected {expected}"
                )
            if not numpy.all(numpy.isfinite(matrix)):
                raise DisciplineEvaluationError(discipline.name, f"partial {key} is not finite")
            checked[key] = matrix
        return {
            (output, variable): checked[(output, variable)]
            for output in output_names
            for variable in input_names
            if (output, variable) in checked
        }
    derivatives = {
        (output, variable): numpy.zeros((sizes[output], sizes[variable]))
        for output in output_names
        for variable in input_names
    }
    for variable in input_names:
        base = numpy.asarray(state[variable], dtype=float)
        ref = layout.refs[variable]
        shape = layout.shapes[variable]
        for i in range(sizes[variable]):
            perturbed = base.copy().reshape(-1)
            step = FD_PARTIALS_REL_STEP * max(abs(perturbed[i]), ref)
            perturbed[i] += step
            # The step actually taken after rounding u_i + h (exact in floating point).
            actual = perturbed[i] - base.reshape(-1)[i]
            moved = dict(state)
            moved[variable] = _coerce(perturbed.reshape(shape), shape)
            result = evaluate(discipline, moved)
            for output in output_names:
                difference = numpy.ravel(result[output]) - numpy.ravel(outputs[output])
                derivatives[(output, variable)][:, i] = difference / actual
    return derivatives


N2_EXHAUSTIVE_MAX: int = 8
"""``n2_report`` searches all permutations up to this many disciplines (8! = 40,320 orders)."""


@dataclass(frozen=True)
class N2Report:
    """Feedback count of the N2 (design structure) matrix, given order and reordered.

    Parameters
    ----------
    order : tuple[str, ...]
        Discipline names in the given order.
    feedbacks : int
        Couplings whose producer runs after at least one of its consumers, given order.
    reordered : tuple[str, ...]
        An order with fewer or equal feedbacks.
    feedbacks_reordered : int
        Feedbacks of ``reordered``.
    """

    order: tuple[str, ...]
    feedbacks: int
    reordered: tuple[str, ...]
    feedbacks_reordered: int


def n2_report(problem: Problem) -> N2Report:
    """Count the feedback couplings of the given order and of a reordering.

    A feedback is a coupling name whose producer comes after at least one of its consumers.
    Up to :data:`N2_EXHAUSTIVE_MAX` disciplines, ``reordered`` is the permutation with the fewest
    feedbacks, ties broken by the first in ``itertools.permutations`` of the given order (an
    optimal given order is returned unchanged). Above it, ``reordered`` is the block order of the
    MDA with each block's disciplines in the given order. The report never changes the MDA order.

    Parameters
    ----------
    problem : Problem
        The problem whose discipline order is analysed.

    Returns
    -------
    N2Report
        Given and reordered orders with their feedback counts.
    """
    disciplines = problem.disciplines
    names = tuple(discipline.name for discipline in disciplines)
    links = _coupling_links(disciplines)
    given = tuple(range(len(disciplines)))
    feedbacks = _feedbacks(given, links)
    if len(disciplines) <= N2_EXHAUSTIVE_MAX:
        best, best_feedbacks = given, feedbacks
        for permutation in itertools.permutations(given):
            if best_feedbacks == 0:
                break
            count = _feedbacks(permutation, links)
            if count < best_feedbacks:
                best, best_feedbacks = permutation, count
    else:
        best = tuple(index for block in _block_order(disciplines) for index in block)
        best_feedbacks = _feedbacks(best, links)
    return N2Report(names, feedbacks, tuple(names[i] for i in best), best_feedbacks)


def _coupling_links(disciplines: Sequence[Discipline]) -> list[tuple[int, list[int]]]:
    """Return ``(producer index, consumer indices)`` for every coupling name."""
    consumers: dict[str, list[int]] = {}
    for index, discipline in enumerate(disciplines):
        for variable in discipline.inputs:
            consumers.setdefault(variable.name, []).append(index)
    return [
        (index, consumers[variable.name])
        for index, discipline in enumerate(disciplines)
        for variable in discipline.outputs
        if variable.name in consumers
    ]


def _feedbacks(order: Sequence[int], links: list[tuple[int, list[int]]]) -> int:
    """Count the couplings whose producer comes after at least one consumer in ``order``."""
    position = [0] * len(order)
    for place, index in enumerate(order):
        position[index] = place
    return sum(
        1
        for producer, consumers in links
        if any(position[producer] > position[consumer] for consumer in consumers)
    )


def _graph(disciplines: Sequence[Discipline]) -> list[list[int]]:
    """Successors of each discipline: d -> e when an output of d is an input of e."""
    consumers: dict[str, list[int]] = {}
    for index, discipline in enumerate(disciplines):
        for variable in discipline.inputs:
            consumers.setdefault(variable.name, []).append(index)
    successors: list[list[int]] = []
    for discipline in disciplines:
        targets = {
            target for variable in discipline.outputs for target in consumers.get(variable.name, [])
        }
        successors.append(sorted(targets))
    return successors


def _components(successors: list[list[int]]) -> list[list[int]]:
    """Strongly connected components (Tarjan 1972, iterative), each sorted by index."""
    n = len(successors)
    index_of = [-1] * n
    low = [0] * n
    on_stack = [False] * n
    stack: list[int] = []
    components: list[list[int]] = []
    counter = 0
    for root in range(n):
        if index_of[root] != -1:
            continue
        work = [(root, 0)]
        while work:
            node, child = work.pop()
            if child == 0:
                index_of[node] = low[node] = counter
                counter += 1
                stack.append(node)
                on_stack[node] = True
            if child < len(successors[node]):
                work.append((node, child + 1))
                target = successors[node][child]
                if index_of[target] == -1:
                    work.append((target, 0))
                elif on_stack[target]:
                    low[node] = min(low[node], index_of[target])
                continue
            if low[node] == index_of[node]:
                component = []
                while True:
                    member = stack.pop()
                    on_stack[member] = False
                    component.append(member)
                    if member == node:
                        break
                components.append(sorted(component))
            if work:
                parent = work[-1][0]
                low[parent] = min(low[parent], low[node])
    return components


def _block_order(disciplines: Sequence[Discipline]) -> list[list[int]]:
    """Blocks (SCCs) in topological order, the smallest given index first among ready ones."""
    successors = _graph(disciplines)
    components = _components(successors)
    block_of = {member: b for b, component in enumerate(components) for member in component}
    block_successors: list[set[int]] = [set() for _ in components]
    indegree = [0] * len(components)
    for node, targets in enumerate(successors):
        for target in targets:
            source_block, target_block = block_of[node], block_of[target]
            if source_block != target_block and target_block not in block_successors[source_block]:
                block_successors[source_block].add(target_block)
                indegree[target_block] += 1
    ready = [(components[b][0], b) for b in range(len(components)) if indegree[b] == 0]
    heapq.heapify(ready)
    order: list[list[int]] = []
    while ready:
        _, b = heapq.heappop(ready)
        order.append(components[b])
        for target_block in block_successors[b]:
            indegree[target_block] -= 1
            if indegree[target_block] == 0:
                heapq.heappush(ready, (components[target_block][0], target_block))
    return order


def _blocks(problem: Problem) -> list[list[Discipline]]:
    """Group the problem's disciplines into blocks, in execution order."""
    return [[problem.disciplines[i] for i in block] for block in _block_order(problem.disciplines)]


def _internal_couplings(block: Sequence[Discipline]) -> list[str]:
    """Return the outputs of block disciplines that are inputs of block disciplines, in order."""
    inputs = {variable.name for discipline in block for variable in discipline.inputs}
    return [
        variable.name
        for discipline in block
        for variable in discipline.outputs
        if variable.name in inputs
    ]
