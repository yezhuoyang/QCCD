"""Not for merging: proves that a failing test keeps a pull request out of main."""


def test_this_fails_on_purpose():
    assert 1 == 2
