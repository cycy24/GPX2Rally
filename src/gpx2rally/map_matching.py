"""Matches a GPS track to the road network (hidden Markov model, Viterbi algorithm)."""

import heapq
import math
from collections import defaultdict

from .track import LocalPlane

RADIUS = 45.0  # m: candidate roads around a point
SIGMA = 10.0  # m: usual error of a phone's GPS
BETA = 15.0  # m: tolerated difference between the GPS distance and the distance by road
MAX_CANDIDATES = 7
MAX_HOLE = 150.0  # m without any road before the GPS track is kept
CELL = 60.0


class RoadNetwork:
    def __init__(self, ways: list[dict], plane: LocalPlane) -> None:
        self.xy, self.neighbours, self.segments, self.grid = {}, defaultdict(list), [], defaultdict(list)
        self.tags = {v["id"]: v["tags"] for v in ways}
        seen = set()
        for v in ways:
            for n, (lat, lon) in zip(v["noeuds"], v["points"]):
                self.xy[n] = plane.xy(lat, lon)
            for a, b in zip(v["noeuds"], v["noeuds"][1:]):
                d = math.dist(self.xy[a], self.xy[b])
                if d == 0 or (min(a, b), max(a, b)) in seen:
                    continue
                seen.add((min(a, b), max(a, b)))
                self.neighbours[a].append((b, d, v["id"]))
                self.neighbours[b].append((a, d, v["id"]))
                i = len(self.segments)
                self.segments.append((a, b, d, v["id"]))
                (x1, y1), (x2, y2) = self.xy[a], self.xy[b]
                for cx in range(math.floor(min(x1, x2) / CELL), math.floor(max(x1, x2) / CELL) + 1):
                    for cy in range(math.floor(min(y1, y2) / CELL), math.floor(max(y1, y2) / CELL) + 1):
                        self.grid[cx, cy].append(i)

    def candidates(self, p: tuple, heading: tuple[float, float] | None, radius: float = RADIUS) -> list[tuple]:
        """[(cost, segment, t, point)] around p; heading: direction of the track."""
        cx, cy, c = math.floor(p[0] / CELL), math.floor(p[1] / CELL), math.ceil(radius / CELL)
        around = range(-c, c + 1)
        nearby, result = {i for u in around for v in around for i in self.grid.get((cx + u, cy + v), ())}, []
        for i in nearby:
            a, b, d, _ = self.segments[i]
            (x1, y1), (x2, y2) = self.xy[a], self.xy[b]
            ux, uy = (x2 - x1) / d, (y2 - y1) / d
            t = min(max((p[0] - x1) * ux + (p[1] - y1) * uy, 0.0), d)
            q = (x1 + ux * t, y1 + uy * t)
            e = math.dist(p, q)
            if e <= radius:
                cost = e * e / (2 * SIGMA * SIGMA)
                if heading:
                    cost += 2 * (1 - abs(ux * heading[0] + uy * heading[1]))
                result.append((cost, i, t, q))
        return sorted(result)[:MAX_CANDIDATES]

    def distances(self, i: int, t: float, limit: float) -> dict:
        """Shortest paths from a point of a segment: {node: (distance, previous)}."""
        a, b, d, _ = self.segments[i]
        heap, seen = [(t, a, -1), (d - t, b, -1)], {}
        while heap:
            c, n, before = heapq.heappop(heap)
            if n in seen or c > limit:
                continue
            seen[n] = (c, None if before == -1 else before)
            for m, dm, _ in self.neighbours[n]:
                if m not in seen:
                    heapq.heappush(heap, (c + dm, m, n))
        return seen


def _link(network: RoadNetwork, seen: dict, start: tuple, finish: tuple) -> tuple | None:
    """(distance, last node crossed) from candidate start to candidate finish, or None."""
    _, i, t, _ = start
    _, j, u, _ = finish
    best = (abs(u - t), None) if i == j else None
    a, b, d, _ = network.segments[j]
    for n, remaining in ((a, u), (b, d - u)):
        if n in seen and (best is None or seen[n][0] + remaining < best[0]):
            best = (seen[n][0] + remaining, n)
    return best


