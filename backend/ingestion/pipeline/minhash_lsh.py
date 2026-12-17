import re

from datasketch import MinHash, MinHashLSH
import numpy as np

MINHASH_NUM_PERM = 128
MINHASH_SCHEME = "affine32"
NEAR_DUP_JACCARD_THRESHOLD = 0.90
_WORD_RE = re.compile(r"\w+", re.UNICODE)


def _shingles(text: str, k: int = 3) -> list[bytes]:
    words = _WORD_RE.findall(text.lower())
    if len(words) >= k:
        return [" ".join(words[i : i + k]).encode("utf-8") for i in range(len(words) - k + 1)]
    norm = " ".join(words)
    if len(norm) < 5:
        return [norm.encode("utf-8")] if norm else []
    return [norm[i : i + 5].encode("utf-8") for i in range(len(norm) - 4)]


def compute_minhash(text: str) -> list[int]:
    """Compute a deterministic 128-permutation MinHash signature using datasketch."""
    shingles = _shingles(text)
    if not shingles:
        return []
    mh = MinHash(num_perm=MINHASH_NUM_PERM)
    mh.update_batch(shingles)
    return mh.hashvalues.tolist()


class MinHashLSHIndex:
    """datasketch MinHashLSH wrapper for fast near-duplicate detection across crawled pages."""

    def __init__(self, threshold: float = NEAR_DUP_JACCARD_THRESHOLD) -> None:
        self.threshold = threshold
        self._lsh = MinHashLSH(threshold=threshold, num_perm=MINHASH_NUM_PERM)
        self._hashes: dict[str, MinHash] = {}

    def add(self, url: str, signature: list[int]) -> None:
        """Insert or replace a URL's MinHash signature in the LSH index."""
        if len(signature) != MINHASH_NUM_PERM:
            return
        if url in self._hashes:
            self.remove(url)
        mh = MinHash(
            num_perm=MINHASH_NUM_PERM,
            hashvalues=np.array(signature, dtype=np.uint64),
            scheme=MINHASH_SCHEME,
        )
        self._hashes[url] = mh
        self._lsh.insert(url, mh)

    def remove(self, url: str) -> None:
        """Remove a URL from the LSH index."""
        if self._hashes.pop(url, None) is not None:
            self._lsh.remove(url)

    def query_near_duplicate(
        self,
        url: str,
        signature: list[int],
        active_urls: set[str],
        threshold: float | None = None,
    ) -> str | None:
        """Return an active owner URL whose MinHash Jaccard similarity exceeds threshold."""
        if len(signature) != MINHASH_NUM_PERM:
            return None
        cutoff = self.threshold if threshold is None else threshold
        mh = MinHash(
            num_perm=MINHASH_NUM_PERM,
            hashvalues=np.array(signature, dtype=np.uint64),
            scheme=MINHASH_SCHEME,
        )
        for cand_url in sorted(self._lsh.query(mh)):
            if cand_url == url or cand_url not in active_urls:
                continue
            cand_mh = self._hashes.get(cand_url)
            if cand_mh is not None and mh.jaccard(cand_mh) > cutoff:
                return cand_url
        return None
