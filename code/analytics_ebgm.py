# Source: app/analytics/ebgm.py
# Deposited with PulseTech PLOS ONE package (V12 Live Sync)
# No credentials or hard-coded paths.

"""
Empirical Bayes Geometric Mean (EBGM) — DuMouchel (1999) Multi-item
Gamma Poisson Shrinker (MGPS).

Reference:
    DuMouchel W. Bayesian data mining in large frequency tables, with an
    application to the FDA spontaneous reporting system. Am Stat.
    1999;53(3):177-190.

Model. For a drug-ADR pair with observed count n (= n11) and expected count
E = n1x * nx1 / nxx, n ~ Poisson(lambda * E). The prior on lambda is
    w * Gamma(alpha1, beta1) + (1 - w) * Gamma(alpha2, beta2)   (rate form).
The posterior is a two-component Gamma mixture with shapes alpha_k + n, rates
beta_k + E and weights Q_k proportional to w_k times the negative-binomial
marginal likelihood of n under component k.

    EBGM = exp(E[log lambda | n])          (geometric mean of the posterior)
         = exp( sum_k Q_k * (digamma(alpha_k + n) - log(beta_k + E)) )
    EB05 = 5th percentile of the posterior mixture

The five prior hyperparameters are estimated from all pairs of an age band by
maximum likelihood (fit_prior). Only pairs with n >= min_n are available, so
the likelihood is truncated at min_n.
"""
import numpy as np
from scipy import optimize
from scipy.special import digamma, gammainc, gammaincinv, gammaln

# Starting values for the optimiser (alpha1, beta1, alpha2, beta2, w)
DEFAULT_PRIOR = (0.2, 0.1, 2.0, 4.0, 1.0 / 3.0)
ALPHA_MIN = 1e-3
_MULTI_STARTS = (
    DEFAULT_PRIOR,
    (0.05, 0.2, 2.0, 4.0, 0.5),
    (0.5, 0.5, 5.0, 2.0, 0.2),
    (0.1, 0.05, 1.5, 1.5, 0.8),
)


def _log_nb(n, E, a, b):
    """log P(n | component) - negative binomial marginal of Poisson-Gamma."""
    return (
        gammaln(a + n)
        - gammaln(a)
        - gammaln(n + 1)
        + a * np.log(b / (b + E))
        + n * np.log(E / (b + E))
    )


def _log_mix(n, E, prior):
    a1, b1, a2, b2, w = prior
    return np.logaddexp(
        np.log(w) + _log_nb(n, E, a1, b1),
        np.log1p(-w) + _log_nb(n, E, a2, b2),
    )