def match_track(points: list[tuple], network: RoadNetwork) -> list[tuple]:
    """Sections [(first GPS index covered, last, [(x, y, way)])]; the way is the one followed AFTER the point."""
    headings = []
    for k in range(len(points)):
        a, b = points[max(k - 1, 0)], points[min(k + 1, len(points) - 1)]
        n = math.dist(a, b)
        headings.append(((b[0] - a[0]) / n, (b[1] - a[1]) / n) if n > 1 else None)
    sections, layers = [], []  # layer: (index, candidates, costs, parents)

    def close() -> None:
        if len(layers) >= 2:
            sections.append(_rebuild(layers, network))
        layers.clear()

    travelled = 0.0
    for k, p in enumerate(points):
        if k:
            travelled += math.dist(points[k - 1], p)
        candidates = network.candidates(p, headings[k])
        if not candidates:
            if travelled > MAX_HOLE:
                close()
            continue
        if layers:
            k0, before, costs, _ = layers[-1]
            new_costs, parents = [math.inf] * len(candidates), [None] * len(candidates)
            for h, c0 in enumerate(before):
                if costs[h] == math.inf:
                    continue
                seen = network.distances(c0[1], c0[2], 3 * travelled + 150)
                for g, c in enumerate(candidates):
                    link = _link(network, seen, c0, c)
                    if link:
                        total = costs[h] + abs(link[0] - travelled) / BETA + c[0]
                        if total < new_costs[g]:
                            path, n = [], link[1]
                            while n is not None:
                                path.append(n)
                                n = seen[n][1]
                            new_costs[g], parents[g] = total, (h, path[::-1])
            if min(new_costs) < math.inf:
                layers.append((k, candidates, new_costs, parents))
                travelled = 0.0
                continue
            if travelled <= MAX_HOLE:
                continue  # lone point on a road without a link: ignored
            close()
        layers.append((k, candidates, [c[0] for c in candidates], [None] * len(candidates)))
        travelled = 0.0
    close()
    return sections


def shortest_route(clicks: list[tuple], network: RoadNetwork) -> tuple:
    """Shortest path by road between clicked points: same form as a section of match_track."""
    steps = []
    for k, p in enumerate(clicks):
        c = network.candidates(p, None, 150.0)
        if not c:
            raise ValueError(f"aucune route à moins de 150 m du point {k + 1}")
        steps.append(c[0])
    parents = [None]
    for k, (a, b) in enumerate(zip(steps, steps[1:])):
        seen = network.distances(a[1], a[2], 6 * math.dist(a[3], b[3]) + 3000)
        link = _link(network, seen, a, b)
        if not link:
            raise ValueError(
                f"pas de route trouvée entre les points {k + 1} et {k + 2} : ajoutez un point entre les deux"
            )
        path, n = [], link[1]
        while n is not None:
            path.append(n)
            n = seen[n][1]
        parents.append([(0, path[::-1])])
    return _rebuild([(k, [c], [0.0], q) for k, (c, q) in enumerate(zip(steps, parents))], network)


def _rebuild(layers: list[tuple], network: RoadNetwork) -> tuple:
    g = min(range(len(layers[-1][2])), key=layers[-1][2].__getitem__)
    end, nodes = layers[-1][1][g], []
    for _, _, _, parents in reversed(layers[1:]):
        h, path = parents[g]
        nodes[:0] = path
        g = h
    begin = layers[0][1][g]
    # repeated nodes and short there-and-backs (U-turns under 60 m, caused by noise)
    stack = []
    for n in nodes:
        if stack and stack[-1] == n:
            continue
        stack.append(n)
        while (
            len(stack) >= 3 and stack[-1] == stack[-3] and math.dist(network.xy[stack[-1]], network.xy[stack[-2]]) < 60
        ):
            del stack[-2:]
    ways = []
    for a, b in zip(stack, stack[1:]):
        ways.append(next((v for m, _, v in network.neighbours[a] if m == b), None))
    ways.append(network.segments[end[1]][3])
    pts = [(*begin[3], network.segments[begin[1]][3])]
    pts += [(*network.xy[n], v) for n, v in zip(stack, ways)]
    pts.append((*end[3], ways[-1]))
    return layers[0][0], layers[-1][0], pts
