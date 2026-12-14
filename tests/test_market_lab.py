import hashlib
import pytest
from observability.meo_market_lab import depth, flow, save


def test_ranges():
    b = depth(dict(bids=[[99.95, 2],[95, 5]], asks=[[100.05, 4],[110, 2]]), 100, 9)
    assert (b['buy'], b['sell']) == (200,400)
    assert b['bands']['500'][0] == [700,95,500]
    assert b['bands']['1000'] == [None, [600,100.05,400]]


@pytest.mark.parametrize("levels", [[[99,2],[99,1]], [[101,1]], [[99,-1]], [[98,1],[99,1]]])
def test_invalid(levels):
    with pytest.raises(ValueError):
        depth(dict(bids=levels, asks=[[101,2]]),1,3)


def test_flow():
    t=dict(id="a",timestamp=90000,side="buy",amount=2,price=5)
    assert flow([t,t],10,91000)['buy']==20
    assert flow([t],10,150000) is None
    with pytest.raises(ValueError):
        flow([t,dict(t,side="sell")],10,91000)


def test_file(tmp_path):
    save(tmp_path,dict(assets={}))
    sha,raw=(tmp_path/'samples.jsonl').read_bytes().strip().split(b' ',1)
    assert sha.decode()==hashlib.sha256(raw).hexdigest()
    assert raw==(tmp_path/'books.json').read_bytes()
