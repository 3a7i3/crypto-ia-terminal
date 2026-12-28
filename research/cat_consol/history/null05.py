"""Sensitivity to stationary distributions. This does not estimate real market false alarm rates."""

from anomalies import classify
from random import Random

for name in ("normal", "lognormal", "uniform"):
    r = Random(5027)
    generate = {
        "normal": lambda: r.gauss(100, 10),
        "lognormal": lambda: r.lognormvariate(0, 1),
        "uniform": r.random,
    }[name]
    n = 5000
    count = sum(
        classify(generate(), [generate() for j in range(96)])["status"] == "CANDIDATE"
        for i in range(n)
    )
    print(name, count, n, count / n)
