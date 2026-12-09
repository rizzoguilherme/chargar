def mean(values):
    if len(values) == 0:
        raise ValueError("lista vazia")
    return sum(values) / len(values)


def median(values):
    if len(values) == 0:
        raise ValueError("lista vazia")
    ordered = sorted(values)
    middle = len(ordered) // 2
    if len(ordered) % 2 == 1:
        return ordered[middle]
    return (ordered[middle - 1] + ordered[middle]) / 2


def normalize(values):
    if len(values) == 0:
        raise ValueError("lista vazia")
    low = min(values)
    high = max(values)
    if low == high:
        return [0.0 for _ in values]
    return [(v - low) / (high - low) for v in values]


def describe(values):
    result = {
        "mean": mean(values),
        "median": median(values),
        "min": min(values),
        "max": max(values),
    }
    print("resumo:", result)
    return result
