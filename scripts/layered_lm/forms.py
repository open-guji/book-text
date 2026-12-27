"""拿书影比字形：一格更像本书里的哪个字。从原图取格、算 HOG 特征，和同书同字的别格比。要 opencv。"""
import collections, functools, json, random, urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import cv2
import numpy as np

BLOB = "https://blob.open-guji.com/sha256/{}/{}.png"
N = 48
IDX = np.indices((N, N))


def fetch(shas, folder):
    """页图按 sha256 取到本地目录，已有的不重取；返回取不到的。"""
    folder.mkdir(parents=True, exist_ok=True)

    def one(s):
        p = folder / f"{s}.png"
        for _ in range(3):
            if p.exists():
                return None
            try:
                req = urllib.request.Request(BLOB.format(s[:2], s), headers={"User-Agent": "guji-layered-lm"})
                data = urllib.request.urlopen(req, timeout=60).read()
                p.with_suffix(".part").write_bytes(data)
                p.with_suffix(".part").rename(p)
            except OSError:
                pass
        return None if p.exists() else s
    with ThreadPoolExecutor(12) as ex:
        return [s for s in ex.map(one, shas) if s]


def feature(img, box):
    x, y, w, h = box
    c = img[max(0, y - 4):y + h + 4, max(0, x - 4):x + w + 4]
    if c.size == 0:
        return None
    ink = (c < 128).astype(np.uint8)
    n, lab, st, _ = cv2.connectedComponentsWithStats(ink, connectivity=8)
    for k in range(1, n):  # 去碎点和贴着格边的竖栏线
        X, _, W, H, A = st[k]
        if A < 6 or (X == 0 or X + W == c.shape[1]) and W < 8 and H > .5 * c.shape[0]:
            ink[lab == k] = 0
    ys, xs = np.where(ink)
    if len(ys) < 20:
        return None
    c = ink[ys.min():ys.max() + 1, xs.min():xs.max() + 1] * 255
    s = (N - 4) / max(c.shape)
    c = cv2.resize(c, (max(1, int(c.shape[1] * s)), max(1, int(c.shape[0] * s))), interpolation=cv2.INTER_AREA)
    o = np.zeros((N, N), np.uint8)
    a, b = (N - c.shape[0]) // 2, (N - c.shape[1]) // 2
    o[a:a + c.shape[0], b:b + c.shape[1]] = c
    o = cv2.GaussianBlur(o, (5, 5), 0).astype(np.float32)
    gx, gy = cv2.Sobel(o, cv2.CV_32F, 1, 0, ksize=1), cv2.Sobel(o, cv2.CV_32F, 0, 1, ksize=1)
    m, t = np.hypot(gx, gy), (np.arctan2(gy, gx) % np.pi) / np.pi * 8
    i, frac = t.astype(int) % 8, t - np.floor(t)
    f = np.zeros((8, N, N), np.float32)
    f[i, IDX[0], IDX[1]] = m * (1 - frac)
    f[(i + 1) % 8, IDX[0], IDX[1]] += m * frac
    v = np.sqrt(cv2.GaussianBlur(f.transpose(1, 2, 0), (9, 9), 0)[2::4, 2::4]).ravel()
    return v / (np.linalg.norm(v) or 1)


@functools.lru_cache(16)
def cells(char, cord):
    """一册的格：(u, 字, (页图 sha256, 坐标用的页宽, 框))。"""
    at = {c["a"]: (p["image"]["sha256"], p["image"]["width"], c["box"]) for p in json.loads(Path(cord).read_text())["pages"] for c in p.get("cells", [])}
    return [(c["u"], c["c"], at[c["a"]]) for p in json.loads(Path(char).read_text())["pages"] for col in p.get("columns", [])
            for c in col.get("cells", []) if c.get("a") in at and len(c["c"]) == 1]


def features(jobs, folder):
    """jobs: [(键, (sha256, 页宽, 框))…] → {键: 特征}。页图要先取好。"""
    by = collections.defaultdict(list)
    for key, q in jobs:
        by[q[0]].append((key, q[1], q[2]))

    def page(job):
        img = cv2.imread(str(folder / f"{job[0]}.png"), 0)
        return [] if img is None else [(key, feature(img, [int(z * img.shape[1] / w) for z in box])) for key, w, box in job[1]]
    with ThreadPoolExecutor(4) as ex:
        return {key: f for r in ex.map(page, by.items()) for key, f in r if f is not None}


