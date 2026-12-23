"""分层合并：每一层给出“选哪个字、见过多少次”，学一组权重合成把握。"""
import json
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
K, NL, NP = 12, 4, 5  # 上下文种数、候选上限、平行文本的长上下文种数（与 count.cpp 一致）
LAYERS = ["通用", "同类", "他本", "同书", "本章"]
USE = ["通用", "同类", "同书", "本章"]  # 他本不算独立证据，不进把握
PUNCT = 1000
REC = np.dtype([("h", "<i4", 7), ("c", "<u4", (5, K, NL)), ("p", "<u4", (NP, NL))])


def groups():
    return [x.strip() for x in (HERE / "groups.txt").read_text().splitlines() if x.strip()]


def load(path):
    """返回（记录, 候选掩码）。"""
    s, gn = np.fromfile(path, dtype=REC), groups()
    size = np.array([len(x) for x in gn] + [2])
    g = s["h"][:, 2]
    return s, np.arange(NL)[None] < size[np.where(g == PUNCT, len(gn), g)][:, None]


def features(s, mask, layers=USE, parallel=True):
    out, u = [], mask / mask.sum(1, keepdims=True)
    safe = lambda x: np.log(np.where(mask, x, 1))
    for name in layers:
        n = s["c"][:, LAYERS.index(name)].astype(np.float32)
        p0 = np.where(mask, n[:, 0] + 2 * u, 0)
        p0 /= p0.sum(1, keepdims=True)
        out.append(safe(p0))
        for k in range(1, K - 1):  # 前后各 4 字的上下文归平行文本，这里不重复算
            out.append(np.where(mask, safe((n[:, k] + p0) / (n[:, k].sum(1, keepdims=True) + 1)) - safe(p0), 0))
    if parallel:
        for k in range(NP):
            n = s["p"][:, k].astype(np.float32)
            out.append(np.where(mask, safe((n + u) / (n.sum(1, keepdims=True) + 1)) - safe(u), 0))
    return np.stack(out, 2).astype(np.float32)


def prob(f, mask, w):
    z = np.where(mask, f @ w, -1e9)
    p = np.exp(z - z.max(1, keepdims=True))
    return p / p.sum(1, keepdims=True)


def fit(f, mask, y, steps=300, l2=1e-3):
    """条件逻辑回归，Adam。"""
    d, i = f.shape[2], np.arange(len(y))
    w, m, v = np.full(d, 0.2, np.float32), np.zeros(d), np.zeros(d)
    for t in range(1, steps + 1):
        p = prob(f, mask, w)
        p[i, y] -= 1
        g = np.einsum("nc,ncd->d", p, f) / len(y) + l2 * w
        m, v = 0.9 * m + 0.1 * g, 0.99 * v + 0.01 * g * g
        w = (w - 0.05 * (m / (1 - 0.9**t)) / (np.sqrt(v / (1 - 0.99**t)) + 1e-8)).astype(np.float32)
    return w


def weights():
    return np.array(json.loads((HERE / "weights.json").read_text())["w"], np.float32)
