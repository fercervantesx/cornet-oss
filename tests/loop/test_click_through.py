from types import SimpleNamespace

from cornet.loop import click_through as ct


def window(x, y, w, h, visible=True, ignoring=False):
    box = SimpleNamespace(ignoring=ignoring)
    box.frame = lambda: SimpleNamespace(origin=SimpleNamespace(x=x, y=y), size=SimpleNamespace(width=w, height=h))
    box.isVisible = lambda: visible
    box.ignoresMouseEvents = lambda: box.ignoring
    box.setIgnoresMouseEvents_ = lambda value: setattr(box, "ignoring", value)
    return box


def test_a_point_is_found_under_a_window_in_top_left_screen_coordinates():
    card = (1100, 600, 400, 300)   # cocoa: bottom-left origin, screen 1000 tall -> covers top-left y from 100 to 400
    assert ct.over(card, [(1345, 150)], 1000) and not ct.over(card, [(1345, 450)], 1000) and not ct.over(card, [(900, 150)], 1000)


def test_windows_over_a_click_ignore_the_mouse_until_it_is_done_and_others_are_left_alone():
    card, elsewhere, hidden = window(1100, 600, 400, 300), window(0, 0, 300, 300), window(1100, 600, 400, 300, visible=False)
    restore, waited = [], []
    with ct.click_through([(1345, 150)], windows=[card, elsewhere, hidden], primary_height=1000, later=lambda s, fn: restore.append(fn), wait=lambda: waited.append(1)) as held:
        assert held == [card] and card.ignoring and not elsewhere.ignoring and not hidden.ignoring
    assert card.ignoring and len(restore) == 1 and waited == [1]   # it takes the mouse again a moment later, not at once; and the run loop turned once after the flag was set
    restore[0]()
    assert not card.ignoring


def test_windows_come_back_even_when_the_action_fails():
    card, restore = window(1100, 600, 400, 300), []
    try:
        with ct.click_through([(1345, 150)], windows=[card], primary_height=1000, later=lambda s, fn: restore.append(fn), wait=lambda: None):
            raise RuntimeError("the click failed")
    except RuntimeError:
        pass
    restore[0]()
    assert not card.ignoring


def test_a_window_that_caught_the_click_anyway_is_noticed_and_hidden_for_a_moment():
    card = window(1100, 600, 400, 300)
    card.key = False
    card.isKeyWindow = lambda: card.key
    card.hidden, card.shown = False, False
    card.orderOut_ = lambda _: setattr(card, "hidden", True)
    card.orderFrontRegardless = lambda: setattr(card, "shown", True)
    later = []
    with ct.click_through([(1345, 150)], windows=[card], primary_height=1000, later=lambda s, fn: later.append(fn), wait=lambda: None) as held:
        keyed = {id(w) for w in held if w.isKeyWindow()}
        card.key = True                                        # the click became the card's: it was not click-through after all
    assert ct.caught(held, keyed) == [card]
    ct.get_out_of_the_way([card], later=lambda s, fn: later.append(fn))
    assert card.hidden and not card.shown
    later[-1]()
    assert card.shown
    assert ct.caught([card], {id(card)}) == []                 # it was already key before the click: nothing to say