def suggest(char, cord, folder, fold, top=4, slack=0.03):
    """整册比一遍字形：格子更像本册另一个字（或差不多像）的，给出那些字。返回 {u: [字…]}。
    每字取全册各格的平均形，至少 3 格才算；错字混在里面影响不大。"""
    L = [x for x in cells(char, cord) if x[1] != "□"]
    lost = fetch(sorted({q[0] for *_, q in L}), folder)
    if lost:
        print("取不到的页图", len(lost))
    F = features([(u, q) for u, _, q in L], folder)
    L = [(u, fold(c)) for u, c, _ in L if u in F]
    if not L:
        return {}
    X = np.stack([F[u] for u, _ in L]).astype(np.float32)
    n = collections.Counter(c for _, c in L)
    names = [c for c in n if n[c] >= 3]
    ix = {c: i for i, c in enumerate(names)}
    own = np.array([ix.get(c, -1) for _, c in L])
    M = np.zeros((len(names), X.shape[1]), np.float32)
    np.add.at(M, own[own >= 0], X[own >= 0])
    norm = np.linalg.norm(M, axis=1)
    S = X @ (M / norm[:, None]).T
    out = {}
    for r, (u, c) in enumerate(L):
        k = own[r]
        me = -1.0
        if k >= 0:  # 去掉这格自己再算平均形
            m = M[k] - X[r]
            me = float(X[r] @ m / (np.linalg.norm(m) or 1))
            S[r, k] = -1
        t = np.argpartition(-S[r], top)[:top]
        t = [int(j) for j in t[np.argsort(-S[r][t])] if S[r, j] > max(me - slack, .5)]
        if t:
            out[u] = [names[j] for j in t]
    return out


def compare(asks, vol, vols, folder, fold, k=12, seed=1):
    """asks: [(册, u, 现字, 疑作)…]，都在 vol 这一册；vols: {册: (char.json 路径, cord.json 路径)}，本册样字不足 3 格的字才到邻近 8 册找。
    返回 [(像现字, 像疑作)…]：和同书同字别格里最像的 3 个的平均相似度，没有样字给 None。样字先从要看的那几页里取，不够再另取页。"""
    want = {x for _, _, a, b in asks for x in (fold(a), fold(b))}
    ask = {(v, u) for v, u, _, _ in asks}
    where, pool = {}, collections.defaultdict(list)
    for v in sorted(vols, key=lambda x: abs(x - vol))[:9]:
        need = {c for c in want if len(pool[c]) < 3}
        if v != vol and not need or not vols[v][1].exists():
            continue
        for u, c, q in cells(*vols[v]):
            if (v, u) in ask:
                where[v, u] = q
            elif fold(c) in need or v == vol and fold(c) in want:
                pool[fold(c)].append(q)
    have = {q[0] for q in where.values()} | {p.stem for p in folder.glob("*.png")}
    rng, pick = random.Random(seed), {}
    for c in sorted(pool):
        rng.shuffle(pool[c])
        pool[c].sort(key=lambda q: q[0] not in have)
        pick[c] = pool[c][:k]
        have |= {q[0] for q in pick[c]}
    lost = fetch(sorted({q[0] for q in [*where.values(), *(q for l in pick.values() for q in l)]}), folder)
    if lost:
        print("取不到的页图", len(lost))
    F = features([*where.items(), *((("样", c, i), q) for c, l in pick.items() for i, q in enumerate(l))], folder)
    S = {c: np.stack(x) for c, l in pick.items() if (x := [F["样", c, i] for i in range(len(l)) if ("样", c, i) in F])}

    def sim(f, c):
        return float(np.sort(S[c] @ f)[::-1][:3].mean()) if c in S else None
    return [(sim(F[v, u], fold(a)), sim(F[v, u], fold(b))) if (v, u) in F else (None, None) for v, u, a, b in asks]
