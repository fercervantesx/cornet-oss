from cornet.agent import jevnet


def test_jev_questions_go_to_typesafe_with_the_persons_own_key_and_to_nobody_without_one():
    jevnet.forget()
    assert jevnet.credential(lambda: "ts-key") == "ts-key"
    jevnet.forget()
    assert jevnet.credential(lambda: None) is None                       # no key: the rules decide
    jevnet.forget()
    assert jevnet.credential(lambda: "") is None


def test_a_credential_is_reused_for_a_moment_and_read_again_after_it():
    jevnet.forget()
    clock = {"t": 0.0}
    reads = []
    key = lambda: (reads.append(1), "ts-key")[1]
    for _ in range(3):
        jevnet.credential(key, now=lambda: clock["t"])
    assert len(reads) == 1
    jevnet.forget()
    jevnet.credential(key, now=lambda: clock["t"])
    assert len(reads) == 2
    clock["t"] = 100.0
    jevnet.credential(key, now=lambda: clock["t"])
    assert len(reads) == 3
