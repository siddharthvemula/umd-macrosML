# The math that turns the photo model's output into dish probabilities. It uses numpy, not
# torch, so the hosted API can do it without loading torch (~1 GB on disk). Used by
# ml/plate_scorer.py (laptop), api/remote_scorer.py (Vercel) and ml/recognizer.py.

import numpy as np


def log_softmax(scores: np.ndarray) -> np.ndarray:
    """Turn each row of raw scores into log-probabilities (whose exp() adds up to 1 per row).

    Example:
        np.exp(log_softmax(np.array([[1.0, 1.0]])))  # -> [[0.5, 0.5]]
    """
    # Subtracting the biggest score first keeps exp() from overflowing; it doesn't change the result.
    shifted = scores - scores.max(axis=-1, keepdims=True)
    return shifted - np.log(np.exp(shifted).sum(axis=-1, keepdims=True))


def average_votes(views: np.ndarray, texts: np.ndarray, scale: float) -> np.ndarray:
    """Let each view split 1 vote over the texts (a softmax), then average the views.

    Args:
        views: one embedding per view of the photo (rows of length 1).
        texts: one embedding per text (rows of length 1).
        scale: the model's learned multiplier for similarities.

    Returns:
        The log of each text's average vote. rank_menu_items applies a softmax to scores,
        and the softmax of these logs gives the averages back.

    Example:
        # one view is all fries, the other all rice: each food gets half the votes
        np.exp(average_votes(np.eye(2), np.eye(2), 100.0))  # -> [0.5, 0.5]
    """
    votes = log_softmax((views @ texts.T).astype(np.float64) * scale)
    # Averaging in log space keeps tiny probabilities from rounding to 0.
    biggest = votes.max(axis=0)
    return biggest + np.log(np.exp(votes - biggest).mean(axis=0))
