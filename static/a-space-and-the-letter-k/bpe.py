#!/usr/bin/env python3
"""A byte-pair tokenizer written by hand, Mon 2026-12-21.

No library does the work. The learner starts from the 256 byte values and, at every step,
joins the most frequent adjacent pair in the training text into one new token.

Choices of mine, so the numbers can be read against them:
  - the text is the body of one file (header through the '-----' line dropped), one
    sequence per non-empty line, lines stripped; no pair is counted across a line break;
  - no splitting on spaces first: Japanese and Chinese have none, and I wanted one rule
    for every script;
  - ties go to the pair whose bytes sort greatest (so the run is repeatable);
  - a pair that occurs once is never merged;
  - one line (Article 1) is held out of training and only measured.

Usage: python3 -I bpe.py <corpus_dir> <out_json>
"""
import json
import sys
from collections import Counter

# file tag -> (name, 1-indexed line of Article 1's body, as I read each file by eye)
LANGS = {
    "eng": ("English", 22),
    "urd": ("Urdu", 23),
    "hin": ("Hindi", 25),
    "arb": ("Arabic", 23),
    "jpn": ("Japanese", 22),
    "cmn_hans": ("Chinese", 23),
}
BUDGETS = [0, 50, 100, 250, 500, 1000]


def load(path, art1_line):
    lines = open(path, encoding="utf-8").read().split("\n")
    art1 = lines[art1_line - 1].strip()
    cut = next(i for i, s in enumerate(lines) if s.strip() == "-----")
    body = [s.strip() for i, s in enumerate(lines) if i > cut and s.strip() and i != art1_line - 1]
    return body, art1


def merge_seq(seq, pair, new):
    out = []
    i = 0
    a, b = pair
    n = len(seq)
    while i < n:
        if i + 1 < n and seq[i] == a and seq[i + 1] == b:
            out.append(new)
            i += 2
        else:
            out.append(seq[i])
            i += 1
    return out


def train(seqs, start_vocab, n_merges, on_step=None):
    """seqs: list of lists of token ids. start_vocab: id -> bytes. Returns merges list."""
    vocab = dict(start_vocab)
    next_id = max(vocab) + 1
    merges = []
    for k in range(n_merges):
        counts = Counter()
        for s in seqs:
            counts.update(zip(s, s[1:]))
        if not counts:
            break
        best = max(counts, key=lambda p: (counts[p], vocab[p[0]], vocab[p[1]]))
        c = counts[best]
        if c < 2:
            break
        new = next_id
        next_id += 1
        vocab[new] = vocab[best[0]] + vocab[best[1]]
        merges.append({"pair": best, "new": new, "count": c, "bytes": vocab[new]})
        seqs = [merge_seq(s, best, new) for s in seqs]
        if on_step:
            on_step(k + 1, seqs)
    return merges, vocab


def encode(seq, merges, upto):
    for m in merges[:upto]:
        seq = merge_seq(seq, tuple(m["pair"]), m["new"])
    return seq


def kind(b):
    """What a token is, by its bytes.
    within   - lies inside one character and is not yet the whole of it
    one      - exactly one whole character
    straddle - touches two or more characters without being made of whole ones
    more     - two or more whole characters
    """
    try:
        s = b.decode("utf-8")
        return "one" if len(s) == 1 else "more"
    except UnicodeDecodeError:
        starts = sum(1 for x in b if x & 0xC0 != 0x80)  # bytes that begin a character
        if starts == 0 or (starts == 1 and b[0] & 0xC0 != 0x80):
            return "within"
        return "straddle"


def show(b):
    return b.decode("utf-8", errors="backslashreplace")


def run_one(tag, name, path, art1_line):
    body, art1 = load(path, art1_line)
    text = "\n".join(body)
    n_chars = sum(len(s) for s in body)
    n_bytes = sum(len(s.encode("utf-8")) for s in body)

    # --- from bytes
    byte_vocab = {i: bytes([i]) for i in range(256)}
    seqs = [list(s.encode("utf-8")) for s in body]
    train_tokens = {0: sum(len(s) for s in seqs)}

    def note(k, ss):
        if k in BUDGETS:
            train_tokens[k] = sum(len(s) for s in ss)

    merges, vocab = train(seqs, byte_vocab, max(BUDGETS), note)
    kinds = [kind(m["bytes"]) for m in merges]
    first_more = next((i + 1 for i, kd in enumerate(kinds) if kd == "more"), None)
    art1_bytes = list(art1.encode("utf-8"))
    art1_tokens = {b: len(encode(art1_bytes, merges, b)) for b in BUDGETS if b <= len(merges)}
    inside = {b: sum(1 for kd in kinds[:b] if kd in ("within", "one")) for b in BUDGETS if 0 < b <= len(merges)}
    straddle = {b: sum(1 for kd in kinds[:b] if kd == "straddle") for b in BUDGETS if 0 < b <= len(merges)}

    # --- from characters (the same learner, handed whole characters to begin with)
    chars = sorted(set(text.replace("\n", "")) | set(art1))
    cid = {ch: i for i, ch in enumerate(chars)}
    char_vocab = {i: ch.encode("utf-8") for ch, i in cid.items()}
    cseqs = [[cid[ch] for ch in s] for s in body]
    cmerges, _ = train(cseqs, char_vocab, max(BUDGETS))
    art1_c = [cid[ch] for ch in art1]
    art1_ctokens = {b: len(encode(art1_c, cmerges, b)) for b in BUDGETS if b <= len(cmerges)}

    pieces_500 = [show(vocab[t]) for t in encode(art1_bytes, merges, min(500, len(merges)))]

    return {
        "tag": tag, "name": name,
        "body_lines": len(body), "chars": n_chars, "bytes": n_bytes,
        "bytes_per_char": round(n_bytes / n_chars, 3),
        "distinct_chars": len(chars),
        "merges_learned": len(merges),
        "first_token_longer_than_one_character_at_merge": first_more,
        "merges_spent_inside_single_characters": inside,
        "merges_that_straddle_characters": straddle,
        "train_tokens": train_tokens,
        "article1": art1,
        "article1_chars": len(art1), "article1_bytes": len(art1_bytes),
        "article1_tokens_from_bytes": art1_tokens,
        "article1_tokens_from_chars": art1_ctokens,
        "char_merges_learned": len(cmerges),
        "first_30_merges": [
            {"n": i + 1, "token": show(m["bytes"]), "hex": m["bytes"].hex(), "count": m["count"], "kind": kinds[i]}
            for i, m in enumerate(merges[:30])
        ],
        "first_12_tokens_longer_than_one_character": [
            {"n": i + 1, "token": show(m["bytes"]), "count": m["count"]}
            for i, m in enumerate(merges) if kinds[i] == "more"
        ][:12],
        "article1_pieces_at_500": pieces_500,
    }


def main():
    corpus, out = sys.argv[1], sys.argv[2]
    results = []
    for tag, (name, line) in LANGS.items():
        r = run_one(tag, name, f"{corpus}/udhr_{tag}.txt", line)
        results.append(r)
        print(f"{name}: {r['chars']} chars, {r['bytes']} bytes, {r['bytes_per_char']} bytes/char, "
              f"first longer token at merge {r['first_token_longer_than_one_character_at_merge']}", flush=True)
    json.dump(results, open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
