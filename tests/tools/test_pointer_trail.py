from cornet.tools import pointer_trail as pt


def line(n=30, dx=10.0, dy=0.0, x=100.0, y=100.0, dt=0.033):
    return [(i * dt, x + i * dx, y + i * dy) for i in range(n)]


def test_a_pointer_left_resting_or_nudged_is_not_a_trail():
    assert not pt.moved([(i * 0.03, 500.0, 400.0) for i in range(60)])                       # never moved
    assert not pt.moved([(i * 0.03, 500.0 + (i % 3), 400.0) for i in range(60)])            # a jitter
    assert not pt.moved(line(n=8, dx=10))                                                      # 70 points: too little
    assert pt.moved(line(n=30, dx=10))                                                         # a real sweep


def test_a_path_that_returns_to_where_it_began_does_not_count():
    there_and_back = [(i * 0.03, 100.0 + (60 if i % 2 else 0), 100.0) for i in range(40)]      # long total, never gets far
    assert not pt.moved(there_and_back)


def test_resting_places_are_found_in_the_order_visited():
    a = [(i * 0.05, 200.0, 200.0) for i in range(10)]                    # 0.45 s at A
    travel = [(0.5 + i * 0.03, 200.0 + i * 40, 200.0) for i in range(1, 8)]
    b = [(0.8 + i * 0.05, 520.0, 210.0) for i in range(10)]              # 0.45 s at B
    found = pt.dwells(a + travel + b)
    assert len(found) == 2 and found[0][0] < found[1][0] and abs(found[0][0] - 200) < 5 and abs(found[1][0] - 520) < 5
    assert pt.dwells(travel) == []                                       # passing through is not resting


def test_the_box_surrounds_the_path_keeps_a_minimum_size_and_gives_up_when_it_is_most_of_the_screen():
    samples = [(0, 800.0, 500.0), (0.1, 900.0, 560.0), (0.2, 1000.0, 520.0)]
    x, y, w, h = pt.box(samples, (2560.0, 1440.0))
    assert x <= 800 - pt.MARGIN + 1 and x + w >= 1000 + pt.MARGIN - 1 and w >= pt.MIN_BOX[0] and h >= pt.MIN_BOX[1]
    assert pt.box([(0, 10.0, 10.0), (1, 2500.0, 1400.0)], (2560.0, 1440.0)) is None
    x, y, w, h = pt.box([(0, 5.0, 5.0), (0.1, 60.0, 40.0)], (2560.0, 1440.0))
    assert x == 0 and y == 0                                              # clamped to the display
    assert pt.box([(0, 1300.0, 900.0), (0.1, 1400.0, 950.0)], (2560.0, 1440.0), origin=(1280.0, 0.0))[0] >= 0

