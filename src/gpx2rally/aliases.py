"""Names for the types used throughout the numpy modules."""

from collections.abc import Callable

import numpy as np

Array = np.ndarray
Surface = Callable[[Array], Array]  # plan points (n, 2) -> one value each: height of the ground, clearance, test...
Say = Callable[[str], object]  # shows a message to the user
