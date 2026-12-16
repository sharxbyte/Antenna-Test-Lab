"""Pictures and plain words of the materials."""
import numpy as np

from rcsrange import looks
from rcsrange.materials import films, library


def test_every_material_is_described_and_pictured():
    lib = library()
    for k in [*lib, *films()]:
        assert looks.look(k), f"no row in descriptions.csv matches {k}"
        a = looks.picture(k, 32)
        assert a.shape == (32, 32, 3) and a.dtype == np.uint8 and np.array_equal(a, looks.picture(k, 32))
    for k, m in lib.items():
        said = dict(looks.describe(m, 10e9))
        assert all(said.values()) and "Toward radar" in said and "Common uses" in said, k
