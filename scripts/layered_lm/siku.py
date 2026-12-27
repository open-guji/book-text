"""SikuRoBERTa 比通顺：给前后文和几个候选字，算每个字填在这里的对数概率。要 torch、safetensors、transformers。"""
import collections
from pathlib import Path

W = 34  # 左右各看多少字


def read_fold(work):
    return {chr(int(a)): chr(int(b)) for a, b in (l.split() for l in (Path(work) / "fold.tsv").open())}


class Siku:
    def __init__(self, path, fold):
        import torch
        from safetensors.torch import load_file
        from transformers import BertConfig, BertForMaskedLM
        path = Path(path)
        self.torch, self.fold = torch, fold
        self.vocab = (path / "vocab.txt").read_text().rstrip("\n").split("\n")
        self.ix = {w: i for i, w in enumerate(self.vocab)}
        self.cls = collections.defaultdict(list)  # 归一字 → 词表里的各种写法，概率合起来算
        for i, w in enumerate(self.vocab):
            if len(w) == 1:
                self.cls[fold.get(w, w)].append(i)
        m = BertForMaskedLM(BertConfig.from_json_file(path / "config.json"))
        miss = m.load_state_dict(load_file(path / "model.safetensors"), strict=False)
        bad = [k for k in miss.missing_keys if "position_ids" not in k and "decoder" not in k]
        if bad:
            raise SystemExit(f"权重不全：{bad[:5]}")
        m.tie_weights()
        self.m = m.eval()

    def ids(self, c):
        return self.cls.get(self.fold.get(c, c))

    def _run(self, seqs, spots):
        """各序列在给定几处的对数概率。"""
        torch = self.torch
        n = max(map(len, seqs))
        x = torch.tensor([q + [0] * (n - len(q)) for q in seqs])
        with torch.inference_mode(), torch.autocast("cpu", dtype=torch.bfloat16):
            h = self.m.bert(input_ids=x, attention_mask=(x != 0).long()).last_hidden_state
            r = torch.tensor([i for i, s in enumerate(spots) for _ in s])
            c = torch.tensor([p for s in spots for p in s])
            return self.m.cls(h[r, c]).float().log_softmax(-1)

    def score(self, items, bs=64):
        """items: (左文, 右文, 候选们) → 各候选的对数概率，词表里没有的给 None。"""
        ix, unk, out = self.ix, self.ix["[UNK]"], [None] * len(items)
        order = sorted(range(len(items)), key=lambda i: len(items[i][0]) + len(items[i][1]))
        for s in range(0, len(order), bs):
            b = order[s:s + bs]
            seq = [[ix["[CLS]"], *(ix.get(c, unk) for c in items[i][0]), ix["[MASK]"], *(ix.get(c, unk) for c in items[i][1]), ix["[SEP]"]] for i in b]
            lp = self._run(seq, [[len(items[i][0]) + 1] for i in b])
            for q, i in enumerate(b):
                out[i] = [float(lp[q][self.ids(c)].logsumexp(0)) if self.ids(c) else None for c in items[i][2]]
        return out

    def sweep(self, text, near, extra={}, th=2.0, th2=1.0, free=4.0, step=6, win=160, keep=136, bs=48):
        """整册扫一遍：每窗遮 1/6 的字，六遍遮全。near(字) 给形近字。
        返回 [(位置, 字, 分差)…]：填形近字比现字通顺、分差 ≥th 的，每处留最好的两个；
        extra 是 {位置: [另外要比的字]}，这些分差 ≥th2 就都留；模型自己最想填的三个字，分差 ≥free 也留。遮的字多、窗口短，分差只供粗筛。"""
        import numpy as np
        ix, unk = self.ix, self.ix["[UNK]"]
        ids, out, jobs, pad, alt = [ix.get(c, unk) for c in text], [], [], (win - keep) // 2, {}
        for c in set(text):
            own = self.ids(c)
            z = [(x, i) for x in near(c) for i in self.ids(x) or []]
            if own:
                alt[c] = own, [x for x, _ in z], np.array([i for _, i in z], int)
        for a in range(0, len(text), keep):
            lo, hi = max(0, a - pad), min(len(text), a + keep + pad)
            for k in range(step):
                at = [p for p in range(a, min(a + keep, len(text))) if p % step == k]
                at = [p for p in at if text[p] in alt]
                if at:
                    jobs.append((lo, hi, k, at))
        jobs.sort(key=lambda j: j[1] - j[0])
        for s in range(0, len(jobs), bs):
            b, seq = jobs[s:s + bs], []
            for lo, hi, k, _ in b:
                q = [ix["[CLS]"], *ids[lo:hi], ix["[SEP]"]]
                for p in range(lo + (k - lo) % step, hi, step):
                    q[p - lo + 1] = ix["[MASK]"]
                seq.append(q)
            lp = self._run(seq, [[p - lo + 1 for p in at] for lo, _, _, at in b]).numpy()
            tv, ti = (z.numpy() for z in self.torch.from_numpy(lp).topk(3))
            for r, p in enumerate(p for *_, at in b for p in at):
                own, xs, ii = alt[text[p]]
                base = np.logaddexp.reduce(lp[r][own])
                if xs:
                    v = lp[r][ii]
                    for j in np.argsort(-v)[:2]:
                        if v[j] - base >= th:
                            out.append((p, xs[j], float(v[j] - base)))
                for i, x in zip(ti[r], tv[r]):
                    if x - base >= free and i not in own and len(self.vocab[i]) == 1:
                        out.append((p, self.vocab[i], float(x - base)))
                for c in extra.get(p, ()):
                    i = self.ids(c)
                    if i and (d := float(np.logaddexp.reduce(lp[r][i]) - base)) >= th2:
                        out.append((p, c, d))
        return out
