# RC-1: rate bounds
@mark.parametrize(
    'rate', [5], ids=['SPEC-1']
)
def test_rate(rate):
    """Check TC-1 against https://example.invalid/records/SW-1."""
    # SYS-1
    assert rate > 0, 'TR-1 is not a trace reference here'


def test_without_reference():
    pass
