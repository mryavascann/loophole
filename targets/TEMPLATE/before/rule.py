"""Example rule, first version: one point for every right answer that arrives."""


def score(sent, truth):
    return sum(truth[question] == answer for question, answer in sent)
