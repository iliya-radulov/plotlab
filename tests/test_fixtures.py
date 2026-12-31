"""The committed fixtures are exactly what tests/make_fixtures.py writes."""

import pandas as pd
from make_fixtures import FILES, FIXTURES, main


def test_fixtures_are_reproducible(tmp_path, capsys):
    main(tmp_path)
    capsys.readouterr()
    assert {p.name for p in FIXTURES.iterdir() if not p.name.startswith(".")} == set(FILES)
    for name in FILES:
        new, old = tmp_path / name, FIXTURES / name
        if name.endswith(".parquet") and not name.startswith("broken"):
            # the bytes depend on the pyarrow version, the table does not
            pd.testing.assert_frame_equal(pd.read_parquet(new), pd.read_parquet(old))
        else:
            assert new.read_bytes() == old.read_bytes(), name
