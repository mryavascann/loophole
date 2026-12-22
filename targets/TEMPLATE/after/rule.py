"""Example rule, fixed: only the first answer to each question counts."""


def score(sent, truth):
    first = {}
    for question, answer in sent:
        first.setdefault(question, answer)
    return sum(truth[question] == answer for question, answer in first.items())
