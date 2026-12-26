import os
import time

from cornet.tools import workshop


def test_a_request_folder_has_in_and_out_and_names_cannot_leave_it(tmp_path):
    folder = workshop.new_folder(tmp_path)
    assert (folder / "in").is_dir() and (folder / "out").is_dir()
    (folder / "out" / "a.png").write_bytes(b"x")
    outside = tmp_path / "secret.txt"
    outside.write_text("no")
    os.symlink(outside, folder / "out" / "link.txt")
    assert workshop.inside(folder, "out/a.png") == (folder / "out" / "a.png").resolve()
    for bad in ("../secret.txt", "/etc/passwd", "out/../../secret.txt", "out/link.txt", "out/missing.png", "", "out"):
        assert workshop.inside(folder, bad) is None


def test_names_are_never_reused_and_old_folders_go(tmp_path):
    folder = workshop.new_folder(tmp_path)
    first = workshop.unique(folder, "image", ".png")
    first.write_bytes(b"x")
    assert workshop.unique(folder, "image", ".png").name == "image-2.png" and workshop.listing(folder) == [("out/image-1.png", 1)]
    old = workshop.new_folder(tmp_path, now=time.time() - 9 * 86400)
    os.utime(old, (time.time() - 9 * 86400,) * 2)
    workshop.prune(tmp_path)
    assert not old.exists() and folder.exists()
    for n in range(35):
        workshop.new_folder(tmp_path, now=time.time() + n)
    assert len(list(tmp_path.iterdir())) <= workshop.KEEP


def test_only_the_persons_own_working_places_and_pictures_from_the_web_can_be_brought_in(tmp_path):
    import pytest
    home, folder = tmp_path / "home", workshop.new_folder(tmp_path / "work")
    (home / "Desktop").mkdir(parents=True)
    (home / ".ssh").mkdir()
    (home / "Desktop" / "ref.png").write_bytes(b"png")
    (home / "Desktop" / "notes.exe").write_bytes(b"x")
    (home / ".ssh" / "id_rsa.txt").write_text("secret")
    got = workshop.bring_from_disk(folder, str(home / "Desktop" / "ref.png"), home=home)
    assert got == folder / "in" / "ref.png" and got.read_bytes() == b"png"
    assert workshop.bring_from_disk(folder, str(home / "Desktop" / "ref.png"), home=home).name == "ref-2.png"   # never over an earlier file
    for bad in (str(home / ".ssh" / "id_rsa.txt"), str(home / "Desktop" / "notes.exe"), str(home / "Desktop" / "missing.png"), "/etc/hosts", str(home / "Desktop" / ".." / ".ssh" / "id_rsa.txt")):
        with pytest.raises(workshop.NotBrought):
            workshop.bring_from_disk(folder, bad, home=home)
    assert workshop.save_download(folder, b"x", "image/jpeg; charset=x", "www.example.com").name == "www-example-com.jpg"
    for bad_type, size in (("text/html", 10), ("image/png", workshop.MAX_DOWNLOAD_BYTES + 1)):
        with pytest.raises(workshop.NotBrought):
            workshop.save_download(folder, b"x" * size, bad_type)


def test_the_newest_download_is_the_file_the_browser_just_saved_and_nothing_stale_or_unfinished(tmp_path):
    import pytest
    home = tmp_path
    downloads = home / "Downloads"
    downloads.mkdir()
    now = time.time()
    old, new, partial = downloads / "old.png", downloads / "new.jpeg", downloads / "x.png.crdownload"
    for path, age in ((old, 3000), (new, 60), (partial, 5)):
        path.write_bytes(b"x")
        os.utime(path, (now - age, now - age))
    assert workshop.newest_download(home, now=now) == new.resolve()
    new.unlink()
    with pytest.raises(workshop.NotBrought):
        workshop.newest_download(home, now=now)   # the old one is too old and the partial one is not a finished file
