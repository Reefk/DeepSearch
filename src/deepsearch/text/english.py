"""English normalizer: lowercase, no accents, words made of letters and digits."""

import itertools
import unicodedata

# Characters that join two alphanumeric pieces into one identifier or word:
# INV-2024-11, 3.12, a/b, snake_case, 10:30, and apostrophes (don't).
# The curly apostrophe (U+2019) is listed too, because NFKC does not turn it
# into a plain one.
_JOINERS = frozenset("-./_:'\u2019")

# A joiner that also ends a part with a meaning of its own: a path or link
# ("apex/r/f_login1004/login", "S4/S19-MaxPositionSize"). Each part between
# slashes is indexed whole too, so a code written inside a path is found by
# itself (ADR-024 follow-up, Phase 7).
_PATH_SEPARATOR = "/"

# Safety limit for the "repeat until stable" loop in `normalize`.
_MAX_PASSES = 10


def _normalize_once(text: str) -> str:
    """One pass of all cleaning steps."""
    # NFKC: full-width letters become normal ones, ligatures are split, etc.
    text = unicodedata.normalize("NFKC", text)
    # casefold: a stronger lower() (the German sharp s becomes "ss").
    text = text.casefold()
    # Accent folding: split letters from their accents (NFD), drop the accent
    # marks (category Mn), and glue the rest back together (NFC).
    decomposed = unicodedata.normalize("NFD", text)
    stripped = "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")
    text = unicodedata.normalize("NFC", stripped)
    # Collapse any run of whitespace into one space and strip the ends.
    return " ".join(text.split())


class EnglishNormalizer:
    """Keyword-search normalizer for English (also the default for other languages)."""

    lang = "en"

    def normalize(self, text: str) -> str:
        """Clean the text. Idempotent: normalizing twice equals normalizing once."""
        # One pass is not always enough: NFKC and casefold can create characters
        # that the other step would change again. Repeat until nothing changes.
        # That fixed point is what makes the function idempotent.
        for _ in range(_MAX_PASSES):
            cleaned = _normalize_once(text)
            if cleaned == text:
                break
            text = cleaned
        return text

    def terms(self, text: str) -> list[str]:
        """Split text into index words (letters and digits only), in order.

        - "Invoice" gives ["invoice"].
        - Pieces joined by one of - . / _ : ' give the whole joined form first,
          then the parts: "INV-2024-11" gives ["inv202411", "inv", "2024", "11"]
          and "don't" gives ["dont", "don", "t"].
        - Each part between slashes is also given whole, after the whole form:
          "S4/S19-Max" gives ["s4s19max", "s19max", "s4", "s19", "max"], so a code
          inside a path or link is found by itself.
        - No stemming and no stopword removal; that is decided later by measurement.
        """
        # The whole form has NO separators on purpose: the FTS5 unicode61
        # tokenizer keeps only letters and digits inside a token, so a form like
        # "inv-2024-11" would be cut into pieces. "inv202411" survives as one token.
        text = self.normalize(text)
        result: list[str] = []
        parts: list[str] = []  # pieces of the identifier being built
        slashes: list[int] = []  # where a part after a slash starts, as an index into parts
        current: list[str] = []  # characters of the piece being built
        joiner_seen = False  # a joiner directly followed the last piece

        def finish_identifier() -> None:
            if len(parts) > 1:
                result.append("".join(parts))
            if slashes:
                bounds = [0, *slashes, len(parts)]
                for start, end in itertools.pairwise(bounds):
                    if end - start > 1:  # a single piece is in the parts already
                        result.append("".join(parts[start:end]))
            result.extend(parts)
            parts.clear()
            slashes.clear()

        for ch in text:
            if ch.isalnum():
                current.append(ch)
                continue
            # Not a letter or digit: the current piece (if any) ends here.
            if current:
                parts.append("".join(current))
                current.clear()
                joiner_seen = ch in _JOINERS
                if not joiner_seen:
                    finish_identifier()
                elif ch == _PATH_SEPARATOR:
                    slashes.append(len(parts))
            elif joiner_seen:
                # Two separators in a row ("a--b"): not a join, close the identifier.
                joiner_seen = False
                finish_identifier()
        if current:
            parts.append("".join(current))
        finish_identifier()
        return result
