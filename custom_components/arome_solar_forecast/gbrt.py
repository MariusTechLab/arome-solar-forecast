"""Small histogram gradient boosting regressor (squared error), numpy only.

Same idea as scikit-learn's HistGradientBoostingRegressor: features binned
into at most max_bins quantile bins, trees grown leaf-wise up to max_leaf_nodes,
L2-regularised leaf values. Each split learns on which side missing values
go (the side that reduces the error most). The model
serialises to plain lists so it can be kept in a Home Assistant Store.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np



@dataclass
class Tree:
    feature: list[int] = field(default_factory=list)
    threshold: list[float] = field(default_factory=list)
    left: list[int] = field(default_factory=list)
    right: list[int] = field(default_factory=list)
    value: list[float] = field(default_factory=list)
    missing_left: list[bool] = field(default_factory=list)

    def add(self, value: float) -> int:
        self.feature.append(-1)
        self.threshold.append(0.0)
        self.left.append(-1)
        self.right.append(-1)
        self.value.append(value)
        self.missing_left.append(False)
        return len(self.value) - 1

    def predict(self, x: np.ndarray) -> np.ndarray:
        feat, thr = np.array(self.feature), np.array(self.threshold)
        left, right, val = np.array(self.left), np.array(self.right), np.array(self.value)
        miss = np.array(self.missing_left, dtype=bool)
        node = np.zeros(len(x), dtype=int)
        rows = np.arange(len(x))
        while True:
            active = feat[node] >= 0
            if not active.any():
                return val[node]
            n, r = node[active], rows[active]
            v = x[r, feat[n]]
            go_left = (v <= thr[n]) | (np.isnan(v) & miss[n])
            node[active] = np.where(go_left, left[n], right[n])


@dataclass
class GradientBoosting:
    max_iter: int = 300
    learning_rate: float = 0.05
    max_leaf_nodes: int = 15
    min_samples_leaf: int = 20
    l2_regularization: float = 1.0
    max_bins: int = 255  # including one bin for missing values
    baseline: float = 0.0
    trees: list[Tree] = field(default_factory=list)

    def _bin(self, x: np.ndarray) -> tuple[np.ndarray, list[np.ndarray]]:
        nb = self.max_bins
        edges, bins = [], np.empty(x.shape, dtype=np.int32)
        for j in range(x.shape[1]):
            col = x[:, j]
            ok = col[~np.isnan(col)]
            uniq = np.unique(ok)
            if len(uniq) <= nb - 1:
                e = (uniq[:-1] + uniq[1:]) / 2
            else:
                q = np.quantile(ok, np.linspace(0, 1, nb)[1:-1])
                e = np.unique(q)
            edges.append(e)
            b = np.searchsorted(e, col, side="left")
            b[np.isnan(col)] = nb - 1
            bins[:, j] = b
        return bins, edges

    def fit(self, x: np.ndarray, y: np.ndarray) -> GradientBoosting:
        x, y = np.asarray(x, dtype=float), np.asarray(y, dtype=float)
        n, nf = x.shape
        nb = self.max_bins
        bins, edges = self._bin(x)
        offset = (bins + np.arange(nf) * nb).astype(np.int64)
        self.baseline = float(y.mean())
        self.trees = []
        pred = np.full(n, self.baseline)
        lam, msl = self.l2_regularization, self.min_samples_leaf

        def hist(idx: np.ndarray, resid: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
            o = offset[idx].ravel()
            g = np.bincount(o, weights=np.repeat(resid[idx], nf), minlength=nf * nb).reshape(nf, nb)
            c = np.bincount(o, minlength=nf * nb).reshape(nf, nb)
            return g, c

        def best_split(g: np.ndarray, c: np.ndarray):
            # Last bin = missing values; try them on each side of every threshold.
            gl, cl = np.cumsum(g[:, :-1], axis=1), np.cumsum(c[:, :-1], axis=1)
            gn, cn = g[:, -1:], c[:, -1:]
            gt, ct = g.sum(axis=1, keepdims=True), c.sum(axis=1, keepdims=True)
            best = None
            for miss_left in (False, True):
                gL, cL = (gl + gn, cl + cn) if miss_left else (gl, cl)
                gR, cR = gt - gL, ct - cL
                gain = gL ** 2 / (cL + lam) + gR ** 2 / (cR + lam) - gt ** 2 / (ct + lam)
                gain[(cL < msl) | (cR < msl)] = -np.inf
                j, b = np.unravel_index(np.argmax(gain), gain.shape)
                if np.isfinite(gain[j, b]) and gain[j, b] > 1e-12 and (best is None or gain[j, b] > best[0]):
                    best = (float(gain[j, b]), int(j), int(b), miss_left)
            return best

        for _ in range(self.max_iter):
            resid = y - pred
            tree = Tree()
            root = tree.add(0.0)
            leaves = {root: np.arange(n)}
            hists = {root: hist(leaves[root], resid)}
            cand = {root: best_split(*hists[root])}
            while len(leaves) < self.max_leaf_nodes:
                ok = {k: v for k, v in cand.items() if v is not None}
                if not ok:
                    break
                node = max(ok, key=lambda k: ok[k][0])
                _, j, b, miss_left = ok[node]
                idx = leaves.pop(node)
                parent = hists.pop(node)
                cand.pop(node)
                col = bins[idx, j]
                mask = (col <= b) | ((col == nb - 1) & miss_left)
                lid, rid = tree.add(0.0), tree.add(0.0)
                tree.feature[node] = j
                tree.threshold[node] = float(edges[j][b]) if b < len(edges[j]) else 1e300
                tree.left[node], tree.right[node] = lid, rid
                tree.missing_left[node] = miss_left
                # Histogram of the smaller child only; the other is the parent minus it.
                children = sorted(((lid, idx[mask]), (rid, idx[~mask])), key=lambda item: len(item[1]))
                small = hist(children[0][1], resid)
                large = (parent[0] - small[0], parent[1] - small[1])
                for (child, sub), h in zip(children, (small, large)):
                    leaves[child] = sub
                    hists[child] = h
                    cand[child] = best_split(*h) if len(sub) >= 2 * msl else None
            for leaf, idx in leaves.items():
                v = self.learning_rate * resid[idx].sum() / (len(idx) + lam)
                tree.value[leaf] = float(v)
                pred[idx] += v
            self.trees.append(tree)
        return self

    def predict(self, x: np.ndarray) -> np.ndarray:
        x = np.asarray(x, dtype=float)
        out = np.full(len(x), self.baseline)
        for tree in self.trees:
            out += tree.predict(x)
        return out

    def to_dict(self) -> dict:
        return {"baseline": self.baseline, "trees": [[t.feature, t.threshold, t.left, t.right, t.value, t.missing_left] for t in self.trees]}

    @classmethod
    def from_dict(cls, data: dict) -> GradientBoosting:
        model = cls(baseline=float(data["baseline"]))
        model.trees = [Tree(*[list(part) for part in t]) for t in data["trees"]]
        return model
