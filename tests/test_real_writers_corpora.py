"""Corpus loaders for the real-writer accuracy test. All blog text here is made up."""

import hashlib
import itertools
import random

import pytest

from validation.class_reading.run import COMMON, part_of
from validation.real_writers import corpora


def _split(writer):
    return (
        "dev"
        if int(hashlib.sha256(f"rw90-v1:{writer}".encode()).hexdigest(), 16) % 100 < 50
        else "holdout"
    )


def _name(unused, split=None):
    """First made-up blogger number in the wanted bucket and split."""
    for n in itertools.count(1000):
        w = f"b{n}"
        if (part_of(w) == "unused") == unused and split in (None, _split(w)):
            return str(n)


def _post(seed, words=320):
    r = random.Random(seed)
    common = sorted(COMMON)
    return " ".join(
        r.choice(common)
        if i % 2
        else "".join(r.choice("abcdefghijklmnopqrstuvwxyz") for _ in range(6))
        for i in range(words)
    )


def _blog(folder, name, age, posts):
    body = "".join(f"<date>1,May,2004</date>\n<post>\n{p}\n</post>\n" for p in posts)
    (folder / f"{name}.female.{age}.Student.Aries.xml").write_text(
        f"<Blog>\n{body}</Blog>\n", encoding="latin-1"
    )


def _posts(name, n=4, words=320):
    return [_post(f"{name}-{k}", words) for k in range(n)]


@pytest.fixture
def blogs(tmp_path):
    dev, hold, seen = _name(True, "dev"), _name(True, "holdout"), _name(False)
    # dev blogger: one long post to cut, one short post to drop, one near copy to drop
    long = _post("long", 900)
    _blog(tmp_path, dev, 15, [long, *_posts(dev, 3), _post("short", 299), long + " again"])
    _blog(tmp_path, hold, 25, _posts(hold))
    _blog(tmp_path, seen, 25, _posts(seen))
    return tmp_path, dev, hold, long


def test_only_unused_bucket_bloggers_load_and_split_filters(blogs):
    folder, dev, hold, _ = blogs
    a, b = corpora.load_blogs(folder, "dev"), corpora.load_blogs(folder, "holdout")
    assert {d.writer for d in a} == {"b" + dev}
    assert {d.writer for d in b} == {"b" + hold}
    assert {d.group for d in a} == {"teen"}
    assert {d.group for d in b} == {"adult"}
    assert len({d.doc_id for d in a + b}) == len(a + b)


def test_word_cut_short_drop_and_near_copy(blogs):
    folder, dev, _, long = blogs
    docs = corpora.load_blogs(folder, "dev")
    assert len(docs) == 4  # long + 3; the 299-word post and the near copy are gone
    assert sorted(len(d.text.split()) for d in docs) == [320, 320, 320, 600]
    assert max(docs, key=lambda d: len(d.text)).text.split() == long.split()[:600]


@pytest.mark.parametrize("age,group", [(17, "teen"), (18, "adult")])
def test_age_boundary(tmp_path, age, group):
    name = _name(True, "dev")
    _blog(tmp_path, name, age, _posts(name))
    assert {d.group for d in corpora.load_blogs(tmp_path, "dev")} == {group}


def test_writer_needs_four_usable_posts(tmp_path):
    name = _name(True, "dev")
    _blog(tmp_path, name, 30, [*_posts(name, 3), _post("short", 100)])
    assert corpora.load_blogs(tmp_path, "dev") == []


def test_non_prose_and_repetitive_posts_drop(tmp_path):
    name = _name(True, "dev")
    listing = " ".join(f"item{chr(97 + i % 26)}{chr(97 + i // 26)}" for i in range(320))
    repetitive = "the and of " * 120
    _blog(tmp_path, name, 30, [*_posts(name, 4), listing, repetitive])
    assert len(corpora.load_blogs(tmp_path, "dev")) == 4


def test_empty_dir_and_bad_split_raise(tmp_path):
    with pytest.raises(FileNotFoundError):
        corpora.load_blogs(tmp_path, "dev")
    with pytest.raises(ValueError):
        corpora.load_blogs(tmp_path, "test")


def test_riddell_juola():
    if not corpora.RIDDELL_JUOLA.is_dir():
        pytest.skip("Riddell-Juola baselines not present")
    docs = corpora.load_riddell_juola()
    writers = {d.writer for d in docs}
    print(f"riddell_juola: {len(writers)} writers, {len(docs)} docs")
    assert len(writers) >= 60
    assert {d.group for d in docs} == {"adult"}
    assert all(300 <= len(d.text.split()) <= 600 for d in docs)
    assert all(d.doc_id.startswith(d.writer) for d in docs)
    assert len({d.doc_id for d in docs}) == len(docs)
