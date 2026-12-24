import re
import unicodedata


def tokens(text):
    text = unicodedata.normalize("NFC", text).casefold()
    text = text.replace("’", "'").replace("ʼ", "'").replace("‘", "'")
    return tuple(re.findall(r"[^\W_]+(?:'[^\W_]+)*", text))


def count_matches(text, phrases):
    words = tokens(text)
    patterns = {tokens(p) for p in phrases}
    taken = set()
    total = 0
    for size in sorted({len(p) for p in patterns if p}, reverse=True):
        for i in range(len(words) - size + 1):
            span = range(i, i + size)
            if words[i:i + size] in patterns and taken.isdisjoint(span):
                taken.update(span)
                total += 1
    return total
