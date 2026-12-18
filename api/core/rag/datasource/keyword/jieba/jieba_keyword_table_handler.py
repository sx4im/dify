import re
import unicodedata
from collections import Counter
from collections.abc import Callable
from operator import itemgetter
from typing import cast


class JiebaKeywordTableHandler:
    def __init__(self):
        from core.rag.datasource.keyword.jieba.stopwords import STOPWORDS

        tfidf = self._load_tfidf_extractor()
        tfidf.stop_words = STOPWORDS  # type: ignore[attr-defined]
        self._tfidf = tfidf

    def _load_tfidf_extractor(self):
        """
        Load jieba TFIDF extractor with fallback strategy.

        Loading Flow:
        ┌─────────────────────────────────────────────────────────────────────┐
        │                      jieba.analyse.default_tfidf                    │
        │                              exists?                                │
        └─────────────────────────────────────────────────────────────────────┘
                           │                              │
                          YES                            NO
                           │                              │
                           ▼                              ▼
                ┌──────────────────┐       ┌──────────────────────────────────┐
                │  Return default  │       │   jieba.analyse.TFIDF exists?    │
                │      TFIDF       │       └──────────────────────────────────┘
                └──────────────────┘                │                │
                                                   YES              NO
                                                    │                │
                                                    │                ▼
                                                    │   ┌────────────────────────────┐
                                                    │   │  Try import from          │
                                                    │   │  jieba.analyse.tfidf.TFIDF │
                                                    │   └────────────────────────────┘
                                                    │          │            │
                                                    │        SUCCESS      FAILED
                                                    │          │            │
                                                    ▼          ▼            ▼
                                        ┌────────────────────────┐    ┌─────────────────┐
                                        │  Instantiate TFIDF()   │    │  Build fallback │
                                        │  & cache to default    │    │  _SimpleTFIDF   │
                                        └────────────────────────┘    └─────────────────┘
        """
        import jieba.analyse  # type: ignore

        tfidf = getattr(jieba.analyse, "default_tfidf", None)
        if tfidf is not None:
            return tfidf

        tfidf_class = getattr(jieba.analyse, "TFIDF", None)
        if tfidf_class is None:
            try:
                from jieba.analyse.tfidf import TFIDF  # type: ignore

                tfidf_class = TFIDF
            except Exception:
                tfidf_class = None

        if tfidf_class is not None:
            tfidf = tfidf_class()
            jieba.analyse.default_tfidf = tfidf  # type: ignore[attr-defined]
            return tfidf

        return self._build_fallback_tfidf()

    @staticmethod
    def _build_fallback_tfidf():
        """Fallback lightweight TFIDF for environments missing jieba's TFIDF."""
        import jieba  # type: ignore

        from core.rag.datasource.keyword.jieba.stopwords import STOPWORDS

        class _SimpleTFIDF:
            def __init__(self):
                self.stop_words = STOPWORDS
                self._lcut = getattr(jieba, "lcut", None)

            def extract_tags(self, sentence: str, top_k: int | None = 20, **kwargs):
                # Basic frequency-based keyword extraction as a fallback when TF-IDF is unavailable.
                top_k = cast(int | None, kwargs.pop("topK", top_k))
                if top_k is None:
                    top_k = 20
                cut = getattr(jieba, "cut", None)
                if self._lcut:
                    tokens = self._lcut(sentence)
                elif callable(cut):
                    tokens = list(cast(Callable[[str], list[str]], cut)(sentence))
                else:
                    tokens = re.findall(r"\w+", sentence)

                words = [w for w in tokens if w and w not in self.stop_words]
                freq: dict[str, int] = {}
                for w in words:
                    freq[w] = freq.get(w, 0) + 1

                sorted_words = sorted(freq.items(), key=itemgetter(1), reverse=True)
                if top_k is not None:
                    sorted_words = sorted_words[:top_k]

                return [item[0] for item in sorted_words]

        return _SimpleTFIDF()

    def extract_keywords(self, text: str, max_keywords_per_chunk: int | None = 10) -> set[str]:
        """Extract keywords with JIEBA tfidf."""
        limit = max_keywords_per_chunk or 10
        keywords = self._tfidf.extract_tags(
            sentence=text,
            topK=limit,
        )
        # jieba.analyse.extract_tags returns an untyped list when withFlag is False by default.
        keywords = cast(list[str], keywords)

        # Jieba only groups Han characters and ASCII letters/digits. Words in
        # other scripts come back as one-character tokens (which TF-IDF then
        # drops) and accented Latin words are cut at the accent, so restore
        # those whole words from the text itself. Fragments of a restored
        # word are dropped so they do not crowd it out of the keyword budget.
        unicode_words = self._unicode_words(text)
        if unicode_words:
            restored = unicode_words[:limit]
            fragments = {word for word in keywords if any(word != whole and word in whole for whole in restored)}
            keywords = restored + [word for word in keywords if word not in fragments and word not in restored]
            keywords = keywords[:limit]

        return set(self._expand_tokens_with_subtokens(set(keywords)))

    @staticmethod
    def _unicode_words(text: str) -> list[str]:
        """Whole words Jieba cannot group, most frequent first.

        Covers scripts written with spaces between words (Arabic, Cyrillic,
        Greek, Hebrew, Hangul, Indic, accented Latin, ...). Han, kana and
        Thai are left to Jieba/other segmenters: they are written without
        spaces, so a letter run there is a phrase, not a word.
        """
        from core.rag.datasource.keyword.jieba.stopwords import STOPWORDS

        def unsegmented(char: str) -> bool:
            code = ord(char)
            return (
                0x0E00 <= code <= 0x0E7F  # Thai
                or 0x3040 <= code <= 0x30FF  # Hiragana / Katakana
                or 0x3400 <= code <= 0x4DBF  # Han extension A
                or 0x4E00 <= code <= 0x9FFF  # Han
                or 0xF900 <= code <= 0xFAFF  # Han compatibility
            )

        words: list[str] = []
        current: list[str] = []
        for char in unicodedata.normalize("NFC", text):
            category = unicodedata.category(char)
            if category.startswith("L") or (current and (category.startswith("M") or char in "\u200c\u200d")):
                current.append(char)
            elif current:
                words.append("".join(current))
                current = []
        if current:
            words.append("".join(current))

        candidates = [
            word
            for word in words
            if 2 <= len(word) <= 32
            and word.lower() not in STOPWORDS
            and any(ord(char) > 127 and not unsegmented(char) for char in word)
            and not any(unsegmented(char) for char in word)
        ]
        counts = Counter(candidates)
        first_seen = {word: index for index, word in enumerate(reversed(candidates))}
        return sorted(counts, key=lambda word: (-counts[word], len(candidates) - first_seen[word]))

    def _expand_tokens_with_subtokens(self, tokens: set[str]) -> set[str]:
        """Get subtokens from a list of tokens., filtering for stopwords."""
        from core.rag.datasource.keyword.jieba.stopwords import STOPWORDS

        results = set()
        for token in tokens:
            results.add(token)
            sub_tokens = re.findall(r"\w+", token)
            if len(sub_tokens) > 1:
                results.update({w for w in sub_tokens if w not in STOPWORDS})

        return results
