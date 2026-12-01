"""CAPM expected return and the security market line alpha."""


def capm_expected(beta: float, rf: float, mrp: float) -> float:
    return rf + beta * mrp


def sml_alpha(realised: float, expected: float) -> float:
    return realised - expected