def fit_prior(n, E, min_n=3, start=DEFAULT_PRIOR):
    """Maximum-likelihood estimate of (alpha1, beta1, alpha2, beta2, w).

    n, E : arrays of observed and expected counts for every evaluated pair
    min_n: the minimum count used to select pairs (likelihood is truncated)

    Both Gamma shape parameters are bounded below at ALPHA_MIN (1e-3) because an
    unconstrained truncated-likelihood fit tends toward alpha -> 0, making the
    endpoint numerically sensitive; fixed multi-start L-BFGS-B in log/logit
    coordinates with analytic gradients keeps the fit finite and deterministic.
    """
    n = np.asarray(n, dtype=float)
    E = np.asarray(E, dtype=float)
    keep = (E > 0) & (n >= min_n)
    n, E = n[keep], E[keep]
    if len(n) < 10:
        return tuple(start)

    below = np.arange(min_n, dtype=float)
    bounds = [
        (np.log(ALPHA_MIN), np.log(50.0)),
        (np.log(1e-4), np.log(50.0)),
        (np.log(ALPHA_MIN), np.log(50.0)),
        (np.log(1e-4), np.log(50.0)),
        (-10.0, 10.0),
    ]

    def unpack(t):
        return (
            float(np.exp(np.clip(t[0], bounds[0][0], bounds[0][1]))),
            float(np.exp(np.clip(t[1], bounds[1][0], bounds[1][1]))),
            float(np.exp(np.clip(t[2], bounds[2][0], bounds[2][1]))),
            float(np.exp(np.clip(t[3], bounds[3][0], bounds[3][1]))),
            float(1.0 / (1.0 + np.exp(-np.clip(t[4], -10.0, 10.0)))),
        )

    def nll_and_grad(t):
        a1, b1, a2, b2, w = unpack(t)
        log_w, log_1w = np.log(w), np.log1p(-w)
        l1 = log_w + _log_nb(n, E, a1, b1)
        l2 = log_1w + _log_nb(n, E, a2, b2)
        lm = np.logaddexp(l1, l2)
        q1 = np.exp(l1 - lm)
        q2 = 1.0 - q1

        ll = lm.copy()
        grad_a1 = np.sum(q1 * (digamma(a1 + n) - digamma(a1) + np.log(b1 / (b1 + E))))
        grad_b1 = np.sum(q1 * (a1 / b1 - (a1 + n) / (b1 + E)))
        grad_a2 = np.sum(q2 * (digamma(a2 + n) - digamma(a2) + np.log(b2 / (b2 + E))))
        grad_b2 = np.sum(q2 * (a2 / b2 - (a2 + n) / (b2 + E)))
        grad_tw = np.sum(q1 - w)

        if min_n > 0:
            lb1 = log_w + _log_nb(below[None, :], E[:, None], a1, b1)
            lb2 = log_1w + _log_nb(below[None, :], E[:, None], a2, b2)
            pb1, pb2 = np.exp(lb1), np.exp(lb2)
            p_ge = np.clip(1.0 - np.sum(pb1 + pb2, axis=1), 1e-300, None)
            ll = ll - np.log(p_ge)
            inv_pge = 1.0 / p_ge

            grad_a1 += np.sum(inv_pge * np.sum(
                pb1 * (digamma(a1 + below[None, :]) - digamma(a1) + np.log(b1 / (b1 + E[:, None]))), axis=1
            ))
            grad_b1 += np.sum(inv_pge * np.sum(pb1 * (a1 / b1 - (a1 + below[None, :]) / (b1 + E[:, None])), axis=1))
            grad_a2 += np.sum(inv_pge * np.sum(
                pb2 * (digamma(a2 + below[None, :]) - digamma(a2) + np.log(b2 / (b2 + E[:, None]))), axis=1
            ))
            grad_b2 += np.sum(inv_pge * np.sum(pb2 * (a2 / b2 - (a2 + below[None, :]) / (b2 + E[:, None])), axis=1))
            grad_tw += np.sum(inv_pge * np.sum(pb1 * (1.0 - w) - pb2 * w, axis=1))

        val = -float(np.sum(ll))
        if not np.isfinite(val):
            return 1e300, np.zeros(5)
        grad = -np.array([grad_a1 * a1, grad_b1 * b1, grad_a2 * a2, grad_b2 * b2, grad_tw], dtype=float)
        if not np.all(np.isfinite(grad)):
            grad = np.zeros(5)
        return val, grad

    starts = [tuple(start)] + [s for s in _MULTI_STARTS if s != tuple(start)]
    best_res = None
    for st in starts:
        a1, b1, a2, b2, w = st
        w_c = np.clip(w, 1e-4, 1.0 - 1e-4)
        t0 = np.array([
            np.log(max(a1, ALPHA_MIN)),
            np.log(max(b1, 1e-4)),
            np.log(max(a2, ALPHA_MIN)),
            np.log(max(b2, 1e-4)),
            np.log(w_c / (1.0 - w_c)),
        ])
        res = optimize.minimize(
            nll_and_grad, t0, method="L-BFGS-B", jac=True, bounds=bounds,
            options={"ftol": 1e-12, "gtol": 1e-7, "maxiter": 500},
        )
        if np.isfinite(res.fun) and (best_res is None or res.fun < best_res.fun):
            best_res = res

    if best_res is None:
        return tuple(start)
    a1, b1, a2, b2, w = unpack(best_res.x)
    # Convention: component 1 is the one with the smaller prior mean
    if a1 / b1 > a2 / b2:
        a1, b1, a2, b2, w = a2, b2, a1, b1, 1.0 - w
    return (float(a1), float(b1), float(a2), float(b2), float(w))


