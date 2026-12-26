"""The pointer and drawing layer (app/draw_overlay.py)."""


def test_points_on_a_second_display_land_inside_that_displays_layer():
    from types import SimpleNamespace
    from cornet.app.draw_overlay import to_local
    def frame(x, y, w, h): return SimpleNamespace(origin=SimpleNamespace(x=x, y=y), size=SimpleNamespace(width=w, height=h))
    laptop = frame(0, 0, 1728, 1117)
    assert to_local(100, 200, laptop, 1117) == (100, 917)                         # the primary display: just flip y
    above = frame(-200, 1117, 2560, 1440)                                        # an external display above and left of it
    # its top-left corner is at global (-200, -1440); a point 50 points in from that corner:
    assert to_local(-150, -1390, above, 1117) == (50, 1390)                      # 50 right, 50 down from its top (1440 - 50 up)
    right = frame(1728, 300, 1920, 1080)                                         # to the right, its bottom 300 above the laptop's
    top = 1117 - (300 + 1080)                                                    # = -263: its top edge in global y
    assert to_local(1728 + 10, top + 20, right, 1117) == (10, 1060)
