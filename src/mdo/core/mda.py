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
from mdo.core.errors import MDANotConverged, ProblemDefinitionError, UnitMismatchError
from mdo.core.problem import Problem
from mdo.core.variables import Value, _coerce

_Evaluate = Callable[[Discipline, Mapping[str, Value]], dict[str, Value]]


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
            for _ in range(self.max_iter):
                old = {name: values[name] for name in internal}
                self._iterate(block, values, evaluate)
                residuals = {
                    name: self._residual(name, old[name], values[name]) for name in internal
                }
                residual = max(residuals.values())
                history.append(residual)
                iterations += 1
                if residual <= self.tol:
                    break
            else:
                result = MDAResult(dict(values), False, iterations, tuple(history), dict(counts))
                worst = max(residuals, key=residuals.__getitem__)
                raise MDANotConverged(
                    f"{type(self).__name__} did not converge on block "
                    f"{[discipline.name for discipline in block]} "
                    f"after {self.max_iter} iterations: "
                    f"residual {residual:.3e} > tol {self.tol:.1e}, largest on coupling {worst!r}",
                    result,
                )
        return MDAResult(values, True, iterations, tuple(history), counts)

    @abc.abstractmethod
    def _iterate(
        self, block: Sequence[Discipline], values: dict[str, Value], evaluate: _Evaluate
    ) -> None:
        """Run one iteration of the block, updating ``values`` in place."""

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

    Martins and Ning, *Engineering Design Optimization* (2021), Alg. 13.2.
    """

    def _iterate(
        self, block: Sequence[Discipline], values: dict[str, Value], evaluate: _Evaluate
    ) -> None:
        """Evaluate each block discipline in order and write its outputs at once."""
        for discipline in block:
            values.update(evaluate(discipline, values))


class Jacobi(MDA):
    """Nonlinear Jacobi: every block discipline with the values from the start of the iteration.

    The new outputs are written only after all block disciplines have run.
    Martins and Ning, *Engineering Design Optimization* (2021), Alg. 13.1.
    """

    def _iterate(
        self, block: Sequence[Discipline], values: dict[str, Value], evaluate: _Evaluate
    ) -> None:
        """Evaluate every block discipline on a snapshot, then write all outputs."""
        snapshot = dict(values)
        updates: dict[str, Value] = {}
        for discipline in block:
            updates.update(evaluate(discipline, snapshot))
        values.update(updates)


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