def posterior(n, E, prior=DEFAULT_PRIOR):
    """Posterior shapes, rates and weights for one pair."""
    a1, b1, a2, b2, w = prior
    l1 = np.log(w) + _log_nb(n, E, a1, b1)
    l2 = np.log1p(-w) + _log_nb(n, E, a2, b2)
    q1 = float(np.exp(l1 - np.logaddexp(l1, l2)))
    return (a1 + n, b1 + E, a2 + n, b2 + E, q1)


def ebgm_eb05(n, E, prior=DEFAULT_PRIOR, q=0.05):
    """Return (EBGM, EB_q) for observed n and expected E."""
    A1, B1, A2, B2, Q1 = posterior(n, E, prior)
    Q2 = 1.0 - Q1
    ebgm = float(np.exp(Q1 * (digamma(A1) - np.log(B1)) + Q2 * (digamma(A2) - np.log(B2))))
    # Vectorized C-level Gamma CDF using gammainc/gammaincinv
    q_lo1 = gammaincinv(A1, q) / B1
    q_lo2 = gammaincinv(A2, q) / B2
    lo, hi = min(float(q_lo1), float(q_lo2)), max(float(q_lo1), float(q_lo2))
    for _ in range(100):
        mid = 0.5 * (lo + hi)
        if Q1 * gammainc(A1, B1 * mid) + Q2 * gammainc(A2, B2 * mid) < q:
            lo = mid
        else:
            hi = mid
    return ebgm, 0.5 * (lo + hi)


def compute_ebgm_batch(n11, n1x, nx1, nxx, prior=None, q=0.05):
    """Vectorized batch EBGM and EB05 calculation across arrays."""
    n = np.asarray(n11, dtype=float)
    E = np.asarray(n1x, dtype=float) * np.asarray(nx1, dtype=float) / float(nxx)
    ebgm_out = np.full(len(n), np.nan, dtype=float)
    eb05_out = np.full(len(n), np.nan, dtype=float)
    valid = E > 0
    if not np.any(valid):
        return ebgm_out, eb05_out

    nv, Ev = n[valid], E[valid]
    a1, b1, a2, b2, w = prior or DEFAULT_PRIOR
    l1 = np.log(w) + _log_nb(nv, Ev, a1, b1)
    l2 = np.log1p(-w) + _log_nb(nv, Ev, a2, b2)
    Q1 = np.exp(l1 - np.logaddexp(l1, l2))
    Q2 = 1.0 - Q1

    A1, B1 = a1 + nv, b1 + Ev
    A2, B2 = a2 + nv, b2 + Ev
    ebgm_v = np.exp(Q1 * (digamma(A1) - np.log(B1)) + Q2 * (digamma(A2) - np.log(B2)))

    q1 = gammaincinv(A1, q) / B1
    q2 = gammaincinv(A2, q) / B2
    lo = np.minimum(q1, q2)
    hi = np.maximum(q1, q2)
    for _ in range(100):
        mid = 0.5 * (lo + hi)
        cdf = Q1 * gammainc(A1, B1 * mid) + Q2 * gammainc(A2, B2 * mid)
        less = cdf < q
        lo = np.where(less, mid, lo)
        hi = np.where(less, hi, mid)

    ebgm_out[valid] = np.round(ebgm_v, 4)
    eb05_out[valid] = np.round(0.5 * (lo + hi), 4)
    return ebgm_out, eb05_out


def compute_ebgm(ct: dict, prior=None) -> dict:
    """EBGM and EB05 for one 2x2 table.

    ct    : dict with keys n11, n1x, nx1, nxx
    prior : fitted prior from fit_prior(); DEFAULT_PRIOR if None
    Signal criterion: EB05 > 2
    """
    n11, n1x, nx1, nxx = ct["n11"], ct["n1x"], ct["nx1"], ct["nxx"]
    if nxx == 0 or n1x == 0 or nx1 == 0:
        return {"ebgm": None, "eb05": None}
    E = (n1x * nx1) / nxx
    if E <= 0:
        return {"ebgm": None, "eb05": None}
    try:
        ebgm, eb05 = ebgm_eb05(float(n11), float(E), prior or DEFAULT_PRIOR)
        return {"ebgm": round(ebgm, 4), "eb05": round(eb05, 4)}
    except Exception:
        return {"ebgm": None, "eb05": None}
